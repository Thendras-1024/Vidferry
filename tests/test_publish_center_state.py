from types import SimpleNamespace

from app.backend.runtime import create_backend_module


class _Cursor:
    def __init__(self, rowcounts):
        self.calls = []
        self._rowcounts = iter(rowcounts)
        self.rowcount = 0

    def execute(self, statement, params=()):
        self.calls.append((statement, params))
        self.rowcount = next(self._rowcounts, 0)


def test_publish_status_reconciliation_repairs_success_records_without_touching_failed_records(monkeypatch):
    backend = create_backend_module()
    cursor = _Cursor([0, 2, 0])
    events = []
    monkeypatch.setattr(
        backend,
        "backend_logger",
        SimpleNamespace(info=lambda message, *args: events.append(message % args)),
    )

    backend._reconcile_youtube_statuses_with_material_records(cursor, 7)

    repair_sql = cursor.calls[1][0]
    reset_sql = cursor.calls[2][0]
    assert "status IN ('confirmed', 'reused')" in repair_sql
    assert "deleted_at IS NULL" in repair_sql
    assert "invalidated_at IS NULL" in repair_sql
    assert "status IN ('confirmed', 'reused')" in reset_sql
    assert events == [
        "youtube publish status reconciled : owner_user_id = 7 | repaired_count = 2 | status = confirmed"
    ]


def test_publish_center_material_sort_groups_scheduled_before_published():
    backend = create_backend_module()

    order_sql = backend._material_order_sql({
        "sourceType": "youtube_processed",
        "sort": "publishStatus",
    })

    assert "scheduled_publish_tasks" in order_sql
    assert "scheduled_publish_targets" in order_sql
    assert "scheduled_task.status IN ('scheduled', 'queued', 'running', 'waiting_existing')" in order_sql
    assert "scheduled_target.status IN ('queued', 'running', 'waiting_existing')" in order_sql
    assert "published_record" in order_sql
    assert "THEN 1" in order_sql
    assert "THEN 2" in order_sql
    assert "ELSE 0" in order_sql


def test_default_material_sort_remains_unchanged():
    backend = create_backend_module()

    assert backend._material_order_sql({"sourceType": "youtube_download", "sort": "publishStatus"}) == "upload_time DESC, id DESC"
