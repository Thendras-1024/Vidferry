import pytest

from app.backend.runtime import create_backend_module


def test_skill_call_validates_schema_and_rejects_unknown_params():
    backend = create_backend_module()

    call = backend.validate_skill_call({
        "skill": "youtube-url-import",
        "action": "prepare_import",
        "params": {"urls": ["https://www.youtube.com/watch?v=Y-G0NIwtH9M"]},
    })

    assert call["action"] == "prepare_import"
    with pytest.raises(ValueError, match="未知字段"):
        backend.validate_skill_call({
            "skill": "youtube-url-import",
            "action": "prepare_import",
            "params": {"urls": ["https://www.youtube.com/watch?v=Y-G0NIwtH9M"], "ownerUserId": 1},
        })
    with pytest.raises(ValueError, match="数组过长"):
        backend.validate_skill_call({
            "skill": "youtube-url-import",
            "action": "prepare_import",
            "params": {"urls": [f"https://youtu.be/video-{index:04d}" for index in range(11)]},
        })


def test_server_builds_skill_envelope_and_owns_user_context(monkeypatch):
    backend = create_backend_module()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 88)

    envelope = backend.build_agent_skill_call(
        "youtube-video-search",
        "search",
        {"query": "robotics", "limit": 3},
        session_id="session-1",
        page_context={"page": "agent"},
        selected_video_ids=["video-1"],
    )

    assert envelope["schemaVersion"] == "skill-call-v1"
    assert envelope["requestId"]
    assert envelope["userContext"] == {
        "channel": "web",
        "sessionId": "session-1",
        "ownerUserId": 88,
        "pageContext": {"page": "agent"},
        "selectedVideoIds": ["video-1"],
    }


def test_runtime_loads_selected_skill_and_uses_only_allowed_tools(monkeypatch):
    backend = create_backend_module()
    calls = []
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 88)
    monkeypatch.setattr(
        backend,
        "_run_agent_tool",
        lambda name, args, session_id="": calls.append((name, args, session_id)) or {"name": name},
    )

    actions = iter([
        {"type": "select_skill", "skill": "youtube-url-import"},
        {"type": "run_skill_action", "skill": "youtube-url-import", "action": "prepare_import", "params": {
            "urls": ["https://www.youtube.com/watch?v=Y-G0NIwtH9M", "https://www.youtube.com/watch?v=DkUuOr21v4s"],
        }},
        {"type": "final", "answer": "已读取。"},
    ])
    monkeypatch.setattr(backend, "_call_agent_contract", lambda *_a, **_k: (next(actions), {}, {}))
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _s: [])
    result = next(payload for event, payload in backend._run_react_loop_stream("把这些视频导入", {"page": "agent"}, "session-1") if event == "react_result")
    results = result["tool_results"]
    assert result["selected_skills"] == ["youtube-url-import"]
    assert [name for name, _args, _session in calls] == [
        "inspect_youtube_url",
        "inspect_youtube_url",
    ]
    assert [item["tool"] for item in results] == [
        "inspect_youtube_url",
        "inspect_youtube_url",
    ]


def test_llm_action_contract_accepts_only_catalog_skill_names():
    backend = create_backend_module()

    action = backend.validate_agent_action(
        {"type": "skill", "skill": "youtube-video-search", "action": "search", "params": {"query": "AI"}},
        [],
        ["youtube-video-search"],
    )

    assert action["type"] == "skill"
    with pytest.raises(Exception) as exc_info:
        backend.validate_agent_action(
            {"type": "skill", "skill": "douyin-upload", "action": "publish", "params": {}},
            [],
            ["youtube-video-search"],
        )
    assert "skill 不在白名单中" in str(exc_info.value)
