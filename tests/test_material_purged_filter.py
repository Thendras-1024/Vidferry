from app.backend.runtime import create_backend_module


def test_material_where_keeps_purged_records_without_opt_in_filter():
    backend = create_backend_module("test_material_purged_filter_default")

    where, values = backend._material_where({"sourceType": "youtube_processed"}, 7)

    assert "purged" not in where
    assert values == [7, "youtube_processed"]


def test_material_where_excludes_purged_records_with_opt_in_filter():
    backend = create_backend_module("test_material_purged_filter_opt_in")

    where, values = backend._material_where({"sourceType": "youtube_processed", "excludePurged": "true"}, 7)

    assert "COALESCE(NULLIF(status, ''), 'ready') != 'purged'" in where
    assert values == [7, "youtube_processed"]


def test_material_summary_excludes_purged_records_only_when_requested():
    backend = create_backend_module("test_material_purged_filter_summary")

    class Cursor:
        def __init__(self):
            self.calls = []

        def execute(self, sql, values):
            self.calls.append((sql, values))

        def fetchone(self):
            return {"total": 0, "processed": 0, "downloaded": 0, "videos": 0, "images": 0, "other": 0}

    cursor = Cursor()
    backend._material_summary(cursor, 7)
    backend._material_summary(cursor, 7, exclude_purged=True)

    assert "purged" not in cursor.calls[0][0]
    assert cursor.calls[0][1] == [7]
    assert "COALESCE(NULLIF(status, ''), 'ready') != 'purged'" in cursor.calls[1][0]
    assert cursor.calls[1][1] == [7]
