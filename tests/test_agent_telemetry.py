import contextlib
import sys
import types

import pytest

from app.backend.runtime import create_backend_module


def test_agent_telemetry_redacts_text_and_disabled_scope_is_noop(monkeypatch):
    backend = create_backend_module("test_agent_telemetry")
    summary = backend._agent_telemetry_safe({"message": "sk-secret-value", "count": 2})
    assert summary["message"]["chars"] == len("sk-secret-value")
    assert "sk-secret-value" not in str(summary)

    monkeypatch.setattr(backend, "LANGFUSE_ENABLED", False)
    with backend.agent_telemetry_chat("private prompt", "session-1", 1) as telemetry:
        telemetry.event("policy_check", input_data={"prompt": "private prompt"})
        assert telemetry.trace_id == ""


def test_agent_kuaishou_metrics_context_ignores_null_video_context():
    backend = create_backend_module("test_agent_kuaishou_metrics_context")

    assert backend._agent_kuaishou_metrics_context({"videoContext": None}) is None


def test_agent_telemetry_does_not_replace_body_exception(monkeypatch):
    backend = create_backend_module("test_agent_telemetry_exception")

    @contextlib.contextmanager
    def observation(**_kwargs):
        yield types.SimpleNamespace(trace_id="trace", id="observation", update=lambda **_values: None)

    class FakeLangfuse:
        def __init__(self, **_kwargs):
            pass

        start_as_current_observation = staticmethod(observation)

    @contextlib.contextmanager
    def propagate_attributes(**_kwargs):
        yield

    monkeypatch.setattr(backend, "_agent_telemetry_active", lambda: True)
    monkeypatch.setattr(backend, "_agent_telemetry_endpoint_available", lambda: True)
    monkeypatch.setattr(backend, "LANGFUSE_PUBLIC_KEY", "public")
    monkeypatch.setattr(backend, "LANGFUSE_SECRET_KEY", "secret")
    monkeypatch.setitem(sys.modules, "langfuse", types.SimpleNamespace(
        Langfuse=FakeLangfuse,
        propagate_attributes=propagate_attributes,
    ))

    with pytest.raises(ValueError, match="body failure"):
        with backend.agent_telemetry_chat("message"):
            raise ValueError("body failure")


def test_agent_telemetry_reports_unavailable_endpoint_with_action(monkeypatch, caplog):
    backend = create_backend_module("test_agent_telemetry_unavailable")

    monkeypatch.setattr(backend, "LANGFUSE_HOST", "http://127.0.0.1:3300")
    monkeypatch.setattr(
        backend._telemetry_socket,
        "create_connection",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ConnectionRefusedError()),
    )
    backend._AGENT_TELEMETRY_PROBE_CACHE.clear()

    with caplog.at_level("WARNING"):
        assert backend._agent_telemetry_endpoint_available() is False
        assert backend._agent_telemetry_endpoint_available() is False

    messages = [record.getMessage() for record in caplog.records if "langfuse telemetry unavailable" in record.getMessage()]
    assert len(messages) == 1
    assert "reason = connection_refused" in messages[0]
    assert "docker compose up -d" in messages[0]
    assert "LANGFUSE_ENABLED=false" in messages[0]
