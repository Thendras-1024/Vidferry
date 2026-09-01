from pathlib import Path
from subprocess import CompletedProcess

from app.backend.runtime import create_backend_module


class _Cursor:
    def __init__(self, material_row=None):
        self.material_row = material_row
        self.queries = []

    def execute(self, statement, params=()):
        self.queries.append((statement, params))

    def fetchone(self):
        return self.material_row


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


def _absolute_material_path(tmp_path):
    return tmp_path / "videoFile" / "1" / "retry.mp4"


def test_retry_absolute_path_is_used_for_reservation(monkeypatch, tmp_path):
    backend = create_backend_module("test_publish_retry_reservation_path")
    cursor = _Cursor()
    material_path = _absolute_material_path(tmp_path)
    monkeypatch.setattr(backend, "BASE_DIR", tmp_path)
    monkeypatch.setattr(backend, "init_database_tables", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", lambda: _Connection(cursor))

    result = backend.reserve_publish_tasks_pending([{
        "ownerUserId": 1,
        "platformType": 2,
        "fileList": [str(material_path)],
    }])

    assert result == []
    assert cursor.queries[0][1] == (1, [str(material_path), "1/retry.mp4"], [str(material_path), "1/retry.mp4"])


def test_retry_absolute_path_is_used_for_final_persistence(monkeypatch, tmp_path):
    backend = create_backend_module("test_publish_retry_final_path")
    cursor = _Cursor({"id": 1})
    material_path = _absolute_material_path(tmp_path)
    monkeypatch.setattr(backend, "BASE_DIR", tmp_path)
    monkeypatch.setattr(backend, "init_database_tables", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", lambda: _Connection(cursor))
    monkeypatch.setattr(backend, "_row_to_material", lambda _row: {"source_video_id": "video-1"})
    monkeypatch.setattr(backend, "_get_youtube_video_record", lambda *_args: {})
    monkeypatch.setattr(backend, "_archive_published_material", lambda *_args, **_kwargs: 1)

    result = backend._mark_published_materials(
        [str(material_path)], platform_type=2, owner_user_id=1,
    )

    assert result == ["video-1"]
    assert cursor.queries[0][1] == (1, [str(material_path), "1/retry.mp4"], [str(material_path), "1/retry.mp4"])


def test_successful_publish_without_local_record_becomes_uncertain(monkeypatch):
    backend = create_backend_module("test_publish_retry_empty_persistence")
    persisted_statuses = []
    task = {
        "publishTaskId": "retry-1",
        "platformType": 2,
        "platformName": "视频号",
        "accountName": "account",
        "accountId": 1,
        "ownerUserId": 1,
        "accountFile": "account.json",
        "fileList": ["1/retry.mp4"],
        "absoluteFiles": ["1/retry.mp4"],
        "title": "标题",
        "description": "",
        "tags": [],
        "publishDatetimes": [0],
    }

    def mark(*_args, **kwargs):
        persisted_statuses.append(kwargs["status"])
        return ["video-1"] if kwargs["status"] == "running" else []

    monkeypatch.setattr(backend, "_mark_published_materials", mark)
    monkeypatch.setattr(backend, "_get_publish_account_lock", lambda *_args, **_kwargs: __import__("threading").Lock())
    monkeypatch.setattr(backend, "_publish_runner_command", lambda *_args, **_kwargs: ["runner"])
    monkeypatch.setattr(backend, "_run_isolated_publish_command", lambda *_args, **_kwargs: CompletedProcess(["runner"], 0, "", ""))

    result = backend._execute_publish_target(task)

    assert result["status"] == "uncertain"
    assert persisted_statuses == ["running", "confirmed", "uncertain"]


def test_confirmed_retry_migration_is_scoped_to_the_original_failed_record():
    migration = Path("app/db/migrations/postgresql/V040__reconcile_confirmed_publish_retries.sql").read_text(encoding="utf-8")

    assert "job.source = 'retry'" in migration
    assert "target.status = 'confirmed'" in migration
    assert "record.publish_task_id = job.source_ref_id" in migration
    assert "record.status = 'failed'" in migration
    assert "record.owner_user_id = job.owner_user_id" in migration
    assert "record.video_id = job.video_id" in migration
    assert "record.platform_type = target.platform_type" in migration
    assert "UPDATE youtube_videos" in migration
