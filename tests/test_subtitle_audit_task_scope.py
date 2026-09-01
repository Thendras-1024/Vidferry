import json

import pytest

from app.backend.runtime import create_backend_module


def _backend():
    return create_backend_module()


def test_content_safety_confirmation_reuses_requested_job_id(monkeypatch):
    backend = _backend()
    submitted = []
    monkeypatch.setattr(backend, "create_youtube_workflow_job", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not create a new job")))
    monkeypatch.setattr(
        backend,
        "resolve_content_safety_confirmation",
        lambda job_id, *_args: {"id": job_id, "ownerUserId": 7, "publishToDouyin": False},
    )
    monkeypatch.setattr(backend, "_submit_workflow_job", lambda _resource, _target, job, _message: submitted.append(job["id"]))

    with backend.app.test_request_context(json={"decision": "safe", "ranges": [], "reason": "人工确认"}):
        backend.g.current_user = {"id": 7}
        response = backend.confirm_youtube_workflow_content_safety("job-1")

    assert response[1] == 202
    assert submitted == ["job-1"]


def test_source_subtitle_audit_frame_requires_owned_evidence(monkeypatch, tmp_path):
    backend = _backend()
    evidence_dir = tmp_path / "job-1_source_subtitle_audit"
    evidence_dir.mkdir()
    frame_file = evidence_dir / "frame_1.jpg"
    frame_file.write_bytes(b"frame")

    class Connection:
        def execute(self, _sql, _params):
            return self

        def fetchone(self):
            return {"source_subtitle_analysis": json.dumps({"evidenceFrames": [{"frameIndex": 1, "assetName": "frame_1.jpg"}]})}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(backend, "YOUTUBE_PROCESSED_DIR", tmp_path)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: Connection())

    assert backend.get_source_subtitle_audit_frame(7, "job-1", 1) == frame_file
    with pytest.raises(LookupError):
        backend.get_source_subtitle_audit_frame(7, "job-1", 2)


def test_delete_subtitle_audit_keeps_other_runs_for_same_video(monkeypatch, tmp_path):
    backend = _backend()
    for job_id in ("job-1", "job-2"):
        evidence_dir = tmp_path / f"{job_id}_source_subtitle_audit"
        evidence_dir.mkdir()
        (evidence_dir / "frame_1.jpg").write_bytes(b"frame")

    class Cursor:
        def __init__(self):
            self.executed = []

        def execute(self, sql, params):
            self.executed.append((sql, list(params)))
            if "SELECT id, video_id, status" in sql and "video_id IN" not in sql:
                self.rows = [{"id": "job-1", "video_id": "video-1", "status": "success"}]
            elif "SELECT id, video_id, status" in sql:
                self.rows = [
                    {"id": "job-1", "video_id": "video-1", "status": "success"},
                    {"id": "job-2", "video_id": "video-1", "status": "success"},
                ]
            elif "SELECT COUNT(*)" in sql:
                self.rows = [(1,)]
            else:
                self.rows = []
            self.rowcount = 0
            return self

        def fetchall(self):
            return self.rows

        def fetchone(self):
            return self.rows[0] if self.rows else None

    class Connection:
        def __init__(self):
            self.cursor_instance = Cursor()

        def cursor(self):
            return self.cursor_instance

        def commit(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    connection = Connection()
    monkeypatch.setattr(backend, "YOUTUBE_PROCESSED_DIR", tmp_path)
    monkeypatch.setattr(backend, "init_database_tables", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", lambda **_kwargs: connection)

    result = backend.delete_subtitle_audits(7, ["job-1"])

    assert result["deletedJobCount"] == 2
    assert not (tmp_path / "job-1_source_subtitle_audit").exists()
    assert not (tmp_path / "job-2_source_subtitle_audit").exists()
    assert any("job-2" in params for _sql, params in connection.cursor_instance.executed)
