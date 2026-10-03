"""Agent 的可失败 Langfuse 遥测门面。"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import hashlib
import logging as _telemetry_logging
import random as _telemetry_random
import socket as _telemetry_socket
import threading as _telemetry_threading
import time as _telemetry_time
from urllib.parse import urlparse as _telemetry_urlparse


_AGENT_TELEMETRY_CURRENT = ContextVar("agent_telemetry_current", default=None)


def _agent_telemetry_hash(value):
    return hashlib.sha256(str(value or "").encode("utf-8", "replace")).hexdigest()[:16]


def _agent_telemetry_text(value):
    text = str(value or "")
    return {"chars": len(text), "sha256": _agent_telemetry_hash(text)}


def _agent_telemetry_safe(value, depth=0):
    """只保留结构、计数和短枚举，绝不上传原始提示词、工具正文或路径。"""
    if depth >= 3:
        return {"kind": type(value).__name__}
    if isinstance(value, dict):
        return {str(key)[:48]: _agent_telemetry_safe(item, depth + 1) for key, item in list(value.items())[:20]}
    if isinstance(value, (list, tuple, set)):
        return {"count": len(value), "items": [_agent_telemetry_safe(item, depth + 1) for item in list(value)[:5]]}
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return value
    return _agent_telemetry_text(value)


def _agent_telemetry_active():
    if not LANGFUSE_ENABLED or LANGFUSE_SAMPLE_RATE <= 0:
        return False
    return LANGFUSE_SAMPLE_RATE >= 1 or _telemetry_random.random() <= LANGFUSE_SAMPLE_RATE


_AGENT_TELEMETRY_PROBE_CACHE = {}
_AGENT_TELEMETRY_PROBE_LOCK = _telemetry_threading.Lock()
_AGENT_TELEMETRY_PROBE_TTL = 30


def _agent_telemetry_endpoint():
    try:
        parsed = _telemetry_urlparse(str(LANGFUSE_HOST or ""))
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not host or parsed.scheme not in {"http", "https"} or not all(
            char.isascii() and (char.isalnum() or char in ".-:") for char in host
        ):
            raise ValueError("invalid endpoint")
        display_host = f"[{host}]" if ":" in host else host
        return host, port, f"{parsed.scheme}://{display_host}:{port}"
    except (ValueError, TypeError):
        return None, None, "invalid_endpoint"


def _agent_telemetry_failure_action(reason, host):
    if reason == "connection_refused" and host in {"localhost", "127.0.0.1", "::1"}:
        return "run docker compose up -d in the Langfuse compose directory; probe retries after 30 seconds; or set LANGFUSE_ENABLED=false and restart backend"
    if reason == "invalid_endpoint":
        return "check LANGFUSE_HOST scheme and port, then restart backend after changing environment variables"
    if reason == "connection_timeout":
        return "check endpoint network and firewall; timeout does not prove the service is stopped"
    return "check telemetry endpoint availability and exporter configuration; business execution continues"


def _agent_telemetry_endpoint_available():
    host, port, endpoint = _agent_telemetry_endpoint()
    key = _agent_telemetry_hash(LANGFUSE_HOST)
    with _AGENT_TELEMETRY_PROBE_LOCK:
        now = _telemetry_time.monotonic()
        cached = _AGENT_TELEMETRY_PROBE_CACHE.get(key)
        if cached and now - cached[0] < _AGENT_TELEMETRY_PROBE_TTL:
            return cached[1]
        reason = "invalid_endpoint"
        available = False
        if host:
            try:
                with _telemetry_socket.create_connection((host, port), timeout=0.5):
                    available = True
            except ConnectionRefusedError:
                reason = "connection_refused"
            except TimeoutError:
                reason = "connection_timeout"
            except OSError:
                reason = "connection_failed"
        # 配置地址不持久保存；有界缓存避免重复切换端点时积累状态。
        if len(_AGENT_TELEMETRY_PROBE_CACHE) >= 4 and key not in _AGENT_TELEMETRY_PROBE_CACHE:
            _AGENT_TELEMETRY_PROBE_CACHE.pop(next(iter(_AGENT_TELEMETRY_PROBE_CACHE)))
        _AGENT_TELEMETRY_PROBE_CACHE[key] = (_telemetry_time.monotonic(), available)
        if available:
            if cached and not cached[1]:
                backend_logger.info("langfuse telemetry recovered : endpoint = %s | status = available", endpoint)
            return True
        backend_logger.warning(
            "langfuse telemetry unavailable : endpoint = %s | reason = %s | impact = telemetry_only | action = %s",
            endpoint, reason, _agent_telemetry_failure_action(reason, host),
        )
        return False


class _AgentOtlpLogFilter(_telemetry_logging.Filter):
    """仅归纳 OTLP exporter 已知连接故障，未知错误仍保留安全诊断。"""
    _vidferry_otel = True

    def __init__(self):
        super().__init__()
        self.last = {}
        self.lock = _telemetry_threading.Lock()

    def filter(self, record):
        try:
            text = record.getMessage()
            if record.levelno < _telemetry_logging.WARNING:
                record.msg, record.args = sanitize_agent_output(text), ()
                return True
            lowered = text.lower()
            if any(word in lowered for word in ("connection refused", "winerror 10061", "errno 111")):
                reason = "connection_refused"
            elif "timeout" in lowered or "timed out" in lowered:
                reason = "connection_timeout" if "max retries or shutdown" not in lowered else "export_failed"
            elif "failed to establish a new connection" in lowered:
                reason = "connection_failed"
            elif "failed to export span batch" in lowered:
                reason = "export_failed"
            else:
                reason = "unknown"
            host, _port, endpoint = _agent_telemetry_endpoint()
            if reason != "unknown":
                now = _telemetry_time.monotonic()
                with self.lock:
                    key = (endpoint, reason)
                    if now - self.last.get(key, float("-inf")) < 30:
                        return False
                    self.last = {item: stamp for item, stamp in self.last.items() if now - stamp < 30}
                    self.last[key] = now
                record.msg = "otel export failed : endpoint = %s | reason = %s | impact = telemetry_only | action = %s"
                record.args = (endpoint, reason, _agent_telemetry_failure_action(reason, host))
            else:
                record.msg = "otel exporter error : reason = unknown | detail = %s"
                record.args = (sanitize_agent_output(text),)
            if record.exc_info:
                frames = record.exc_info[2]
                stack = []
                while frames:
                    stack.append(f"{frames.tb_frame.f_code.co_name} : {frames.tb_lineno}")
                    frames = frames.tb_next
                record.msg += " | error_type = %s | traceback = %s"
                record.args += (record.exc_info[0].__name__, " -> ".join(stack))
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
            return True
        except Exception:
            record.msg = "otel exporter error : reason = log_normalization_failed | impact = telemetry_only"
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
            return True


_agent_otlp_logger = _telemetry_logging.getLogger("opentelemetry.exporter.otlp.proto.http.trace_exporter")
if not any(getattr(item, "_vidferry_otel", False) for item in _agent_otlp_logger.filters):
    _agent_otlp_logger.addFilter(_AgentOtlpLogFilter())


class _AgentTelemetryRun:
    def __init__(self, client=None, root=None, owner_user_id=None, session_id=""):
        self.client = client
        self.root = root
        self.owner_user_id = owner_user_id
        self.session_id = session_id
        self.trace_id = str(getattr(root, "trace_id", "") or "")
        self.root_observation_id = str(getattr(root, "id", "") or "")

    def event(self, name, *, input_data=None, output_data=None, metadata=None, as_type="span"):
        if not self.client or not self.root:
            return
        try:
            with self.client.start_as_current_observation(
                name=name,
                as_type=as_type,
                input=_agent_telemetry_safe(input_data or {}),
                metadata=_agent_telemetry_safe(metadata or {}),
            ) as observation:
                observation.update(output=_agent_telemetry_safe(output_data or {}))
        except Exception as exc:
            backend_logger.warning(
                "agent telemetry observation skipped : name = %s | error_type = %s",
                name,
                type(exc).__name__,
            )

    def update(self, *, output_data=None, metadata=None):
        if not self.root:
            return
        try:
            self.root.update(
                output=_agent_telemetry_safe(output_data or {}),
                metadata=_agent_telemetry_safe(metadata or {}),
            )
        except Exception as exc:
            backend_logger.warning("agent telemetry root update skipped : error_type = %s", type(exc).__name__)


@contextmanager
def agent_telemetry_chat(message, session_id="", owner_user_id=None, streamed=False):
    run = _AgentTelemetryRun(owner_user_id=owner_user_id, session_id=session_id)
    if not _agent_telemetry_active() or not LANGFUSE_PUBLIC_KEY or not LANGFUSE_SECRET_KEY:
        yield run
        return
    stack = None
    try:
        if not _agent_telemetry_endpoint_available():
            yield run
            return
        from langfuse import Langfuse, propagate_attributes

        client = Langfuse(
            public_key=LANGFUSE_PUBLIC_KEY,
            secret_key=LANGFUSE_SECRET_KEY,
            base_url=LANGFUSE_HOST,
            environment=LANGFUSE_ENVIRONMENT,
            sample_rate=LANGFUSE_SAMPLE_RATE,
        )
        stack = ExitStack()
        root = stack.enter_context(client.start_as_current_observation(
            name="agent.chat",
            as_type="span",
            input={"message": _agent_telemetry_text(message), "streamed": bool(streamed)},
            metadata={"agent_run_type": "chat"},
        ))
        run = _AgentTelemetryRun(client, root, owner_user_id=owner_user_id, session_id=session_id)
        stack.enter_context(propagate_attributes(
            user_id=str(owner_user_id or "-"),
            session_id=str(session_id or "-"),
            environment=LANGFUSE_ENVIRONMENT,
            trace_name="agent.chat",
        ))
    except Exception as exc:
        if stack is not None:
            stack.close()
        backend_logger.warning("agent telemetry disabled for request : error_type = %s", type(exc).__name__)
        yield _AgentTelemetryRun(owner_user_id=owner_user_id, session_id=session_id)
        return
    with stack:
        yield run


def _agent_telemetry_current():
    return _AGENT_TELEMETRY_CURRENT.get()


@contextmanager
def agent_telemetry_scope(run):
    token = _AGENT_TELEMETRY_CURRENT.set(run)
    try:
        yield run
    finally:
        _AGENT_TELEMETRY_CURRENT.reset(token)


def agent_telemetry_event(name, *, input_data=None, output_data=None, metadata=None, as_type="span"):
    run = _agent_telemetry_current()
    if run:
        run.event(name, input_data=input_data, output_data=output_data, metadata=metadata, as_type=as_type)


def agent_telemetry_link(**values):
    trace_id = str(values.get("trace_id") or "")
    owner_user_id = values.get("owner_user_id")
    if not trace_id or owner_user_id is None:
        return
    fields = {
        key: str(values.get(key) or "")
        for key in ("root_observation_id", "session_id", "agent_run_id", "proposal_id", "workflow_job_id", "dispatch_job_id")
    }
    try:
        with _db_connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_evaluation_links (
                    trace_id, root_observation_id, owner_user_id, session_id, agent_run_id,
                    proposal_id, workflow_job_id, dispatch_job_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (trace_id) DO UPDATE SET
                    root_observation_id = CASE WHEN EXCLUDED.root_observation_id <> '' THEN EXCLUDED.root_observation_id ELSE agent_evaluation_links.root_observation_id END,
                    session_id = CASE WHEN EXCLUDED.session_id <> '' THEN EXCLUDED.session_id ELSE agent_evaluation_links.session_id END,
                    agent_run_id = CASE WHEN EXCLUDED.agent_run_id <> '' THEN EXCLUDED.agent_run_id ELSE agent_evaluation_links.agent_run_id END,
                    proposal_id = CASE WHEN EXCLUDED.proposal_id <> '' THEN EXCLUDED.proposal_id ELSE agent_evaluation_links.proposal_id END,
                    workflow_job_id = CASE WHEN EXCLUDED.workflow_job_id <> '' THEN EXCLUDED.workflow_job_id ELSE agent_evaluation_links.workflow_job_id END,
                    dispatch_job_id = CASE WHEN EXCLUDED.dispatch_job_id <> '' THEN EXCLUDED.dispatch_job_id ELSE agent_evaluation_links.dispatch_job_id END,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (trace_id, fields["root_observation_id"], int(owner_user_id), fields["session_id"], fields["agent_run_id"], fields["proposal_id"], fields["workflow_job_id"], fields["dispatch_job_id"]),
            )
            conn.commit()
    except Exception as exc:
        backend_logger.warning("agent telemetry link skipped : error_type = %s", type(exc).__name__)


def agent_telemetry_link_current(**values):
    run = _agent_telemetry_current()
    if not run:
        return
    payload = dict(values)
    payload.setdefault("session_id", run.session_id)
    payload.update(
        trace_id=run.trace_id,
        root_observation_id=run.root_observation_id,
        owner_user_id=run.owner_user_id,
    )
    try:
        agent_telemetry_link(**payload)
    except Exception as exc:
        backend_logger.warning("agent telemetry current link skipped : error_type = %s", type(exc).__name__)


def agent_telemetry_workflow_terminal(job_id, status, *, message="", dispatch_job_id=""):
    job_id = str(job_id or "")
    if not job_id:
        return
    try:
        with _db_connect(row_factory=True) as conn:
            row = conn.execute(
                "SELECT * FROM agent_evaluation_links WHERE workflow_job_id = %s ORDER BY updated_at DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        if not row:
            return
        values = dict(row)
        agent_telemetry_link(**{**values, "dispatch_job_id": dispatch_job_id or values.get("dispatch_job_id")})
        _agent_telemetry_async_event(values, "workflow_terminal", {"status": status, "message": _agent_telemetry_text(message)})
    except Exception as exc:
        backend_logger.warning("agent telemetry workflow terminal skipped : error_type = %s", type(exc).__name__)


def agent_telemetry_dispatch_terminal(dispatch_job_id, status, *, message=""):
    dispatch_job_id = str(dispatch_job_id or "")
    if not dispatch_job_id:
        return
    try:
        with _db_connect(row_factory=True) as conn:
            row = conn.execute(
                "SELECT * FROM agent_evaluation_links WHERE dispatch_job_id = %s ORDER BY updated_at DESC LIMIT 1",
                (dispatch_job_id,),
            ).fetchone()
        if row:
            _agent_telemetry_async_event(dict(row), "workflow_terminal", {"status": status, "message": _agent_telemetry_text(message)})
    except Exception as exc:
        backend_logger.warning("agent telemetry dispatch terminal skipped : error_type = %s", type(exc).__name__)


def agent_telemetry_proposal_confirmed(proposal_id, workflow_job_ids=None, dispatch_job_id=""):
    proposal_id = str(proposal_id or "")
    if not proposal_id:
        return
    try:
        with _db_connect(row_factory=True) as conn:
            row = conn.execute(
                "SELECT * FROM agent_evaluation_links WHERE proposal_id = %s ORDER BY updated_at DESC LIMIT 1",
                (proposal_id,),
            ).fetchone()
        if not row:
            return
        link = dict(row)
        workflow_ids = [str(item or "") for item in (workflow_job_ids or []) if str(item or "")]
        for workflow_job_id in workflow_ids or [""]:
            agent_telemetry_link(**{**link, "workflow_job_id": workflow_job_id, "dispatch_job_id": dispatch_job_id})
        _agent_telemetry_async_event(
            link,
            "execution_confirm",
            {"proposal_id": proposal_id, "workflow_job_count": len(workflow_ids), "dispatch_job_id": dispatch_job_id},
        )
        _agent_telemetry_async_event(
            link,
            "workflow_dispatch",
            {"proposal_id": proposal_id, "workflow_job_count": len(workflow_ids), "dispatch_job_id": dispatch_job_id},
        )
    except Exception as exc:
        backend_logger.warning("agent telemetry execution confirmation skipped : error_type = %s", type(exc).__name__)


def _agent_telemetry_async_event(link, name, output_data):
    if not _agent_telemetry_active() or not LANGFUSE_PUBLIC_KEY or not LANGFUSE_SECRET_KEY:
        return
    if not _agent_telemetry_endpoint_available():
        return
    try:
        from langfuse import Langfuse

        client = Langfuse(public_key=LANGFUSE_PUBLIC_KEY, secret_key=LANGFUSE_SECRET_KEY, base_url=LANGFUSE_HOST, environment=LANGFUSE_ENVIRONMENT)
        span = client.start_observation(
            name=name,
            as_type="span",
            trace_context={"trace_id": link["trace_id"], "parent_span_id": link.get("root_observation_id") or None},
            metadata={"agent_run_id": link.get("agent_run_id") or "", "workflow_job_id": link.get("workflow_job_id") or ""},
        )
        span.update(output=_agent_telemetry_safe(output_data))
        span.end()
    except Exception as exc:
        backend_logger.warning("agent telemetry async observation skipped : error_type = %s", type(exc).__name__)
