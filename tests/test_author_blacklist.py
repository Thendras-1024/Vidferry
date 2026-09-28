from contextlib import contextmanager
from pathlib import Path

from app.backend.runtime import create_backend_module
from app.core import author_blacklist_service as service


def test_author_name_normalization_handles_unicode_case_and_spaces():
    assert service.normalize_author_name("  The   Fisher-Zhangs IN China  ") == "the fisher-zhangs in china"
    assert service.normalize_author_name("ＡＢＣ") == "abc"
    assert service.normalize_author_name("") == ""


def test_blacklist_lookup_is_scoped_to_owner(monkeypatch):
    calls = []

    class Connection:
        def execute(self, sql, params):
            calls.append((sql, params))
            return self

        def fetchone(self):
            owner_id, normalized = calls[-1][1]
            if owner_id == 7 and normalized == "blocked author":
                return {
                    "id": 11, "author_name": "Blocked Author", "note": "",
                    "created_at": "", "updated_at": "",
                }
            return None

    @contextmanager
    def connect(**_kwargs):
        yield Connection()

    monkeypatch.setattr(service, "init_database_tables", lambda: None, raising=False)
    monkeypatch.setattr(service, "_db_connect", connect, raising=False)

    assert service.is_author_blacklisted(7, " BLOCKED   AUTHOR ")["blacklisted"] is True
    assert service.is_author_blacklisted(8, "Blocked Author")["blacklisted"] is False
    assert all("owner_user_id = %s" in sql for sql, _params in calls)


def test_bulk_blacklist_lookup_uses_one_cursor_query():
    calls = []

    class Cursor:
        def execute(self, sql, params):
            calls.append((sql, params))

        def fetchall(self):
            return [{"normalized_author_name": "blocked author"}]

    result = service.get_blacklisted_author_names(
        7,
        [" Blocked   Author ", "Allowed Author"],
        cursor=Cursor(),
    )

    assert result == {"blocked author"}
    assert len(calls) == 1
    assert calls[0][1][0] == 7


def test_missing_author_is_not_blocked_without_database_access(monkeypatch):
    monkeypatch.setattr(service, "_db_connect", lambda **_kwargs: (_ for _ in ()).throw(AssertionError("database should not be used")), raising=False)
    assert service.is_author_blacklisted(7, "") == {"checked": False, "blacklisted": False, "entry": None}


def test_shared_single_video_save_stops_before_insert_when_blacklisted(monkeypatch):
    backend = create_backend_module("author_blacklist_save_test")
    monkeypatch.setattr(backend, "check_video_author_blacklist", lambda _owner, _video, cursor=None: {"checked": True, "blacklisted": True})

    class Cursor:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("blacklisted video must not execute SQL")

    result = backend._save_one_youtube_video_with_cursor(
        Cursor(),
        {"id": "abcdefghijk", "url": "https://www.youtube.com/watch?v=abcdefghijk", "channel": "Blocked Author"},
        "test",
        7,
    )
    assert result == {"decision": "blacklisted", "item": None, "authorName": "Blocked Author"}


def test_author_blacklist_migration_is_user_scoped_and_tracks_import_counts():
    content = Path("app/db/migrations/postgresql/V048__author_blacklist.sql").read_text(encoding="utf-8")
    assert "owner_user_id BIGINT NOT NULL" in content
    assert "UNIQUE (owner_user_id, normalized_author_name)" in content
    assert content.count("blacklisted_count INTEGER NOT NULL DEFAULT 0") == 2
    assert content.count("author_name TEXT NOT NULL DEFAULT ''") == 2


def test_manual_youtube_import_log_arguments_match_template(monkeypatch):
    backend = create_backend_module("author_blacklist_import_log_test")
    messages = []

    class StrictLogger:
        def info(self, message, *args):
            messages.append(message % args)

        def exception(self, *_args, **_kwargs):
            pass

    monkeypatch.setattr(backend, "backend_logger", StrictLogger())
    monkeypatch.setattr(backend, "_current_account_owner_id", lambda: 7)
    monkeypatch.setattr(backend, "_validate_youtube_url", lambda url: url)
    monkeypatch.setattr(backend, "_extract_youtube_video_id", lambda _url: "abcdefghijk")
    monkeypatch.setattr(
        backend,
        "_import_youtube_video_by_url",
        lambda _url, quick_metadata=True: {"id": "abcdefghijk", "channel": "Allowed Author"},
    )
    monkeypatch.setattr(
        backend,
        "save_new_youtube_videos",
        lambda *_args, **_kwargs: {
            "created": 1,
            "duplicate": 0,
            "publishedDuplicate": 0,
            "blacklisted": 0,
            "blacklistedItems": [],
            "requested": 1,
            "items": [],
        },
    )

    with backend.app.test_request_context(
        "/youtube/videos/import",
        method="POST",
        json={"url": "https://youtu.be/abcdefghijk", "groupId": 1},
    ):
        response = backend.app.make_response(backend.import_youtube_video())

    assert response.status_code == 200
    assert any("YouTube import completed" in message for message in messages)
