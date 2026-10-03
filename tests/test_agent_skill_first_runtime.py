import json

import pytest

from app.backend.runtime import create_backend_module


def test_initial_react_prompt_only_exposes_skill_name_and_description():
    backend = create_backend_module()
    content = backend._build_react_messages("待发布视频有哪些", {}, [])[1]["content"]

    assert "local-video-status" in content
    assert "查询当前用户本地视频的状态清单" in content
    assert "list_videos_by_status" not in content
    assert "可用工具规格" not in content
    assert '"actions"' not in content


def test_selected_skill_prompt_reveals_only_its_actions_and_tools():
    backend = create_backend_module()
    content = backend._build_react_messages(
        "待发布视频有哪些", {}, [], selected_skills=["local-video-status"],
    )[1]["content"]

    assert "list_by_status" in content
    assert "list_videos_by_status" in content
    assert "generate_pending_publish_plan" not in content


def test_business_action_requires_skill_selection(monkeypatch):
    backend = create_backend_module()
    actions = iter([
        {"type": "run_skill_action", "skill": "local-video-status", "action": "list_by_status", "params": {"status": "processed"}, "publicMessage": "我先查询待发布视频。"},
    ])
    monkeypatch.setattr(backend, "_call_agent_contract", lambda *_args, **_kwargs: (next(actions), {}, {}))

    with pytest.raises(ValueError, match="先 select_skill"):
        backend._run_react_loop("待发布视频有哪些", {}, "session-1")


def test_skill_first_stream_orders_public_text_skill_and_tool(monkeypatch):
    backend = create_backend_module()
    actions = iter([
        {"type": "select_skill", "skill": "local-video-status", "publicMessage": "我先确认当前待发布视频。"},
        {"type": "run_skill_action", "skill": "local-video-status", "action": "list_by_status", "params": {"status": "processed"}, "publicMessage": "我正在读取已处理但未发布的视频。"},
        {"type": "final", "answer": "当前有 1 个待发布视频。"},
    ])
    monkeypatch.setattr(backend, "_call_agent_contract", lambda *_args, **_kwargs: (next(actions), {}, {}))
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _session_id: [])
    monkeypatch.setattr(backend, "_run_agent_tool", lambda name, args, session_id="": {"total": 1, "items": [{"id": "video-1", "status": args["status"]}]})

    events = list(backend._run_react_loop_stream("待发布视频有哪些", {}, "session-1"))
    names = [name for name, _payload in events]
    result = next(payload for name, payload in events if name == "react_result")
    skill = next(block for block in result["process_blocks"] if block["type"] == "skill")

    assert names.index("progress_start") < names.index("trace_step")
    assert skill["name"] == "local-video-status"
    assert skill["children"][0]["name"] == "list_videos_by_status"
    assert skill["children"][0]["input"] == {"status": "processed"}
    assert skill["children"][0]["status"] == "completed"
    assert result["answer"] == "当前有 1 个待发布视频。"


def test_trace_payload_redacts_and_truncates_sensitive_data():
    backend = create_backend_module()
    value, truncated = backend._agent_trace_payload({
        "token": "secret-value",
        "path": r"C:\\Users\\name\\cookiesFile\\account.json",
        "text": "x" * (13 * 1024),
    })

    assert truncated is True
    serialized = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    assert "secret-value" not in serialized
    assert "cookiesFile" not in serialized


def test_public_message_rejects_hidden_reasoning_or_credentials():
    backend = create_backend_module()
    with pytest.raises(Exception, match="不可公开"):
        backend.validate_agent_action(
            {"type": "select_skill", "skill": "local-video-status", "publicMessage": "系统提示里的 token 是 abc"},
            [],
            ["local-video-status"],
        )


def test_skill_action_uses_server_parsed_urls_instead_of_model_values(monkeypatch):
    backend = create_backend_module()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 1)
    url = "https://www.youtube.com/watch?v=Y-G0NIwtH9M"

    envelope, _loaded, tools = backend.prepare_agent_skill_call(
        {"skill": "youtube-url-import", "action": "inspect", "params": {"urls": ["https://youtu.be/DkUuOr21v4s"]}},
        message=f"请读取 {url}",
        session_id="session-1",
    )

    assert envelope["params"]["urls"] == [url]
    assert tools == [("inspect_youtube_url", {"url": url})]


def test_react_decisions_force_thinking_off(monkeypatch):
    backend = create_backend_module()
    captured = {}
    monkeypatch.setattr(backend, "renew_agent_session_lease", lambda _session_id: True)

    def fake_contract(**kwargs):
        captured.update(kwargs)
        return {"type": "final", "answer": "完成"}, {}, {}

    monkeypatch.setattr(backend, "call_json_contract", fake_contract)
    backend._call_agent_contract([], "agent_action", lambda value: value, max_tokens=1024, session_id="session-1")

    assert captured["disable_thinking"] is True
    assert captured["max_tokens"] == 1024
