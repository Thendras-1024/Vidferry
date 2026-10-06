import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from app.core import douyin_analytics_service as service
from app.core.agent_douyin_analytics import normalize_douyin_agent_args


HEADERS = [
    "作品名称", "发布时间", "体裁", "审核状态", "播放量", "完播率", "5s完播率", "封面点击率", "2s跳出率", "平均播放时长",
    "点赞量", "分享量", "评论量", "收藏量", "主页访问量", "粉丝增量",
]


def test_title_normalization_and_latest_dedup():
    older = {"title": "  Ａ  B\u00a0 ", "publishedAt": datetime(2026, 10, 1), "titleHash": service.douyin_title_hash("Ａ B")}
    newer = {"title": "A B", "publishedAt": datetime(2026, 10, 3), "titleHash": service.douyin_title_hash("A B")}
    result = service.douyin_deduplicate_rows([older, newer])
    assert service.douyin_normalize_title("  Ａ  B\u00a0 ") == "A B"
    assert len(result) == 1
    assert result[0]["publishedAt"] == newer["publishedAt"]


def test_parse_rows_supports_units_rates_and_invalid_dates():
    rows = [
        HEADERS,
        ["作品", "2026-10-03 12:00:00", "横屏", "公开", "1.2万", "45%", "0.3", "2.5%", "10%", "12.5", "320", "1,000", "18", "2", "30", "4"],
        ["坏日期", "not-a-date", "横屏", "公开", "-", "-", "-", "-", "-", "-", "-", "-", "-", "-", "-", "-"],
    ]
    parsed, warnings = service.douyin_parse_rows(rows)
    assert parsed[0]["views"] == 12000
    assert parsed[0]["completionRate"] == 0.45
    assert parsed[0]["coverClickRate"] == 0.025
    assert parsed[0]["shares"] == 1000
    assert parsed[0]["favorites"] == 2
    assert warnings


def test_missing_required_column_is_rejected():
    with pytest.raises(ValueError, match="缺少字段"):
        service.douyin_parse_rows([["作品名称"], ["作品"]])


def test_default_period_is_seven_inclusive_days(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 4, 9, 0, tzinfo=tz)

    monkeypatch.setattr(service, "_DysDateTime", FixedDateTime)
    start, end = service._dys_period(None, None)
    assert start.isoformat() == "2026-09-28"
    assert end.isoformat() == "2026-10-04"


def test_agent_args_are_read_only_and_bounded():
    args = normalize_douyin_agent_args("list_douyin_video_metrics", {"limit": 999, "sortBy": "bad"})
    assert args["limit"] == 100
    assert args["sortBy"] == "views"
    assert normalize_douyin_agent_args("other", {"x": 1}) == {"x": 1}


def test_skill_manifest_and_dispatch_are_registered():
    manifest = json.loads(Path("skills/douyin-analytics/skill.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "douyin-analytics"
    assert manifest["actions"]["list_videos"]["allowedTools"] == ["list_douyin_video_metrics"]
    assert manifest["actions"]["metrics"]["allowedTools"] == ["get_douyin_video_metrics"]
    source = Path("app/core/agent_skill_dispatch.py").read_text(encoding="utf-8")
    assert '("douyin-analytics", "list_videos")' in source
    assert '("douyin-analytics", "metrics")' in source


def test_stdlib_xlsx_fallback_reads_shared_strings(tmp_path, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "openpyxl", None)
    xml = """<?xml version='1.0'?><worksheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><sheetData><row r='1'><c r='A1' t='s'><v>0</v></c></row><row r='2'><c r='A2' t='s'><v>1</v></c></row></sheetData></worksheet>"""
    shared = """<?xml version='1.0'?><sst xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><si><t>作品名称</t></si><si><t>测试</t></si></sst>"""
    path = tmp_path / "tiny.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/sharedStrings.xml", shared)
        archive.writestr("xl/worksheets/sheet1.xml", xml)
    assert service._dys_read_workbook(path)[0][0] == "作品名称"
