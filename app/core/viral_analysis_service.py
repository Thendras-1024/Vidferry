"""爆款视频分析：页面候选看板、Agent 动态分析与受控动作。"""

from __future__ import annotations

import datetime as _dt
import hashlib as _hashlib
import json as _json
import re as _re
import shutil as _shutil
import time as _time
import urllib.request as _urlopen
import uuid as _uuid
from pathlib import Path as _Path
from zoneinfo import ZoneInfo as _ZoneInfo

from app.core.errors import BackgroundQueueFullError


VIRAL_TIMEZONE = _ZoneInfo("Asia/Shanghai")
VIRAL_TRANSCRIPT_RETENTION_DAYS = 30
VIRAL_AGENT_DEFAULT_DAYS = 60
VIRAL_AGENT_DEFAULT_DURATION_SECONDS = 1800
VIRAL_AGENT_DEFAULT_LIMIT = 5
VIRAL_AGENT_MAX_LIMIT = 10
VIRAL_PAGE_MAX_SIZE = 50
VIRAL_ACTIONS = {
    "import", "download", "process", "import_download", "import_download_process",
}
VIRAL_ANALYSIS_MODES = {"metadata_only", "deep"}
VIRAL_ANALYSIS_VERSION = "viral-v2"
_VIRAL_CONFIDENCE_ORDER = {"high": 3, "medium": 2, "low": 1}
_VIRAL_RECOMMENDATION_ORDER = {"keep": 3, "observe": 2, "discard": 1}
_VIRAL_BATCH_COLUMNS = "id, owner_user_id, entry_type, keyword, analysis_mode, filters_snapshot, status, scanned_count, analyzed_count, created_at, updated_at, completed_at"
_VIRAL_ITEM_COLUMNS = "id, batch_id, owner_user_id, video_id, source_url, title, channel, thumbnail, analysis_mode, analysis_version, keep_status, rank, recommendation_level, metadata_snapshot, analysis_status, selected_for_analysis, transcript_source, transcript_language, transcript_hash, transcript_expires_at, result, failure_reason, created_at, updated_at"
_VIRAL_PROPOSAL_COLUMNS = "id, owner_user_id, batch_id, action, item_ids, status, expires_at, result, created_at, updated_at"


def _viral_owner_id():
    owner = _agent_current_user_id() if callable(globals().get("_agent_current_user_id")) else None
    if owner:
        return int(owner)
    return int(_current_account_owner_id())


def _viral_now():
    return _dt.datetime.now(VIRAL_TIMEZONE).replace(tzinfo=None).replace(microsecond=0)


def _viral_json(value, fallback=None):
    if isinstance(value, (dict, list)):
        return value
    try:
        return _json.loads(value or "{}")
    except (TypeError, ValueError):
        return fallback if fallback is not None else {}


def _viral_date_days(days, now=None):
    return (_dt.datetime.now(VIRAL_TIMEZONE).date() - _dt.timedelta(days=int(days))).isoformat() if now is None else (now - _dt.timedelta(days=int(days))).isoformat()


def parse_viral_relative_time(text, *, now=None):
    """解析 Agent 的相对发布时间，统一使用 Asia/Shanghai。"""
    source = str(text or "")
    today = now or _dt.datetime.now(VIRAL_TIMEZONE).date()
    patterns = (
        (r"近\s*两个月|过去\s*两个月", 60),
        (r"近\s*(?:一|1)个?月|过去\s*(?:一|1)个?月", 30),
        (r"(?:近|过去)\s*(\d+)\s*个月", None),
        (r"(?:近|过去)\s*(\d+)\s*天", None),
    )
    for pattern, fixed_days in patterns:
        match = _re.search(pattern, source, _re.I)
        if match:
            days = fixed_days if fixed_days is not None else int(match.group(1)) * (30 if "月" in pattern else 1)
            return (today - _dt.timedelta(days=days)).isoformat()
    return ""


def _viral_duration_seconds(text):
    source = str(text or "")
    if _re.search(r"半小时", source):
        return 1800
    match = _re.search(r"(?:不超过|少于|以内|小于|最多|内)\s*(\d+(?:\.\d+)?)\s*(小时|分钟|分|秒|s|m|h)", source, _re.I)
    if not match:
        match = _re.search(r"(\d+(?:\.\d+)?)\s*(小时|分钟|分|秒|s|m|h)\s*(?:以内|内|以下)", source, _re.I)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).lower()
    return int(amount * (3600 if unit in {"小时", "h"} else 60 if unit in {"分钟", "分", "m"} else 1))


def _viral_min_duration_seconds(text):
    source = str(text or "")
    match = _re.search(r"(?:不少于|至少|不短于|大于|超过)\s*(\d+(?:\.\d+)?)\s*(小时|分钟|分|秒|s|m|h)", source, _re.I)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).lower()
    return int(amount * (3600 if unit in {"小时", "h"} else 60 if unit in {"分钟", "分", "m"} else 1))


def _normalize_viral_mode(value):
    mode = str(value or "metadata_only").strip().lower()
    if mode in {"metadata", "metadata-only", "元数据", "元数据模式"}:
        mode = "metadata_only"
    if mode in {"deep", "深度", "深度模式", "asr", "音频"}:
        mode = "deep"
    if mode not in VIRAL_ANALYSIS_MODES:
        raise ValueError("analysis_mode 仅支持 metadata_only 或 deep")
    return mode


def parse_viral_agent_filters(text, *, limit=None, language="", analysis_mode="metadata_only"):
    source = str(text or "")
    after = parse_viral_relative_time(text)
    absolute_dates = _re.findall(r"20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}", source)
    absolute_dates = [value.replace("/", "-").replace(".", "-") for value in absolute_dates]
    before = ""
    if len(absolute_dates) >= 2:
        after, before = absolute_dates[0], absolute_dates[1]
    elif absolute_dates:
        value = absolute_dates[0]
        if _re.search(_re.escape(value) + r"\s*(?:之前|以前)", source):
            before = value
        else:
            after = value
    before_match = _re.search(r"(?:到|至|截止|之前|以前)\s*(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})", source)
    if before_match:
        before = before_match.group(1).replace("/", "-").replace(".", "-")
    duration = _viral_duration_seconds(text)
    min_duration = _viral_min_duration_seconds(text)
    limit_match = _re.search(r"(?:前|取|要|分析)\s*(\d+)\s*(?:条|个|部|条视频)?", str(text or ""))
    requested_limit = limit if limit is not None else (int(limit_match.group(1)) if limit_match else VIRAL_AGENT_DEFAULT_LIMIT)
    requested_limit = int(requested_limit)
    if requested_limit < 1:
        raise ValueError("数量必须大于 0")
    if requested_limit > VIRAL_AGENT_MAX_LIMIT:
        raise ValueError(f"一次最多分析 {VIRAL_AGENT_MAX_LIMIT} 条视频")
    return {
        "publishedAfter": after or _viral_date_days(VIRAL_AGENT_DEFAULT_DAYS),
        "publishedBefore": before,
        "minDurationSeconds": min_duration,
        "maxDurationSeconds": duration or VIRAL_AGENT_DEFAULT_DURATION_SECONDS,
        "limit": requested_limit,
        "language": str(language or "").strip(),
        "analysisMode": _normalize_viral_mode(analysis_mode),
        "timezone": "Asia/Shanghai",
    }


def _viral_metadata_score(item):
    views = item.get("viewCount")
    likes = item.get("likeCount")
    comments = item.get("commentCount")
    published = str(item.get("publishedAt") or "")
    score = 0
    if views is not None:
        score += min(35, int(max(0, int(views or 0)) ** 0.5 / 20))
    if likes is not None and views:
        score += min(20, round(float(likes) / max(float(views), 1) * 1000))
    if comments is not None and views:
        score += min(15, round(float(comments) / max(float(views), 1) * 3000))
    if published:
        score += 10
    return max(0, min(100, round(score / 70 * 100)))


def viral_heat_score(item):
    """播放、点赞、评论参与评分；频道粉丝数永远不参与。"""
    metadata = _viral_metadata_score(item)
    content = int((_viral_json(item.get("result"), {}) or {}).get("contentScore") or 0)
    return round(metadata * 0.55 + content * 0.45)


def _viral_recommendation(total_score, confidence):
    if confidence == "high" and total_score >= 70:
        return "keep"
    if total_score >= 50 or (confidence == "high" and total_score >= 40):
        return "observe"
    return "discard"


def _viral_timestamp(value):
    try:
        return int(_dt.datetime.fromisoformat(str(value or "").replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def _viral_item_payload(row):
    item = dict(row or {})
    metadata = _viral_json(item.get("metadata_snapshot"), {})
    result = _viral_json(item.get("result"), {})
    return {
        "id": str(item.get("id") or ""), "batchId": str(item.get("batch_id") or ""),
        "videoId": str(item.get("video_id") or ""), "url": item.get("source_url") or "",
        "title": item.get("title") or "", "channel": item.get("channel") or "",
        "thumbnail": item.get("thumbnail") or "", "metadata": metadata,
        "channelFollowerCount": metadata.get("channelFollowerCount"),
        "analysisStatus": item.get("analysis_status") or "pending",
        "analysisMode": item.get("analysis_mode") or result.get("analysisMode") or "metadata_only",
        "analysisVersion": item.get("analysis_version") or result.get("version") or VIRAL_ANALYSIS_VERSION,
        "keepStatus": item.get("keep_status") or "candidate",
        "rank": item.get("rank") or result.get("rank"),
        "recommendationLevel": item.get("recommendation_level") or result.get("recommendationLevel") or "observe",
        "selected": bool(item.get("selected_for_analysis")),
        "transcriptSource": item.get("transcript_source") or "unavailable",
        "transcriptLanguage": item.get("transcript_language") or "",
        "transcriptExpiresAt": item.get("transcript_expires_at") or "",
        "result": result, "score": result.get("score"),
        "dataConfidence": result.get("dataConfidence") or "low",
        "failureReason": item.get("failure_reason") or "",
    }


def _viral_search_candidates(keyword, limit):
    videos = _search_youtube_with_ytdlp(keyword, limit) or _search_youtube_fallback(keyword, limit)
    return _dedupe_videos(videos, limit)


def create_viral_agent_search(keyword, text="", limit=None, language="", analysis_mode="metadata_only"):
    owner = _viral_owner_id()
    keyword = str(keyword or "").strip()
    if not keyword:
        raise ValueError("关键词不能为空")
    started_at = _time.monotonic()
    mode = _normalize_viral_mode(analysis_mode or ("deep" if _re.search(r"深度|ASR|音频", str(text or ""), _re.I) else "metadata_only"))
    filters = parse_viral_agent_filters(text, limit=limit, language=language, analysis_mode=mode)
    backend_logger.info(
        "viral analysis search started : owner_user_id = %s | provider = youtube | operation = search | analysis_mode = %s | limit = %s | request_length = %s | fallback = false",
        owner, mode, filters["limit"], len(str(text or "")),
    )
    try:
        candidates = []
        scan_limit = min(VIRAL_PAGE_MAX_SIZE, max(filters["limit"] * 3, filters["limit"]))
        for item in _viral_search_candidates(keyword, scan_limit):
            published = str(item.get("publishedAt") or "")
            if filters["publishedAfter"] and published and published < filters["publishedAfter"]:
                continue
            if filters["publishedBefore"] and published and published > filters["publishedBefore"]:
                continue
            duration = float(item.get("durationSeconds") or 0)
            if duration and filters["minDurationSeconds"] and duration < filters["minDurationSeconds"]:
                continue
            if duration and duration > filters["maxDurationSeconds"]:
                continue
            candidates.append(item)
            if len(candidates) >= filters["limit"]:
                break
    except Exception as exc:
        backend_logger.exception(
            "viral analysis search failed : owner_user_id = %s | provider = youtube | operation = search | analysis_mode = %s | duration_ms = %s | fallback = failed | error_type = %s",
            owner, mode, round((_time.monotonic() - started_at) * 1000), type(exc).__name__,
        )
        raise
    batch_id = f"viral_batch_{_uuid.uuid4().hex}"
    now = _viral_now()
    with _db_connect() as conn:
        conn.execute("INSERT INTO viral_analysis_batches (id, owner_user_id, entry_type, keyword, analysis_mode, filters_snapshot, scanned_count, status, created_at, updated_at) VALUES (%s, %s, 'agent', %s, %s, %s, %s, 'pending_analysis', %s, %s)", (batch_id, owner, keyword, mode, _json.dumps(filters, ensure_ascii=False), len(candidates), now, now))
        for video in candidates:
            metadata = {"viewCount": video.get("viewCount"), "likeCount": video.get("likeCount"), "commentCount": video.get("commentCount"), "durationSeconds": video.get("durationSeconds"), "publishedAt": video.get("publishedAt"), "channelFollowerCount": video.get("subscribers")}
            conn.execute("INSERT INTO viral_analysis_items (id, batch_id, owner_user_id, video_id, source_url, title, channel, thumbnail, analysis_mode, metadata_snapshot, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", (f"viral_item_{_uuid.uuid4().hex}", batch_id, owner, video.get("id") or "", video.get("url") or "", video.get("title") or "", video.get("channel") or "", video.get("thumbnail") or "", mode, _json.dumps(metadata, ensure_ascii=False), now, now))
        conn.commit()
    batch = get_viral_batch(batch_id, owner)
    if batch["items"]:
        submission = start_viral_analysis([item["id"] for item in batch["items"]], mode, owner)
    else:
        with _db_connect() as conn:
            conn.execute(
                "UPDATE viral_analysis_batches SET status = 'empty', completed_at = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s",
                (_viral_now(), _viral_now(), batch_id, owner),
            )
            conn.commit()
        submission = {"status": "empty", "count": 0, "itemIds": [], "analysisMode": mode}
    result = get_viral_batch(batch_id, owner)
    result["submission"] = submission
    backend_logger.info(
        "viral analysis search completed : owner_user_id = %s | batch_id = %s | provider = youtube | operation = search | analysis_mode = %s | status = %s | item_count = %s | duration_ms = %s | fallback = false",
        owner, batch_id, mode, submission["status"], len(candidates), round((_time.monotonic() - started_at) * 1000),
    )
    return result


def get_viral_batch(batch_id, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    with _db_connect(row_factory=True) as conn:
        batch = conn.execute(f"SELECT {_VIRAL_BATCH_COLUMNS} FROM viral_analysis_batches WHERE id = %s AND owner_user_id = %s", (batch_id, owner)).fetchone()
        if not batch:
            raise LookupError("爆款分析批次不存在")
        rows = conn.execute(f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE batch_id = %s AND owner_user_id = %s ORDER BY COALESCE(rank, 2147483647), created_at, id", (batch_id, owner)).fetchall()
    return _viral_batch_payload(batch, rows)


def list_viral_batches(owner_user_id=None, status=""):
    owner = int(owner_user_id or _viral_owner_id())
    with _db_connect(row_factory=True) as conn:
        values = [owner]
        sql = f"SELECT {_VIRAL_BATCH_COLUMNS} FROM viral_analysis_batches WHERE owner_user_id = %s"
        if status:
            sql += " AND status = %s"
            values.append(status)
        sql += " ORDER BY created_at DESC LIMIT 50"
        batches = conn.execute(sql, values).fetchall()
        if not batches:
            return []
        ids = [row["id"] for row in batches]
        marks = ",".join("%s" for _ in ids)
        item_rows = conn.execute(
            f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE owner_user_id = %s AND batch_id IN ({marks}) ORDER BY COALESCE(rank, 2147483647), created_at, id",
            [owner, *ids],
        ).fetchall()
    grouped = {batch_id: [] for batch_id in ids}
    for row in item_rows:
        grouped.setdefault(row["batch_id"], []).append(row)
    return [_viral_batch_payload(batch, grouped.get(batch["id"], [])) for batch in batches]


def _viral_batch_payload(batch, rows):
    return {
        "id": batch["id"], "keyword": batch["keyword"], "entryType": batch["entry_type"],
        "analysisMode": batch.get("analysis_mode") or "metadata_only", "status": batch["status"],
        "filtersSnapshot": _viral_json(batch.get("filters_snapshot"), {}),
        "scannedCount": int(batch.get("scanned_count") or 0), "analyzedCount": int(batch.get("analyzed_count") or 0),
        "createdAt": batch.get("created_at") or "", "updatedAt": batch.get("updated_at") or "",
        "completedAt": batch.get("completed_at") or "", "items": [_viral_item_payload(row) for row in rows],
    }


def _viral_start_import(item, owner):
    video = {"id": item["video_id"], "url": item["source_url"], "title": item["title"], "channel": item["channel"], "thumbnail": item["thumbnail"], **_viral_json(item["metadata_snapshot"], {})}
    return save_one_youtube_video(video, "爆款视频分析", owner)


def _viral_rank_batch(batch_id, owner):
    with _db_connect(row_factory=True) as conn:
        rows = conn.execute(f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE batch_id = %s AND owner_user_id = %s", (batch_id, owner)).fetchall()
        finished_count = sum(1 for row in rows if row.get("analysis_status") in {"completed", "failed"})
        if rows and finished_count != len(rows):
            conn.execute("UPDATE viral_analysis_batches SET analyzed_count = %s, status = 'analyzing', updated_at = %s WHERE id = %s AND owner_user_id = %s", (finished_count, _viral_now(), batch_id, owner))
            conn.commit()
            return
        sortable = []
        for row in rows:
            result = _viral_json(row.get("result"), {})
            confidence = result.get("dataConfidence") or "low"
            recommendation = result.get("recommendationLevel") or row.get("recommendation_level") or "observe"
            metadata = _viral_json(row.get("metadata_snapshot"), {})
            sortable.append((row, result, metadata, confidence, recommendation))
        sortable.sort(key=lambda item: (
            -float(item[1].get("totalScore", item[1].get("score") or 0)),
            -_VIRAL_CONFIDENCE_ORDER.get(item[3], 1),
            -_VIRAL_RECOMMENDATION_ORDER.get(item[4], 2),
            -float(item[1].get("contentValue", item[1].get("contentScore") or 0)),
            -_viral_timestamp(item[2].get("publishedAt")),
            -int(item[2].get("viewCount") or 0),
            str(item[0].get("video_id") or ""),
        ))
        for rank, (row, result, _metadata, _confidence, recommendation) in enumerate(sortable, 1):
            result["rank"] = rank
            result["recommendationLevel"] = recommendation
            conn.execute("UPDATE viral_analysis_items SET rank = %s, recommendation_level = %s, result = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s", (rank, recommendation, _json.dumps(result, ensure_ascii=False), _viral_now(), row["id"], owner))
        status = "completed" if sortable else "empty"
        conn.execute(
            "UPDATE viral_analysis_batches SET analyzed_count = %s, status = %s, completed_at = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s",
            (sum(1 for row in rows if row.get("analysis_status") in {"completed", "failed"}), status, _viral_now(), _viral_now(), batch_id, owner),
        )
        conn.commit()


def _run_viral_analysis_items(item_ids, owner_user_id):
    return [run_viral_analysis_item(item_id, owner_user_id) for item_id in item_ids]


def start_viral_analysis(item_ids, analysis_mode=None, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    ids = list(dict.fromkeys(str(value or "").strip() for value in item_ids or [] if str(value or "").strip()))
    if not ids:
        return {"count": 0, "itemIds": []}
    mode = _normalize_viral_mode(analysis_mode)
    with _db_connect(row_factory=True) as conn:
        owned = conn.execute("SELECT id, batch_id FROM viral_analysis_items WHERE owner_user_id = %s AND id = ANY(%s)", (owner, ids)).fetchall()
    if len(owned) != len(set(ids)):
        raise PermissionError("只能分析当前用户看板中的视频")
    batch_ids = list({row.get("batch_id") for row in owned if row.get("batch_id")})
    with _db_connect() as conn:
        conn.execute("UPDATE viral_analysis_items SET selected_for_analysis = TRUE, analysis_mode = %s, analysis_status = 'queued', updated_at = %s WHERE owner_user_id = %s AND id = ANY(%s)", (mode, _viral_now(), owner, ids))
        if batch_ids:
            conn.execute("UPDATE viral_analysis_batches SET status = 'analyzing', completed_at = NULL, updated_at = %s WHERE owner_user_id = %s AND id = ANY(%s)", (_viral_now(), owner, batch_ids))
        conn.commit()
    try:
        _submit_background_task("viral_analysis", _run_viral_analysis_items, ids, owner, owner_user_id=owner)
    except BackgroundQueueFullError:
        with _db_connect() as conn:
            conn.execute("UPDATE viral_analysis_items SET analysis_status = 'pending', updated_at = %s WHERE owner_user_id = %s AND id = ANY(%s) AND analysis_status = 'queued'", (_viral_now(), owner, ids))
            if batch_ids:
                conn.execute("UPDATE viral_analysis_batches SET status = 'deferred', updated_at = %s WHERE owner_user_id = %s AND id = ANY(%s)", (_viral_now(), owner, batch_ids))
            conn.commit()
        backend_logger.warning("viral analysis deferred : owner_user_id = %s | item_count = %s | reason = queue_full", owner, len(ids))
        return {"status": "deferred", "count": 0, "itemIds": ids, "analysisMode": mode}
    return {"status": "queued", "count": len(ids), "itemIds": ids, "analysisMode": mode}


def resolve_viral_items(selector="", item_ids=None, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    with _db_connect(row_factory=True) as conn:
        rows = conn.execute(f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE owner_user_id = %s ORDER BY COALESCE(rank, 2147483647), created_at, id", (owner,)).fetchall()
    wanted = {str(value).strip() for value in (item_ids or []) if str(value).strip()}
    source = str(selector or "")
    wanted.update(_re.findall(r"viral_item_[a-f0-9]+", source, _re.I))
    batch_ids = set(_re.findall(r"viral_batch_[a-f0-9]+", source, _re.I))
    scoped_rows = [row for row in rows if not batch_ids or str(row.get("batch_id")) in batch_ids]
    numbers = [int(value) for value in _re.findall(r"(?:NO\.?|第)\s*(\d+)", source, _re.I)]
    if numbers:
        wanted.update(str(row.get("id")) for row in scoped_rows if row.get("rank") in numbers)
    if _re.search(r"评分最高|最高的?\s*两|top\s*2", source, _re.I):
        wanted.update(str(row.get("id")) for row in scoped_rows[:2])
    if _re.search(r"建议保留|保留", source):
        wanted.update(str(row.get("id")) for row in scoped_rows if _viral_json(row.get("result"), {}).get("recommendationLevel") == "keep")
    if _re.search(r"有\s*ASR|ASR", source, _re.I):
        wanted.update(str(row.get("id")) for row in scoped_rows if row.get("transcript_source") == "asr")
    title_terms = _re.findall(r"标题(?:包含|有)\s*[“\"]?([^”\"]+)", source)
    if title_terms:
        wanted.update(str(row.get("id")) for row in scoped_rows if any(term.strip() in (row.get("title") or "") for term in title_terms))
    return [_viral_item_payload(row) for row in scoped_rows if str(row.get("id")) in wanted]


def execute_viral_action(action, item_ids, owner_user_id=None):
    proposal = create_viral_action_proposal(action, item_ids, owner_user_id)
    return confirm_viral_action_proposal(proposal["id"], owner_user_id)


def create_viral_action_proposal(action, item_ids, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    action = str(action or "").strip()
    if action not in VIRAL_ACTIONS:
        raise ValueError("看板动作不在允许范围内")
    ids = list(dict.fromkeys(str(value or "").strip() for value in item_ids or [] if str(value or "").strip()))
    if not ids:
        raise ValueError("请先勾选看板视频")
    with _db_connect(row_factory=True) as conn:
        rows = conn.execute(f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE owner_user_id = %s AND id = ANY(%s)", (owner, ids)).fetchall()
    if len(rows) != len(set(ids)):
        raise PermissionError("只能操作当前用户看板中的视频")
    if len({row["batch_id"] for row in rows}) != 1:
        raise ValueError("同一提案只能包含一个批次中的视频")
    proposal_id = f"viral_proposal_{_uuid.uuid4().hex}"
    expires = _viral_now() + _dt.timedelta(minutes=30)
    batch_id = str(rows[0]["batch_id"])
    with _db_connect() as conn:
        conn.execute("INSERT INTO viral_import_proposals (id, owner_user_id, batch_id, action, item_ids, expires_at, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (proposal_id, owner, batch_id, action, _json.dumps(ids), expires, _viral_now(), _viral_now()))
        conn.commit()
    return {"id": proposal_id, "action": action, "itemIds": ids, "count": len(ids), "status": "pending", "expiresAt": expires}


def update_viral_item_state(item_ids, state, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    ids = list(dict.fromkeys(str(value or "").strip() for value in item_ids or [] if str(value or "").strip()))
    state = str(state or "").strip().lower()
    if not ids:
        raise ValueError("请先选择看板视频")
    if state not in {"candidate", "kept", "ignored"}:
        raise ValueError("视频状态仅支持 candidate、kept 或 ignored")
    with _db_connect() as conn:
        updated = conn.execute(
            "UPDATE viral_analysis_items SET keep_status = %s, updated_at = %s WHERE owner_user_id = %s AND id = ANY(%s)",
            (state, _viral_now(), owner, ids),
        ).rowcount
        conn.commit()
    if updated != len(ids):
        raise PermissionError("只能修改当前用户看板中的视频")
    return {"itemIds": ids, "keepStatus": state, "count": updated}


def confirm_viral_action_proposal(proposal_id, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    started_at = _time.monotonic()
    with _db_connect(row_factory=True) as conn:
        proposal = conn.execute(f"SELECT {_VIRAL_PROPOSAL_COLUMNS} FROM viral_import_proposals WHERE id = %s AND owner_user_id = %s", (proposal_id, owner)).fetchone()
        if not proposal:
            raise LookupError("提案不存在")
        if proposal["status"] != "pending" or proposal["expires_at"] <= _viral_now():
            raise ValueError("提案已确认、过期或不可用")
        claimed = conn.execute(
            "UPDATE viral_import_proposals SET status = 'executing', updated_at = %s WHERE id = %s AND owner_user_id = %s AND status = 'pending'",
            (_viral_now(), proposal_id, owner),
        ).rowcount
        conn.commit()
    if claimed != 1:
        raise ValueError("该看板动作已执行，请勿重复提交")
    ids = _viral_json(proposal["item_ids"], [])
    with _db_connect(row_factory=True) as conn:
        rows = conn.execute(f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE owner_user_id = %s AND id = ANY(%s)", (owner, ids)).fetchall()
    if len(rows) != len(ids):
        result = {"id": proposal_id, "action": proposal["action"], "itemIds": ids, "jobIds": [], "count": len(rows), "status": "failed", "errorType": "missing_items"}
        with _db_connect() as conn:
            conn.execute(
                "UPDATE viral_import_proposals SET status = 'failed', result = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s",
                (_json.dumps(result, ensure_ascii=False), _viral_now(), proposal_id, owner),
            )
            conn.commit()
        raise LookupError("提案中的看板视频已不存在")
    action = proposal["action"]
    backend_logger.info(
        "viral action started : owner_user_id = %s | proposal_id = %s | action = %s | item_count = %s | fallback = false",
        owner, proposal_id, action, len(rows),
    )
    jobs = []
    imported_count = 0
    blacklisted_count = 0
    importable_video_ids = set()
    try:
        if action in {"import", "import_download", "import_download_process"}:
            for row in rows:
                saved = _viral_start_import(row, owner)
                if saved.get("decision") == "blacklisted":
                    blacklisted_count += 1
                    continue
                importable_video_ids.add(row["video_id"])
                if saved.get("decision") == "created":
                    imported_count += 1
        for row in rows:
            if action in {"import_download", "import_download_process"} and row["video_id"] not in importable_video_ids:
                continue
            if action in {"download", "import_download"}:
                job = create_youtube_workflow_job({"ownerUserId": owner, "videoId": row["video_id"], "url": row["source_url"], "title": row["title"], "channel": row["channel"], "operation": "agent_download_only"})
                _submit_workflow_job("download", run_youtube_download_job, job, "看板下载任务提交失败")
                jobs.append(job.get("id"))
            elif action in {"process", "import_download_process"}:
                job = create_youtube_workflow_job({"ownerUserId": owner, "videoId": row["video_id"], "url": row["source_url"], "title": row["title"], "channel": row["channel"], "operation": "agent_download_then_process"})
                _submit_workflow_job("processing", run_youtube_workflow, job, "看板处理任务提交失败")
                jobs.append(job.get("id"))
    except Exception as exc:
        status = "partial" if imported_count or jobs else "failed"
        result = {
            "id": proposal_id, "action": action, "itemIds": ids, "jobIds": jobs,
            "count": len(rows), "status": status, "errorType": type(exc).__name__,
        }
        with _db_connect() as conn:
            conn.execute(
                "UPDATE viral_import_proposals SET status = %s, result = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s",
                (status, _json.dumps(result, ensure_ascii=False), _viral_now(), proposal_id, owner),
            )
            conn.commit()
        backend_logger.exception(
            "viral action failed : owner_user_id = %s | proposal_id = %s | action = %s | item_count = %s | submitted_count = %s | duration_ms = %s | fallback = failed | error_type = %s",
            owner, proposal_id, action, len(rows), len(jobs), round((_time.monotonic() - started_at) * 1000), type(exc).__name__,
        )
        raise
    result = {"id": proposal_id, "action": action, "itemIds": ids, "jobIds": jobs, "count": len(rows), "blacklistedCount": blacklisted_count, "status": "confirmed"}
    with _db_connect() as conn:
        conn.execute(
            "UPDATE viral_import_proposals SET status = 'confirmed', result = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s",
            (_json.dumps(result, ensure_ascii=False), _viral_now(), proposal_id, owner),
        )
        conn.commit()
    backend_logger.info(
        "viral action completed : owner_user_id = %s | proposal_id = %s | action = %s | item_count = %s | submitted_count = %s | blacklisted_count = %s | status = confirmed | duration_ms = %s | fallback = false",
        owner, proposal_id, action, len(rows), len(jobs), blacklisted_count, round((_time.monotonic() - started_at) * 1000),
    )
    return result


def cleanup_viral_transcripts(now=None):
    cutoff = now or _viral_now()
    try:
        with _db_connect() as conn:
            cursor = conn.execute("DELETE FROM viral_transcripts WHERE expires_at <= %s", (cutoff,))
            conn.execute("UPDATE viral_analysis_items SET transcript_source = 'unavailable', transcript_language = '', transcript_hash = NULL, transcript_expires_at = NULL, updated_at = %s WHERE transcript_expires_at IS NOT NULL AND transcript_expires_at <= %s", (cutoff, cutoff))
            conn.commit()
        return cursor.rowcount
    except Exception as exc:
        backend_logger.exception("viral transcript cleanup failed : error_type = %s", type(exc).__name__)
        return 0


def store_viral_transcript(item_id, owner_user_id, transcript, source, language=""):
    owner = int(owner_user_id)
    text = str(transcript or "")
    digest = _hashlib.sha256(text.encode("utf-8")).hexdigest()
    expires = _viral_now() + _dt.timedelta(days=VIRAL_TRANSCRIPT_RETENTION_DAYS)
    with _db_connect() as conn:
        conn.execute("INSERT INTO viral_transcripts (item_id, owner_user_id, language, source, transcript, transcript_hash, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (item_id) DO UPDATE SET transcript = EXCLUDED.transcript, transcript_hash = EXCLUDED.transcript_hash, expires_at = EXCLUDED.expires_at, source = EXCLUDED.source, language = EXCLUDED.language", (item_id, owner, language, source, text, digest, expires))
        conn.execute("UPDATE viral_analysis_items SET transcript_source = %s, transcript_language = %s, transcript_hash = %s, transcript_expires_at = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s", (source, language, digest, expires, _viral_now(), item_id, owner))
        conn.commit()
    return digest


def get_viral_transcript(item_id, owner_user_id=None):
    owner = int(owner_user_id or _viral_owner_id())
    cleanup_viral_transcripts()
    with _db_connect(row_factory=True) as conn:
        row = conn.execute("SELECT language, source, transcript, transcript_hash, expires_at FROM viral_transcripts WHERE item_id = %s AND owner_user_id = %s", (item_id, owner)).fetchone()
    if not row:
        raise LookupError("完整转写不存在或已过期")
    return {"language": row["language"], "source": row["source"], "transcript": row["transcript"], "transcriptHash": row["transcript_hash"], "expiresAt": row["expires_at"]}


def _viral_item_row(item_id, owner):
    with _db_connect(row_factory=True) as conn:
        return conn.execute(f"SELECT {_VIRAL_ITEM_COLUMNS} FROM viral_analysis_items WHERE id = %s AND owner_user_id = %s", (item_id, owner)).fetchone()


def _viral_caption_segments(url, language=""):
    try:
        import yt_dlp
        with yt_dlp.YoutubeDL({**_base_ytdlp_opts(), "skip_download": True, "quiet": True, "noplaylist": True}) as ydl:
            info = ydl.extract_info(url, download=False) or {}
        tracks = info.get("subtitles") or {}
        source = "manual"
        if not tracks:
            tracks = info.get("automatic_captions") or {}
            source = "automatic"
        preferred = [language, language.split("-")[0] if language else "", "en", "zh-Hans", "zh"]
        selected = next((tracks[key] for key in preferred if key and key in tracks), None)
        selected_language = next((key for key in preferred if key and key in tracks), "")
        if not selected:
            selected_language, selected = next(iter(tracks.items()), ("", []))
        track = next((item for item in selected if item.get("ext") in {"vtt", "srv3", "json3"}), selected[0] if selected else {})
        track_url = track.get("url") if isinstance(track, dict) else ""
        if not track_url:
            return [], "", "unavailable"
        content = _urlopen.urlopen(track_url, timeout=15).read().decode("utf-8", errors="replace")
        segments = []
        for match in _re.finditer(r"(\d{2}:\d{2}:\d{2}\.\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2}\.\d{3})\s*\n([^\n]+(?:\n(?!\n)[^\n]+)*)", content):
            def seconds(value):
                hour, minute, second = value.replace(",", ".").split(":")
                return int(hour) * 3600 + int(minute) * 60 + float(second)
            text = _re.sub(r"<[^>]+>", "", match.group(3)).replace("\n", " ").strip()
            if text:
                segments.append({"start": seconds(match.group(1)), "end": seconds(match.group(2)), "text": text})
        return segments, selected_language, source if segments else "unavailable"
    except Exception:
        return [], "", "unavailable"


def run_viral_analysis_item(item_id, owner_user_id):
    owner = int(owner_user_id)
    now = _viral_now()
    with _db_connect() as conn:
        claimed = conn.execute("UPDATE viral_analysis_items SET analysis_status = 'running', failure_reason = '', updated_at = %s WHERE id = %s AND owner_user_id = %s AND analysis_status = 'queued'", (now, item_id, owner)).rowcount
        conn.commit()
    if claimed != 1:
        return _viral_item_payload(_viral_item_row(item_id, owner))
    row = _viral_item_row(item_id, owner)
    work_dir = _Path(BASE_DIR) / ".runtime" / "viral-analysis" / str(item_id)
    try:
        mode = _normalize_viral_mode(row.get("analysis_mode"))
        metadata = _viral_json(row["metadata_snapshot"], {})
        job = {"id": item_id, "videoId": row["video_id"], "url": row["source_url"], "metadata": metadata}
        with _db_connect(row_factory=True) as conn:
            batch = conn.execute(
                "SELECT filters_snapshot FROM viral_analysis_batches WHERE id = %s AND owner_user_id = %s",
                (row["batch_id"], owner),
            ).fetchone()
        filters = _viral_json((batch or {}).get("filters_snapshot"), {})
        segments, language, transcript_source = _viral_caption_segments(row["source_url"], filters.get("language") or "")
        if not segments and mode == "deep":
            work_dir.mkdir(parents=True, exist_ok=True)
            audio = _download_candidate_audio(job, work_dir)
            whisper_audio = _extract_audio_for_whisper(audio, work_dir)
            segments, language = _transcribe_audio(whisper_audio)
            transcript_source = "asr"
        if not segments:
            direct_text = " ".join(str(value or "").strip() for value in (
                row.get("title"), metadata.get("description"), metadata.get("summary"), metadata.get("subtitleText"),
            ) if str(value or "").strip())
            if direct_text:
                duration = max(1, int(metadata.get("durationSeconds") or 1))
                segments = [{"start": 0, "end": duration, "text": direct_text}]
                transcript_source = "metadata"
        transcript = _candidate_transcript_text(segments)
        if transcript:
            store_viral_transcript(item_id, owner, transcript, transcript_source, language or "")
        features = _candidate_content_features(segments, job["metadata"])
        llm = _candidate_llm_analysis(features) if transcript else {}
        heat_score = _viral_metadata_score(job["metadata"])
        content_score = int(features.get("contentScore") or 0)
        available = sum(value is not None for value in (metadata.get("viewCount"), metadata.get("likeCount"), metadata.get("commentCount"), metadata.get("publishedAt")))
        data_confidence = "high" if available >= 3 and transcript_source in {"manual", "automatic", "asr"} else "medium" if available >= 2 or transcript else "low"
        total_score = round(heat_score * 0.55 + content_score * 0.45)
        recommendation = _viral_recommendation(total_score, data_confidence)
        risks = list(features.get("risks") or []) + list(llm.get("risks") or [])
        if transcript_source == "unavailable":
            risks.append("没有可用的原生文本或 ASR 转写，内容判断仅供低置信度参考")
        reasons = list(features.get("reasons") or [])
        reasons.insert(0, f"热度分 {heat_score}，内容分 {content_score}，按 55% / 45% 合成")
        result = {
            "version": VIRAL_ANALYSIS_VERSION, "analysisMode": mode, "analysisMethod": transcript_source,
            "score": total_score, "totalScore": total_score, "heatScore": heat_score,
            "contentScore": content_score, "contentValue": content_score, "confidence": features.get("confidence"),
            "dataConfidence": data_confidence, "recommendationLevel": recommendation,
            "recommendationReason": reasons[0],
            "summary": llm.get("summary") or ("已基于可直接获取的文本与元数据完成分析。" if transcript else "仅基于可用元数据完成低置信度分析。"),
            "hookExcerpt": features.get("hookExcerpt") or "", "reasons": reasons[:5],
            "risks": list(dict.fromkeys(risks))[:4], "clipMoments": (llm.get("clipMoments") or [])[:1],
            "transcriptChars": features.get("transcriptChars") or 0,
            "transcriptHash": _hashlib.sha256(transcript.encode("utf-8")).hexdigest() if transcript else "",
        }
        with _db_connect() as conn:
            conn.execute("UPDATE viral_analysis_items SET analysis_status = 'completed', analysis_version = %s, recommendation_level = %s, result = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s", (VIRAL_ANALYSIS_VERSION, recommendation, _json.dumps(result, ensure_ascii=False), _viral_now(), item_id, owner))
            conn.commit()
        backend_logger.info("viral analysis completed : owner_user_id = %s | item_id = %s | analysis_mode = %s | transcript_source = %s | transcript_chars = %s", owner, item_id, mode, transcript_source, len(transcript))
    except Exception as exc:
        with _db_connect() as conn:
            conn.execute("UPDATE viral_analysis_items SET analysis_status = 'failed', failure_reason = %s, updated_at = %s WHERE id = %s AND owner_user_id = %s", (str(exc)[:500], _viral_now(), item_id, owner))
            conn.commit()
        backend_logger.exception("viral analysis failed : owner_user_id = %s | item_id = %s | error_type = %s", owner, item_id, type(exc).__name__)
    finally:
        _shutil.rmtree(work_dir, ignore_errors=True)
        if row:
            _viral_rank_batch(row["batch_id"], owner)
    return _viral_item_payload(_viral_item_row(item_id, owner))
