from datetime import datetime
from types import SimpleNamespace

from app.backend.runtime import create_backend_module


class _Cursor:
    def __init__(self, task_row):
        self.calls = []
        self._fetchone_values = [None, task_row]

    def execute(self, statement, params=None):
        self.calls.append((statement, params))

    def fetchone(self):
        return self._fetchone_values.pop(0) if self._fetchone_values else None


class _Connection:
    row_factory = None

    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self._cursor

    def commit(self):
        return None


def test_scheduled_publish_insert_is_owned_and_duplicate_check_is_user_scoped(monkeypatch):
    backend = create_backend_module()
    log_events = []
    task_row = {
        "id": "task-1",
        "video_id": "video-1",
        "material_id": 151,
        "owner_user_id": 42,
    }
    cursor = _Cursor(task_row)
    connection = _Connection(cursor)

    monkeypatch.setattr(backend, "_parse_scheduled_publish_time", lambda _value: datetime(2026, 8, 25, 19, 55))
    monkeypatch.setattr(backend, "_current_account_owner_id", lambda: 42)
    monkeypatch.setattr(backend, "normalize_publish_targets", lambda _data: [{
        "platformType": 5,
        "platformName": "B站",
        "accountId": 7,
    }])
    monkeypatch.setattr(backend, "_validate_publish_processed_files", lambda _files, _owner: (
        [r"E:\Vidferry\videoFile\42\video.mp4"],
        [{
            "id": 151,
            "owner_user_id": 42,
            "source_video_id": "video-1",
            "file_path": "42/video.mp4",
            "storage_key": "42/video.mp4",
        }],
    ))
    monkeypatch.setattr(backend, "_check_accounts_for_publish", lambda _targets: [{
        "id": 7, "name": "账号 A", "filePath": "42/bilibili/account.json"
    }])
    monkeypatch.setattr(backend, "_resolve_publish_tags", lambda *_args: None)
    monkeypatch.setattr(backend, "validate_prepublish_guard_or_raise", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(backend, "_get_youtube_video_record", lambda *_args: {"title": "视频"})
    monkeypatch.setattr(backend, "_archive_published_material", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(backend, "_now_iso", lambda: "2026-08-25 18:33:48")
    monkeypatch.setattr(backend, "_scheduled_task_payload", lambda _cursor, row: row)
    monkeypatch.setattr(backend, "_db_connect", lambda: connection)
    monkeypatch.setattr(backend, "backend_logger", SimpleNamespace(
        info=lambda message, *args: log_events.append(message % args),
    ))

    result = backend.create_scheduled_publish_task({
        "scheduledAt": "2026-08-25 19:55",
        "fileList": ["asset-151"],
        "targets": [{"platformType": 5, "accountId": 7}],
    })

    insert_sql, insert_params = next((sql, params) for sql, params in cursor.calls if "INSERT INTO scheduled_publish_tasks" in sql)
    duplicate_sql, duplicate_params = next((sql, params) for sql, params in cursor.calls if "FROM published_youtube_materials" in sql)
    assert "owner_user_id" in insert_sql
    assert 42 in insert_params
    assert "42/video.mp4" in insert_params
    assert r"E:\Vidferry\videoFile\42\video.mp4" not in insert_params
    assert "owner_user_id = %s" in duplicate_sql
    assert 42 in duplicate_params
    assert result["owner_user_id"] == 42
    assert any(event.startswith("scheduled publish create started : task_id = ") for event in log_events)
    assert any("scheduled publish create completed" in event and "status = scheduled" in event for event in log_events)


def test_scheduled_publish_worker_logs_execution_lifecycle(monkeypatch):
    backend = create_backend_module()
    log_events = []
    released = []
    logger = SimpleNamespace(
        info=lambda message, *args: log_events.append(message % args),
        exception=lambda message, *args: log_events.append(message % args),
    )
    monkeypatch.setattr(backend, "backend_logger", logger)
    monkeypatch.setattr(backend, "run_scheduled_publish_task", lambda _task_id: {"status": "queued"})
    monkeypatch.setattr(backend, "_scheduled_publish_slots", SimpleNamespace(release=lambda: released.append(True)))

    backend._run_scheduled_publish_task("task-1")

    assert log_events[0] == "scheduled publish execution started : task_id = task-1"
    assert "scheduled publish execution completed : task_id = task-1 | status = queued | duration_ms = " in log_events[1]
    assert released == [True]
