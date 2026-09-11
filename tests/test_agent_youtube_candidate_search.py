from contextlib import contextmanager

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
    monkeypatch.setattr(backend, '_translate_segments', lambda segments, *_args, **_kwargs: [
        {'subtitle': '中文标题'}
    ])

    assert backend._agent_translate_import_title('Original title') == ('中文标题', 'translated')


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
