import pytest

from app.backend.runtime import create_backend_module


def _backend():
    backend = create_backend_module("test_agent_video_leads_backend")
    backend.AGENT_SKILL_ROUTING_MODE = "shadow"
    return backend


def test_selected_video_leads_returns_details_and_truncation(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "get_agent_video_selection_details", lambda: {
        "videoIds": ["first-video", "second-video"], "items": [],
    })
    monkeypatch.setattr(backend, "get_video_detail", lambda video_id: {
        "found": True,
        "id": video_id,
        "title": f"标题 {video_id}",
        "channel": "作者",
        "duration": "10:00",
        "groupName": "旅行",
        "latestTask": {"status": "success"},
        "publishDraft": {"title": "待发布标题"},
        "publishedPlatforms": [{"platform": "抖音"}],
    })
    monkeypatch.setattr(backend, "_agent_selected_video_materials", lambda _video_id: [{"sourceType": "youtube_processed"}])

    result = backend.get_selected_video_leads(1)

    assert result["total"] == 2
    assert result["truncated"] is True
    assert result["items"] == [{
        "id": "first-video", "title": "标题 first-video", "channel": "作者", "duration": "10:00",
        "groupName": "旅行", "downloadStatus": None, "translateStatus": None, "publishStatus": None,
        "latestTask": {"status": "success"}, "materials": [{"sourceType": "youtube_processed"}],
        "publishDraft": {"title": "待发布标题"}, "publishedPlatforms": [{"platform": "抖音"}],
    }]


def test_selected_video_update_rejects_unowned_video(monkeypatch):
    backend = _backend()

    class Cursor:
        def execute(self, sql, _params):
            self.rows = [{"video_id": "owned-video"}] if "SELECT video_id FROM youtube_videos" in sql else []

        def fetchall(self):
            return self.rows

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def cursor(self):
            return Cursor()

        def commit(self):
            raise AssertionError("未授权视频不能写入选择集")

    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: Connection())

    with pytest.raises(ValueError, match="不存在或无权"):
        backend.update_agent_video_selection(["owned-video", "other-users-video"])


def test_video_leads_skill_is_lazy_and_required_before_tool(monkeypatch):
    backend = _backend()
    prompt = backend._build_react_messages("测试", {}, [])[1]["content"]
    assert any(item["name"] == "video-leads" for item in backend.list_agent_skills())
    assert "只使用 Agent 已提供的白名单工具" not in prompt
    assert "已选视频线索查询" in backend.load_skill("video-leads")["instructions"]

    actions = iter([
        {"type": "tool", "tool": "get_selected_video_leads", "args": {}},
        {"type": "final", "answer": "完成"},
    ])
    monkeypatch.setattr(backend, "_call_agent_contract", lambda *_args, **_kwargs: (next(actions), {}, {}))

    answer, results, _, _ = backend._run_react_loop("当前选中的哪些视频", {}, "session-1")

    assert answer == "完成"
    assert "必须先 load_skill" in results[0]["error"]


def test_selected_video_question_loads_skill_and_uses_server_selection(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _session_id="": ["selected-video"])
    monkeypatch.setattr(backend, "get_selected_video_leads", lambda _limit=None: {
        "total": 1, "truncated": False,
        "items": [{"id": "selected-video", "title": "已选视频", "latestTask": {"status": "running"}}],
    })

    state = backend._node_react_loop({
        "message": "当前选中的哪些视频？",
        "context": {"videoSelection": ["spoofed-video"]},
        "session_id": "session-1",
    })

    assert [item["tool"] for item in state["tool_results"]] == ["load_skill", "get_selected_video_leads"]
    assert "已选视频" in state["answer"]
    assert "spoofed-video" not in state["answer"]


def test_selected_video_action_still_creates_only_a_proposal(monkeypatch):
    backend = _backend()
    proposal = {"action": "process", "videoIds": ["selected-video"], "requiresConfirmation": True}
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _session_id="": ["selected-video"])
    monkeypatch.setattr(backend, "prepare_video_action", lambda *_args, **_kwargs: proposal)

    state = backend._node_react_loop({"message": "处理当前选中的视频", "context": {}, "session_id": "session-1"})

    assert state["tool_results"] == [{"tool": "prepare_video_action", "args": {"action": "process"}, "result": proposal}]


@pytest.mark.parametrize("message", [
    "哪些视频导入了还没有下载的？",
    "带下载视频有哪些？",
    "待下载视频有哪些？",
    "下载视频有哪些？",
    "下载队列有哪些？",
    "哪些视频还没有下载？",
    "哪些视频可以下载？",
])
def test_imported_pending_download_query_uses_pending_download_skill(message):
    backend = _backend()
    backend.AGENT_INTENT_ORCHESTRATION_ENABLED = True

    assert backend._agent_search_request(message) is None
    assert backend._select_agent_tools(message) == [
        ("load_skill", {"name": "youtube-pending-downloads"}),
        ("list_pending_download_videos", {}),
    ]
    assert backend._agent_intent_route(message)["tools"] == backend._select_agent_tools(message)


def test_pending_download_status_excludes_published_and_purged_videos():
    backend = _backend()

    clause, values = backend._youtube_video_status_clause("notDownloaded")

    assert values == []
    assert "publish_status" in clause
    assert "local_files_state" in clause
    assert "published_youtube_materials" in clause
    assert "confirmed" in clause
    assert "reused" in clause


def test_pending_download_tool_reuses_owner_scoped_status_query(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "list_videos_by_status", lambda status, limit=None: {
        "status": status, "label": "未下载", "total": 1, "items": [{"id": "video-1"}],
    })

    assert backend.list_pending_download_videos(5) == {
        "status": "notDownloaded", "label": "未下载", "total": 1, "items": [{"id": "video-1"}],
    }


def test_pending_download_query_executes_skill_before_tool(monkeypatch):
    backend = _backend()
    calls = []
    monkeypatch.setattr(backend, "_run_agent_tool", lambda name, args, session_id="": calls.append((name, args)) or ({"name": args.get("name")} if name == "load_skill" else {"status": "notDownloaded", "label": "未下载", "total": 0, "items": []}))

    state = backend._node_react_loop({"message": "哪些视频导入了还没有下载的？", "context": {}, "session_id": "session-1"})

    assert calls == [
        ("load_skill", {"name": "youtube-pending-downloads"}),
        ("list_pending_download_videos", {}),
    ]
    assert "未下载" in state["answer"]


def test_youtube_keyword_search_requires_its_skill(monkeypatch):
    backend = _backend()
    actions = iter([
        {"type": "tool", "tool": "search_youtube_candidates", "args": {"query": "旅行"}},
        {"type": "final", "answer": "完成"},
    ])
    monkeypatch.setattr(backend, "_call_agent_contract", lambda *_args, **_kwargs: (next(actions), {}, {}))

    answer, results, _, _ = backend._run_react_loop("搜索 YouTube 旅行视频", {}, "session-1")

    assert answer == "完成"
    assert "必须先 load_skill" in results[0]["error"]
    assert "youtube-video-search" in results[0]["error"]


def test_changed_selection_invalidates_execution_and_copywriting_proposals(monkeypatch):
    backend = _backend()
    backend._AGENT_EXECUTION_PROPOSALS["proposal-1"] = {
        "sessionId": "session-1",
        "action": "download",
        "videoIds": ["previous-video"],
        "selectionScoped": True,
        "requiresTargets": False,
        "requiresProcessingOptions": False,
        "expiresAt": 9999999999,
    }
    copywriting = backend._agent_copywriting_new_proposal(
        "session-1", "生成文案", [{"id": "previous-video"}], ["previous-video"],
    )
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda: ["replacement-video"])
    monkeypatch.setattr(backend, "get_agent_session", lambda _session_id: {"id": _session_id})

    with pytest.raises(ValueError, match="视频选择已变更"):
        backend.confirm_agent_execution_proposal("proposal-1", "session-1")
    with pytest.raises(ValueError, match="视频选择已变更"):
        backend.generate_agent_copywriting_candidates(copywriting["proposalId"], "session-1", "previous-video")
