"""抖音已发布作品导出解析、快照和分析服务。"""

from __future__ import annotations

import hashlib as _dys_hashlib
import json as _dys_json
import re as _dys_re
import unicodedata as _dys_unicodedata
import zipfile as _dys_zipfile
import xml.etree.ElementTree as _dys_etree
from collections import Counter as _DysCounter
from datetime import date as _DysDate, datetime as _DysDateTime, time as _DysTime, timedelta as _DysTimedelta
from pathlib import Path as _DysPath
from zoneinfo import ZoneInfo as _DysZoneInfo


_DYS_PLATFORM = "douyin"
_DYS_PLATFORM_TYPE = 3
_DYS_TZ = _DysZoneInfo("Asia/Shanghai")
_DYS_REQUIRED_COLUMNS = ("作品名称", "发布时间", "体裁", "审核状态", "播放量", "完播率", "5s完播率", "封面点击率", "2s跳出率", "平均播放时长", "点赞量", "分享量", "评论量", "收藏量", "主页访问量", "粉丝增量")
_DYS_RATE_FIELDS = {"completionRate", "fiveSecondCompletionRate", "coverClickRate", "twoSecondBounceRate"}
_DYS_COLUMN_MAP = {"作品名称": "title", "发布时间": "publishedAt", "体裁": "genre", "审核状态": "reviewStatus", "播放量": "views", "完播率": "completionRate", "5s完播率": "fiveSecondCompletionRate", "封面点击率": "coverClickRate", "2s跳出率": "twoSecondBounceRate", "平均播放时长": "avgWatchDurationSeconds", "点赞量": "likes", "分享量": "shares", "评论量": "comments", "收藏量": "favorites", "主页访问量": "profileVisits", "粉丝增量": "followersGained"}
_DYS_METRIC_FIELDS = tuple(value for value in _DYS_COLUMN_MAP.values() if value not in {"title", "publishedAt", "genre", "reviewStatus"})


def douyin_normalize_title(value):
    text = _dys_unicodedata.normalize("NFKC", str(value or "").replace("\u00a0", " "))
    return " ".join(text.split())


def douyin_title_hash(value):
    return _dys_hashlib.sha256(douyin_normalize_title(value).encode("utf-8")).hexdigest()


def _dys_parse_datetime(value):
    if isinstance(value, (int, float)) and value > 20_000:
        return (_DysDateTime(1899, 12, 30, tzinfo=_DYS_TZ) + _DysTimedelta(days=float(value))).astimezone(_DYS_TZ)
    if isinstance(value, _DysDateTime):
        return value.replace(tzinfo=value.tzinfo or _DYS_TZ).astimezone(_DYS_TZ)
    if isinstance(value, _DysDate):
        return _DysDateTime.combine(value, _DysTime.min, tzinfo=_DYS_TZ)
    text = str(value or "").strip().lstrip("\ufeff")
    if not text:
        return None
    text = text.replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
    try:
        parsed = _DysDateTime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                parsed = _DysDateTime.strptime(text, pattern)
                break
            except ValueError:
                parsed = None
        if parsed is None:
            raise ValueError("发布时间不是有效日期")
    return parsed.replace(tzinfo=parsed.tzinfo or _DYS_TZ).astimezone(_DYS_TZ)


def _dys_number(value, rate=False):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().replace(",", "").replace("，", "")
        if not text or text in {"-", "—", "–", "N/A", "无"}:
            return None
        match = _dys_re.fullmatch(r"([+-]?[\d.]+)\s*([万亿wW]?)\s*%?", text)
        if not match:
            raise ValueError(f"数值格式无效: {text[:30]}")
        number = float(match.group(1))
        unit = match.group(2)
        number *= {"万": 10_000, "亿": 100_000_000, "w": 10_000, "W": 10_000}.get(unit, 1)
        if text.endswith("%"):
            number /= 100
    if rate and number > 1 and number <= 100:
        number /= 100
    return number if not number.is_integer() else int(number)


def douyin_parse_rows(rows):
    if not rows:
        return [], []
    headers = [str(item or "").strip().lstrip("\ufeff") for item in rows[0]]
    missing = [item for item in _DYS_REQUIRED_COLUMNS if item not in headers]
    if missing:
        raise ValueError(f"导出文件缺少字段: {', '.join(missing)}")
    indexes = {name: headers.index(name) for name in headers}
    parsed = []
    warnings = []
    def cell(values, index):
        return values[index] if index < len(values) else None
    for row_number, values in enumerate(rows[1:], start=2):
        if not any(str(item or "").strip() for item in values):
            continue
        title = str(cell(values, indexes["作品名称"]) or "")
        if not douyin_normalize_title(title):
            warnings.append(f"第 {row_number} 行作品名称为空")
            continue
        try:
            published_at = _dys_parse_datetime(cell(values, indexes["发布时间"]))
        except ValueError as exc:
            warnings.append(f"第 {row_number} 行发布时间无效")
            continue
        if not published_at:
            warnings.append(f"第 {row_number} 行发布时间为空")
            continue
        item = {"title": title, "titleHash": douyin_title_hash(title), "publishedAt": published_at, "genre": str(cell(values, indexes["体裁"]) or "").strip(), "reviewStatus": str(cell(values, indexes["审核状态"]) or "").strip() or "未知"}
        for source, target in _DYS_COLUMN_MAP.items():
            if target in {"title", "publishedAt", "genre", "reviewStatus"}:
                continue
            try:
                item[target] = _dys_number(cell(values, indexes[source]), target in _DYS_RATE_FIELDS)
            except ValueError:
                item[target] = None
                warnings.append(f"第 {row_number} 行字段 {source} 无法解析")
        item["parseWarnings"] = []
        parsed.append(item)
    return parsed, warnings


def douyin_deduplicate_rows(rows):
    latest = {}
    for row in rows or []:
        key = row.get("titleHash") or douyin_title_hash(row.get("title"))
        current = latest.get(key)
        if current is None or row.get("publishedAt") > current.get("publishedAt"):
            latest[key] = {**row, "titleHash": key}
    return sorted(latest.values(), key=lambda item: item.get("publishedAt") or _DysDateTime.min.replace(tzinfo=_DYS_TZ), reverse=True)


def _dys_period(from_date, to_date):
    today = _DysDateTime.now(_DYS_TZ).date()
    if to_date in (None, ""):
        to_date = today
    elif isinstance(to_date, _DysDateTime):
        to_date = to_date.date()
    elif not isinstance(to_date, _DysDate):
        to_date = _DysDate.fromisoformat(str(to_date).strip())
    if from_date in (None, ""):
        from_date = to_date - _DysTimedelta(days=6)
    elif isinstance(from_date, _DysDateTime):
        from_date = from_date.date()
    elif not isinstance(from_date, _DysDate):
        from_date = _DysDate.fromisoformat(str(from_date).strip())
    if from_date > to_date:
        raise ValueError("fromDate 不能晚于 toDate")
    return from_date, to_date


def _dys_read_workbook(path):
    try:
        from openpyxl import load_workbook
    except ImportError:
        load_workbook = None
    if load_workbook:
        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
        try:
            sheet = workbook.active
            return [[cell.value for cell in row] for row in sheet.iter_rows(values_only=False)]
        finally:
            workbook.close()
    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    with _dys_zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = _dys_etree.fromstring(archive.read("xl/sharedStrings.xml"))
            for node in root.findall("x:si", namespace):
                shared.append("".join(text.text or "" for text in node.iterfind(".//x:t", namespace)))
        sheet_name = "xl/worksheets/sheet1.xml"
        root = _dys_etree.fromstring(archive.read(sheet_name))
        output = []
        for row_node in root.findall(".//x:sheetData/x:row", namespace):
            cells = {}
            for cell in row_node.findall("x:c", namespace):
                ref = cell.attrib.get("r", "A1")
                letters = "".join(char for char in ref if char.isalpha())
                index = 0
                for char in letters:
                    index = index * 26 + ord(char.upper()) - 64
                index -= 1
                value_node = cell.find("x:v", namespace)
                inline = cell.find("x:is", namespace)
                if inline is not None:
                    value = "".join(text.text or "" for text in inline.iterfind(".//x:t", namespace))
                elif value_node is None:
                    value = None
                else:
                    raw = value_node.text or ""
                    value = shared[int(raw)] if cell.attrib.get("t") == "s" and raw.isdigit() and int(raw) < len(shared) else raw
                    if cell.attrib.get("t") == "n":
                        try:
                            value = float(value) if "." in value else int(value)
                        except ValueError:
                            pass
                cells[index] = value
            output.append([cells.get(index) for index in range(max(cells.keys(), default=-1) + 1)])
        return output


def douyin_parse_xlsx(path):
    return douyin_parse_rows(_dys_read_workbook(path))


def _dys_json_dumps(value):
    return _dys_json.dumps(value, ensure_ascii=False, default=str)


def _dys_account_row(row):
    item = dict(row)
    item["file_path"] = row["filePath"]
    item["user_name"] = row["userName"]
    return item


def _dys_accounts(owner_user_id, account_id=None):
    with _db_connect(row_factory=True) as conn:
        if account_id not in (None, ""):
            row = conn.execute("SELECT id, type, filePath, userName, status, owner_user_id FROM user_info WHERE id = %s AND owner_user_id = %s AND type = %s", (int(account_id), owner_user_id, _DYS_PLATFORM_TYPE)).fetchone()
            rows = [row] if row else []
        else:
            rows = conn.execute("SELECT id, type, filePath, userName, status, owner_user_id FROM user_info WHERE owner_user_id = %s AND type = %s AND status = 1 ORDER BY id", (owner_user_id, _DYS_PLATFORM_TYPE)).fetchall()
    if account_id not in (None, "") and not rows:
        raise PermissionError("抖音账号不存在或不属于当前用户")
    accounts = [_dys_account_row(row) for row in rows]
    if len(accounts) == 1:
        if int(accounts[0].get("status") or 0) != 1:
            raise DouyinAnalyticsStopError("抖音账号登录态已标记异常，请先重新连接")
        return accounts[0], None
    if not accounts:
        raise DouyinAnalyticsStopError("当前用户没有可用的抖音账号")
    return None, {"needsClarification": True, "reason": "当前用户存在多个有效抖音账号，请选择一个", "candidates": [{"accountId": item["id"], "accountName": item.get("user_name") or "未命名账号"} for item in accounts]}


def _dys_snapshot_row(row):
    if not row:
        return None
    item = dict(row)
    metrics = item.get("metrics") or {}
    if not isinstance(metrics, dict):
        try:
            metrics = _dys_json.loads(metrics)
        except (TypeError, ValueError):
            metrics = {}
    return {"platformWorkId": item.get("platform_work_id") or "", "platformWorkUrl": item.get("platform_work_url") or "", "title": item.get("title") or "", "publishedAt": item.get("published_at").isoformat() if hasattr(item.get("published_at"), "isoformat") else str(item.get("published_at") or ""), "capturedAt": item.get("captured_at").isoformat() if hasattr(item.get("captured_at"), "isoformat") else str(item.get("captured_at") or ""), "source": item.get("source") or "", "metrics": metrics, "publishRecordId": item.get("publish_record_id")}


def _dys_save_snapshot(owner_user_id, account_id, row, batch_hash):
    payload = {key: value for key, value in row.items() if key not in {"title", "publishedAt", "titleHash"}}
    payload.update({"titleHash": row["titleHash"], "genre": row.get("genre") or "", "reviewStatus": row.get("reviewStatus") or "", "importBatchHash": batch_hash, "parseWarnings": row.get("parseWarnings") or []})
    with _db_connect(row_factory=True) as conn:
        saved = conn.execute("INSERT INTO platform_metric_snapshots (owner_user_id, platform_type, account_id, platform_work_id, platform_work_url, title, published_at, source, metrics) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CAST(%s AS jsonb)) RETURNING *", (owner_user_id, _DYS_PLATFORM_TYPE, account_id, row["titleHash"], "", row["title"], row["publishedAt"], "douyin_creator_export", _dys_json_dumps(payload))).fetchone()
    return _dys_snapshot_row(saved)


def _dys_snapshot_history(owner_user_id, account_id, work_id):
    with _db_connect(row_factory=True) as conn:
        rows = conn.execute("SELECT * FROM platform_metric_snapshots WHERE owner_user_id = %s AND platform_type = %s AND account_id = %s AND platform_work_id = %s ORDER BY captured_at DESC, id DESC LIMIT 10", (owner_user_id, _DYS_PLATFORM_TYPE, account_id, work_id)).fetchall()
    return [_dys_snapshot_row(row) for row in rows]


def _dys_metric_value(item, key):
    value = (item.get("metrics") or {}).get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _dys_derived(metrics):
    views = _dys_metric_value({"metrics": metrics}, "views")
    result = {}
    for target, source in (("likeRate", "likes"), ("commentRate", "comments"), ("shareRate", "shares"), ("favoriteRate", "favorites"), ("profileVisitRate", "profileVisits"), ("followerConversionRate", "followersGained")):
        value = _dys_metric_value({"metrics": metrics}, source)
        result[target] = value / views if value is not None and views and views > 0 else None
    counts = [metrics.get(key) or 0 for key in ("likes", "comments", "shares", "favorites") if isinstance(metrics.get(key), (int, float))]
    result["engagementRate"] = sum(counts) / views if counts and views and views > 0 else None
    result["completionRate"] = metrics.get("completionRate")
    for key in ("fiveSecondCompletionRate", "coverClickRate", "twoSecondBounceRate"):
        result[key] = metrics.get(key)
    return result


def _dys_analyze(items, from_date, to_date, excluded, deduplicated, warnings):
    totals, averages = {}, {}
    for key in ("views", "likes", "comments", "shares", "favorites", "profileVisits", "followersGained", "avgWatchDurationSeconds"):
        values = [_dys_metric_value(item, key) for item in items]
        values = [value for value in values if value is not None]
        if values:
            totals[key] = sum(values)
            averages[key] = sum(values) / len(values)
    rate_values = [_dys_derived(item.get("metrics") or {}) for item in items]
    rates = {}
    for key in ("likeRate", "commentRate", "shareRate", "favoriteRate", "profileVisitRate", "followerConversionRate", "engagementRate", "completionRate", "fiveSecondCompletionRate", "coverClickRate", "twoSecondBounceRate"):
        values = [item.get(key) for item in rate_values if isinstance(item.get(key), (int, float))]
        if values:
            rates[key] = sum(values) / len(values)
    sort_map = {"views": lambda item: _dys_metric_value(item, "views") or -1, "engagementRate": lambda item: (_dys_derived(item.get("metrics") or {}).get("engagementRate") if _dys_derived(item.get("metrics") or {}).get("engagementRate") is not None else -1), "completionRate": lambda item: _dys_metric_value(item, "completionRate") if _dys_metric_value(item, "completionRate") is not None else -1, "followersGained": lambda item: _dys_metric_value(item, "followersGained") or -1}
    rankings = {name: sorted(items, key=func, reverse=True)[:10] for name, func in sort_map.items()}
    for item in items:
        item["derived"] = _dys_derived(item.get("metrics") or {})
    best = rankings["views"][:3]
    anomalies = []
    if len(items) < 3:
        anomalies.append({"type": "insufficient_sample", "message": "样本量少于 3 条，表现结论置信度较低"})
    if items:
        view_values = [_dys_metric_value(item, "views") for item in items if _dys_metric_value(item, "views") is not None]
        if len(view_values) >= 3:
            median = sorted(view_values)[len(view_values) // 2]
            for item in items:
                views = _dys_metric_value(item, "views")
                if views is not None and median and views >= median * 5:
                    anomalies.append({"type": "high_views", "titleHash": item["platformWorkId"], "message": "播放量明显高于样本中位数"})
    tokens = _DysCounter(token for item in best for token in _dys_re.findall(r"[\u4e00-\u9fff]{2,6}|[A-Za-z]{3,}", item.get("title") or ""))
    genres = _DysCounter(str(item.get("genre") or "").strip() for item in best if str(item.get("genre") or "").strip())
    strategy = {"confidence": "low" if len(items) < 3 else "medium", "observations": [], "suggestions": []}
    if tokens:
        strategy["observations"].append({"type": "title_pattern", "tokens": [token for token, _ in tokens.most_common(5)]})
        strategy["suggestions"].append("优先复用高表现作品中重复出现的标题主题，并继续用同区间数据验证")
    if genres:
        strategy["observations"].append({"type": "genre_pattern", "genres": [genre for genre, _ in genres.most_common(5)]})
        strategy["suggestions"].append("优先复盘高表现体裁的选题和开场结构，再用后续样本验证留存表现")
    if rates.get("engagementRate") is not None:
        strategy["suggestions"].append("围绕互动率较高的选题增加明确的评论、分享和收藏引导")
    return {"account": None, "period": {"fromDate": from_date.isoformat(), "toDate": to_date.isoformat(), "timezone": "Asia/Shanghai", "inclusive": True}, "sample_count": len(items), "sampleCount": len(items), "deduplicated_count": deduplicated, "deduplicatedCount": deduplicated, "excluded_by_status": excluded, "excludedByStatus": excluded, "totals": totals, "averages": averages, "rates": rates, "rankings": rankings, "anomalies": anomalies, "strategy": strategy, "warnings": warnings}


def _dys_collect_account_export(account, owner_user_id):
    path = douyin_export_xlsx(account, owner_user_id)
    try:
        return douyin_parse_xlsx(path), _dys_hashlib.sha256(_DysPath(path).read_bytes()).hexdigest()
    finally:
        try:
            _DysPath(path).unlink(missing_ok=True)
        except OSError:
            pass


def list_douyin_video_metrics(account_id=None, from_date=None, to_date=None, sort_by="views", limit=50, include_strategy=True, _result_limit=100):
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("抖音数据查询缺少当前用户身份")
    from_date, to_date = _dys_period(from_date, to_date)
    account, clarification = _dys_accounts(owner_user_id, account_id)
    if clarification:
        empty = {"sample_count": 0, "sampleCount": 0, "deduplicated_count": 0, "deduplicatedCount": 0, "excluded_by_status": {}, "excludedByStatus": {}, "totals": {}, "averages": {}, "rates": {}, "rankings": {}, "anomalies": [], "strategy": None, "warnings": []}
        return {"platform": _DYS_PLATFORM, "account": None, "period": {"fromDate": from_date.isoformat(), "toDate": to_date.isoformat(), "timezone": "Asia/Shanghai", "inclusive": True}, **empty, **clarification}
    parsed, batch_hash = _dys_collect_account_export(account, owner_user_id)
    rows, parse_warnings = parsed
    deduped = douyin_deduplicate_rows(rows)
    in_period = [row for row in deduped if from_date <= row["publishedAt"].date() <= to_date]
    excluded = {}
    for row in in_period:
        if str(row.get("reviewStatus") or "") != "公开":
            excluded[row.get("reviewStatus") or "未知"] = excluded.get(row.get("reviewStatus") or "未知", 0) + 1
    public = [row for row in in_period if row.get("reviewStatus") == "公开"]
    for row in public:
        snapshot = _dys_save_snapshot(owner_user_id, account["id"], row, batch_hash)
        row["snapshot"] = snapshot
        row["platformWorkId"] = row["titleHash"]
        row["metrics"] = {key: row.get(key) for key in _DYS_METRIC_FIELDS}
    sort_by = sort_by if sort_by in {"views", "engagementRate", "completionRate", "followersGained"} else "views"
    result = _dys_analyze(public, from_date, to_date, excluded, len(in_period), parse_warnings)
    result["account"] = {"accountId": account["id"], "accountName": account.get("user_name") or ""}
    if _result_limit is None:
        result_limit = len(public)
    else:
        requested_limit = max(1, min(int(limit or 50), 100))
        result_limit = min(requested_limit, max(1, min(int(_result_limit), 100)))
    result["items"] = sorted(public, key=lambda item: ((item.get("derived") or {}).get(sort_by) if sort_by in {"engagementRate", "completionRate"} else item.get(sort_by)) or -1, reverse=True)[:result_limit]
    result["sortBy"] = sort_by
    result["strategy"] = result["strategy"] if include_strategy else None
    return result


def get_douyin_video_metrics(title_hash=None, title=None, account_id=None, from_date=None, to_date=None):
    normalized_hash = str(title_hash or "").strip() or douyin_title_hash(title)
    if not normalized_hash or normalized_hash == douyin_title_hash(""):
        raise ValueError("需要提供 titleHash 或作品名称")
    listing = list_douyin_video_metrics(account_id, from_date, to_date, "views", 100, True, None)
    if listing.get("needsClarification"):
        return listing
    item = next((row for row in listing.get("items") or [] if row.get("titleHash") == normalized_hash or row.get("platformWorkId") == normalized_hash), None)
    if not item:
        raise ValueError("指定作品不在当前时间范围或不是公开作品")
    account = listing.get("account") or {}
    history = _dys_snapshot_history(_agent_current_user_id(), account.get("accountId"), normalized_hash)
    current = item.get("snapshot") or {"platformWorkId": normalized_hash, "title": item.get("title"), "metrics": item.get("metrics")}
    previous = history[1] if len(history) > 1 else None
    delta = {}
    for key, value in (current.get("metrics") or {}).items():
        old = (previous or {}).get("metrics", {}).get(key)
        delta[key] = value - old if isinstance(value, (int, float)) and isinstance(old, (int, float)) else None
    return {
        "platform": _DYS_PLATFORM,
        "account": account,
        "period": listing.get("period"),
        "sample_count": listing.get("sample_count", 0),
        "sampleCount": listing.get("sampleCount", 0),
        "deduplicated_count": listing.get("deduplicated_count", 0),
        "deduplicatedCount": listing.get("deduplicatedCount", 0),
        "excluded_by_status": listing.get("excluded_by_status") or {},
        "excludedByStatus": listing.get("excludedByStatus") or {},
        "totals": listing.get("totals") or {},
        "averages": listing.get("averages") or {},
        "rates": listing.get("rates") or {},
        "rankings": {
            key: [
                {**row, "rank": index + 1}
                for index, row in enumerate(listing.get("rankings", {}).get(key, []))
                if row.get("titleHash") == normalized_hash or row.get("platformWorkId") == normalized_hash
            ]
            for key in listing.get("rankings", {})
        },
        "anomalies": listing.get("anomalies") or [],
        "strategy": listing.get("strategy"),
        "current": {**current, "derived": item.get("derived")},
        "history": history,
        "delta": delta,
        "warnings": listing.get("warnings") or [],
    }

