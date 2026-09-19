"""Agent 工作流 Run/Step 状态、幂等和受控任务操作。"""

from __future__ import annotations

import hashlib as _hashlib
import json as _json
import threading as _threading
import time as _time
import uuid as _uuid


_AGENT_RUN_TERMINAL = {"success", "partial", "failed", "cancelled"}
_AGENT_STEP_SUCCESS = {"success", "reused"}
_AGENT_STEP_FAILED = {"failed", "abnormal"}
_AGENT_STEP_ACTIVE = {"running", "waiting_publish"}
_AGENT_RUN_COLUMNS = "id, owner_user_id, session_id, proposal_id, proposal_key, action, status, idempotency_key, error_reason, created_at, started_at, finished_at, updated_at"
_AGENT_STEP_COLUMNS = "id, run_id, owner_user_id, ordinal, kind, action, video_id, workflow_job_id, candidate_analysis_job_id, retry_of_step_id, status, error_reason, created_at, updated_at"
_AGENT_WORKFLOW_CACHE_LOCK = _threading.Lock()
_AGENT_WORKFLOW_CACHE_CLIENT = None
_AGENT_WORKFLOW_CACHE_FAILURE_AT = 0.0


def _agent_workflow_owner():
    owner = _agent_current_user_id()
    if owner is None:
        raise PermissionError("登录用户不能为空")
    return int(owner)


def _agent_workflow_idempotency(owner, session_id, proposal_id, proposal_key):
    return _hashlib.sha256(f"{owner}:{session_id}:{proposal_key}:{proposal_id}".encode("utf-8")).hexdigest()


def _agent_workflow_row(row):
    item = dict(row or {})
    return {
        "id": str(item.get("id") or ""), "ownerUserId": item.get("owner_user_id"),
        "sessionId": str(item.get("session_id") or ""), "proposalId": str(item.get("proposal_id") or ""),
        "proposalKey": str(item.get("proposal_key") or ""), "action": str(item.get("action") or ""),
        "status": str(item.get("status") or "queued"), "idempotencyKey": str(item.get("idempotency_key") or ""),
        "errorReason": str(item.get("error_reason") or ""), "createdAt": item.get("created_at") or "",
        "startedAt": item.get("started_at") or "", "finishedAt": item.get("finished_at") or "", "updatedAt": item.get("updated_at") or "",
    }


def _agent_workflow_step_row(row):
    item = dict(row or {})
    return {
        "id": str(item.get("id") or ""), "runId": str(item.get("run_id") or ""), "ordinal": int(item.get("ordinal") or 0),
        "kind": str(item.get("kind") or "workflow"), "action": str(item.get("action") or ""),
        "status": str(item.get("status") or "queued"), "errorReason": str(item.get("error_reason") or ""),
        "videoId": str(item.get("video_id") or ""), "workflowJobId": str(item.get("workflow_job_id") or ""),
        "candidateAnalysisJobId": str(item.get("candidate_analysis_job_id") or ""), "retryOfStepId": str(item.get("retry_of_step_id") or ""),
        "createdAt": item.get("created_at") or "", "updatedAt": item.get("updated_at") or "",
    }


def create_agent_workflow_run(session_id, proposal_id, proposal_key, action, *, workflow_jobs=None, analysis_jobs=None):
    owner = _agent_workflow_owner()
    session_id, proposal_id, proposal_key = (str(value or "").strip() for value in (session_id, proposal_id, proposal_key))
    if not session_id or not proposal_id or not proposal_key:
        raise ValueError("Agent 工作流缺少提案归属")
    idem = _agent_workflow_idempotency(owner, session_id, proposal_id, proposal_key)
    run_id = f"agent_run_{_uuid.uuid4().hex}"
    workflow_jobs = [item for item in workflow_jobs or [] if isinstance(item, dict) and item.get("id")]
    analysis_jobs = [item for item in analysis_jobs or [] if isinstance(item, dict) and item.get("id")]
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT {_AGENT_RUN_COLUMNS} FROM agent_workflow_runs WHERE idempotency_key = %s", (idem,))
        existing = cursor.fetchone()
        if existing:
            run_id = existing["id"]
        else:
            cursor.execute("INSERT INTO agent_workflow_runs (id, owner_user_id, session_id, proposal_id, proposal_key, action, idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s)", (run_id, owner, session_id, proposal_id, proposal_key, str(action or "workflow"), idem))
        cursor.execute("SELECT COUNT(*) AS total FROM agent_workflow_steps WHERE run_id = %s", (run_id,))
        if int(cursor.fetchone()["total"] or 0) == 0:
            ordinal = 0
            for kind, items, field in (("workflow", workflow_jobs, "workflow_job_id"), ("candidate_analysis", analysis_jobs, "candidate_analysis_job_id")):
                for item in items:
                    step_id = f"agent_step_{_uuid.uuid4().hex}"
                    step_key = f"{idem}:{kind}:{item['id']}"
                    cursor.execute(f"INSERT INTO agent_workflow_steps (id, run_id, owner_user_id, ordinal, kind, action, video_id, {field}, idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING", (step_id, run_id, owner, ordinal, kind, str(action or kind), item.get("videoId") or "", str(item["id"]), step_key))
                    ordinal += 1
        conn.commit()
    return get_agent_workflow_run(run_id)


def _agent_workflow_cache_key(owner, run_id):
    return f"{REDIS_KEY_PREFIX}:agent:workflow:{int(owner)}:{str(run_id)}"


def _agent_workflow_cache_client():
    global _AGENT_WORKFLOW_CACHE_CLIENT, _AGENT_WORKFLOW_CACHE_FAILURE_AT
    if not REDIS_ENABLED:
        return None
    with _AGENT_WORKFLOW_CACHE_LOCK:
        if _AGENT_WORKFLOW_CACHE_CLIENT is not None:
            return _AGENT_WORKFLOW_CACHE_CLIENT
        try:
            import redis
            _AGENT_WORKFLOW_CACHE_CLIENT = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=0.2, socket_timeout=0.2)
            return _AGENT_WORKFLOW_CACHE_CLIENT
        except Exception as exc:
            now = _time.monotonic()
            if now - _AGENT_WORKFLOW_CACHE_FAILURE_AT > 60:
                _AGENT_WORKFLOW_CACHE_FAILURE_AT = now
                backend_logger.warning("agent workflow cache init failed : error_type = %s", exc.__class__.__name__)
            return None


def _agent_workflow_cache_log_failure(exc):
    global _AGENT_WORKFLOW_CACHE_FAILURE_AT
    now = _time.monotonic()
    if now - _AGENT_WORKFLOW_CACHE_FAILURE_AT > 60:
        _AGENT_WORKFLOW_CACHE_FAILURE_AT = now
        backend_logger.warning("agent workflow cache unavailable : error_type = %s", exc.__class__.__name__)


def _agent_workflow_cache_get(owner, run_id):
    client = _agent_workflow_cache_client()
    if client is None:
        return None
    try:
        raw = client.get(_agent_workflow_cache_key(owner, run_id))
        return _json.loads(raw) if raw else None
    except Exception as exc:
        _agent_workflow_cache_log_failure(exc)
        return None


def _agent_workflow_cache_set(owner, item):
    if item.get("status") not in {"queued", "running", "waiting_publish"}:
        return
    client = _agent_workflow_cache_client()
    if client is None:
        return
    try:
        client.setex(_agent_workflow_cache_key(owner, item["id"]), max(1, int(AGENT_WORKFLOW_CACHE_TTL_SECONDS)), _json.dumps(item, ensure_ascii=False, default=str))
    except Exception as exc:
        _agent_workflow_cache_log_failure(exc)


def _agent_workflow_cache_delete(owner, run_id):
    client = _agent_workflow_cache_client()
    if client is None:
        return
    try:
        client.delete(_agent_workflow_cache_key(owner, run_id))
    except Exception as exc:
        _agent_workflow_cache_log_failure(exc)


def _agent_workflow_job_summary(job):
    if not job:
        return None
    return {
        "id": str(job.get("id") or ""), "videoId": str(job.get("videoId") or ""), "status": str(job.get("status") or "queued"),
        "step": str(job.get("step") or "queued"), "progress": float(job.get("progress") or 0), "message": str(job.get("message") or ""),
        "errorReason": str(job.get("errorReason") or ""), "publishConfirmationRequired": bool(job.get("publishConfirmationRequired")),
        "publishConfirmationStatus": str(job.get("publishConfirmationStatus") or ""), "publishProgress": job.get("publishProgress") or {},
        "result": job.get("result") or {},
    }


def _agent_workflow_step_status(step, workflow_jobs, candidate_jobs):
    job = workflow_jobs.get(step["workflowJobId"]) if step.get("workflowJobId") else candidate_jobs.get(step.get("candidateAnalysisJobId"))
    if job is None:
        return "failed", "工作流关联任务不存在", None
    status = str(job.get("status") or "queued")
    if status == "waiting_existing":
        status = "waiting_publish"
    return status, str(job.get("errorReason") or job.get("message") or ""), job


def _agent_workflow_status(statuses, fallback="queued"):
    if not statuses:
        return fallback
    allowed = {"queued", "running", "waiting_publish", "waiting_confirmation", "paused", "success", "reused", "partial", "needs_verification", "failed", "abnormal", "cancelled"}
    normalized = [status if status in allowed else "needs_verification" for status in statuses]
    if any(status in _AGENT_STEP_ACTIVE for status in normalized):
        return "running"
    if "queued" in normalized:
        return "queued"
    if "waiting_confirmation" in normalized:
        return "waiting_confirmation"
    if "paused" in normalized:
        return "paused"
    if all(status in _AGENT_STEP_SUCCESS for status in normalized):
        return "success"
    if "partial" in normalized:
        return "partial"
    if "needs_verification" in normalized and not any(status in _AGENT_STEP_SUCCESS for status in normalized):
        return "needs_verification"
    if any(status in _AGENT_STEP_SUCCESS for status in normalized) and any(status in (_AGENT_STEP_FAILED | {"cancelled", "needs_verification"}) for status in normalized):
        return "partial"
    if any(status in _AGENT_STEP_FAILED for status in normalized):
        return "failed"
    if all(status == "cancelled" for status in normalized):
        return "cancelled"
    backend_logger.warning("agent workflow unknown status : status = %s", ",".join(normalized))
    return "needs_verification"


def _agent_persist_workflow_state(run_id, owner, run, steps, status):
    now = _candidate_now()
    changed_steps = [step for step in steps if step.get("_state_changed")]
    if not changed_steps and str(run.get("status") or "queued") == status:
        return
    with _db_connect() as conn:
        for step in steps:
            if step in changed_steps:
                step.pop("_state_changed", None)
                conn.execute("UPDATE agent_workflow_steps SET status = %s, error_reason = %s, updated_at = %s WHERE id = %s AND run_id = %s AND owner_user_id = %s", (step["status"], step.get("errorReason") or "", now, step["id"], str(run_id), owner))
        started_at = run.get("startedAt") or (now if status != "queued" else None)
        finished_at = now if status in _AGENT_RUN_TERMINAL else None
        error_reason = next((step.get("errorReason") for step in steps if step.get("errorReason")), "")
        conn.execute("UPDATE agent_workflow_runs SET status = %s, error_reason = %s, started_at = %s, finished_at = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s", (status, error_reason, started_at, finished_at, now, str(run_id), owner))
        conn.commit()


def get_agent_workflow_run(run_id):
    owner = _agent_workflow_owner()
    cached = _agent_workflow_cache_get(owner, run_id)
    if cached:
        return cached
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT {_AGENT_RUN_COLUMNS} FROM agent_workflow_runs WHERE id = %s AND owner_user_id = %s", (str(run_id), owner))
        run = cursor.fetchone()
        if not run:
            return None
        cursor.execute(f"SELECT {_AGENT_STEP_COLUMNS} FROM agent_workflow_steps WHERE run_id = %s AND owner_user_id = %s ORDER BY ordinal, created_at", (str(run_id), owner))
        raw_steps = cursor.fetchall()
        workflow_ids = [str(row["workflow_job_id"]) for row in raw_steps if row.get("workflow_job_id")]
        candidate_ids = [str(row["candidate_analysis_job_id"]) for row in raw_steps if row.get("candidate_analysis_job_id")]
        workflow_jobs, candidate_jobs = {}, {}
        if workflow_ids:
            cursor.execute(f"SELECT {_WORKFLOW_JOB_COLUMNS} FROM youtube_workflow_jobs WHERE owner_user_id = %s AND id = ANY(%s)", (owner, workflow_ids))
            workflow_jobs = {str(row["id"]): _row_to_workflow_job(row) for row in cursor.fetchall()}
        if candidate_ids:
            cursor.execute(f"SELECT {_CANDIDATE_JOB_COLUMNS} FROM candidate_analysis_jobs WHERE owner_user_id = %s AND session_id = %s AND id = ANY(%s)", (owner, str(run.get("session_id") or ""), candidate_ids))
            candidate_jobs = {str(row["id"]): _candidate_job_payload(row) for row in cursor.fetchall()}
    steps = []
    for raw_step in raw_steps:
        step = _agent_workflow_step_row(raw_step)
        old_status = step["status"]
        status, message, job = _agent_workflow_step_status(step, workflow_jobs, candidate_jobs)
        step["status"] = status
        step["message"] = message
        step["errorReason"] = message if status in _AGENT_STEP_FAILED or status == "needs_verification" else ""
        step["job"] = _agent_workflow_job_summary(job)
        step["_state_changed"] = old_status != status or str(raw_step.get("error_reason") or "") != step["errorReason"]
        steps.append(step)
    status = _agent_workflow_status([step["status"] for step in steps], str(run.get("status") or "queued"))
    item = _agent_workflow_row(run)
    item["status"] = status
    item["steps"] = [{key: value for key, value in step.items() if key != "_state_changed"} for step in steps]
    _agent_persist_workflow_state(run_id, owner, run, steps, status)
    _agent_workflow_cache_set(owner, item)
    return item


def _agent_workflow_job_runner(job):
    if str(job.get("operation") or "") == "agent_download_only":
        return run_youtube_download_job
    if str(job.get("operation") or "") in {"agent_download_then_process", "process", "workflow_publish"}:
        return run_youtube_workflow
    if str(job.get("step") or "") == "download":
        return run_youtube_download_job
    return run_youtube_workflow if any(job.get(key) for key in ("publishToDouyin", "publishToBilibili", "publishToXiaohongshu", "publishToKuaishou", "publishToTencent")) else run_youtube_translate_job


def _agent_control_item(step, status, result=None, message=""):
    return {"stepId": step.get("id") or "", "taskId": step.get("workflowJobId") or step.get("candidateAnalysisJobId") or "", "status": status, "message": message or (result or {}).get("message") or ""}


def control_agent_workflow_run(run_id, action):
    owner = _agent_workflow_owner()
    action = str(action or "").strip().lower()
    if action not in {"cancel", "pause", "resume", "retry"}:
        raise ValueError("不支持的 Agent 工作流操作")
    _agent_workflow_cache_delete(owner, run_id)
    run = get_agent_workflow_run(run_id)
    if not run:
        raise LookupError("Agent 工作流不存在")
    retryable = {"partial", "needs_verification", "failed", "abnormal", "cancelled", "paused"}
    result_items, requested, succeeded, failed, skipped = [], 0, 0, 0, 0
    for step in run.get("steps") or []:
        previous_status = step.get("status") or "queued"
        actionable = ((action != "retry" or previous_status in retryable) and (action != "resume" or previous_status in {"paused", "running"}) and (action != "pause" or previous_status in {"queued", "running"}) and (action != "cancel" or previous_status not in _AGENT_RUN_TERMINAL))
        if not actionable:
            skipped += 1
            result_items.append(_agent_control_item(step, "skipped", message="当前状态无需操作"))
            continue
        requested += 1
        should_requeue = (action == "resume" and previous_status == "paused") or (action == "retry" and previous_status in retryable)
        try:
            if step.get("workflowJobId"):
                job = control_youtube_workflow_job(step["workflowJobId"], action, owner)
                if should_requeue and job.get("status") == "queued":
                    try:
                        _submit_background_task(workflow_job_resource(job), _agent_workflow_job_runner(job), job["id"], owner_user_id=owner)
                    except Exception as exc:
                        update_youtube_workflow_job(job["id"], status="failed", step="failed", message="工作流任务未能排队", error_reason="QUEUE_SUBMIT_FAILED")
                        raise RuntimeError("工作流任务未能排队") from exc
            elif step.get("candidateAnalysisJobId"):
                session_id = run.get("sessionId") or ""
                job = control_candidate_analysis_job(step["candidateAnalysisJobId"], action, session_id=session_id) if session_id else control_candidate_analysis_job(step["candidateAnalysisJobId"], action)
                if should_requeue and job.get("status") == "queued":
                    try:
                        _submit_background_task("candidate_analysis", run_candidate_analysis_job, job["id"], owner_user_id=owner)
                    except Exception as exc:
                        _candidate_update_job(job["id"], status="failed", step="failed", message="候选分析任务未能排队", error_reason="QUEUE_SUBMIT_FAILED", finished_at=_candidate_now())
                        raise RuntimeError("候选分析任务未能排队") from exc
            else:
                skipped += 1
                result_items.append(_agent_control_item(step, "skipped", message="工作流步骤缺少关联任务"))
                continue
            succeeded += 1
            result_items.append(_agent_control_item(step, "success", job))
        except Exception as exc:
            failed += 1
            result_items.append(_agent_control_item(step, "failed", message=str(exc)[:200]))
    control_status = "noop" if requested == 0 else ("success" if failed == 0 else ("failed" if succeeded == 0 else "partial"))
    _agent_workflow_cache_delete(owner, run_id)
    response = get_agent_workflow_run(run_id) or {"id": run_id, "status": "needs_verification", "steps": []}
    response["controlResult"] = {"status": control_status, "requested": requested, "succeeded": succeeded, "failed": failed, "skipped": skipped, "items": result_items}
    return response
