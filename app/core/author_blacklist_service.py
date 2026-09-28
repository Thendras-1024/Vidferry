"""用户级 YouTube 原作者黑名单。"""

import unicodedata


def normalize_author_name(value):
    text = unicodedata.normalize("NFKC", str(value or ""))
    return " ".join(text.split()).casefold()


def _author_blacklist_item(row):
    item = dict(row)
    return {
        "id": int(item.get("id") or 0),
        "authorName": item.get("author_name") or "",
        "note": item.get("note") or "",
        "createdAt": item.get("created_at") or "",
        "updatedAt": item.get("updated_at") or "",
    }


def list_author_blacklist(owner_user_id):
    init_database_tables()
    with _db_connect(row_factory=True) as conn:
        rows = conn.execute(
            "SELECT * FROM author_blacklist WHERE owner_user_id = %s ORDER BY updated_at DESC, id DESC",
            (owner_user_id,),
        ).fetchall()
    return [_author_blacklist_item(row) for row in rows]


def create_author_blacklist_entry(owner_user_id, author_name, note=""):
    display_name = " ".join(str(author_name or "").split())
    normalized = normalize_author_name(display_name)
    if not normalized:
        raise ValueError("作者名称不能为空")
    if len(display_name) > 200:
        raise ValueError("作者名称不能超过 200 个字符")
    note = str(note or "").strip()
    if len(note) > 500:
        raise ValueError("备注不能超过 500 个字符")
    init_database_tables()
    try:
        with _db_connect(row_factory=True) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO author_blacklist (owner_user_id, author_name, normalized_author_name, note) VALUES (%s, %s, %s, %s) RETURNING *",
                (owner_user_id, display_name, normalized, note),
            )
            row = cursor.fetchone()
    except DATABASE_INTEGRITY_ERRORS as exc:
        raise ValueError("该作者已在黑名单中") from exc
    backend_logger.info("author blacklist created : owner_user_id = %s | entry_id = %s", owner_user_id, row["id"])
    return _author_blacklist_item(row)


def update_author_blacklist_entry(owner_user_id, entry_id, author_name, note=""):
    display_name = " ".join(str(author_name or "").split())
    normalized = normalize_author_name(display_name)
    if not normalized:
        raise ValueError("作者名称不能为空")
    if len(display_name) > 200:
        raise ValueError("作者名称不能超过 200 个字符")
    note = str(note or "").strip()
    if len(note) > 500:
        raise ValueError("备注不能超过 500 个字符")
    try:
        with _db_connect(row_factory=True) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE author_blacklist SET author_name = %s, normalized_author_name = %s, note = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s AND owner_user_id = %s RETURNING *",
                (display_name, normalized, note, int(entry_id), owner_user_id),
            )
            row = cursor.fetchone()
    except DATABASE_INTEGRITY_ERRORS as exc:
        raise ValueError("该作者已在黑名单中") from exc
    if not row:
        raise LookupError("黑名单记录不存在")
    backend_logger.info("author blacklist updated : owner_user_id = %s | entry_id = %s", owner_user_id, entry_id)
    return _author_blacklist_item(row)


def delete_author_blacklist_entry(owner_user_id, entry_id):
    with _db_connect() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM author_blacklist WHERE id = %s AND owner_user_id = %s", (int(entry_id), owner_user_id))
        deleted = cursor.rowcount
    if not deleted:
        raise LookupError("黑名单记录不存在")
    backend_logger.info("author blacklist deleted : owner_user_id = %s | entry_id = %s", owner_user_id, entry_id)
    return {"id": int(entry_id)}


def is_author_blacklisted(owner_user_id, author_name, cursor=None):
    normalized = normalize_author_name(author_name)
    if not normalized:
        return {"checked": False, "blacklisted": False, "entry": None}
    if cursor is not None:
        cursor.execute(
            "SELECT * FROM author_blacklist WHERE owner_user_id = %s AND normalized_author_name = %s",
            (owner_user_id, normalized),
        )
        row = cursor.fetchone()
    else:
        init_database_tables()
        with _db_connect(row_factory=True) as conn:
            row = conn.execute(
                "SELECT * FROM author_blacklist WHERE owner_user_id = %s AND normalized_author_name = %s",
                (owner_user_id, normalized),
            ).fetchone()
    return {"checked": True, "blacklisted": bool(row), "entry": _author_blacklist_item(row) if row else None}


def get_blacklisted_author_names(owner_user_id, author_names, cursor=None):
    normalized_names = sorted({normalize_author_name(name) for name in author_names or [] if normalize_author_name(name)})
    if not normalized_names:
        return set()
    placeholders = ",".join("%s" for _ in normalized_names)
    if cursor is not None:
        cursor.execute(
            f"SELECT normalized_author_name FROM author_blacklist WHERE owner_user_id = %s AND normalized_author_name IN ({placeholders})",
            [owner_user_id, *normalized_names],
        )
        rows = cursor.fetchall()
    else:
        init_database_tables()
        with _db_connect(row_factory=True) as conn:
            rows = conn.execute(
                f"SELECT normalized_author_name FROM author_blacklist WHERE owner_user_id = %s AND normalized_author_name IN ({placeholders})",
                [owner_user_id, *normalized_names],
            ).fetchall()
    return {dict(row).get("normalized_author_name") for row in rows}


def create_author_blacklist_notifications(owner_user_id, videos):
    issues = []
    for video in videos or []:
        video_id = str(video.get("id") or "unknown")
        author_name = str(video.get("channel") or "未知作者")
        title = str(video.get("title") or "未命名视频")
        issues.append(_notification_issue(
            "author-blacklisted", "warning", f"author-blacklisted:{video_id}:{normalize_author_name(author_name)}",
            "视频导入已拦截", f"{title} 的原作者 {author_name} 在你的黑名单中，视频未写入线索库。",
            {"path": "/blacklist"}, [{"id": video_id, "title": title}],
        ))
    if issues:
        _sync_notification_issues(issues, owner_user_id=owner_user_id, resolve_stale=False)


def create_author_blacklist_notification(owner_user_id, video):
    create_author_blacklist_notifications(owner_user_id, [video])


def check_video_author_blacklist(owner_user_id, video, cursor=None):
    result = is_author_blacklisted(owner_user_id, video.get("channel"), cursor=cursor)
    if not result["checked"]:
        backend_logger.warning(
            "author blacklist check skipped : owner_user_id = %s | video_id = %s | reason = missing_author",
            owner_user_id, video.get("id") or "",
        )
    if result["blacklisted"]:
        create_author_blacklist_notification(owner_user_id, video)
        backend_logger.warning(
            "video import blacklisted : owner_user_id = %s | video_id = %s | author_name = %s",
            owner_user_id, video.get("id") or "", video.get("channel") or "",
        )
    return result
