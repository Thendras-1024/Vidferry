"""按用户持久化 Agent 已选视频，并提供受控查询数据。"""

from __future__ import annotations


_AGENT_VIDEO_SELECTION_LIMIT = 100


def _normalize_agent_video_selection(video_ids):
    if not isinstance(video_ids, list):
        raise ValueError("视频选择格式不正确。")
    selected = []
    for video_id in video_ids:
        normalized = str(video_id or "").strip()
        if normalized and normalized not in selected:
            selected.append(normalized)
    if len(selected) > _AGENT_VIDEO_SELECTION_LIMIT:
        raise ValueError(f"一次最多选择 {_AGENT_VIDEO_SELECTION_LIMIT} 个视频。")
    return selected


def _agent_video_selection_owner_id():
    owner_user_id = _agent_current_user_id()
    if not owner_user_id:
        raise PermissionError("Agent 视频选择缺少当前用户身份")
    return owner_user_id


def _agent_selected_video_rows(owner_user_id):
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT videos.*
            FROM agent_video_selections AS selections
            JOIN youtube_videos AS videos
              ON videos.video_id = selections.video_id
             AND videos.owner_user_id = selections.owner_user_id
            WHERE selections.owner_user_id = %s
            ORDER BY selections.position ASC
            """,
            (owner_user_id,),
        )
        return [_row_to_youtube_video(row) for row in cursor.fetchall()]


def _agent_selected_video_items(owner_user_id):
    videos = _agent_selected_video_rows(owner_user_id)
    return [_agent_video_selection_item(video) for video in _agent_video_card_details(videos)]


def get_agent_video_selection_details():
    owner_user_id = _agent_video_selection_owner_id()
    items = _agent_selected_video_items(owner_user_id)
    return {
        "videoIds": [item["id"] for item in items],
        "items": items,
    }


def get_agent_video_selection(_session_id=""):
    if not _agent_current_user_id():
        return []
    return get_agent_video_selection_details()["videoIds"]


def update_agent_video_selection(video_ids):
    selected = _normalize_agent_video_selection(video_ids)
    owner_user_id = _agent_video_selection_owner_id()
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        if selected:
            placeholders = ",".join("%s" for _ in selected)
            cursor.execute(
                f"SELECT video_id FROM youtube_videos WHERE owner_user_id = %s AND video_id IN ({placeholders})",
                [owner_user_id, *selected],
            )
            allowed = {str(row["video_id"] or "") for row in cursor.fetchall()}
            if len(allowed) != len(selected):
                raise ValueError("所选视频不存在或无权访问。")
        cursor.execute("DELETE FROM agent_video_selections WHERE owner_user_id = %s", (owner_user_id,))
        for position, video_id in enumerate(selected):
            cursor.execute(
                """
                INSERT INTO agent_video_selections (owner_user_id, video_id, position)
                VALUES (%s, %s, %s)
                """,
                (owner_user_id, video_id, position),
            )
        conn.commit()
    return get_agent_video_selection_details()


def get_selected_video_leads(limit=None):
    limit = max(1, min(int(limit or AGENT_MAX_TOOL_ROWS), _AGENT_VIDEO_SELECTION_LIMIT))
    selection = get_agent_video_selection_details()
    items = []
    for video_id in selection["videoIds"][:limit]:
        detail = get_video_detail(video_id)
        if not detail.get("found"):
            continue
        material = _agent_selected_video_materials(video_id)
        items.append({
            "id": detail.get("id") or video_id,
            "title": detail.get("title") or "未命名视频",
            "channel": detail.get("channel") or "",
            "duration": detail.get("duration") or "",
            "groupName": detail.get("groupName") or "",
            "downloadStatus": detail.get("downloadStatus"),
            "translateStatus": detail.get("translateStatus"),
            "publishStatus": detail.get("publishStatus"),
            "latestTask": detail.get("latestTask") or {},
            "materials": material,
            "publishDraft": detail.get("publishDraft") or {},
            "publishedPlatforms": detail.get("publishedPlatforms") or [],
        })
    return {
        "total": len(selection["videoIds"]),
        "truncated": len(selection["videoIds"]) > len(items),
        "items": items,
    }


def _agent_selected_video_materials(video_id):
    owner_user_id = _agent_video_selection_owner_id()
    with _db_connect(row_factory=True) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT source_type, status, upload_time
            FROM file_records
            WHERE owner_user_id = %s AND source_video_id = %s
            ORDER BY upload_time DESC, id DESC
            LIMIT 8
            """,
            (owner_user_id, video_id),
        )
        return [
            {
                "sourceType": row["source_type"] or "",
                "status": row["status"] or "",
                "updatedAt": row["upload_time"] or "",
            }
            for row in cursor.fetchall()
        ]
