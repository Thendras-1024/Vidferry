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


def test_group_creation_intent_and_combined_approval(monkeypatch):
    backend, groups, session = _backend(monkeypatch)
    monkeypatch.setattr(backend, "create_youtube_video_group", lambda name, owner: {"id": 3, "name": name})
    monkeypatch.setattr(backend, "save_one_youtube_video", lambda item, query, owner, group_id=None: {"decision": "created", "item": {**item, "groupId": group_id}})
    assert backend._agent_group_creation_intent('https://youtu.be/abc 创建一个新分组“国产汽车”') == "国产汽车"
    assert backend._agent_group_creation_intent('https://youtu.be/abc 创建一个分组叫“国产汽车”') == "国产汽车"
    page_context = {}
    request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建一个新分组“国产汽车”',
        page_context,
        [{"tool": "inspect_youtube_url", "result": {"item": {"id": "abc", "title": "Video", "url": "https://youtu.be/abc"}}}],
    )
    assert request["type"] == "youtube_import_combined"
    resolved = backend._agent_resolve_approval_request(request["requestId"], "session-1", "approve_execute")
    assert resolved["shouldResume"] is True
    result = backend._agent_import_approval(
        "session-1", 'https://youtu.be/abc 创建一个新分组“国产汽车”', page_context,
        [{"tool": "inspect_youtube_url", "result": {"item": {"id": "abc", "title": "Video", "url": "https://youtu.be/abc"}}}],
    )
    assert result is None
    assert session["context"]["pendingApproval"]["status"] == "completed"


def test_similar_group_requires_clarification(monkeypatch):
    backend, _groups, session = _backend(monkeypatch)
    monkeypatch.setattr(backend, "_agent_youtube_groups", lambda: [{"id": 1, "name": "国产汽车"}])
    request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建一个新分组“国产车辆”',
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {"id": "abc"}}}],
    )
    assert request["type"] == "youtube_group_clarification"
    assert "国产汽车" in request["question"]
    backend._agent_resolve_approval_request(request["requestId"], "session-1", "use_similar")
    assert session["context"]["pendingApproval"]["resolvedValue"] == 1


def test_creation_request_reuses_exact_group_with_combined_approval(monkeypatch):
    backend, _groups, _session = _backend(monkeypatch)
    request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建新分组“旅游”',
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {
            "id": "abc", "title": "Travel", "url": "https://youtu.be/abc",
        }}}],
    )
    assert request["type"] == "youtube_import_combined"
    assert request["reuseGroup"] is True
    assert "Travel" in request["plan"]
    assert "https://youtu.be/abc" in request["plan"]


def test_clarification_can_continue_with_new_group_name(monkeypatch):
    backend, _groups, session = _backend(monkeypatch)
    monkeypatch.setattr(backend, "_agent_youtube_groups", lambda: [{"id": 1, "name": "国产汽车"}])
    monkeypatch.setattr(backend, "create_youtube_video_group", lambda name, owner: {"id": 3, "name": name})
    request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建新分组“国产车辆”',
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {
            "id": "abc", "title": "Video", "url": "https://youtu.be/abc",
        }}}],
    )
    resolved = backend._agent_resolve_approval_request(request["requestId"], "session-1", "create_other", "新能源车")
    assert resolved["shouldResume"] is True
    next_request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建新分组“国产车辆”',
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {
            "id": "abc", "title": "Video", "url": "https://youtu.be/abc",
        }}}],
    )
    assert next_request["type"] == "youtube_import_combined"
    assert next_request["groupName"] == "新能源车"


def test_clarification_can_select_another_existing_group(monkeypatch):
    backend, _groups, session = _backend(monkeypatch)
    groups = [{"id": 1, "name": "国产汽车"}, {"id": 2, "name": "旅游"}]
    monkeypatch.setattr(backend, "_agent_youtube_groups", lambda: groups)
    request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建新分组“国产车辆”',
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {
            "id": "abc", "title": "Video", "url": "https://youtu.be/abc",
        }}}],
    )
    backend._agent_resolve_approval_request(request["requestId"], "session-1", "create_other", "旅游")
    next_request = backend._agent_import_approval(
        "session-1",
        'https://youtu.be/abc 创建新分组“国产车辆”',
        {},
        [{"tool": "inspect_youtube_url", "result": {"item": {
            "id": "abc", "title": "Video", "url": "https://youtu.be/abc",
        }}}],
    )
    assert next_request["type"] == "youtube_import_combined"
    assert next_request["reuseGroup"] is True
    assert next_request["groupName"] == "旅游"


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


def test_existing_url_import_skill_creates_and_confirms_one_four_url_batch(monkeypatch):
    backend, _groups, _session = _backend(monkeypatch)
    urls = [
        "https://www.youtube.com/watch?v=Y-G0NIwtH9M",
        "https://www.youtube.com/watch?v=DkUuOr21v4s",
        "https://www.youtube.com/watch?v=q57D6k_Pdo4",
        "https://www.youtube.com/watch?v=TPTtcV3qJ4U",
    ]
    message = "，".join(urls) + "把这些视频导入"

    def fake_tool(name, args, session_id=""):
        assert name == "inspect_youtube_url"
        video_id = args["url"].split("v=", 1)[1]
        return {"item": {
            "id": video_id,
            "url": args["url"],
            "title": f"Video {video_id}",
            "channel": f"Channel {video_id}",
        }}

    saved_ids = []
    monkeypatch.setattr(backend, "_run_agent_tool", fake_tool)
    monkeypatch.setattr(backend, "_agent_translate_import_title", lambda title: (title, "unchanged"))
    monkeypatch.setattr(backend, "claim_agent_proposal_state", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(backend, "update_agent_proposal_state", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        backend,
        "save_one_youtube_video",
        lambda item, _query, _owner, group_id=None: (
            saved_ids.append(item["id"]) or
            {"decision": "created", "item": {**item, "groupId": group_id}}
        ),
    )

    route = backend._agent_intent_route(message, {})
    tool_results = backend._fallback_tool_results(message, "session-1", route["tools"])
    proposal = backend._create_agent_import_proposal("session-1", tool_results, {}, message)
    result = backend.confirm_agent_import_proposal(
        proposal["proposalId"],
        "session-1",
        selected_ids=[item["id"] for item in proposal["items"]],
    )

    assert route["skillCall"]["skill"] == "youtube-url-import"
    assert route["skillCall"]["action"] == "prepare_import"
    assert route["skillCall"]["params"]["urls"] == urls
    assert len(proposal["items"]) == 4
    assert result["createdCount"] == 4
    assert saved_ids == [url.split("v=", 1)[1] for url in urls]
