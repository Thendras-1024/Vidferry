from pathlib import Path
from contextlib import contextmanager

import pytest

import app.core.viral_analysis_service as viral_service
from app.core.errors import BackgroundQueueFullError
from app.core.viral_analysis_service import parse_viral_agent_filters


def test_viral_filters_parse_relative_absolute_duration_and_mode():
    result = parse_viral_agent_filters("从 2026-01-01 到 2026-02-01，半小时内取 3 条", analysis_mode="deep")
    assert result["publishedAfter"] == "2026-01-01"
    assert result["publishedBefore"] == "2026-02-01"
    assert result["maxDurationSeconds"] == 1800
    assert result["limit"] == 3
    assert result["analysisMode"] == "deep"


def test_viral_filters_reject_limit_above_ten():
    with pytest.raises(ValueError, match="最多分析 10"):
        parse_viral_agent_filters("分析 11 条")


def test_viral_filters_support_absolute_before_date():
    result = parse_viral_agent_filters("2026-02-01 之前的视频")
    assert result["publishedBefore"] == "2026-02-01"


def test_viral_alignment_migration_and_skill_exist():
    migration = Path("app/db/migrations/postgresql/V046__viral_analysis_alignment.sql")
    skill = Path("skills/viral-video-analysis/SKILL.md")
    assert migration.exists()
    assert "viral_import_proposals" in migration.read_text(encoding="utf-8")
    assert "metadata_only" in skill.read_text(encoding="utf-8")


def test_batch_analysis_uses_one_background_queue_slot(monkeypatch):
    class Connection:
        def execute(self, sql, _params):
            self.sql = sql
            return self

        def fetchall(self):
            return [{"id": "item-1"}, {"id": "item-2"}]

        def commit(self):
            pass

    @contextmanager
    def connect(*_args, **_kwargs):
        yield Connection()

    submitted = []
    monkeypatch.setattr(viral_service, "_db_connect", connect, raising=False)
    monkeypatch.setattr(viral_service, "_viral_now", lambda: "now")
    monkeypatch.setattr(viral_service, "_submit_background_task", lambda *args, **kwargs: submitted.append((args, kwargs)), raising=False)

    result = viral_service.start_viral_analysis(["item-1", "item-2"], "metadata_only", 1)

    assert result["status"] == "queued"
    assert len(submitted) == 1
    assert submitted[0][0][2] == ["item-1", "item-2"]


def test_full_queue_defers_batch_without_raising(monkeypatch):
    updates = []

    class Connection:
        def execute(self, sql, _params):
            updates.append(sql)
            return self

        def fetchall(self):
            return [{"id": "item-1"}]

        def commit(self):
            pass

    @contextmanager
    def connect(*_args, **_kwargs):
        yield Connection()

    monkeypatch.setattr(viral_service, "_db_connect", connect, raising=False)
    monkeypatch.setattr(viral_service, "_viral_now", lambda: "now")
    monkeypatch.setattr(viral_service, "backend_logger", type("Logger", (), {"warning": lambda *_args: None})(), raising=False)
    monkeypatch.setattr(viral_service, "_submit_background_task", lambda *_args, **_kwargs: (_ for _ in ()).throw(BackgroundQueueFullError("viral_analysis")), raising=False)

    result = viral_service.start_viral_analysis(["item-1"], "metadata_only", 1)

    assert result["status"] == "deferred"
    assert any("analysis_status = 'pending'" in sql for sql in updates)
