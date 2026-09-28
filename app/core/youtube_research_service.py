"""YouTube 研究页的批量导入与关键词预设。"""

import collections
import concurrent.futures
import datetime
import re
import urllib.parse
import uuid


_YOUTUBE_IMPORT_URL_PATTERN = re.compile(
    r"https?://(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/[^\s<>\"]+",
    re.IGNORECASE,
)
_YOUTUBE_IMPORT_STOPWORDS = {
    "and", "the", "with", "from", "this", "that", "video", "vlog", "shorts", "official", "new",
    "china", "chinese", "travel", "tour", "touring", "explore", "documentary", "documentaries",
    "in", "of", "to", "for", "a", "an", "my", "your", "our", "their", "life", "daily", "day",
}
_YOUTUBE_TRAVEL_HINTS = {
    "中国": "china",
    "china": "china",
    "旅行": "travel",
    "旅游": "travel",
    "旅拍": "travel",
    "vlog": "vlog",
    "纪录片": "documentary",
    "城市": "city",
    "美食": "food",
    "风景": "scenery",
    "探店": "food",
}
_YOUTUBE_TECH_HINTS = {
    "科技": "technology",
    "tech": "technology",
    "technology": "technology",
    "汽车": "car",
    "car": "car",
    "手机": "phone",
    "phone": "phone",
    "无人机": "drone",
    "drone": "drone",
    "机器人": "robot",
    "robot": "robot",
}
_YOUTUBE_PET_HINTS = {
    "萌宠": "cute pets",
    "宠物": "pets",
    "猫": "cat",
    "狗": "dog",
    "cat": "cat",
    "dog": "dog",
    "cute": "cute pets",
    "pet": "pets",
    "pets": "pets",
}
_YOUTUBE_FUNNY_HINTS = {
    "搞笑": "funny",
    "笑": "funny",
    "comedy": "funny",
    "funny": "funny",
    "humor": "funny",
}


def _row_to_youtube_url_import_job(row):
    item = dict(row)
    return {
        "jobId": item.get("id") or "",
        "ownerUserId": int(item.get("owner_user_id") or 0),
        "groupId": item.get("group_id"),
        "groupName": item.get("group_name_snapshot") or "",
        "requested": int(item.get("requested") or 0),
        "found": int(item.get("found") or 0),
        "created": int(item.get("created_count") or 0),
        "duplicate": int(item.get("duplicate_count") or 0),
        "failed": int(item.get("failed_count") or 0),
        "blacklisted": int(item.get("blacklisted_count") or 0),
        "status": item.get("status") or "queued",
        "message": item.get("message") or "",
        "source": item.get("source") or "",
        "createdAt": item.get("created_at") or "",
        "startedAt": item.get("started_at") or "",
        "finishedAt": item.get("finished_at") or "",
        "updatedAt": item.get("updated_at") or "",
    }


def _row_to_youtube_url_import_job_item(row):
    item = dict(row)
    return {
        "id": int(item.get("id") or 0),
        "jobId": item.get("job_id") or "",
        "ordinal": int(item.get("ordinal") or 0),
        "url": item.get("url") or "",
        "videoId": item.get("video_id") or "",
        "title": item.get("title") or "",
        "authorName": item.get("author_name") or "",
        "decision": item.get("decision") or "failed",
        "error": item.get("error") or "",
        "createdAt": item.get("created_at") or "",
    }


def _normalize_youtube_import_urls(payload):
    if isinstance(payload, dict):
        raw_urls = payload.get("urls")
        if isinstance(raw_urls, str):
            raw_urls = re.split(r"[\s,]+", raw_urls.strip())
        if not isinstance(raw_urls, list):
            raw_urls = []
        if not raw_urls and isinstance(payload.get("urlsText"), str):
            raw_urls = re.split(r"[\s,]+", payload.get("urlsText").strip())
    elif isinstance(payload, list):
        raw_urls = payload
    else:
        raw_urls = re.split(r"[\s,]+", str(payload or "").strip())
    urls = []
    seen = set()
    for raw in raw_urls:
        text = str(raw or "").strip()
        if not text:
            continue
        if "\n" in text or "\r" in text:
            for part in re.split(r"[\s,]+", text):
                if part.strip():
                    match = _YOUTUBE_IMPORT_URL_PATTERN.search(part)
                    value = match.group(0).rstrip("),.，。;；]】>") if match else part.strip()
                    key = re.sub(r"([?&])(feature|si|list|index)=[^&]*", "", value, flags=re.IGNORECASE).rstrip("?&")
                    if key not in seen:
                        seen.add(key)
                        urls.append(value)
            continue
        match = _YOUTUBE_IMPORT_URL_PATTERN.search(text)
        value = match.group(0).rstrip("),.，。;；]】>") if match else text
        key = re.sub(r"([?&])(feature|si|list|index)=[^&]*", "", value, flags=re.IGNORECASE).rstrip("?&")
        if key not in seen:
            seen.add(key)
            urls.append(value)
    return urls


def _extract_keyword_tokens(titles, hints):
    counts = collections.Counter()
    for title in titles:
        text = str(title or "").strip().lower()
        if not text:
            continue
        for key, alias in hints.items():
            if key in text:
                counts[alias] += 3
        for token in re.findall(r"[a-z]+(?:-[a-z]+)?|[\u4e00-\u9fff]{2,}", text):
            normalized = token.strip().lower()
            if not normalized or normalized in _YOUTUBE_IMPORT_STOPWORDS:
                continue
            if len(normalized) == 1:
                continue
            if normalized in hints:
                counts[hints[normalized]] += 2
            elif normalized.isascii() and normalized.isalpha():
                counts[normalized] += 1
            elif len(normalized) >= 2:
                counts[normalized] += 1
    ordered = [word for word, _count in counts.most_common() if word not in _YOUTUBE_IMPORT_STOPWORDS]
    return ordered


def _build_travel_preset_query(owner_user_id, group_id=None):
    init_youtube_video_table()
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        if group_id in (None, ""):
            cursor.execute(
                "SELECT title FROM youtube_videos WHERE owner_user_id = %s AND local_files_state != 'purged' AND COALESCE(title, '') != '' ORDER BY updated_at DESC, id DESC LIMIT 400",
                (owner_user_id,),
            )
        else:
            cursor.execute(
                "SELECT title FROM youtube_videos WHERE owner_user_id = %s AND group_id = %s AND local_files_state != 'purged' AND COALESCE(title, '') != '' ORDER BY updated_at DESC, id DESC LIMIT 400",
                (owner_user_id, int(group_id)),
            )
        titles = [row["title"] for row in cursor.fetchall()]
    tokens = _extract_keyword_tokens(titles, _YOUTUBE_TRAVEL_HINTS)
    if not tokens:
        return "china travel vlog"
    preferred = []
    for token in tokens:
        if token not in preferred:
            preferred.append(token)
        if len(preferred) >= 4:
            break
    if "china" not in preferred:
        preferred.insert(0, "china")
    return " ".join(preferred[:4])


def build_youtube_search_preset_query(preset_key, owner_user_id, group_id=None):
    key = str(preset_key or "").strip()
    if key == "travel_china":
        return _build_travel_preset_query(owner_user_id, group_id)
    if key == "tech_china":
        return "china technology cars phones drones robots"
    if key == "pet_cute":
        return "cute pets cats dogs animals"
    if key == "funny":
        return "funny videos comedy"
    raise ValueError("未知预设")


def create_youtube_url_import_job(urls, owner_user_id, group_id=None):
    init_youtube_video_table()
    normalized_urls = _normalize_youtube_import_urls(urls)
    if not normalized_urls:
        raise ValueError("请至少输入一个 YouTube 链接")
    if len(normalized_urls) > 100:
        raise ValueError("单批最多导入 100 条链接")
    job_id = uuid.uuid4().hex
    timestamp = datetime.datetime.now().isoformat(timespec="microseconds")
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        target_group = _resolve_youtube_group(cursor, owner_user_id, group_id)
        cursor.execute(
            """
            INSERT INTO youtube_url_import_jobs (
                id, owner_user_id, group_id, group_name_snapshot, requested, status, message, source, created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, 'queued', %s, %s, %s, %s)
            """,
            (
                job_id,
                owner_user_id,
                target_group["id"],
                target_group["name"],
                len(normalized_urls),
                "批量导入任务已提交",
                "manual-url-batch",
                timestamp,
                timestamp,
            ),
        )
        for ordinal, url in enumerate(normalized_urls, start=1):
            cursor.execute(
                """
                INSERT INTO youtube_url_import_job_items (
                    job_id, ordinal, url, video_id, title, decision, error, created_at
                )
                VALUES (%s, %s, %s, '', '', 'queued', '', %s)
                """,
                (job_id, ordinal, url, timestamp),
            )
    return get_youtube_url_import_job(job_id, owner_user_id)


def get_youtube_url_import_job(job_id, owner_user_id=None):
    init_youtube_video_table()
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        if owner_user_id is None:
            cursor.execute("SELECT * FROM youtube_url_import_jobs WHERE id = %s", (job_id,))
        else:
            cursor.execute("SELECT * FROM youtube_url_import_jobs WHERE id = %s AND owner_user_id = %s", (job_id, owner_user_id))
        row = cursor.fetchone()
        if not row:
            raise LookupError("批量导入任务不存在")
        job = _row_to_youtube_url_import_job(row)
        cursor.execute(
            "SELECT * FROM youtube_url_import_job_items WHERE job_id = %s ORDER BY ordinal ASC, id ASC",
            (job_id,),
        )
        job["items"] = [_row_to_youtube_url_import_job_item(row) for row in cursor.fetchall()]
        return job


def _claim_youtube_url_import_job(job_id):
    timestamp = datetime.datetime.now().isoformat(timespec="microseconds")
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE youtube_url_import_jobs
            SET status = 'running', message = %s, started_at = %s, updated_at = %s
            WHERE id = %s AND status = 'queued'
            """,
            ("正在批量导入 YouTube 链接", timestamp, timestamp, job_id),
        )
        if cursor.rowcount == 0:
            return None
        cursor.execute("SELECT * FROM youtube_url_import_jobs WHERE id = %s", (job_id,))
        return _row_to_youtube_url_import_job(cursor.fetchone())


def _update_youtube_url_import_job(job_id, **changes):
    if not changes:
        return
    fields = []
    values = []
    for key, value in changes.items():
        fields.append(f"{key} = %s")
        values.append(value)
    values.append(job_id)
    with _db_connect() as conn:
        conn.execute(
            f"UPDATE youtube_url_import_jobs SET {', '.join(fields)} WHERE id = %s",
            values,
        )


def _record_youtube_url_import_item(job, ordinal, url, decision, error="", video_id="", title="", author_name=""):
    timestamp = datetime.datetime.now().isoformat(timespec="microseconds")
    with _db_connect() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE youtube_url_import_job_items
            SET url = %s,
                video_id = %s,
                title = %s,
                author_name = %s,
                decision = %s,
                error = %s
            WHERE job_id = %s AND ordinal = %s
            """,
            (
                url,
                video_id,
                title[:500],
                str(author_name or "")[:200],
                decision,
                str(error or "")[:1000],
                job["jobId"],
                ordinal,
            ),
        )
        if cursor.rowcount == 0:
            cursor.execute(
                """
                INSERT INTO youtube_url_import_job_items (
                    job_id, ordinal, url, video_id, title, author_name, decision, error, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    job["jobId"],
                    ordinal,
                    url,
                    video_id,
                    title[:500],
                    str(author_name or "")[:200],
                    decision,
                    str(error or "")[:1000],
                    timestamp,
                ),
            )
        conn.execute(
            """
            UPDATE youtube_url_import_jobs
            SET found = found + 1,
                created_count = created_count + %s,
                duplicate_count = duplicate_count + %s,
                failed_count = failed_count + %s,
                blacklisted_count = blacklisted_count + %s,
                message = %s,
                updated_at = %s
            WHERE id = %s AND status = 'running'
            """,
            (
                1 if decision == "created" else 0,
                1 if decision == "duplicate" else 0,
                1 if decision == "failed" else 0,
                1 if decision == "blacklisted" else 0,
                f"已处理 {ordinal} / {job['requested']}",
                timestamp,
                job["jobId"],
            ),
        )


def _process_youtube_url_import_item(job, ordinal, url):
    try:
        normalized_url = _validate_youtube_url(url)
    except ValueError as exc:
        return {"ordinal": ordinal, "url": url, "decision": "failed", "error": str(exc)}

    try:
        video = _import_youtube_video_by_url(normalized_url, quick_metadata=True)
        result = save_one_youtube_video(video, "manual-url-batch", job["ownerUserId"], job_created_at=job.get("createdAt", ""), group_id=job.get("groupId"))
        decision = result.get("decision") or "failed"
        item = result.get("item") or {}
        return {
            "ordinal": ordinal,
            "url": normalized_url,
            "decision": decision,
            "videoId": item.get("id") or video.get("id") or "",
            "title": item.get("title") or video.get("title") or "",
            "authorName": result.get("authorName") or video.get("channel") or "",
            "error": "原作者在当前用户黑名单中" if decision == "blacklisted" else "",
        }
    except DATABASE_INTEGRITY_ERRORS:
        return {"ordinal": ordinal, "url": normalized_url, "decision": "duplicate"}
    except Exception as exc:
        backend_logger.exception(
            "YouTube batch import item failed : job_id = %s | ordinal = %s",
            job["jobId"],
            ordinal,
        )
        return {
            "ordinal": ordinal,
            "url": normalized_url,
            "decision": "failed",
            "error": str(exc),
        }


def run_youtube_url_import_job(job_id):
    job = _claim_youtube_url_import_job(job_id)
    if not job:
        return None
    try:
        with _db_connect(row_factory=True) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT ordinal, url FROM youtube_url_import_job_items WHERE job_id = %s ORDER BY ordinal ASC, id ASC",
                (job_id,),
            )
            queued_urls = [dict(row) for row in cursor.fetchall()]
        backend_logger.info(
            "YouTube batch import started : job_id = %s | owner_user_id = %s | items = %s | group_id = %s",
            job_id,
            job["ownerUserId"],
            len(queued_urls),
            job.get("groupId") or "",
        )
        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=5, thread_name_prefix="vidferry-youtube-import") as executor:
            future_map = {
                executor.submit(_process_youtube_url_import_item, job, int(item["ordinal"]), item["url"]): int(item["ordinal"])
                for item in queued_urls
            }
            for future in concurrent.futures.as_completed(future_map):
                result = future.result()
                results.append(result)
                _record_youtube_url_import_item(
                    job,
                    int(result["ordinal"]),
                    result.get("url") or "",
                    result.get("decision") or "failed",
                    result.get("error") or "",
                    result.get("videoId") or "",
                    result.get("title") or "",
                    result.get("authorName") or "",
                )
                backend_logger.info(
                    "YouTube batch import item completed : job_id = %s | ordinal = %s | decision = %s | video_id = %s",
                    job_id,
                    result.get("ordinal") or 0,
                    result.get("decision") or "failed",
                    result.get("videoId") or "",
                )
        current = get_youtube_url_import_job(job_id)
        _update_youtube_url_import_job(
            job_id,
            status="success",
            message=f"批量导入完成，实际处理 {current['found']} 条",
            finished_at=datetime.datetime.now().isoformat(timespec="microseconds"),
            updated_at=datetime.datetime.now().isoformat(timespec="microseconds"),
        )
        current = get_youtube_url_import_job(job_id)
        backend_logger.info(
            "YouTube batch import completed : job_id = %s | requested = %s | created = %s | duplicate = %s | blacklisted = %s | failed = %s",
            job_id,
            current.get("requested") or 0,
            current.get("created") or 0,
            current.get("duplicate") or 0,
            current.get("blacklisted") or 0,
            current.get("failed") or 0,
        )
        return current
    except Exception as exc:
        backend_logger.exception("YouTube batch import failed : job_id = %s", job_id)
        _update_youtube_url_import_job(
            job_id,
            status="failed",
            message=f"批量导入失败: {str(exc)}",
            finished_at=datetime.datetime.now().isoformat(timespec="microseconds"),
            updated_at=datetime.datetime.now().isoformat(timespec="microseconds"),
        )
        return get_youtube_url_import_job(job_id)


def recover_stale_youtube_url_import_jobs(timeout_minutes=30):
    """Mark abandoned running imports as failed after a process restart."""
    now = datetime.datetime.now()
    cutoff = now - datetime.timedelta(minutes=max(1, int(timeout_minutes)))
    with _db_connect() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """UPDATE youtube_url_import_jobs
               SET status = 'failed', message = %s, finished_at = %s, updated_at = %s
               WHERE status IN ('queued', 'running') AND COALESCE(updated_at, started_at, created_at) < %s""",
            ("批量导入任务超时，可能因后台进程中断", now.isoformat(), now.isoformat(), cutoff),
        )
        return cursor.rowcount
