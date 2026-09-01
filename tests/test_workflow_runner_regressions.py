from contextlib import contextmanager
from types import SimpleNamespace

from app.core import workflow_runner


class _FakeConnection:
    def execute(self, _sql, _params):
        return self

    def fetchone(self):
        return {"blocked": False}


def test_source_title_translation_retry_block_uses_named_row(monkeypatch):
    captured = {}

    @contextmanager
    def fake_db_connect(**kwargs):
        captured.update(kwargs)
        yield _FakeConnection()

    monkeypatch.setattr(workflow_runner, "_db_connect", fake_db_connect, raising=False)

    assert workflow_runner._source_title_translation_retry_blocked("video-1", 7) is False
    assert captured == {"row_factory": True}


def test_agent_download_then_process_downloads_before_source_validation(monkeypatch, tmp_path):
    initial_job = {
        "id": "job-1",
        "videoId": "video-1",
        "ownerUserId": 7,
        "operation": "agent_download_then_process",
        "processVersion": "plain",
        "subtitleLanguage": "zh",
        "translationEnabled": False,
        "burnProfile": "2k",
    }
    source_file = tmp_path / "source.mp4"
    source_file.write_bytes(b"video")
    events = []

    monkeypatch.setattr(workflow_runner, "backend_logger", SimpleNamespace(info=lambda *_args: None), raising=False)
    monkeypatch.setattr(workflow_runner, "PROCESS_VERSION_EDITING", "editing", raising=False)
    monkeypatch.setattr(workflow_runner, "PROCESS_VERSION_TRANSLATION", "translation", raising=False)
    monkeypatch.setattr(workflow_runner, "claim_youtube_workflow_job", lambda *_args, **_kwargs: dict(initial_job), raising=False)
    monkeypatch.setattr(workflow_runner, "_ensure_source_title_translation", lambda _job: None, raising=False)
    monkeypatch.setattr(workflow_runner, "_subtitle_language_meta", lambda _language: ("zh", {"label": "中文"}), raising=False)
    monkeypatch.setattr(workflow_runner, "_normalize_process_version", lambda _version: "plain", raising=False)
    monkeypatch.setattr(workflow_runner, "_get_youtube_video_record", lambda *_args: {"downloadStatus": 1}, raising=False)
    monkeypatch.setattr(workflow_runner, "_video_has_processed_output", lambda *_args: False, raising=False)
    monkeypatch.setattr(
        workflow_runner,
        "update_youtube_workflow_job",
        lambda _job_id, **changes: {**initial_job, **changes},
        raising=False,
    )
    monkeypatch.setattr(workflow_runner, "start_workflow_event", lambda *_args, **_kwargs: "event-1", raising=False)
    monkeypatch.setattr(workflow_runner, "finish_workflow_event", lambda *_args, **_kwargs: None, raising=False)
    monkeypatch.setattr(workflow_runner, "_download_youtube_video", lambda _job: events.append("download") or source_file, raising=False)
    monkeypatch.setattr(workflow_runner, "_register_downloaded_video_material", lambda *_args: None, raising=False)
    monkeypatch.setattr(workflow_runner, "update_youtube_video_artifacts", lambda *_args, **_kwargs: None, raising=False)
    monkeypatch.setattr(workflow_runner, "_validate_burn_profile_source_resolution", lambda *_args: events.append("validate"), raising=False)
    monkeypatch.setattr(workflow_runner, "_resolve_source_subtitle_processing", lambda job, _source: job, raising=False)
    monkeypatch.setattr(workflow_runner, "_process_subtitles_with_events", lambda *_args, **_kwargs: ({"path": source_file, "skipped": True}, None, None), raising=False)
    monkeypatch.setattr(workflow_runner, "_save_processed_video_to_material", lambda *_args: {}, raising=False)
    monkeypatch.setattr(workflow_runner, "_publish_workflow_outputs", lambda *_args, **_kwargs: None, raising=False)

    workflow_runner.run_youtube_workflow("job-1")

    assert events == ["download", "validate"]


def test_unbound_local_workflow_error_has_stable_reason():
    error = workflow_runner._workflow_error_fields(
        UnboundLocalError("cannot access local variable 'job' where it is not associated with a value")
    )

    assert error["error_code"] == "VF-WORKFLOW-INTERNAL-STATE"
    assert error["error_type"] == "WORKFLOW_INTERNAL_STATE_ERROR"
    assert "内部状态错误" in error["error_reason"]
