import contextlib
import datetime
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import project_butler
from app.backend.runtime import create_backend_module


def _backend():
    return create_backend_module("test_agent_controlled_actions_backend")


def test_video_short_code_and_explicit_message_identifier():
    backend = _backend()

    compact = backend._agent_compact_video({"id": "AbCdEf12345", "title": "Video"})

    assert compact["shortCode"] == "#AbCdEf12345"
    assert backend._agent_message_video_id("处理 #AbCdEf12345") == "AbCdEf12345"


def test_agent_video_status_card_uses_source_metadata_instead_of_record_update_time():
    backend = _backend()

    item = backend._agent_video_status_card_item({
        "id": "AbCdEf12345",
        "title": "Original video title",
        "chineseTitle": "中文视频标题",
        "channel": "Travel author",
        "duration": "11:28",
        "publishedAt": "2026-08-29",
        "groupName": "旅游",
        "updatedAt": "2026-08-29 16:02:25",
    })

    assert item["title"] == "中文视频标题"
    assert item["originalTitle"] == "Original video title"
    assert item["publishedAt"] == "2026-08-29"
    assert item["groupName"] == "旅游"
    assert "updatedAt" not in item
    assert "shortCode" not in item


def test_agent_execution_summary_preserves_internal_code_and_exposes_display_metadata():
    backend = _backend()

    summary = backend._agent_execution_video_summary({
        "id": "AbCdEf12345",
        "title": "Original video title",
        "chineseTitle": "中文视频标题",
        "channel": "Travel author",
        "duration": "11:28",
        "publishedAt": "2026-08-29",
        "groupName": "旅游",
    })

    assert summary["title"] == "中文视频标题"
    assert summary["originalTitle"] == "Original video title"
    assert summary["publishedAt"] == "2026-08-29"
    assert summary["groupName"] == "旅游"
    assert summary["shortCode"] == "#AbCdEf12345"


def test_agent_video_status_query_reads_group_name_from_current_users_group(monkeypatch):
    backend = _backend()

    class Cursor:
        def __init__(self):
            self.sql = ""
            self.params = []

        def execute(self, sql, params):
            self.sql = sql
            self.params = list(params)

        def fetchall(self):
            return [{
                "id": 1,
                "video_id": "AbCdEf12345",
                "title": "Original video title",
                "published_at": "2026-08-29",
                "group_id": 9,
                "group_name": "旅游",
            }]

    class Connection:
        def __init__(self):
            self.cursor_value = Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def cursor(self):
            return self.cursor_value

        def commit(self):
            pass

    connection = Connection()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda: ["first-video", "second-video"])
    monkeypatch.setattr(backend, "init_youtube_video_table", lambda: None)
    monkeypatch.setattr(backend, "_reconcile_youtube_statuses_with_material_records", lambda *_args: None)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: connection)

    items = backend._agent_video_card_status_items("initial")

    assert items[0]["groupName"] == "旅游"
    assert "LEFT JOIN youtube_video_groups groups" in connection.cursor_value.sql
    assert "groups.owner_user_id = videos.owner_user_id" in connection.cursor_value.sql
    assert "owner_user_id = videos.owner_user_id" in connection.cursor_value.sql
    assert "youtube_videos.owner_user_id" not in connection.cursor_value.sql
    assert connection.cursor_value.params[0] == 7


def test_youtube_video_status_clause_supports_aliased_outer_video_table():
    backend = _backend()

    default_clause, _ = backend._youtube_video_status_clause("initial")
    aliased_clause, _ = backend._youtube_video_status_clause("initial", "videos")

    assert "youtube_videos.owner_user_id" in default_clause
    assert "youtube_videos.video_id" in default_clause
    assert "videos.owner_user_id" in aliased_clause
    assert "videos.video_id" in aliased_clause
    assert "youtube_videos." not in aliased_clause


def test_agent_telemetry_link_current_is_fail_open_for_chat_persistence(monkeypatch):
    backend = _backend()
    run = backend._AgentTelemetryRun(owner_user_id=7, session_id="session-default")
    run.trace_id = "trace-1"
    run.root_observation_id = "root-1"
    captured = {}
    monkeypatch.setattr(backend, "agent_telemetry_link", lambda **values: captured.update(values))

    with backend.agent_telemetry_scope(run):
        backend.agent_telemetry_link_current(session_id="session-explicit", agent_run_id="run-1")

    assert captured["session_id"] == "session-explicit"
    assert captured["agent_run_id"] == "run-1"
    assert captured["trace_id"] == "trace-1"

    monkeypatch.setattr(backend, "agent_telemetry_link", lambda **_values: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(backend, "finalize_agent_turn", lambda *_args, **_kwargs: {"runId": "run-1"})
    with backend.agent_telemetry_scope(run):
        finalized = backend._finalize_agent_chat_turn(
            "session-explicit", "回答", {}, input_summary={}, output={}, started_at=0,
        )

    assert finalized == {"runId": "run-1"}


def test_agent_video_presentations_use_labeled_source_metadata_without_visible_codes():
    root = Path(__file__).resolve().parents[1]
    status_card = (root / "sau_frontend/src/components/AgentVideoStatusCard.vue").read_text(encoding="utf-8")
    workspace = (root / "sau_frontend/src/components/AgentWorkspace.vue").read_text(encoding="utf-8")
    processing_options = (root / "sau_frontend/src/components/AgentProcessingOptions.vue").read_text(encoding="utf-8")
    selection_tray = (root / "sau_frontend/src/components/AgentVideoSelectionTray.vue").read_text(encoding="utf-8")

    assert "原视频标题：" in status_card
    assert "发布时间：" in status_card
    assert "分组：" in status_card
    assert "video.updatedAt" not in status_card
    assert "video.shortCode" not in status_card
    assert "原视频标题：" in workspace
    assert "message.executionProposal.video?.title" not in workspace
    assert "video.publishedAt" not in workspace
    assert "video.groupName" not in workspace
    assert "video.shortCode" not in workspace
    assert "AgentProcessingOptions" in workspace
    assert "agent-execution-video-list" in workspace
    assert ".agent-execution-video-list .agent-proposal-copy strong" in workspace
    assert "height: auto" in workspace
    assert "display: block" in workspace
    assert "text-overflow: clip" in workspace
    assert "white-space: normal" in workspace
    assert "overflow-wrap: anywhere" in workspace
    assert "本次处理参数" in processing_options
    assert "字幕与烧录" in processing_options
    assert "画面与封面" in processing_options
    assert "审核与评论" in processing_options
    assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in processing_options
    assert "translationEnabled" not in processing_options
    assert "评论烧制" in processing_options
    assert "原字幕遮挡" in processing_options
    assert "已选 {{ count }} 个视频" in selection_tray
    assert "grid-auto-columns: calc((100% - 30px) / 4)" in selection_tray
    assert "overflow-x: auto" in selection_tray
    assert "移除该视频" in selection_tray
    assert "分组：{{ video.groupName || '未分组' }}" in selection_tray


def test_local_video_status_query_does_not_search_youtube():
    backend = _backend()

    assert backend._agent_search_request("有哪些待处理的视频？") is None
    assert backend._agent_rule_lead_intent("有哪些待处理的视频？") is True
    assert backend._select_agent_tools("有哪些待处理的视频？") == [
        ("list_videos_by_status", {"status": "downloaded"}),
    ]


def test_local_video_status_query_routes_pending_processing_consistently():
    backend = _backend()
    backend.AGENT_INTENT_ORCHESTRATION_ENABLED = True

    expected = [("list_videos_by_status", {"status": "downloaded"})]

    assert backend._select_agent_tools("待处理视频有哪些") == expected
    assert backend._agent_intent_route("待处理视频有哪些")["tools"] == expected


def test_agent_video_status_card_uses_active_storage_scope(monkeypatch):
    backend = _backend()
    calls = []

    class Cursor:
        def execute(self, sql, params=None):
            calls.append((sql, params))
            return self

        def fetchall(self):
            return []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def cursor(self):
            return Cursor()

        def commit(self):
            pass

    monkeypatch.setattr(backend, "init_youtube_video_table", lambda: None)
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_reconcile_youtube_statuses_with_material_records", lambda *_args: None)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: Connection())

    backend._agent_video_card_status_items("downloaded")

    select_sql = next(sql for sql, _params in calls if "SELECT videos.*" in sql)
    assert "local_files_state != 'purged'" in select_sql


def test_intent_routes_local_queries_without_external_discovery():
    backend = _backend()
    backend.AGENT_INTENT_ORCHESTRATION_ENABLED = True

    cases = {
        "请查询当前工作流设置": ("get_workflow_settings", {}),
        "请查询账号状态": ("get_account_status", {}),
        "请查询素材库": ("list_material_records", {}),
    }
    for message, expected in cases.items():
        tools = backend._select_agent_tools(message)
        assert tools == [expected]
        assert all(name != "search_youtube_candidates" for name, _args in tools)


def test_intent_routes_selected_video_query_to_video_leads_skill():
    backend = _backend()
    backend.AGENT_INTENT_ORCHESTRATION_ENABLED = True

    assert backend._select_agent_tools("当前有没有已选视频") == [
        ("load_skill", {"name": "video-leads"}),
        ("get_selected_video_leads", {}),
    ]


def test_intent_route_exposes_versioned_result_and_safe_write_boundary():
    backend = _backend()
    backend.AGENT_INTENT_ORCHESTRATION_ENABLED = True

    result = backend._agent_intent_route("搜索上海旅游视频")
    assert result["version"] == "agent-intent-v1"
    assert result["intent"] == "discover_videos"
    assert result["specialist"] == "discovery"
    assert result["tools"][:2] == [
        ("load_skill", {"name": "youtube-video-search"}),
        ("search_youtube_candidates", result["tools"][1][1]),
    ]

    write_result = backend._agent_intent_route("帮我发布", {"videoSelection": ["video-1"]})
    assert write_result["nextState"] == "needs_clarification"
    assert write_result["tools"] == []


def test_agent_clarification_protocol_validates_option_count_and_recommendation():
    backend = _backend()

    clarification = backend.build_agent_clarification(
        "platform", "请选择平台", [
            {"id": "xhs", "label": "小红书", "description": "图文和短视频", "recommended": True},
            {"id": "douyin", "label": "抖音", "description": "短视频"},
        ],
    )
    assert clarification["version"] == "agent-clarification-v1"
    assert clarification["current"] == 1
    assert clarification["total"] == 1
    assert len(clarification["clarificationId"]) > 8

    with pytest.raises(ValueError):
        backend.build_agent_clarification("platform", "请选择平台", [{"id": "xhs"}])


def test_agent_fallback_does_not_hide_unknown_tool_errors(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "_select_agent_tools", lambda _message: [("get_account_status", {})])
    monkeypatch.setattr(backend, "_run_agent_tool", lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyError("db column")))
    with pytest.raises(KeyError, match="db column"):
        backend._fallback_tool_results("查询账号状态")


def test_selected_video_allows_controlled_publish_proposal():
    backend = _backend()

    decision = backend.agent_policy_check("请帮我发布", {"videoSelection": ["AbCdEf12345"]})

    assert decision["allowed"] is True
    assert decision["category"] == "confirmed_proposal"


def test_processing_pending_video_uses_full_download_and_process_workflow(monkeypatch):
    backend = _backend()
    submitted = []
    created = []
    video = {"id": "AbCdEf12345", "title": "Video", "downloadStatus": 0}
    monkeypatch.setattr(backend, "create_youtube_workflow_job", lambda payload: created.append(payload) or {"id": "job-1", "ownerUserId": 7})
    monkeypatch.setattr(backend, "_submit_background_task", lambda resource, runner, job_id, owner_user_id: submitted.append((resource, runner, job_id, owner_user_id)))
    monkeypatch.setattr(backend, "_agent_execution_workflow_payload", lambda _video: {"videoId": _video["id"]})
    monkeypatch.setattr(backend, "_agent_execution_has_downloaded_source", lambda _video: False)

    prepared = backend._agent_execution_prepare_videos("process", [video], [], "")
    result = backend._agent_execution_submit_one("process", video, [])

    assert prepared == [None]
    assert result["videoId"] == video["id"]
    assert created[0]["operation"] == "agent_download_then_process"
    assert submitted == [("processing", backend.run_youtube_workflow, "job-1", 7)]


def test_processing_downloaded_video_reuses_download(monkeypatch):
    backend = _backend()
    submitted = []
    video = {"id": "AbCdEf12345", "title": "Video", "downloadStatus": 1}
    monkeypatch.setattr(backend, "create_youtube_workflow_job", lambda _payload: {"id": "job-1", "ownerUserId": 7})
    monkeypatch.setattr(backend, "_submit_background_task", lambda resource, runner, job_id, owner_user_id: submitted.append((resource, runner, job_id, owner_user_id)))
    monkeypatch.setattr(backend, "_agent_execution_workflow_payload", lambda _video: {"videoId": _video["id"]})
    monkeypatch.setattr(backend, "_agent_execution_has_downloaded_source", lambda _video: True)

    backend._agent_execution_submit_one("process", video, [])

    assert submitted == [("processing", backend.run_youtube_translate_job, "job-1", 7)]


def test_agent_publish_workflow_defers_source_validation_until_after_download(monkeypatch):
    backend = _backend()
    created = []
    submitted = []
    video = {"id": "AbCdEf12345", "title": "Video", "downloadStatus": 0}
    monkeypatch.setattr(backend, "_agent_execution_workflow_payload", lambda _video, _targets: {"videoId": _video["id"], "burnProfile": "2k"})
    monkeypatch.setattr(backend, "_agent_execution_has_downloaded_source", lambda _video: False)
    monkeypatch.setattr(backend, "create_youtube_workflow_job", lambda payload: created.append(payload) or {"id": "job-1", "ownerUserId": 7})
    monkeypatch.setattr(backend, "_submit_background_task", lambda resource, runner, job_id, owner_user_id: submitted.append((resource, runner, job_id, owner_user_id)))

    backend._agent_execution_submit_one("workflow_publish", video, [{"platformType": 3, "accountName": "account"}])

    assert created[0]["operation"] == "agent_download_then_process"
    assert submitted == [("processing", backend.run_youtube_workflow, "job-1", 7)]


def test_workflow_without_publish_targets_completes_after_processing(monkeypatch):
    backend = _backend()
    updates = []
    job = {"id": "job-1", "videoId": "AbCdEf12345", "ownerUserId": 7}
    monkeypatch.setattr(backend, "get_youtube_workflow_job", lambda _job_id: job)
    monkeypatch.setattr(backend, "_get_youtube_video_record", lambda *_args: {})
    monkeypatch.setattr(backend, "_ensure_workflow_publish_schedule", lambda _job_id, value: (value, ""))
    monkeypatch.setattr(backend, "start_workflow_event", lambda *_args, **_kwargs: "event-1")
    monkeypatch.setattr(backend, "finish_workflow_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(backend, "update_youtube_workflow_job", lambda _job_id, **changes: updates.append(changes) or {**job, **changes})

    result = backend._publish_workflow_outputs("job-1", job, "processed.mp4", {"file_path": "processed.mp4"})

    assert result == []
    assert updates[-1]["status"] == "success"
    assert "未配置发布平台账号" in updates[-1]["message"]


def test_agent_video_selection_is_account_scoped(monkeypatch):
    backend = _backend()
    captured = []
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_agent_selected_video_items", lambda owner_user_id: captured.append(owner_user_id) or [{
        "id": "AbCdEf12345", "title": "中文标题", "channel": "作者", "duration": "11:28", "groupName": "旅游", "thumbnail": "thumb.jpg",
    }])

    result = backend.get_agent_video_selection_details()

    assert captured == [7]
    assert result["videoIds"] == ["AbCdEf12345"]
    assert result["items"][0]["title"] == "中文标题"


def test_agent_video_selection_replaces_only_current_users_rows(monkeypatch):
    backend = _backend()
    inserted = []

    class Cursor:
        rows = []

        def execute(self, sql, params):
            if "SELECT video_id FROM youtube_videos" in sql:
                self.rows = [{"video_id": value} for value in params[1:]]
            elif "INSERT INTO agent_video_selections" in sql:
                inserted.append(params)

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
            pass

    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: Connection())
    monkeypatch.setattr(backend, "get_agent_video_selection_details", lambda: {"videoIds": [item[1] for item in inserted], "items": []})

    result = backend.update_agent_video_selection(["first-video", "first-video", "second-video"])

    assert result["videoIds"] == ["first-video", "second-video"]
    assert inserted == [(7, "first-video", 0), (7, "second-video", 1)]
    with pytest.raises(ValueError, match="最多选择"):
        backend.update_agent_video_selection([str(index) for index in range(101)])


def test_new_status_card_keeps_account_video_selection(monkeypatch):
    backend = _backend()
    session_id = "session-1"
    monkeypatch.setattr(backend, "get_agent_session", lambda value: {"context": {}} if value == session_id else None)
    monkeypatch.setattr(backend, "_agent_video_card_status_items", lambda _status: [])
    monkeypatch.setattr(backend, "_agent_video_card_details", lambda videos: videos)
    monkeypatch.setattr(backend, "_agent_video_card_store_snapshot", lambda _snapshot: None)

    card = backend.create_agent_video_status_card(session_id, "initial", "待处理")

    assert card["cardId"]


def test_video_card_snapshot_survives_backend_memory_reset(monkeypatch):
    backend = _backend()
    session_id = "session-1"
    card_id = "card-1"
    snapshot = {
        "cardId": card_id,
        "sessionId": session_id,
        "status": "initial",
        "label": "待处理",
        "createdAt": time.time() - 120,
        "expiresAt": time.time() - 60,
        "items": [{"id": "AbCdEf12345"}, {"id": "ZyXwVu98765"}],
    }
    monkeypatch.setattr(backend, "get_agent_session", lambda value: {
        "context": {"agentVideoCardSnapshots": {card_id: snapshot}}
    } if value == session_id else None)
    backend._AGENT_VIDEO_CARD_SNAPSHOTS.clear()

    page = backend.get_agent_video_status_card_page(card_id, session_id, 1)

    assert page["items"] == snapshot["items"]
    assert backend._AGENT_VIDEO_CARD_SNAPSHOTS[card_id]["expiresAt"] > time.time()


def test_prepare_action_requires_card_selection(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _session_id: [])

    with pytest.raises(ValueError, match="视频卡片"):
        backend.prepare_video_action("process", "session-1")

    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _session_id: ["AbCdEf12345"])
    proposal = backend.prepare_video_action("process", "session-1")

    assert proposal == {
        "action": "process",
        "actionLabel": "处理视频",
        "videoIds": ["AbCdEf12345"],
        "requiresConfirmation": True,
    }


def test_published_platform_is_rejected_for_any_account(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "get_publish_platforms", lambda _video_id: {
        "items": [{"platformType": 3, "platform": "抖音", "accountName": "first"}],
    })
    video = {"id": "AbCdEf12345", "title": "Video"}

    with pytest.raises(backend.WorkflowConflictError, match="不能重复发布"):
        backend._agent_assert_not_published_platform([video], [{"platformType": 3, "accountId": 99}])

    backend._agent_assert_not_published_platform([video], [{"platformType": 4, "accountId": 99}])


def test_agent_processing_payload_uses_saved_workflow_settings(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_workflow_settings", lambda owner_user_id: {
        "processVersion": "editing_v1",
        "subtitleLanguage": "zh-CN",
        "highlightIntroEnabled": True,
        "coverIntroEnabled": True,
        "commentBurnEnabled": True,
        "highlightCount": 2,
    })

    payload = backend._agent_execution_workflow_payload({"id": "AbCdEf12345", "title": "Video"})

    assert payload["ownerUserId"] == 7
    assert payload["processVersion"] == "editing_v1"
    assert payload["highlightIntroEnabled"] is True
    assert payload["commentBurnEnabled"] is True


def test_pending_publish_plan_does_not_nest_database_connections(monkeypatch):
    backend = _backend()
    active_connections = 0

    class Cursor:
        def execute(self, *_args):
            return None

        def fetchone(self):
            return {"status": 1}

    class Connection:
        row_factory = False

        def cursor(self):
            return Cursor()

    @contextlib.contextmanager
    def connect(**_kwargs):
        nonlocal active_connections
        active_connections += 1
        try:
            yield Connection()
        finally:
            active_connections -= 1

    monkeypatch.setattr(backend, "_agent_pending_publish_rows", lambda _limit: [(
        {"id": "video-1", "title": "Video", "processedFilePath": "/tmp/video.mp4"},
        {"ownerUserId": 7, "publishToDouyin": True, "account": "douyin-account"},
    )])

    def published_platforms(_video_id):
        assert active_connections == 0
        return {"items": []}

    monkeypatch.setattr(backend, "get_publish_platforms", published_platforms)
    monkeypatch.setattr(backend, "_db_connect", connect)

    result = backend.generate_pending_publish_plan()

    assert result["total"] == 1
    assert active_connections == 0


def test_agent_execution_processing_options_are_one_time_overrides(monkeypatch):
    backend = _backend()
    settings = {
        "processVersion": "translation_v1",
        "subtitleLanguage": "zh-CN",
        "subtitleMode": "auto",
        "burnProfile": "stable",
        "subtitleSize": "large",
        "translatorLabel": "Vidferry",
        "watermarkEnabled": False,
        "watermarkText": "",
        "coverSignature": "Vidferry",
        "highlightIntroEnabled": True,
        "highlightCount": 3,
        "coverIntroEnabled": True,
        "contentSafetyReviewEnabled": False,
        "commentBurnEnabled": False,
        "commentBurnCount": 30,
        "subtitleMaskEnabled": False,
        "commentBurnAvailable": True,
        "subtitleMaskAvailable": True,
    }
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_workflow_settings", lambda _owner_user_id: settings)

    override = {
        "processVersion": "editing_v1",
        "subtitleMode": "force_burn",
        "watermarkEnabled": True,
        "watermarkText": "VF",
        "commentBurnEnabled": True,
        "commentBurnCount": 40,
        "commentTranslationMode": "google",
        "subtitleMaskEnabled": True,
    }
    payload = backend._agent_execution_workflow_payload(
        {"id": "AbCdEf12345", "title": "Video"}, processing_options=override,
    )

    assert payload["processVersion"] == "editing_v1"
    assert payload["watermarkText"] == "VF"
    assert payload["commentBurnEnabled"] is True
    assert payload["commentTranslationMode"] == "google"
    assert payload["subtitleMaskEnabled"] is True
    assert settings["processVersion"] == "translation_v1"
    assert settings["watermarkEnabled"] is False


def test_agent_execution_processing_options_reject_unknown_fields_and_normalize_dependencies(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "get_workflow_settings", lambda _owner_user_id: {
        "processVersion": "editing_v1",
        "subtitleMode": "auto",
        "commentBurnAvailable": True,
        "subtitleMaskAvailable": True,
    })

    with pytest.raises(ValueError, match="不支持的字段"):
        backend._agent_execution_processing_options(7, {"translationEnabled": False})

    options, _capabilities = backend._agent_execution_processing_options(7, {
        "subtitleMode": "auto",
        "subtitleMaskEnabled": True,
        "commentBurnEnabled": True,
    })

    assert options["subtitleMaskEnabled"] is False
    assert options["commentBurnEnabled"] is True


def test_agent_execution_proposal_includes_editable_processing_defaults(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "_agent_execution_intent", lambda *_args: "process")
    monkeypatch.setattr(backend, "get_agent_video_selection", lambda _session_id: ["AbCdEf12345"])
    monkeypatch.setattr(backend, "_agent_execution_video", lambda _value: {
        "id": "AbCdEf12345", "title": "Original", "chineseTitle": "中文标题", "downloadStatus": 1,
    })
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_workflow_settings", lambda _owner_user_id: {
        "processVersion": "editing_v1", "subtitleMode": "force_burn", "commentBurnAvailable": True,
        "subtitleMaskAvailable": True,
    })
    monkeypatch.setattr(backend, "agent_telemetry_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(backend, "agent_telemetry_link_current", lambda **_kwargs: None)

    proposal = backend._create_agent_execution_proposal("session-1", "处理所选视频", {}, prepared={
        "action": "process", "videoIds": ["AbCdEf12345"], "requiresConfirmation": True,
    })

    assert proposal["requiresProcessingOptions"] is True
    assert proposal["processingOptions"]["processVersion"] == "editing_v1"
    assert proposal["processingOptionCapabilities"] == {
        "commentBurnAvailable": True,
        "subtitleMaskAvailable": True,
    }


def test_confirmed_execution_proposal_persists_actual_processing_options(monkeypatch):
    backend = _backend()
    captured = {}
    monkeypatch.setattr(backend, "update_agent_proposal_state", lambda *_args, **kwargs: captured.update(kwargs))

    backend._complete_agent_execution_proposal(
        "proposal-1", "session-1", {"message": "任务已创建", "jobs": []},
        processing_options={"processVersion": "editing_v1", "watermarkEnabled": True},
    )

    assert captured["proposal_updates"] == {
        "processingOptions": {"processVersion": "editing_v1", "watermarkEnabled": True},
    }


def test_execution_confirmation_passes_one_processing_snapshot_to_each_selected_video(monkeypatch):
    backend = _backend()
    proposal_id = "proposal-batch"
    backend._AGENT_EXECUTION_PROPOSALS[proposal_id] = {
        "sessionId": "session-1",
        "action": "process",
        "videoIds": ["first-video", "second-video"],
        "requiresTargets": False,
        "requiresProcessingOptions": True,
        "processingOptions": {"processVersion": "translation_v1", "subtitleMode": "auto"},
        "expiresAt": time.time() + 60,
    }
    submitted_options = []
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_agent_execution_processing_options", lambda _owner_user_id, options=None: (
        {"processVersion": "editing_v1", "subtitleMode": "force_burn", **(options or {})}, {}
    ))
    monkeypatch.setattr(backend, "_agent_execution_video", lambda value: {"id": value["videoId"], "downloadStatus": 1})
    monkeypatch.setattr(backend, "_agent_assert_not_published_platform", lambda *_args: None)
    monkeypatch.setattr(backend, "_agent_execution_prepare_videos", lambda *_args: [None, None])
    monkeypatch.setattr(
        backend,
        "_agent_execution_submit_one",
        lambda _action, video, _targets, _schedule, _prepared, processing_options: submitted_options.append((video["id"], processing_options)) or {"job": {"id": video["id"]}},
    )
    monkeypatch.setattr(backend, "_complete_agent_execution_proposal", lambda *_args: _args[2])
    monkeypatch.setattr(backend, "agent_telemetry_proposal_confirmed", lambda *_args: None)

    backend.confirm_agent_execution_proposal(
        proposal_id, "session-1", video_ids=["first-video", "second-video"],
        processing_options={"processVersion": "editing_v1", "subtitleMode": "force_burn"},
    )

    assert [video_id for video_id, _options in submitted_options] == ["first-video", "second-video"]
    assert submitted_options[0][1] == submitted_options[1][1]
    assert submitted_options[0][1]["processVersion"] == "editing_v1"


def test_execution_confirmation_rejects_selection_above_queue_capacity(monkeypatch):
    backend = _backend()
    proposal_id = "proposal-capacity"
    backend._AGENT_EXECUTION_PROPOSALS[proposal_id] = {
        "sessionId": "session-1",
        "action": "process",
        "videoIds": ["first-video", "second-video", "third-video"],
        "requiresTargets": False,
        "requiresProcessingOptions": False,
        "expiresAt": time.time() + 60,
    }
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_agent_execution_video", lambda value: {"id": value["videoId"], "downloadStatus": 1})
    monkeypatch.setattr(backend, "_agent_assert_not_published_platform", lambda *_args: None)
    monkeypatch.setattr(backend, "_agent_execution_prepare_videos", lambda *_args: [None, None, None])
    monkeypatch.setattr(backend, "_agent_execution_queue_requirements", lambda *_args: {"processing": 3})
    monkeypatch.setattr(backend, "_background_queue_capacity", lambda *_args: {
        "available": 2,
        "ownerLimit": 2,
        "ownerPending": 0,
    })
    submitted = []
    monkeypatch.setattr(backend, "_agent_execution_submit_one", lambda *_args: submitted.append(True))

    with pytest.raises(ValueError, match="仅可接收 2 个任务"):
        backend.confirm_agent_execution_proposal(proposal_id, "session-1")

    assert submitted == []
    assert backend._AGENT_EXECUTION_PROPOSALS[proposal_id].get("status", "pending") == "pending"


def test_agent_execution_capacity_uses_publish_queue_for_direct_publish(monkeypatch):
    backend = _backend()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "_agent_execution_queue_requirements", lambda *_args: {"publish_dispatch": 3})
    monkeypatch.setattr(backend, "_publish_queue_capacity", lambda _owner: {
        "available": 2,
        "ownerLimit": 2,
        "ownerPending": 0,
    })

    with pytest.raises(ValueError, match="发布队列当前仅可接收 2 个任务"):
        backend._agent_assert_execution_queue_capacity("publish_now", [{"id": "a"}] * 3)


def test_published_processed_video_can_update_local_copywriting():
    backend = _backend()

    assert backend._agent_copywriting_is_ready_video({"translateStatus": 1, "publishStatus": 1})
    assert not backend._agent_copywriting_is_ready_video({"translateStatus": 0, "publishStatus": 1})


def test_copywriting_prompt_serializes_datetime_video_metadata():
    messages = _backend().llm_prompts.agent_copywriting_messages(
        "改写文案",
        {"id": "video-1", "processedAt": datetime.datetime(2026, 8, 17, 23, 30, 28)},
    )

    assert "2026-08-17 23:30:28" in messages[1]["content"]


def test_removed_agent_tools_are_not_registered_or_dispatchable():
    backend = _backend()
    removed = {
        "explain_vidferry_pipeline",
        "get_workflow_overview",
        "list_short_video_projects",
        "get_short_video_project",
    }

    assert removed.isdisjoint(backend._agent_tool_names())
    assert backend._select_agent_tools("请查看短视频拼接项目和完整工作流") == []
    for name in removed:
        with pytest.raises(ValueError, match="不在白名单"):
            backend._run_agent_tool(name, {})


def test_project_butler_uses_internal_workflow_overview(monkeypatch):
    fake_backend = SimpleNamespace(
        _get_project_workflow_overview=lambda: {"counts": {"initial": 2}, "labels": {"initial": "待处理"}},
        get_account_status=lambda: {"items": []},
        list_failed_jobs=lambda: {"items": []},
    )
    monkeypatch.setitem(sys.modules, "sau_backend", fake_backend)

    result = project_butler.butler_result("下一步怎么做")

    assert result["toolResults"][0]["tool"] == "project_workflow_overview"
    assert result["toolResults"][0]["result"]["counts"]["initial"] == 2


def test_agent_soul_is_injected_only_into_agent_prompts(tmp_path):
    backend = _backend()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_agent_soul", lambda owner_user_id: "SOUL_TEST_RULE")

    try:
        assert "SOUL_TEST_RULE" in backend.agent_react_system_prompt()
        assert "SOUL_TEST_RULE" in backend.agent_reply_messages("问题", {})[0]["content"]
        assert "SOUL_TEST_RULE" in backend.agent_reply_stream_messages("问题", {})[0]["content"]
        assert "SOUL_TEST_RULE" not in backend.editing_analysis_system_prompt()
    finally:
        monkeypatch.undo()


def test_missing_agent_soul_falls_back_to_existing_prompt(tmp_path):
    backend = _backend()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_agent_soul", lambda owner_user_id: "")

    try:
        prompt = backend.agent_react_system_prompt()
    finally:
        monkeypatch.undo()

    assert "<agent_soul>" not in prompt
    assert "受控运营 Agent" in prompt


def test_agent_workflow_status_preserves_partial_result():
    backend = _backend()

    assert backend._agent_workflow_status(["success", "failed"]) == "partial"
    assert backend._agent_workflow_status(["cancelled", "success"]) == "partial"
    assert backend._agent_workflow_status(["paused", "paused"]) == "paused"


def test_agent_workflow_status_matrix_keeps_active_and_verification_states():
    backend = _backend()

    assert backend._agent_workflow_status(["failed", "running"]) == "running"
    assert backend._agent_workflow_status(["failed", "queued"]) == "queued"
    assert backend._agent_workflow_status(["failed", "waiting_confirmation"]) == "waiting_confirmation"
    assert backend._agent_workflow_status(["partial"]) == "partial"
    assert backend._agent_workflow_status(["needs_verification"]) == "needs_verification"
    assert backend._agent_workflow_status(["cancelled", "cancelled"]) == "cancelled"
    assert backend._agent_workflow_status(["unknown_state"]) == "needs_verification"


def test_candidate_analysis_confirmation_claims_without_reentrant_lock(monkeypatch):
    backend = _backend()
    proposal_id = "candidate-proposal-1"
    backend._AGENT_CANDIDATE_ANALYSIS_PROPOSALS[proposal_id] = {
        "proposalId": proposal_id,
        "sessionId": "session-1",
        "ownerUserId": 7,
        "status": "pending",
        "expiresAt": time.time() + 60,
        "items": [{"id": "video-1", "url": "https://example.com/video-1"}],
    }
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "claim_agent_proposal_state", lambda *_args: True)
    monkeypatch.setattr(backend, "create_candidate_analysis_jobs", lambda *_args: [{"id": "job-1", "videoId": "video-1"}])
    monkeypatch.setattr(backend, "create_agent_workflow_run", lambda *_args, **_kwargs: {"id": "run-1"})
    monkeypatch.setattr(backend, "update_agent_proposal_state", lambda *_args, **_kwargs: None)

    result = backend.confirm_candidate_analysis_proposal(proposal_id, "session-1", ["video-1"])

    assert result["workflowRun"]["id"] == "run-1"
    assert proposal_id not in backend._AGENT_CANDIDATE_ANALYSIS_PROPOSALS


def test_agent_workflow_retry_requeues_failed_candidate_analysis(monkeypatch):
    backend = _backend()
    run = {
        "id": "run-1",
        "status": "failed",
        "steps": [{
            "id": "step-1", "status": "failed", "workflowJobId": "",
            "candidateAnalysisJobId": "candidate-1",
        }],
    }
    submitted = []
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_agent_workflow_run", lambda _run_id: run)
    monkeypatch.setattr(backend, "control_candidate_analysis_job", lambda job_id, action: {
        "id": job_id, "status": "queued", "action": action,
    })
    monkeypatch.setattr(backend, "_submit_background_task", lambda *args, **kwargs: submitted.append((args, kwargs)))

    backend.control_agent_workflow_run("run-1", "retry")

    assert submitted == [(("candidate_analysis", backend.run_candidate_analysis_job, "candidate-1"), {"owner_user_id": 7})]


def test_agent_workflow_retry_does_not_duplicate_queued_candidate(monkeypatch):
    backend = _backend()
    run = {
        "id": "run-1",
        "status": "queued",
        "steps": [{
            "id": "step-1", "status": "queued", "workflowJobId": "",
            "candidateAnalysisJobId": "candidate-1",
        }],
    }
    controlled = []
    submitted = []
    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 7)
    monkeypatch.setattr(backend, "get_agent_workflow_run", lambda _run_id: run)
    monkeypatch.setattr(backend, "control_candidate_analysis_job", lambda job_id, action: controlled.append((job_id, action)))
    monkeypatch.setattr(backend, "_submit_background_task", lambda *args, **kwargs: submitted.append((args, kwargs)))

    backend.control_agent_workflow_run("run-1", "retry")

    assert controlled == []
    assert submitted == []
