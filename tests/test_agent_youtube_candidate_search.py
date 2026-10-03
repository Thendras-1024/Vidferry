from contextlib import contextmanager

import pytest

from app.backend.runtime import create_backend_module


def test_agent_candidate_search_is_owner_scoped_and_keeps_score_order(monkeypatch):
    backend = create_backend_module()
    videos = [
        {"id": "low", "score": 10},
        {"id": "mine", "score": 90},
        {"id": "other", "score": 50},
        {"id": "high", "score": 100},
    ]
    queries = []

    class Cursor:
        def execute(self, sql, params=()):
            queries.append((sql, params))
            self.rows = [{"video_id": "mine"}] if "owner_user_id" in sql else [
                {"video_id": "mine"},
                {"video_id": "other"},
            ]
            return self

        def fetchall(self):
            return self.rows

    @contextmanager
    def connect(**_kwargs):
        yield type("Connection", (), {"cursor": lambda self: Cursor()})()

    monkeypatch.setattr(backend, "_agent_current_user_id", lambda: 42)
    monkeypatch.setattr(backend, "_search_youtube_with_ytdlp", lambda *_args: videos)
    monkeypatch.setattr(backend, "init_youtube_video_table", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", connect)
    monkeypatch.setattr(backend, "_agent_enrich_candidate_metadata", lambda item: dict(item))
    monkeypatch.setattr(backend, "_enrich_video_metadata", lambda item, *_args, **_kwargs: dict(item))
    monkeypatch.setattr(backend, "_candidate_metadata_score", lambda item: (item["score"], []))

    result = backend.search_youtube_candidates("topic", limit=3)

    assert [item["id"] for item in result["items"]] == ["high", "other", "low"]
    assert result["excludedExisting"] == 1
    assert len(queries) == 1
    assert "owner_user_id = %s" in queries[0][0]
    assert queries[0][1][0] == 42


def test_agent_youtube_url_stops_before_inline_instruction():
    backend = create_backend_module()

    assert backend._agent_youtube_url(
        'https://www.youtube.com/watch?v=Kfl-YabMJrM给我加到“旅”的分组'
    ) == 'https://www.youtube.com/watch?v=Kfl-YabMJrM'


def test_agent_youtube_urls_extracts_multiple_inline_links():
    backend = create_backend_module()
    message = (
        'https://www.youtube.com/watch?v=Y-G0NIwtH9M，'
        'https://www.youtube.com/watch?v=DkUuOr21v4s，'
        'https://www.youtube.com/watch?v=q57D6k_Pdo4，'
        'https://www.youtube.com/watch?v=TPTtcV3qJ4U把这些视频导入'
    )

    assert backend._agent_youtube_urls(message) == [
        'https://www.youtube.com/watch?v=Y-G0NIwtH9M',
        'https://www.youtube.com/watch?v=DkUuOr21v4s',
        'https://www.youtube.com/watch?v=q57D6k_Pdo4',
        'https://www.youtube.com/watch?v=TPTtcV3qJ4U',
    ]


def test_url_import_route_wins_over_generic_board_pronoun():
    backend = create_backend_module()
    message = (
        'https://www.youtube.com/watch?v=Y-G0NIwtH9M，'
        'https://www.youtube.com/watch?v=DkUuOr21v4s把这些视频导入'
    )

    route = backend._agent_intent_route(message, {"videoContext": {"source": "viral-analysis"}})

    assert route["skillCall"]["skill"] == "youtube-url-import"
    assert route["skillCall"]["action"] == "prepare_import"
    assert route["skillCall"]["params"]["urls"] == backend._agent_youtube_urls(message)
    assert [name for name, _args in route["tools"]] == [
        "inspect_youtube_url",
        "inspect_youtube_url",
    ]


def test_url_import_route_keeps_explicit_group_name_in_skill_params():
    backend = create_backend_module()

    route = backend._agent_intent_route(
        "https://www.youtube.com/watch?v=Y-G0NIwtH9M 导入到旅行视频分组",
        {},
    )

    assert route["skillCall"]["params"]["groupName"] == "旅行"


def test_url_import_accepts_ten_urls_but_does_not_execute_eleven(monkeypatch):
    backend = create_backend_module()
    backend.AGENT_SKILL_ROUTING_MODE = "shadow"
    video_ids = [
        "Y-G0NIwtH9M", "DkUuOr21v4s", "q57D6k_Pdo4", "TPTtcV3qJ4U", "Kfl-YabMJrM",
        "a1b2c3D4E5F", "Z9Y8X7W6V5U", "Q1W2E3R4T5Y", "M1N2B3V4C5X", "L9K8J7H6G5F",
        "P0O9I8U7Y6T",
    ]
    urls = [f"https://www.youtube.com/watch?v={video_id}" for video_id in video_ids]

    ten = backend._agent_intent_route("，".join(urls[:10]) + "全部导入", {})
    eleven = backend._agent_intent_route("，".join(urls) + "全部导入", {})

    assert len(ten["skillCall"]["params"]["urls"]) == 10
    assert len(ten["tools"]) == 10
    assert eleven["skillCall"]["skill"] == "youtube-url-import"
    assert len(eleven["skillCall"]["params"]["urls"]) == 10
    assert eleven["constraints"] == {"maxUrls": 10, "providedUrlCount": 11}
    assert eleven["nextState"] == "needs_clarification"
    assert eleven["tools"] == []

    monkeypatch.setattr(
        backend,
        "_run_agent_tool",
        lambda *_args, **_kwargs: pytest.fail("超过 10 个 URL 时不应调用 Tool"),
    )
    state = backend._node_react_loop({
        "message": "，".join(urls) + "全部导入",
        "context": {},
        "session_id": "session-1",
    })
    assert "一次最多导入 10 个" in state["answer"]


def test_url_import_node_does_not_fall_into_selected_videos_or_board(monkeypatch):
    backend = create_backend_module()
    backend.AGENT_SKILL_ROUTING_MODE = "shadow"
    message = (
        'https://www.youtube.com/watch?v=Y-G0NIwtH9M，'
        'https://www.youtube.com/watch?v=DkUuOr21v4s把这些视频导入'
    )
    calls = []

    def fake_tool(name, args, session_id=""):
        calls.append((name, args))
        return {"url": args.get("url"), "videoId": args.get("url", "")[-11:], "title": "candidate"}

    monkeypatch.setattr(backend, "_run_agent_tool", fake_tool)
    state = backend._node_react_loop({
        "message": message,
        "context": {"videoContext": {"source": "viral-analysis", "viralItemId": "viral_item_ab12"}},
        "session_id": "session-1",
    })

    assert [name for name, _args in calls] == ["inspect_youtube_url", "inspect_youtube_url"]
    assert state["skill_call"]["skill"] == "youtube-url-import"


def test_agent_youtube_search_filters_parse_publish_window_and_duration_window():
    backend = create_backend_module()

    filters = backend._agent_search_filters(
        "搜索旅行视频，2025-01-01之后，2025-03-01之前，时长至少3分钟且不超过8分钟"
    )

    assert filters == {
        "publishedAfter": "2025-01-01",
        "publishedBefore": "2025-03-01",
        "minDurationSeconds": 180,
        "maxDurationSeconds": 480,
    }


def test_agent_group_intent_uses_unique_prefix_match(monkeypatch):
    backend = create_backend_module()
    monkeypatch.setattr(backend, '_agent_youtube_groups', lambda: [
        {'id': 7, 'name': '旅行'},
        {'id': 8, 'name': '美食'},
    ])

    assert backend._agent_resolve_import_group('旅') == (7, '旅行')


def test_agent_group_intent_parses_quoted_group_after_inline_url():
    backend = create_backend_module()

    assert backend._agent_group_intent(
        'https://www.youtube.com/watch?v=Kfl-YabMJrM给我加到“旅”的分组', {}
    ) == ('name', '旅')


def test_agent_import_candidate_preserves_translated_title_and_group():
    backend = create_backend_module()
    candidate = backend._agent_compact_candidate({
        'id': 'Kfl-YabMJrM', 'title': 'Original title',
        'translatedTitle': '中文标题', 'groupId': 7, 'groupName': '旅行',
    })

    assert candidate['title'] == 'Original title'
    assert candidate['translatedTitle'] == '中文标题'
    assert candidate['groupId'] == 7
    assert candidate['groupName'] == '旅行'


def test_agent_import_title_translation_reuses_google_translation_chain(monkeypatch):
    backend = create_backend_module()
    monkeypatch.setattr(backend, '_translate_source_titles', lambda titles: [
        {'translatedTitle': '中文标题', 'status': 'translated'}
    ])

    assert backend._agent_translate_import_title('Original title') == ('中文标题', 'translated')


def test_agent_import_candidates_translate_missing_titles_as_one_batch(monkeypatch):
    backend = create_backend_module()
    calls = []
    monkeypatch.setattr(backend, '_translate_source_titles', lambda titles: (
        calls.append(titles) or [
            {'translatedTitle': f'中文 {index}', 'status': 'translated'}
            for index, _title in enumerate(titles, start=1)
        ]
    ))

    items = [
        backend._agent_compact_candidate({'id': 'video-1', 'title': 'First title', 'url': 'https://youtu.be/video-1'}),
        backend._agent_compact_candidate({'id': 'video-2', 'title': 'Second title', 'url': 'https://youtu.be/video-2'}),
    ]
    backend._agent_translate_import_titles(items)

    assert calls == [['First title', 'Second title']]
    assert [item['translatedTitle'] for item in items] == ['中文 1', '中文 2']
    assert [item['titleTranslationStatus'] for item in items] == ['translated', 'translated']


def test_agent_import_confirmation_restores_pending_proposal_after_restart(monkeypatch):
    backend = create_backend_module()
    backend._AGENT_IMPORT_PROPOSALS.clear()
    proposal = {
        'proposalId': 'proposal-restart', 'sessionId': 'session-restart', 'status': 'pending',
        'expiresAt': backend._time.time() + 60, 'query': 'restart test', 'requestedAction': '',
        'groupId': None, 'items': [{'id': 'video-1', 'url': 'https://youtu.be/video-1', 'title': 'Video'}],
    }
    monkeypatch.setattr(backend, 'get_agent_proposal_state', lambda *_args: proposal)
    monkeypatch.setattr(backend, '_agent_current_user_id', lambda: 7)
    monkeypatch.setattr(backend, 'save_one_youtube_video', lambda *_args, **_kwargs: {
        'decision': 'created', 'item': proposal['items'][0],
    })
    monkeypatch.setattr(backend, 'update_agent_proposal_state', lambda *_args, **_kwargs: None)

    result = backend.confirm_agent_import_proposal(
        'proposal-restart', 'session-restart', ['video-1']
    )

    assert result['createdCount'] == 1
    assert 'proposal-restart' not in backend._AGENT_IMPORT_PROPOSALS


def test_agent_import_confirmation_does_not_restore_expired_proposal(monkeypatch):
    backend = create_backend_module()
    backend._AGENT_IMPORT_PROPOSALS.clear()
    assert backend._AGENT_IMPORT_PROPOSAL_TTL_SECONDS == 30 * 60
    monkeypatch.setattr(backend, 'get_agent_proposal_state', lambda *_args: {
        'proposalId': 'proposal-expired', 'sessionId': 'session-expired',
        'status': 'pending', 'expiresAt': backend._time.time() - 1,
    })

    try:
        backend.confirm_agent_import_proposal('proposal-expired', 'session-expired', ['video-1'])
    except ValueError as exc:
        assert '30 分钟有效期' in str(exc)
    else:
        raise AssertionError('expired import proposal should not be restored')
