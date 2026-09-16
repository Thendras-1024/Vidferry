from contextlib import contextmanager

from app.backend.runtime import create_backend_module


def _publish_job(task_id, status="queued", scheduled_at=""):
    job = {
        "id": task_id,
        "video_id": "video-1",
        "owner_user_id": 1,
        "status": status,
        "step": "publish",
        "operation": "publish",
        "title": "发布标题",
        "message": "等待发布",
        "created_at": "2026-09-02 10:00:00",
        "updated_at": "2026-09-02 10:00:00",
        "_task_key": f"publish:{task_id}",
        "_publish_ref_id": task_id,
        "publish_to_douyin": 1,
        "account": "creator",
    }
    progress = {
        "status": status,
        "message": "等待定时发布" if scheduled_at else "等待发布",
        "total": 1,
        "completed": 0,
        "confirmed": 0,
        "reused": 0,
        "targets": [{"platform_type": 3, "status": "queued", "message": "等待发布"}],
        "attempts": [{"publishTaskId": task_id, "isRetry": False, "targets": [{"platform_type": 3, "status": "queued", "message": "等待发布"}]}],
    }
    if scheduled_at:
        progress["scheduledAt"] = scheduled_at
    job["publishProgress"] = progress
    event = {"stage": "publish", "status": "queued", "label": "发布", "message": progress["message"], "startedAt": "", "endedAt": "", "durationSeconds": 0}
    return job, [event], []


def test_publish_center_batch_is_not_hidden_by_workflow_for_same_video():
    backend = create_backend_module("test_publish_task_center_visibility")
    workflow = {
        "id": "workflow-1", "video_id": "video-1", "owner_user_id": 1,
        "status": "failed", "step": "publish", "operation": "process", "title": "来源视频",
        "created_at": "2026-09-02 09:00:00", "updated_at": "2026-09-02 09:00:00",
    }
    publish_row = _publish_job("manual-1")
    backend._task_acknowledgements = lambda _user_id: {}
    backend._task_load = lambda **_kwargs: [(workflow, [], []), publish_row]

    result = backend.list_task_center(1)

    assert [item["taskKey"] for item in result["items"]] == ["workflow:workflow-1", "publish:manual-1"]
    assert result["groups"]["active"][0]["taskKey"] == "publish:manual-1"


def test_scheduled_publish_uses_publish_task_key_and_waiting_label():
    backend = create_backend_module("test_scheduled_publish_task_center")
    job, events, materials = _publish_job("scheduled-1", scheduled_at="2026-09-02T12:00:00+08:00")

    item = backend._task_item(job, events, materials)
    graph = backend._task_publish_graph(job, events, materials)

    assert item["taskKey"] == "publish:scheduled-1"
    assert item["status"] == "waiting_publish"
    assert item["currentStage"] == "等待定时发布 0 / 1"
    assert {node["label"] for node in graph["nodes"]} == {"发布", "抖音"}


def test_publish_task_matching_accepts_job_status_fallback():
    backend = create_backend_module("test_publish_task_status_fallback")

    assert backend._publish_task_matches(
        {"id": "manual-1", "status": "queued"},
        {},
    ) is True


def test_publish_retry_uses_dispatch_id_instead_of_task_center_key():
    backend = create_backend_module("test_publish_retry_task_id_mapping")
    job, events, _materials = _publish_job("manual-1", status="failed")
    materials = [{
        "id": 9,
        "publish_task_id": "manual-1",
        "platform_type": 2,
        "status": "failed",
        "account_name": "视频号账号",
        "message": "Cookie 已失效",
    }]

    item = backend._task_item(job, events, materials)

    assert item["taskKey"] == "publish:manual-1"
    assert item["publishTaskId"] == "manual-1"
    assert item["retryTargets"][0]["id"] == 9


def test_publish_uncertain_status_is_presented_as_needs_verification():
    backend = create_backend_module("test_publish_uncertain_status_mapping")

    assert backend._publish_task_event_status("uncertain") == "needs_verification"


def test_task_center_list_counts_publish_rows_with_workflow_rows(monkeypatch):
    backend = create_backend_module("test_publish_task_center_list_counts")
    workflow_job = {
        "id": "workflow-1", "video_id": "video-1", "owner_user_id": 1,
        "status": "success", "operation": "process", "step": "done",
    }
    publish_row = _publish_job("manual-1")

    class Cursor:
        def __init__(self):
            self.rows = []

        def execute(self, sql, _params=()):
            if "COUNT(*)" in sql:
                self.rows = [{"status": "success", "total": 1}]
            elif "SELECT * FROM youtube_workflow_jobs" in sql:
                self.rows = [workflow_job]
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class Connection:
        def cursor(self):
            return Cursor()

    @contextmanager
    def connect(**_kwargs):
        yield Connection()

    monkeypatch.setattr(backend, "_db_connect", connect)
    monkeypatch.setattr(backend, "_publish_center_task_rows", lambda *_args, **_kwargs: [publish_row])

    rows, total, summary = backend._task_load(owner_user_id=1, include_meta=True)

    assert len(rows) == 2
    assert total == 2
    assert summary["waiting_publish"] == 1


def test_task_load_counts_publish_rows_without_workflow_rows(monkeypatch):
    backend = create_backend_module("test_publish_task_center_only_publish")
    publish_row = _publish_job("manual-only")

    class Cursor:
        def __init__(self):
            self.rows = []

        def execute(self, sql, _params=()):
            if "SELECT * FROM youtube_workflow_jobs" in sql:
                self.rows = []
            elif "COUNT(*)" in sql:
                self.rows = []
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class Connection:
        def cursor(self):
            return Cursor()

    @contextmanager
    def connect(**_kwargs):
        yield Connection()

    monkeypatch.setattr(backend, "_db_connect", connect)
    monkeypatch.setattr(backend, "_publish_center_task_rows", lambda *_args, **_kwargs: [publish_row])

    rows, total, summary = backend._task_load(owner_user_id=1, include_meta=True)

    assert len(rows) == 1
    assert total == 1
    assert summary["waiting_publish"] == 1
