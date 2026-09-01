from pathlib import Path

import pytest

from app.backend.runtime import create_backend_module


def test_sensitive_memory_rejects_bearer_and_posix_paths():
    backend = create_backend_module()
    with pytest.raises(ValueError):
        backend._agent_memory_reject_sensitive("Bearer abc123")
    with pytest.raises(ValueError):
        backend._agent_memory_reject_sensitive("/home/user/private.txt")


ROOT = Path(__file__).resolve().parents[1]


def test_durable_memory_migration_scopes_existing_items_to_legacy_until_claimed():
    migration = (ROOT / "app/db/migrations/postgresql/V038__agent_durable_memory.sql").read_text(encoding="utf-8")

    assert "owner_user_id" in migration
    assert "status" in migration
    assert "SET status = 'legacy'" in migration
    assert "idx_agent_memory_owner_active" in migration


def test_explicit_memory_commands_require_explicit_save_forget_or_update_syntax():
    backend = create_backend_module("test_agent_durable_memory_commands")

    assert backend.parse_explicit_agent_memory_command("记住：标题不要使用夸张词")["action"] == "create"
    assert backend.parse_explicit_agent_memory_command("以后按此执行：先预览再发布")["action"] == "create"
    assert backend.parse_explicit_agent_memory_command("忘记 #12")["action"] == "delete"
    assert backend.parse_explicit_agent_memory_command("更新 #12：标题保持简洁")["action"] == "update"
    assert backend.parse_explicit_agent_memory_command("我喜欢简洁标题") is None


def test_memory_selector_contract_only_receives_manifest_and_caps_selected_ids():
    backend = create_backend_module("test_agent_durable_memory_selector")
    manifest = [
        {"id": index, "type": "feedback", "title": f"规则 {index}", "description": "短描述", "version": 1}
        for index in range(1, 60)
    ]

    selector_input = backend._agent_memory_selector_input("帮我写标题", manifest)
    validated = backend._normalize_agent_memory_selector_result({
        "selectedIds": list(range(1, 10)),
        "reasons": {str(index): "relevant" for index in range(1, 10)},
    }, manifest)

    assert len(selector_input["manifest"]) == 50
    assert "content" not in str(selector_input)
    assert validated["selectedIds"] == [1, 2, 3, 4, 5]


def test_durable_memory_queries_enforce_owner_soft_delete_and_version_conditions():
    source = (ROOT / "app/core/agent_memory_durable.py").read_text(encoding="utf-8")

    assert "owner_user_id = %s AND deleted_at IS NULL" in source
    assert "SET status = 'deleted', deleted_at = %s, version = version + 1" in source
    assert "AND version = %s" in source
    assert "status = 'active' AND deleted_at IS NULL AND id IN" in source


def test_agent_chat_injects_selected_durable_memory_and_records_selection():
    backend = create_backend_module("test_agent_durable_memory_chat")
    captured = {}

    class Graph:
        def invoke(self, state):
            captured["prompt"] = backend._build_react_messages(
                state["message"], state["context"], [], skip_budget=True,
            )
            captured["durable_memory"] = state["context"]["_sessionMemory"]["durableMemory"]
            return {"answer": "已按偏好生成", "tool_results": [], "iterations": 0, "safety_decision": {}}

    backend.AGENT_ENABLED = True
    backend._AGENT_GRAPH = Graph()
    backend.agent_session_guard = None
    backend._prepare_agent_session_memory = lambda *_args, **_kwargs: {
        "summary": {}, "recentTurns": [], "messageCount": 0, "available": True,
    }
    backend._start_agent_chat_turn = lambda *_args, **_kwargs: {"sessionId": "memory-session", "messageId": 9}
    backend.handle_explicit_agent_memory_command = lambda *_args, **_kwargs: None
    backend.prepare_agent_durable_memory = lambda *_args, **_kwargs: {
        "items": [{
            "id": 7, "type": "feedback", "title": "标题风格",
            "description": "避免夸张", "content": "标题保持简洁",
        }],
        "selectedIds": [7],
    }
    backend._create_agent_import_proposal = lambda *_args, **_kwargs: None
    backend._agent_result_cards = lambda *_args, **_kwargs: ([], [])
    backend.build_agent_task_plan = lambda *_args, **_kwargs: {}

    def finalize_chat_turn(*_args, **kwargs):
        captured["input_summary"] = kwargs["input_summary"]
        return {"runId": "run-1"}

    backend._finalize_agent_chat_turn = finalize_chat_turn

    result = backend.run_agent_chat("帮我写一个标题")

    assert result["answer"] == "已按偏好生成"
    assert captured["durable_memory"]["selectedIds"] == [7]
    assert "标题保持简洁" in captured["prompt"][1]["content"]
    assert captured["input_summary"]["durableMemoryIds"] == [7]


def test_agent_memory_command_bypasses_model_and_returns_persisted_acknowledgement():
    backend = create_backend_module("test_agent_durable_memory_command_chat")
    captured = {}

    backend.AGENT_ENABLED = True
    backend._AGENT_GRAPH = False
    backend.agent_session_guard = None
    backend._prepare_agent_session_memory = lambda *_args, **_kwargs: {
        "summary": {}, "recentTurns": [], "messageCount": 0, "available": True,
    }
    backend._start_agent_chat_turn = lambda *_args, **_kwargs: {"sessionId": "memory-session", "messageId": 11}
    backend.handle_explicit_agent_memory_command = lambda message, session_id, message_id: captured.setdefault(
        "command", (message, session_id, message_id),
    ) and {"answer": "已记住这条规则（#12），后续会话会在相关时作为参考。"}
    backend.prepare_agent_durable_memory = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("命令不应触发记忆召回"))
    backend._create_agent_import_proposal = lambda *_args, **_kwargs: None
    backend._agent_result_cards = lambda *_args, **_kwargs: ([], [])
    backend.build_agent_task_plan = lambda *_args, **_kwargs: {}

    def finalize_chat_turn(*_args, **kwargs):
        captured["input_summary"] = kwargs["input_summary"]
        return {"runId": "run-2"}

    backend._finalize_agent_chat_turn = finalize_chat_turn

    result = backend.run_agent_chat("记住：标题不要使用夸张词")

    assert captured["command"] == ("记住：标题不要使用夸张词", "memory-session", 11)
    assert result["answer"].startswith("已记住这条规则")
    assert captured["input_summary"]["durableMemoryIds"] == []
