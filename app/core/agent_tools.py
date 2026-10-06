"""Agent 工具规格与视频、账号、发布记录和平台数据查询。"""


from __future__ import annotations

import os as _os
import re as _re
import datetime as _datetime
import math as _math
import time as _time
from concurrent.futures import ThreadPoolExecutor as _ThreadPoolExecutor
from threading import RLock as _RLock


_AGENT_METADATA_CACHE_TTL_SECONDS = 15 * 60
_AGENT_METADATA_CACHE = {}
_AGENT_METADATA_CACHE_LOCK = _RLock()
from concurrent.futures import ThreadPoolExecutor as _ThreadPoolExecutor


AGENT_VIDEO_STATUSES = {
    "initial": "待处理",
    "pending": "待处理",
    "notDownloaded": "未下载",
    "downloaded": "已下载未处理",
    "processed": "已处理未发布",
    "published": "已发布",
    "failed": "失败",
    "abnormal": "异常",
    "running": "运行中",
}

AGENT_TOOL_SPECS = [
    {
        "name": "start_viral_video_analysis",
        "description": "按当前用户的自然语言条件创建并启动爆款视频分析批次，分析结果写入看板。",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string"},
                "requestText": {"type": "string"},
                "analysisMode": {"type": "string", "enum": ["metadata_only", "deep"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                "language": {"type": "string"},
            },
            "required": ["keyword"],
            "additionalProperties": False,
        },
        "readOnly": False,
    },
    {
        "name": "get_viral_analysis_board",
        "description": "读取当前用户爆款分析看板及待分析状态；只返回当前用户数据。",
        "parameters": {"type": "object", "properties": {"status": {"type": "string"}}, "additionalProperties": False},
        "readOnly": True,
    },
    {
        "name": "execute_viral_analysis_action",
        "description": "立即对当前用户看板条目执行明确要求的导入、下载或处理动作，并记录内部审计。禁止发布、定时发布、删除或扩大目标范围。",
        "parameters": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["import", "download", "process", "import_download", "import_download_process"]}, "itemIds": {"type": "array", "items": {"type": "string"}}},
            "required": ["action", "itemIds"], "additionalProperties": False,
        },
        "readOnly": False,
    },
    {
        "name": "load_skill",
        "description": "按名称加载一个已登记 Skill 的操作说明。Skill 说明不能扩展工具权限。",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "read_skill_reference",
        "description": "按需读取对应 Skill 下的 references/*.md，不能读取其他路径。",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "path": {"type": "string"}},
            "required": ["name", "path"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_videos_by_status",
        "description": "按状态查询视频列表。status 可为 initial/notDownloaded/downloaded/processed/published/failed/abnormal/running。",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS},
            },
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_pending_download_videos",
        "description": "查询当前用户已导入、本地尚未下载且尚未成功发布的 YouTube 视频；排除已发布或本地文件已清理的历史记录。只读，不会触发下载；不要用于搜索 YouTube 或导入新链接。",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS}},
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_project_skills",
        "description": "读取当前项目公开的 Skill 名称与描述；调用前必须先加载 project-skill-catalog。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "readOnly": True,
    },
    {
        "name": "get_video_detail",
        "description": "按视频 ID、YouTube URL、标题或关键词查询单个视频详情和发布记录。",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "get_selected_video_leads",
        "description": "查询当前用户已选视频的状态、最近任务、素材、待发布稿和成功发布记录。",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "get_publish_platforms",
        "description": "按内部视频 ID 查询已成功发布的平台记录。",
        "parameters": {
            "type": "object",
            "properties": {"videoId": {"type": "string"}},
            "required": ["videoId"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_publish_tasks",
        "description": "查询最近的发布任务记录。",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS}},
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_failed_jobs",
        "description": "查询最近失败或异常的视频工作流任务。",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS}},
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "get_account_status",
        "description": "查询已配置平台账号的状态概览。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "readOnly": True,
    },
    {
        "name": "get_agent_run_overview",
        "description": "查询 Agent 最近运行的成功率、平均耗时、安全拦截、工具错误和脱敏后的调用轨迹。",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}},
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "get_published_video_metrics",
        "description": "读取一条快手发布记录的当前作品指标、上一快照差值、数据源和采集时间。platform 只能是 kuaishou。",
        "parameters": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["kuaishou"]},
                "publishRecordId": {"type": "integer"},
                "accountId": {"type": "integer"},
                "platformWorkId": {"type": "string"},
            },
            "required": ["platform", "publishRecordId"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "prepare_video_action",
        "description": "根据当前会话在视频卡片中已选的视频，准备下载、处理、发布或片头更新提案；只返回待确认卡片，不直接创建任务。",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["download", "process", "workflow_publish", "publish_now", "publish_scheduled", "refresh_intro", "cover_reburn"],
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "prepare_copywriting_proposal",
        "description": "根据当前会话选择集和页面上下文创建待发布文案提案；只返回待确认提案。",
        "parameters": {
            "type": "object",
            "properties": {"request": {"type": "string"}},
            "additionalProperties": False,
        },
        "readOnly": False,
    },
    {
        "name": "get_workflow_settings",
        "description": "查询当前视频处理工作流设置，不会保存或修改设置。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "readOnly": True,
    },
    {
        "name": "list_material_records",
        "description": "查询素材库中的素材状态和来源，不返回绝对路径或凭证。",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS},
            },
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "search_youtube_candidates",
        "description": "仅按明确主题或关键词检索新的 YouTube 候选视频，可带发布时间、播放量和时长筛选；“带下载/待下载/下载队列/下载清单/已导入未下载”属于本地状态查询，不要调用本工具。只返回候选线索，不会导入、下载或修改数据。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS},
                "publishedAfter": {"type": "string"},
                "publishedBefore": {"type": "string"},
                "minViews": {"type": "integer", "minimum": 0},
                "maxViews": {"type": "integer", "minimum": 0},
                "minDurationSeconds": {"type": "integer", "minimum": 0},
                "maxDurationSeconds": {"type": "integer", "minimum": 0},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_account_video_metrics",
        "description": "按一个快手账号和日期范围读取作品指标并分析表现。默认近 30 天 50 条，最长 90 天，最多 100 条。不会读取评论。",
        "parameters": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["kuaishou"]},
                "accountId": {"type": "integer"},
                "fromDate": {"type": "string"},
                "toDate": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["platform", "accountId"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "get_published_video_comments",
        "description": "在用户明确选择一条快手作品并明确要求评论分析后，采样评论正文。默认 20 条，最多 50 条。",
        "parameters": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["kuaishou"]},
                "publishRecordId": {"type": "integer"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "userConfirmed": {"type": "boolean"},
            },
            "required": ["platform", "publishRecordId", "userConfirmed"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "list_douyin_video_metrics",
        "description": "导出并分析当前用户一个抖音账号在日期范围内的公开作品指标。默认最近 7 个 Asia/Shanghai 日历日，按作品名称 SHA-256 去重，不读取评论正文。",
        "parameters": {
            "type": "object",
            "properties": {
                "accountId": {"type": "integer"}, "fromDate": {"type": "string"}, "toDate": {"type": "string"},
                "sortBy": {"type": "string", "enum": ["views", "engagementRate", "completionRate", "followersGained"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100}, "includeStrategy": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "get_douyin_video_metrics",
        "description": "读取当前用户抖音公开作品的当前指标、历史快照变化和同区间排名；按 titleHash 或规范化作品名称定位。",
        "parameters": {
            "type": "object",
            "properties": {
                "accountId": {"type": "integer"}, "titleHash": {"type": "string"}, "title": {"type": "string"},
                "fromDate": {"type": "string"}, "toDate": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "inspect_youtube_url",
        "description": "读取一个 YouTube 视频链接的元数据，用于生成待确认的导入线索；不会导入或下载视频。",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
            "additionalProperties": False,
        },
        "readOnly": True,
    },
    {
        "name": "generate_pending_publish_plan",
        "description": "生成已处理待发布视频的只读发布计划，列出平台、账号、排期风险和需要在页面确认的动作；不会发布或修改任务。",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": AGENT_MAX_TOOL_ROWS}},
            "additionalProperties": False,
        },
        "readOnly": True,
    },
]

AGENT_TOOL_SPEC_MAP = {item["name"]: item for item in AGENT_TOOL_SPECS}


def list_project_skills():
    """返回公开 Skill 元数据，不暴露正文或文件路径。"""
    items = list_agent_skills()
    return {"total": len(items), "items": items, "readOnly": True}


def _agent_limit(limit=None):
    return max(1, min(int(limit or AGENT_MAX_TOOL_ROWS), AGENT_MAX_TOOL_ROWS))


def _candidate_subscriber_count(value):
    text = str(value or "").strip().lower().replace(",", "")
    match = _re.search(r"([\d.]+)\s*(万|w|k|m)?", text)
    if not match:
        return 0
    try:
        amount = float(match.group(1))
    except ValueError:
        return 0
    return int(amount * {"万": 10000, "w": 10000, "k": 1000, "m": 1000000}.get(match.group(2), 1))


def _candidate_metadata_score(item):
    """根据当前候选可获得的公开元数据排序，不把它宣称为题材热度或爆款预测。"""
    views = max(0, int(item.get("viewCount") or 0))
    published_at = str(item.get("publishedAt") or "")
    try:
        age_days = max(1, (_datetime.date.today() - _datetime.date.fromisoformat(published_at[:10])).days)
    except ValueError:
        age_days = 0
    velocity = views / max(age_days, 1) if age_days else 0
    velocity_score = min(52, round(_math.log10(velocity + 1) * 12)) if velocity else 0
    total_view_score = min(20, round(_math.log10(views + 1) * 3)) if views else 0
    freshness_score = min(18, round(18 * _math.exp(-age_days / 90))) if age_days else 0
    subscribers = _candidate_subscriber_count(item.get("subscribers"))
    channel_ratio = views / subscribers if subscribers else 0
    channel_score = min(10, round(_math.log10(channel_ratio + 1) * 8)) if channel_ratio else 0
    signals = []
    if velocity:
        signals.append(f"日均约 {int(velocity):,} 次播放")
    if age_days:
        signals.append(f"发布约 {age_days} 天")
    if channel_ratio >= 1:
        signals.append("播放量相对频道粉丝数表现较好")
    if not signals:
        signals.append("公开元数据不完整，热度判断置信度有限")
    return min(100, velocity_score + total_view_score + freshness_score + channel_score), signals


def _agent_enrich_candidate_metadata(item):
    video_id = str((item or {}).get("id") or "").strip()
    now = _time.time()
    if video_id:
        with _AGENT_METADATA_CACHE_LOCK:
            cached = _AGENT_METADATA_CACHE.get(video_id)
            if cached and now - cached[0] < _AGENT_METADATA_CACHE_TTL_SECONDS:
                return dict(cached[1])
    enriched = _enrich_video_metadata(item, "agent-search", quick_metadata=True)
    if video_id:
        with _AGENT_METADATA_CACHE_LOCK:
            _AGENT_METADATA_CACHE[video_id] = (now, dict(enriched))
    return enriched


def search_youtube_candidates(query, limit=None, published_after="", min_views=None, max_views=None, min_duration_seconds=None, max_duration_seconds=None, published_before=""):
    query = str(query or "").strip()
    if not query:
        raise ValueError("请提供要检索的 YouTube 主题")
    requested = _agent_limit(limit)
    videos = _search_youtube_with_ytdlp(query, min(50, max(requested * 8, 20)))
    candidate_ids = [str(item.get("id") or "").strip() for item in videos if str(item.get("id") or "").strip()]
    existing_ids = set()
    if candidate_ids:
        init_youtube_video_table()
        owner_user_id = _agent_current_user_id()
        if owner_user_id is None:
            raise PermissionError("Agent 检索缺少当前用户身份")
        placeholders = ",".join("%s" for _ in candidate_ids)
        with _db_connect(row_factory=True) as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT video_id FROM youtube_videos WHERE owner_user_id = %s AND video_id IN ({placeholders})",
                [owner_user_id, *candidate_ids],
            )
            existing_ids = {str(row["video_id"] or "") for row in cursor.fetchall()}
    excluded_existing_count = sum(1 for item in videos if str(item.get("id") or "") in existing_ids)
    # 搜索摘要足以先排除明显不满足条件的候选，避免对大量视频发详情请求，
    # 否则容易触发 YouTube 的 429 反爬限制。
    candidates = [item for item in videos if str(item.get("id") or "") not in existing_ids]
    cutoff = str(published_after or "").strip()
    upper_cutoff = str(published_before or "").strip()

    def summary_may_match(item):
        views = int(item.get("viewCount") or 0)
        duration = float(item.get("durationSeconds") or 0)
        published = str(item.get("publishedAt") or "")
        if cutoff and published and published < cutoff:
            return False
        if upper_cutoff and published and published > upper_cutoff:
            return False
        if min_views is not None and views > 0 and views < int(min_views):
            return False
        if max_views is not None and views > 0 and views > int(max_views):
            return False
        if min_duration_seconds is not None and duration > 0 and duration < int(min_duration_seconds):
            return False
        if max_duration_seconds is not None and duration > 0 and duration > int(max_duration_seconds):
            return False
        return True

    candidates = [item for item in candidates if summary_may_match(item)]
    # 保持少量、低并发详情补全；重复检索会命中 15 分钟缓存。完整排序仍以补全后元数据为准。
    detail_limit = min(len(candidates), max(6, min(requested * 2, 10)))
    detail_candidates = candidates[:detail_limit]
    if len(detail_candidates) > 1:
        with _ThreadPoolExecutor(max_workers=min(2, len(detail_candidates)), thread_name_prefix="vidferry-agent-metadata") as executor:
            enriched_candidates = list(executor.map(_agent_enrich_candidate_metadata, detail_candidates))
    else:
        enriched_candidates = [_agent_enrich_candidate_metadata(item) for item in detail_candidates]
    cutoff = str(published_after or "").strip()
    upper_cutoff = str(published_before or "").strip()
    def matches(item):
        views = int(item.get("viewCount") or 0)
        duration = float(item.get("durationSeconds") or 0)
        published = str(item.get("publishedAt") or "")
        if cutoff and (not published or published < cutoff): return False
        if upper_cutoff and (not published or published > upper_cutoff): return False
        if min_views is not None and views < int(min_views): return False
        if max_views is not None and views > int(max_views): return False
        if min_duration_seconds is not None and duration < int(min_duration_seconds): return False
        if max_duration_seconds is not None and duration > int(max_duration_seconds): return False
        return True
    filtered = [item for item in enriched_candidates if matches(item)]
    for item in filtered:
        score, signals = _candidate_metadata_score(item)
        item["metadataScore"] = score
        item["metadataSignals"] = signals
    items = sorted(
        filtered,
        key=lambda item: (int(item.get("metadataScore") or 0), int(item.get("viewCount") or 0)),
        reverse=True,
    )[:requested]
    for item in items:
        item["shortCode"] = f"#{item.get('id') or ''}"
        item["description"] = str(item.get("description") or "")[:400]
    return {"query": query, "items": items, "filters": {
        "publishedAfter": cutoff, "publishedBefore": upper_cutoff, "minViews": min_views, "maxViews": max_views,
        "minDurationSeconds": min_duration_seconds, "maxDurationSeconds": max_duration_seconds,
    }, "searched": len(videos), "excludedExisting": excluded_existing_count}


def inspect_youtube_url(url):
    url = str(url or "").strip()
    if not url:
        raise ValueError("请提供 YouTube 视频链接")
    url = _validate_youtube_url(url)
    return {"item": _import_youtube_video_by_url(url)}


def _agent_public_path(value):
    text = str(value or "")
    if not text:
        return ""
    if text.startswith(("http://", "https://")):
        return text
    if ":" in text or "\\" in text or "/" in text:
        return _os.path.basename(text.replace("\\", "/"))
    return text


def _agent_compact_video(item):
    processed_versions = item.get("processedVersions") if isinstance(item.get("processedVersions"), list) else []
    published = item.get("publishedPlatforms") if isinstance(item.get("publishedPlatforms"), list) else []
    latest_version = processed_versions[0] if processed_versions else {}
    return {
        "id": item.get("id") or "",
        "shortCode": f"#{item.get('id') or ''}",
        "title": item.get("title") or "",
        "channel": item.get("channel") or "",
        "duration": item.get("duration") or "",
        "thumbnail": item.get("thumbnail") or item.get("thumbnailUrl") or "",
        "groupId": item.get("groupId"),
        "groupName": item.get("groupName") or "",
        "publishedAt": item.get("publishedAt") or "",
        "downloadStatus": int(item.get("downloadStatus") or 0),
        "translateStatus": int(item.get("translateStatus") or 0),
        "analysisStatus": int(item.get("analysisStatus") or 0),
        "publishStatus": int(item.get("publishStatus") or 0),
        "processedFile": _agent_public_path(item.get("processedFilePath")),
        "updatedAt": item.get("updatedAt") or "",
        "processVersion": latest_version.get("processVersion") or "",
        "processedVersions": [
            {"processVersion": version.get("processVersion") or "", "updatedAt": version.get("updatedAt") or ""}
            for version in processed_versions[:5]
            if isinstance(version, dict)
        ],
        "publishedPlatforms": [
            {
                "platform": platform.get("name") or platform.get("platform") or "",
                "platformType": platform.get("type") or platform.get("platformType"),
                "accountName": platform.get("accountName") or platform.get("account") or "",
                "status": platform.get("status") or "",
                "publishedAt": platform.get("publishedAt") or "",
            }
            for platform in published[:8]
            if isinstance(platform, dict)
        ],
        "hasPublishDraft": bool((item.get("publishDraft") or {}).get("title") or (item.get("publishDraft") or {}).get("description")),
    }


def _agent_attach_latest_tasks(items):
    items = [item for item in items if isinstance(item, dict) and item.get("id")]
    if not items:
        return items
    owner_user_id = _agent_current_user_id()
    video_ids = [str(item["id"]) for item in items]
    placeholders = ",".join("%s" for _ in video_ids)
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(
            f"""
            SELECT video_id, process_version, operation, status, step, message, updated_at
            FROM youtube_workflow_jobs
            WHERE owner_user_id = %s AND video_id IN ({placeholders})
            ORDER BY updated_at DESC, created_at DESC
            """,
            [owner_user_id, *video_ids],
        )
        latest = {}
        for row in cursor.fetchall():
            latest.setdefault(str(row["video_id"] or ""), dict(row))
    for item in items:
        task = latest.get(str(item["id"])) or {}
        item["latestTask"] = {
            "operation": task.get("operation") or "",
            "processVersion": task.get("process_version") or "",
            "status": task.get("status") or "",
            "step": task.get("step") or "",
            "message": clean_display_text(task.get("message") or "")[:200],
            "updatedAt": task.get("updated_at") or "",
        }
    return items


def _get_project_workflow_overview():
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("工作流概览缺少当前用户身份")
    statuses = ["initial", "downloaded", "processed", "published", "failed", "abnormal", "running"]
    counts = {status: 0 for status in statuses}
    init_youtube_video_table()
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        _reconcile_youtube_statuses_with_material_records(cursor, owner_user_id)
        conn.commit()
        for status in statuses:
            clause, values = _youtube_video_status_clause(status)
            where_sql = f"owner_user_id = %s{f' AND {clause}' if clause else ''}"
            cursor.execute(
                f"SELECT COUNT(*) AS total FROM youtube_videos WHERE {where_sql}",
                [owner_user_id, *values],
            )
            counts[status] = int((cursor.fetchone() or {})["total"] or 0)
    return {
        "counts": counts,
        "labels": {key: AGENT_VIDEO_STATUSES.get(key, key) for key in statuses},
    }


def agent_list_material_records(keyword="", limit=None):
    records = list_material_records(
        {"page": 1, "pageSize": _agent_limit(limit), "keyword": str(keyword or "").strip()},
        _agent_current_user_id(),
    )
    return {
        "total": int(records.get("total") or 0),
        "items": [
            {
                "id": item.get("id"),
                "filename": _agent_public_path(item.get("filename") or item.get("original_filename") or ""),
                "title": item.get("displayTitle") or "",
                "channel": item.get("displayChannel") or "",
                "sourceType": item.get("source_type") or item.get("sourceType") or "",
                "sourceVideoId": item.get("source_video_id") or item.get("sourceVideoId") or "",
                "processType": item.get("processType") or "",
                "duration": item.get("duration") or "",
                "status": item.get("status") or "",
                "updatedAt": item.get("updated_at") or item.get("updatedAt") or "",
            }
            for item in records.get("items") or []
        ],
    }


def list_videos_by_status(status="initial", limit=None):
    status = str(status or "initial").strip()
    status = status if status in AGENT_VIDEO_STATUSES else "initial"
    page = list_youtube_videos(
        {"status": status, "page": 1, "pageSize": _agent_limit(limit)},
        _agent_current_user_id(),
    )
    return {
        "status": status,
        "label": AGENT_VIDEO_STATUSES.get(status, status),
        "total": int(page.get("total") or 0),
        "items": _agent_attach_latest_tasks([_agent_compact_video(item) for item in page.get("items") or []]),
    }


def list_pending_download_videos(limit=None):
    return list_videos_by_status("notDownloaded", limit)


def _agent_find_video(identifier):
    text = str(identifier or "").strip()
    if not text:
        return None
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        owner_user_id = _agent_current_user_id()
        if not owner_user_id:
            raise PermissionError("视频查询缺少当前用户身份")
        cursor.execute(
            "SELECT * FROM youtube_videos WHERE video_id = %s AND owner_user_id = %s",
            (text, owner_user_id),
        )
        row = cursor.fetchone()
        if not row:
            like = f"%{text}%"
            cursor.execute(
                """
                SELECT * FROM youtube_videos
                WHERE owner_user_id = %s AND (title ILIKE %s OR channel ILIKE %s OR url ILIKE %s)
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1
                """,
                (owner_user_id, like, like, like),
            )
            row = cursor.fetchone()
        if not row:
            return None
        return _row_to_youtube_video(row)


def _agent_guess_identifier(message):
    text = str(message or "").strip()
    url_match = _re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{6,})", text)
    if url_match:
        return url_match.group(1)
    id_match = _re.search(r"\b[A-Za-z0-9_-]{8,}\b", text)
    if id_match:
        return id_match.group(0)
    quoted = _re.findall(r"[「《\"']([^」》\"']{2,80})[」》\"']", text)
    if quoted:
        return quoted[0]
    return text


def get_video_detail(video_id_or_keyword):
    video = _agent_find_video(_agent_guess_identifier(video_id_or_keyword))
    if not video:
        return {"found": False, "message": "未找到匹配视频"}
    detail = _agent_compact_video(video)
    _agent_attach_latest_tasks([detail])
    detail["found"] = True
    detail["url"] = video.get("url") or ""
    detail["publishDraft"] = {
        "title": (video.get("publishDraft") or {}).get("title") or "",
        "description": (video.get("publishDraft") or {}).get("description") or "",
        "tags": (video.get("publishDraft") or {}).get("tags") or [],
        "customTags": (video.get("publishDraft") or {}).get("customTags") or [],
    }
    detail["platforms"] = get_publish_platforms(video.get("id"))
    detail["publishedPlatforms"] = detail["platforms"].get("items") or []
    return detail


def get_publish_platforms(video_id):
    video_id = str(video_id or "").strip()
    if not video_id:
        return {"videoId": "", "items": [], "total": 0}
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("发布记录查询缺少当前用户身份")
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM published_youtube_materials
            WHERE video_id = %s AND owner_user_id = %s
              AND deleted_at IS NULL
              AND COALESCE(NULLIF(status, ''), 'success') IN ('confirmed', 'success', 'reused')
            ORDER BY COALESCE(updated_at, published_at, created_at) DESC, id DESC
            """,
            (video_id, owner_user_id),
        )
        items = [_row_to_published_material(row) for row in cursor.fetchall()]
    return {
        "videoId": video_id,
        "total": len(items),
        "items": [
            {
                "platform": item.get("platform") or platform_name(item.get("platformType")),
                "platformType": item.get("platformType"),
                "accountName": item.get("accountName") or "",
                "status": item.get("status") or "success",
                "publishedAt": item.get("publishedAt") or item.get("updatedAt") or "",
            }
            for item in items
        ],
    }


_PUBLISH_PLAN_PLATFORMS = (
    (3, "publishToDouyin", "account"),
    (5, "publishToBilibili", "bilibiliAccount"),
    (1, "publishToXiaohongshu", "xiaohongshuAccount"),
    (4, "publishToKuaishou", "kuaishouAccount"),
    (2, "publishToTencent", "tencentAccount"),
)


def _agent_pending_publish_rows(limit):
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("发布计划查询缺少当前用户身份")
    clause, values = _youtube_video_status_clause("processed")
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            f"""
            SELECT * FROM youtube_videos
            WHERE owner_user_id = %s AND {clause}
              AND EXISTS (
                  SELECT 1 FROM youtube_workflow_jobs job
                  WHERE job.video_id = youtube_videos.video_id
                    AND job.owner_user_id = %s
              )
            ORDER BY updated_at DESC, created_at DESC
            LIMIT %s
            """,
            (owner_user_id, *values, owner_user_id, int(limit)),
        )
        videos = [_row_to_youtube_video(row) for row in cursor.fetchall()]
        result = []
        for video in videos:
            cursor.execute(
                """
                SELECT * FROM youtube_workflow_jobs
                WHERE video_id = %s AND owner_user_id = %s
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1
                """,
                (video.get("id") or "", owner_user_id),
            )
            job_row = cursor.fetchone()
            if job_row:
                result.append((video, _row_to_workflow_job(job_row)))
        return result


def _agent_publish_schedule_status(schedule, now):
    raw_schedule = str(schedule or "").strip()
    if not raw_schedule:
        return {"status": "notScheduled", "scheduledAt": "", "risk": ""}
    scheduled = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            scheduled = _datetime.datetime.strptime(raw_schedule, fmt)
            break
        except ValueError:
            continue
    if not scheduled:
        return {"status": "invalid", "scheduledAt": raw_schedule, "risk": "定时发布时间格式无效"}
    minimum = (now + _datetime.timedelta(minutes=125)).replace(second=0, microsecond=0)
    if scheduled < minimum:
        return {"status": "tooSoon", "scheduledAt": raw_schedule, "risk": "定时发布时间不足平台要求的 2 小时"}
    return {"status": "ready", "scheduledAt": raw_schedule, "risk": ""}


def _agent_publish_account_status(cursor, owner_user_id, platform_type, account_name):
    if not account_name:
        return "missingAccount"
    cursor.execute(
        """
        SELECT status FROM user_info
        WHERE owner_user_id = %s AND type = %s AND userName = %s
        ORDER BY id DESC LIMIT 1
        """,
        (owner_user_id, platform_type, account_name),
    )
    row = cursor.fetchone()
    return "ready" if row and int(row["status"] or 0) == 1 else "invalidAccount"


def generate_pending_publish_plan(limit=None, now=None):
    requested = _agent_limit(limit)
    now = now or _datetime.datetime.now()
    rows = _agent_pending_publish_rows(requested)
    published_by_video = {
        video.get("id"): get_publish_platforms(video.get("id")).get("items") or []
        for video, _job in rows
    }
    items = []
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        for video, job in rows:
            owner_user_id = job.get("ownerUserId")
            published = published_by_video.get(video.get("id"), [])
            published_types = {int(item.get("platformType") or 0) for item in published}
            platforms = []
            risks = []
            for platform_type, enabled_key, account_key in _PUBLISH_PLAN_PLATFORMS:
                if not job.get(enabled_key):
                    continue
                account_name = str(job.get(account_key) or "")
                platform = platform_name(platform_type)
                if platform_type in published_types:
                    platforms.append({"platform": platform, "accountName": account_name, "status": "alreadyPublished", "action": "skip"})
                    continue
                account_status = _agent_publish_account_status(cursor, owner_user_id, platform_type, account_name)
                platforms.append({"platform": platform, "accountName": account_name, "status": account_status, "action": "confirmInPage"})
                if account_status != "ready":
                    risks.append(f"{platform}账号未配置或异常")
            schedule = _agent_publish_schedule_status(job.get("schedule"), now)
            if schedule["risk"]:
                risks.append(schedule["risk"])
            if not video.get("processedFilePath") and not job.get("processedFilePath"):
                risks.append("未找到处理后的视频文件")
            items.append({
                "videoId": video.get("id") or "",
                "title": video.get("title") or job.get("title") or "",
                "materialStatus": "ready" if not risks else "needsAttention",
                "platforms": platforms,
                "schedule": schedule,
                "risks": risks,
                "requiredAction": "请在页面确认后执行发布",
            })
    return {"items": items, "total": len(items), "readOnly": True}


def agent_list_publish_tasks(limit=None):
    return {"items": list_publish_tasks(_agent_limit(limit), _agent_current_user_id())}


def list_failed_jobs(limit=None):
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("失败任务查询缺少当前用户身份")
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM youtube_workflow_jobs
            WHERE owner_user_id = %s AND status IN ('failed', 'abnormal')
            ORDER BY updated_at DESC, created_at DESC
            LIMIT %s
            """,
            (owner_user_id, _agent_limit(limit)),
        )
        return {
            "items": [
                {
                    "id": row["id"],
                    "videoId": row["video_id"] or "",
                    "title": row["title"] or "",
                    "status": row["status"] or "",
                    "step": row["step"] or "",
                    "message": row["message"] or row["error_reason"] or "",
                    "errorCode": row["error_code"] or "",
                    "updatedAt": row["updated_at"] or row["created_at"] or "",
                }
                for row in cursor.fetchall()
            ]
        }


def get_account_status():
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("账号状态查询缺少当前用户身份")
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute("SELECT id, type, userName, status FROM user_info WHERE owner_user_id = %s ORDER BY type, id", (owner_user_id,))
        rows = cursor.fetchall()
    return {
        "items": [
            {
                "id": row["id"],
                "platform": platform_name(row["type"]),
                "platformType": int(row["type"] or 0),
                "name": row["userName"] or "",
                "status": "valid" if int(row["status"] or 0) == 1 else "abnormal",
            }
            for row in rows
        ]
    }


def get_agent_observability(limit=None):
    return get_agent_run_overview(_agent_limit(limit))
