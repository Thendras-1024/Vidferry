from pathlib import Path

from app.backend.runtime import create_backend_module


def test_youtube_material_paths_keep_downloads_outside_and_processed_videos_inside_library(monkeypatch, tmp_path):
    backend = create_backend_module("test_youtube_material_paths_backend")
    monkeypatch.setattr(backend, "BASE_DIR", tmp_path)

    processed = backend._material_file_path({"source_type": "youtube_processed", "storage_key": "1/processed.mp4"})
    downloaded = backend._material_file_path({"source_type": "youtube_download", "storage_key": "videos/source.mp4"})

    assert processed == tmp_path / "videoFile" / "1" / "processed.mp4"
    assert downloaded == tmp_path / "videos" / "source.mp4"


def test_asset_content_supports_byte_ranges(monkeypatch, tmp_path):
    backend = create_backend_module("test_asset_content_range_backend")
    video_path = Path(tmp_path / "preview.mp4")
    video_path.write_bytes(b"0123456789")
    monkeypatch.setattr(backend, "_current_account_owner_id", lambda: 1)
    monkeypatch.setattr(backend, "_owned_asset_path", lambda *_args: video_path)

    with backend.app.test_request_context("/assets/preview/content", headers={"Range": "bytes=2-5"}):
        response = backend.get_asset_content("preview")
        response.direct_passthrough = False

    assert response.status_code == 206
    assert response.get_data() == b"2345"


def test_cached_source_title_is_attached_without_waiting_for_backfill():
    backend = create_backend_module("test_youtube_chinese_title_backend")

    class Cursor:
        def execute(self, *_args):
            return self

        def fetchall(self):
            return [{"video_id": "video-1", "metadata": '{"sourceTitleZh": "中文标题"}'}]

    videos = [{"id": "video-1", "title": "Original title"}, {"id": "video-2", "title": "Other title"}]

    assert backend._attach_source_title_translations(Cursor(), videos, 1)
    assert videos == [
        {"id": "video-1", "title": "Original title", "chineseTitle": "中文标题"},
        {"id": "video-2", "title": "Other title", "chineseTitle": ""},
    ]


def test_source_title_candidates_query_only_the_current_page():
    backend = create_backend_module("test_youtube_title_page_candidates_backend")

    class Cursor:
        sql = ""
        params = ()

        def execute(self, sql, params=()):
            self.sql = sql
            self.params = params
            return self

        def fetchall(self):
            return [{"video_id": "video-1", "title": "Original title"}]

    cursor = Cursor()
    candidates = backend._source_title_translation_candidates(
        cursor,
        [{"id": "video-1", "title": "Original title"}, {"id": "video-2", "title": "Other title"}],
        1,
        20,
    )
    assert candidates == [{"video_id": "video-1", "title": "Original title"}]
    assert "WITH page" in cursor.sql
    assert "FROM youtube_videos" not in cursor.sql


def test_source_title_batch_translates_foreign_titles_once_and_skips_chinese(monkeypatch):
    backend = create_backend_module("test_youtube_title_batch_backend")
    calls = []

    def translate(segments, *_args, **kwargs):
        calls.append((segments, kwargs))
        return [{**item, "subtitle": f"译文 {index}"} for index, item in enumerate(segments, start=1)]

    monkeypatch.setattr(backend, "_translate_segments", translate)

    results = backend._translate_source_titles(["First title", "中文标题", "Second title"])

    assert [item["status"] for item in results] == ["translated", "native", "translated"]
    assert [item["translatedTitle"] for item in results] == ["译文 1", "中文标题", "译文 2"]
    assert calls == [
        ([{"text": "First title"}, {"text": "Second title"}], {"allow_unchanged": True, "log_context": "source_title"}),
    ]


def test_source_title_batch_failure_falls_back_without_losing_other_titles(monkeypatch):
    backend = create_backend_module("test_youtube_title_batch_fallback_backend")

    def translate(segments, *_args, **_kwargs):
        if len(segments) > 1:
            raise RuntimeError("batch failed")
        if segments[0]["text"] == "Bad title":
            raise RuntimeError("single failed")
        return [{**segments[0], "subtitle": "可用译文"}]

    monkeypatch.setattr(backend, "_translate_segments", translate)

    results = backend._translate_source_titles(["Good title", "Bad title"])

    assert results == [
        {"sourceTitle": "Good title", "translatedTitle": "可用译文", "status": "translated"},
        {"sourceTitle": "Bad title", "translatedTitle": "", "status": "failed"},
    ]


def test_save_video_reuses_candidate_translation_instead_of_queueing(monkeypatch):
    backend = create_backend_module("test_youtube_title_import_cache_backend")
    stored = []
    queued = []

    class Connection:
        def cursor(self):
            return object()

    class Context:
        def __enter__(self):
            return Connection()

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(backend, "init_youtube_video_table", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: Context())
    monkeypatch.setattr(backend, "_resolve_youtube_group", lambda *_args: None)
    monkeypatch.setattr(backend, "_save_one_youtube_video_with_cursor", lambda *_args: {
        "decision": "created",
        "item": {"id": "video-1", "title": "Original title"},
    })
    monkeypatch.setattr(backend, "_store_source_title_translation", lambda *args: stored.append(args))
    monkeypatch.setattr(backend, "_queue_source_title_translations", lambda *args: queued.append(args))

    backend.save_one_youtube_video({
        "id": "video-1",
        "title": "Original title",
        "translatedTitle": "中文标题",
    }, "Agent 检索", 7)

    assert stored == [(7, "video-1", "Original title", "中文标题")]
    assert queued == []


def test_title_backfill_persists_success_and_failure_independently(monkeypatch):
    backend = create_backend_module("test_youtube_title_backfill_backend")
    stored = []
    monkeypatch.setattr(backend, "_translate_source_titles", lambda _titles: [
        {"translatedTitle": "中文标题", "status": "translated"},
        {"translatedTitle": "", "status": "failed"},
    ])
    monkeypatch.setattr(backend, "_store_source_title_translation", lambda *args, **kwargs: stored.append((args, kwargs)))
    backend._TITLE_TRANSLATION_ACTIVE.update({(7, "video-1"), (7, "video-2")})

    backend._run_source_title_translation_batch(7, [
        {"video_id": "video-1", "title": "First title"},
        {"video_id": "video-2", "title": "Second title"},
    ])

    assert stored[0] == ((7, "video-1", "First title", "中文标题"), {})
    assert stored[1][0][:4] == (7, "video-2", "Second title", "")
    assert isinstance(stored[1][0][4], RuntimeError)
    assert (7, "video-1") not in backend._TITLE_TRANSLATION_ACTIVE
    assert (7, "video-2") not in backend._TITLE_TRANSLATION_ACTIVE


def test_agent_video_card_prefers_chinese_title_and_preserves_original_title():
    backend = create_backend_module("test_agent_chinese_title_backend")

    item = backend._agent_video_status_card_item({
        "id": "video-1",
        "title": "Original title",
        "chineseTitle": "中文标题",
    })

    assert item["title"] == "中文标题"
    assert item["originalTitle"] == "Original title"
    assert item["videoContext"]["title"] == "中文标题"
    assert item["videoContext"]["originalTitle"] == "Original title"
