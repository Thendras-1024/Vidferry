import pytest

from app.backend.runtime import create_backend_module


def _backend(monkeypatch):
    backend = create_backend_module()
    groups = [
        {"id": 1, "name": "未分类", "isDefault": True},
        {"id": 2, "name": "旅游", "isDefault": False},
    ]
    session = {"context": {}}
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_agent_youtube_groups", lambda: groups)
    monkeypatch.setattr(backend, "get_agent_session", lambda _session_id: session)
    monkeypatch.setattr(backend, "update_agent_session_context", lambda _session_id, changes: session["context"].update(changes))
    return backend, groups, session


def test_youtube_import_skill_is_discoverable():
    backend = create_backend_module()
    assert any(item["name"] == "youtube-url-import" for item in backend.list_agent_skills())
    loaded = backend.load_skill("youtube-url-import")
    assert "inspect_youtube_url" in loaded["instructions"]
    assert "Other" in loaded["instructions"]


def test_group_intent_defaults_without_group_request(monkeypatch):
    backend, _groups, _session = _backend(monkeypatch)
    assert backend._agent_group_intent("导入 https://youtu.be/abc") == ("default", "")


def test_group_intent_matches_explicit_name_case_insensitively(monkeypatch):
    backend, _groups, _session = _backend(monkeypatch)
    assert backend._agent_prepare_import_group("session-1", "导入到旅游分组", {}) == (None, 2, "旅游")


def test_ambiguous_group_creates_pending_approval_without_import(monkeypatch):
    backend, _groups, session = _backend(monkeypatch)
    request = backend._agent_import_approval(
        "session-1",
        "导入 https://youtu.be/abc 到分组",
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {"id": "abc"}}}],
    )
    assert request["type"] == "youtube_import_group"
    assert request["status"] == "pending"
    assert session["context"]["pendingApproval"]["requestId"] == request["requestId"]


def test_other_group_must_match_existing_group(monkeypatch):
    backend, _groups, session = _backend(monkeypatch)
    request = backend._agent_create_group_approval("session-1", "导入到分组", [
        {"id": 2, "name": "旅游"},
    ])
    with_value = backend._agent_resolve_approval_request(request["requestId"], "session-1", "other", "旅游")
    assert with_value["value"] == 2
    assert session["context"]["pendingApproval"]["status"] == "resolved"


def test_task_meaning_approval_has_five_non_permission_choices(monkeypatch):
    backend, _groups, session = _backend(monkeypatch)
    request = backend._agent_create_task_approval("session-1", "请按计划模式导入视频")
    assert [item["id"] for item in request["options"]] == [
        "approve_execute", "approve_step", "keep_planning", "refine_plan", "reject",
    ]
    resolved = backend._agent_resolve_approval_request(
        request["requestId"], "session-1", "reject",
    )
    assert resolved["shouldResume"] is False
    assert session["context"]["pendingApproval"]["choice"] == "reject"


def test_resolved_approval_cannot_be_replayed(monkeypatch):
    backend, _groups, _session = _backend(monkeypatch)
    request = backend._agent_create_task_approval("session-1", "请按计划模式导入视频")
    backend._agent_resolve_approval_request(request["requestId"], "session-1", "reject")
    with pytest.raises(ValueError, match="已处理"):
        backend._agent_resolve_approval_request(request["requestId"], "session-1", "reject")
