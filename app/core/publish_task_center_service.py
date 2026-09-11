"""发布中心任务转换为统一任务中心数据。"""


def _publish_center_task_status(progress, fallback="pending"):
    return _task_publish_status(progress or {}, _task_status(fallback))


def _publish_task_event_status(status):
    return {
        "queued": "queued", "waiting_existing": "queued", "scheduled": "queued", "running": "running",
        "confirmed": "success", "reused": "reused", "partial": "partial", "uncertain": "needs_verification",
        "failed": "failed", "cancelled": "cancelled",
    }.get(str(status or "").lower(), "pending")


def _publish_task_matches(job, progress, active_only=False, terminal_statuses=(), publish_filter=None):
    status = _publish_center_task_status(progress, job.get("status"))
    if active_only and status not in _TASK_ACTIVE_STATUSES:
        return False
    if terminal_statuses and status not in set(terminal_statuses):
        return False
    publish_filter = publish_filter or {}
    status_filter = str(publish_filter.get("status") or "all").lower()
    status_groups = {
        "active": _TASK_ACTIVE_STATUSES,
        "waiting_confirmation": {"waiting_confirmation"},
        "success": {"success", "reused"},
        "problem": {"partial", "needs_verification", "failed", "abnormal"},
        "reused": {"reused"}, "partial": {"partial"},
        "needs_verification": {"needs_verification"}, "failed": {"failed"},
        "abnormal": {"abnormal"}, "cancelled": {"cancelled"},
    }
    if status_filter in status_groups and status not in status_groups[status_filter]:
        return False
    if str(publish_filter.get("type") or "all").lower() not in {"all", "publish"}:
        return False
    keyword = str(publish_filter.get("keyword") or "").strip().lower()
    if keyword and not any(keyword in str(job.get(field) or "").lower() for field in ("id", "video_id", "title", "message")):
        return False
    updated_from = str(publish_filter.get("updated_from") or "").strip()
    updated_to = str(publish_filter.get("updated_to") or "").strip()
    updated_at = str(job.get("updated_at") or job.get("created_at") or "")[:10]
    if updated_from and updated_at < updated_from:
        return False
    if updated_to and updated_at > updated_to:
        return False
    task_id = str(publish_filter.get("task_id") or "").strip()
    return not task_id or str(job.get("id") or "") == task_id


def _load_publish_center_task_rows(cursor, owner_user_id, *, active_only=False, terminal_statuses=(), publish_filter=None):
    owner_clause = " AND owner_user_id = %s" if owner_user_id is not None else ""
    owner_values = [int(owner_user_id)] if owner_user_id is not None else []
    cursor.execute(
        f"SELECT * FROM publish_dispatch_jobs WHERE source IN ('manual', 'scheduled'){owner_clause} ORDER BY created_at DESC, id DESC",
        owner_values,
    )
    dispatch_roots = [
        _task_row(row) for row in cursor.fetchall()
        if str(row.get("source") or "") in {"manual", "scheduled"}
    ]
    root_ids = [str(row.get("id") or "") for row in dispatch_roots]
    retries_by_root = {}
    if root_ids:
        marks = ",".join("%s" for _ in root_ids)
        cursor.execute(
            f"SELECT * FROM publish_dispatch_jobs WHERE source = 'retry' AND source_ref_id IN ({marks}){owner_clause} ORDER BY created_at, id",
            [*root_ids, *owner_values],
        )
        for row in cursor.fetchall():
            item = _task_row(row)
            retries_by_root.setdefault(str(item.get("source_ref_id") or ""), []).append(item)

    dispatch_ids = [*root_ids, *(str(item.get("id") or "") for rows in retries_by_root.values() for item in rows)]
    targets_by_dispatch = {}
    if dispatch_ids:
        marks = ",".join("%s" for _ in dispatch_ids)
        cursor.execute(
            f"SELECT platform_type, status, message, duration_ms, started_at, finished_at, job_id FROM publish_dispatch_targets WHERE job_id IN ({marks}) ORDER BY platform_type, id",
            dispatch_ids,
        )
        for row in cursor.fetchall():
            target = _task_row(row)
            targets_by_dispatch.setdefault(str(target.get("job_id") or ""), []).append(target)

    scheduled_rows = []
    try:
        cursor.execute(
            f"SELECT * FROM scheduled_publish_tasks WHERE 1 = 1{owner_clause} ORDER BY created_at DESC, id DESC",
            owner_values,
        )
        for row in cursor.fetchall():
            item = _task_row(row)
            if str(item.get("id") or "") not in set(root_ids):
                scheduled_rows.append(item)
    except (AssertionError, KeyError):
        # Compatibility with installations/tests created before scheduled publish tables.
        scheduled_rows = []
    except Exception as exc:
        if getattr(exc, "sqlstate", None) not in {"42P01", "42703"}:
            backend_logger = globals().get("backend_logger")
            if backend_logger:
                backend_logger.exception("publish task center scheduled query failed")
            raise
        scheduled_rows = []

    rows = []
    platform_fields = {3: ("publish_to_douyin", "account"), 5: ("publish_to_bilibili", "bilibili_account"), 1: ("publish_to_xiaohongshu", "xiaohongshu_account"), 4: ("publish_to_kuaishou", "kuaishou_account"), 2: ("publish_to_tencent", "tencent_account")}

    def build_row(root, scheduled=False):
        task_id = str(root.get("id") or "")
        targets = list(targets_by_dispatch.get(task_id, []))
        if scheduled:
            cursor.execute("SELECT * FROM scheduled_publish_targets WHERE task_id = %s ORDER BY platform_type, id", (task_id,))
            targets = []
            for row in cursor.fetchall():
                target = _task_row(row)
                target["settings"] = _task_json(target.get("settings"))
                target["job_id"] = task_id
                target["duration_ms"] = target.get("duration_ms") or 0
                targets.append(target)
        payload = _task_json(root.get("payload"))
        payload_tasks = payload.get("tasks") if isinstance(payload, dict) else []
        first_payload = payload_tasks[0] if payload_tasks and isinstance(payload_tasks[0], dict) else {}
        title = str(first_payload.get("title") or root.get("video_id") or "未命名视频")
        if scheduled and not first_payload.get("title"):
            try:
                cursor.execute(
                    "SELECT title, publish_draft FROM youtube_videos WHERE video_id = %s AND owner_user_id = %s",
                    (root.get("video_id") or "", owner_user_id),
                )
                video = cursor.fetchone()
                video = _task_row(video)
                draft = _task_json(video.get("publish_draft"))
                title = str(draft.get("title") or video.get("title") or title)
            except Exception:
                pass
        job = {
            "id": task_id, "video_id": root.get("video_id") or "", "owner_user_id": root.get("owner_user_id") or owner_user_id,
            "status": root.get("status") or ("scheduled" if scheduled else "queued"), "step": "publish", "operation": "publish",
            "title": title, "message": root.get("message") or "", "created_at": root.get("created_at"),
            "started_at": root.get("started_at"), "updated_at": root.get("updated_at"), "finished_at": root.get("finished_at"),
            "_task_key": f"publish:{task_id}", "_publish_ref_id": task_id,
        }
        if scheduled:
            job["scheduled_at"] = root.get("scheduled_at")
        for target in targets:
            platform_type = int(target.get("platform_type") or 0)
            flag, account_field = platform_fields.get(platform_type, ("", ""))
            if flag:
                job[flag] = 1
                job[account_field] = target.get("account_name") or target.get("settings", {}).get("accountName") or "已选择账号"
        attempt = {
            "publishTaskId": task_id, "isRetry": False, "sequence": 0,
            "status": root.get("status") or ("scheduled" if scheduled else "queued"),
            "message": clean_display_text(root.get("message") or ("等待定时发布" if scheduled else "等待发布")),
            "createdAt": _task_iso(root.get("created_at")), "startedAt": _task_iso(root.get("started_at")),
            "finishedAt": _task_iso(root.get("finished_at")), "updatedAt": _task_iso(root.get("updated_at")),
            "targets": targets,
        }
        attempts = [attempt]
        for sequence, retry in enumerate(retries_by_root.get(task_id, []), start=1):
            retry_id = str(retry.get("id") or "")
            attempts.append({
                "publishTaskId": retry_id, "isRetry": True, "sequence": sequence,
                "status": retry.get("status") or "queued", "message": clean_display_text(retry.get("message") or ""),
                "createdAt": _task_iso(retry.get("created_at")), "startedAt": _task_iso(retry.get("started_at")),
                "finishedAt": _task_iso(retry.get("finished_at")), "updatedAt": _task_iso(retry.get("updated_at")),
                "targets": targets_by_dispatch.get(retry_id, []),
            })
        progress = _task_publish_progress_from_attempts(attempts)
        if scheduled and root.get("scheduled_at"):
            progress["scheduledAt"] = _task_iso(root.get("scheduled_at"))
        job["publishProgress"] = progress
        event_status = _publish_task_event_status(root.get("status") or ("scheduled" if scheduled else "queued"))
        event = {
            "stage": "publish", "status": event_status, "label": "发布", "message": job["message"],
            "startedAt": _task_iso(root.get("started_at") or root.get("created_at")),
            "endedAt": _task_iso(root.get("finished_at")), "durationSeconds": 0,
        }
        materials = []
        if owner_user_id is not None:
            cursor.execute("SELECT * FROM published_youtube_materials WHERE owner_user_id = %s AND publish_task_id = %s AND deleted_at IS NULL ORDER BY id", (int(owner_user_id), task_id))
            materials = [_task_row(row) for row in cursor.fetchall()]
        return job, [event], materials

    for root in dispatch_roots:
        job, events, materials = build_row(root)
        if _publish_task_matches(job, job.get("publishProgress"), active_only, terminal_statuses, publish_filter):
            rows.append((job, events, materials))
    for root in scheduled_rows:
        job, events, materials = build_row(root, scheduled=True)
        if _publish_task_matches(job, job.get("publishProgress"), active_only, terminal_statuses, publish_filter):
            rows.append((job, events, materials))
    return rows
