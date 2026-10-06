"""素材库服务:素材登记、查询、删除、发布记录归档与视频状态同步。"""


_FILE_RECORD_COLUMNS = """
    id, asset_id, filename, original_filename, filesize, upload_time,
    file_path, storage_key, storage_backend, source_type, source_video_id,
    status, duration, duration_seconds, metadata, owner_user_id, purged_at
"""


def _material_file_path(record):
    raw_path = record.get("storage_key") or record.get("file_path") or ""
    if not raw_path:
        return None
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    if record.get("source_type") == "youtube_processed":
        return Path(BASE_DIR / "videoFile" / raw_path)
    if record.get("source_type") == "youtube_download":
        return Path(BASE_DIR / candidate)
    return Path(BASE_DIR / "videoFile" / raw_path)


def _material_file_lookup_values(file_path):
    values = [str(file_path or "")]
    try:
        relative_path = Path(file_path).resolve().relative_to(
            Path(BASE_DIR / "videoFile").resolve()
        ).as_posix()
    except (TypeError, ValueError):
        return values
    if relative_path not in values:
        values.append(relative_path)
    return values


def _material_metadata(record):
    metadata = record.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata
    try:
        return json.loads(metadata)
    except (TypeError, ValueError):
        return {}


def _material_datetime_text(value):
    """将数据库无时区的素材时间保留为本地时间文本，避免 Flask 按 GMT 序列化。"""
    if value is None:
        return ""
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        try:
            return isoformat(timespec="seconds")
        except TypeError:
            return isoformat()
    return value


def _material_source_video_id(record):
    metadata = _material_metadata(record)
    return (
        record.get("source_video_id")
        or metadata.get("videoId")
        or metadata.get("sourceVideoId")
        or ""
    )


def _material_process_version(record):
    metadata = _material_metadata(record)
    return metadata.get("processVersion") or ""


def _material_subtitle_language(record):
    metadata = _material_metadata(record)
    return metadata.get("subtitleLanguage") or ""


def _local_youtube_thumbnail_path(video_id, media_file="", metadata=None):
    candidates = []
    saved_path = (metadata or {}).get("thumbnailPath") or ""
    if saved_path:
        candidates.append(Path(saved_path))
    if media_file:
        candidates.append(Path(media_file))
    if video_id:
        candidates.append(Path(YOUTUBE_DOWNLOAD_DIR) / f"{video_id}.mp4")

    for candidate in candidates:
        for extension in (".webp", ".jpg", ".jpeg", ".png"):
            thumbnail_path = candidate.with_suffix(extension)
            if thumbnail_path.is_file():
                return str(thumbnail_path)
    return ""


def _find_latest_youtube_material(cursor, video_id, source_type, owner_user_id):
    if not video_id:
        return None
    cursor.execute('''
    SELECT id, asset_id, filename, original_filename, filesize, upload_time,
           file_path, storage_key, storage_backend, source_type, source_video_id,
           status, duration, duration_seconds, metadata, owner_user_id, purged_at
    FROM file_records
    WHERE source_type = %s AND owner_user_id = %s
    AND source_video_id = %s
    ORDER BY upload_time DESC, id DESC
    LIMIT 1
    ''', (source_type, owner_user_id, video_id))
    row = cursor.fetchone()
    if row:
        return dict(row)
    return _find_legacy_material_by_video_id(cursor, video_id, source_type, owner_user_id)


def _find_latest_processed_material(cursor, video_id, owner_user_id, process_version=""):
    if not video_id:
        return None
    cursor.execute('''
    SELECT id, asset_id, filename, original_filename, filesize, upload_time,
           file_path, storage_key, storage_backend, source_type, source_video_id,
           status, duration, duration_seconds, metadata, owner_user_id, purged_at
    FROM file_records
    WHERE source_type = 'youtube_processed' AND owner_user_id = %s
      AND source_video_id = %s
    ORDER BY upload_time DESC, id DESC
    LIMIT 50
    ''', (owner_user_id, video_id))
    rows = cursor.fetchall()
    for row in rows:
        record = dict(row)
        if process_version and _material_process_version(record) != process_version:
            continue
        return record
    return _find_legacy_material_by_video_id(cursor, video_id, "youtube_processed", owner_user_id, process_version)


def _find_legacy_material_by_video_id(cursor, video_id, source_type, owner_user_id, process_version=""):
    """兼容历史 metadata 未回填 source_video_id 的素材，限制为单条最新记录。"""
    patterns = (f'%%"videoId"%%{video_id}%%', f'%%"sourceVideoId"%%{video_id}%%')
    cursor.execute('''
    SELECT id, asset_id, filename, original_filename, filesize, upload_time,
           file_path, storage_key, storage_backend, source_type, source_video_id,
           status, duration, duration_seconds, metadata, owner_user_id, purged_at
    FROM file_records
    WHERE source_type = %s AND owner_user_id = %s
      AND source_video_id IS NULL
      AND (metadata ILIKE %s OR metadata ILIKE %s)
    ORDER BY upload_time DESC, id DESC
    LIMIT 20
    ''', (source_type, owner_user_id, *patterns))
    for row in cursor.fetchall():
        record = dict(row)
        if _material_source_video_id(record) != video_id:
            continue
        if process_version and _material_process_version(record) != process_version:
            continue
        return record
    return None


def _delete_replaced_processed_materials(cursor, video_id, process_version, keep_material_id, owner_user_id):
    if not video_id or not process_version:
        return []

    cursor.execute('''
    SELECT id, asset_id, filename, original_filename, filesize, upload_time,
           file_path, storage_key, storage_backend, source_type, source_video_id,
           status, duration, duration_seconds, metadata, owner_user_id, purged_at
    FROM file_records
    WHERE source_type = 'youtube_processed' AND owner_user_id = %s
      AND source_video_id = %s
    ORDER BY upload_time DESC, id DESC
    ''', (owner_user_id, video_id))
    deleted = []
    for row in cursor.fetchall():
        record = dict(row)
        if int(record.get("id") or 0) == int(keep_material_id or 0):
            continue
        if _material_source_video_id(record) != video_id:
            continue
        if _material_process_version(record) != process_version:
            continue

        deleted.append({
            "id": record.get("id"),
            "filename": record.get("filename"),
            "processVersion": process_version,
            "files": _delete_material_files(record),
        })
        cursor.execute(
            "DELETE FROM file_records WHERE id = %s AND owner_user_id = %s",
            (record.get("id"), owner_user_id),
        )
    return deleted


def _sync_youtube_processed_state(cursor, video_id, owner_user_id):
    remaining = _find_latest_processed_material(cursor, video_id, owner_user_id)
    remaining_path = str(_material_file_path(remaining)) if remaining else ""
    if remaining:
        cursor.execute('''
        UPDATE youtube_videos
        SET translate_status = CASE
                WHEN translate_status IN (1, 2) THEN translate_status
                ELSE 1
            END,
            processed_file_path = %s,
            updated_at = CURRENT_TIMESTAMP
        WHERE video_id = %s AND owner_user_id = %s
        ''', (remaining_path, video_id, owner_user_id))
        return {
            "changed": cursor.rowcount > 0,
            "translateStatus": 1,
            "processedFilePath": remaining_path,
            "remainingMaterialId": remaining.get("id"),
            "remainingProcessVersion": _material_process_version(remaining),
        }

    cursor.execute('''
    UPDATE youtube_videos
    SET translate_status = 0,
        publish_status = 0,
        processed_file_path = '',
        analysis_status = 0,
        analysis_result = '',
        publish_draft = '',
        analysis_updated_at = NULL,
        updated_at = CURRENT_TIMESTAMP
    WHERE video_id = %s AND owner_user_id = %s
    ''', (video_id, owner_user_id))
    return {
        "changed": cursor.rowcount > 0,
        "translateStatus": 0,
        "publishStatus": 0,
        "processedFilePath": "",
        "analysisStatus": 0,
        "analysisCleared": True,
    }


def _clear_youtube_analysis_state(cursor, video_id, owner_user_id):
    cursor.execute('''
    UPDATE youtube_videos
    SET analysis_status = 0,
        analysis_result = '',
        publish_draft = '',
        analysis_updated_at = NULL,
        updated_at = CURRENT_TIMESTAMP
    WHERE video_id = %s AND owner_user_id = %s
    ''', (video_id, owner_user_id))
    return {
        "analysisStatus": 0,
        "analysisCleared": cursor.rowcount > 0,
    }


def _delete_material_files(record):
    deleted_files = []
    file_path = _material_file_path(record)
    candidates = []
    if file_path:
        candidates.append(file_path)
        if record.get("source_type") == "youtube_download":
            candidates.extend(file_path.with_suffix(ext) for ext in (".jpg", ".jpeg", ".png", ".webp"))

    seen = set()
    for path in candidates:
        if not path:
            continue
        path_key = str(path)
        if path_key in seen:
            continue
        seen.add(path_key)
        if path.exists():
            try:
                path.unlink()
                deleted_files.append(path_key)
            except Exception as exc:
                print(f"删除素材文件失败 : error_type = {type(exc).__name__}")
    return deleted_files


def delete_material_record(cursor, file_id, owner_user_id):
    cursor.execute(f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE id = %s AND owner_user_id = %s", (file_id, owner_user_id))
    record = cursor.fetchone()
    if not record:
        raise LookupError("File not found")

    record = dict(record)
    source_video_id = _material_source_video_id(record)
    if source_video_id:
        _assert_no_active_youtube_job(cursor, source_video_id, owner_user_id)
        if record.get("source_type") == "youtube_download":
            processed_material = _find_latest_youtube_material(
                cursor, source_video_id, "youtube_processed", owner_user_id
            )
            if processed_material:
                raise WorkflowConflictError(
                    "该视频已存在处理后视频，不能单独删除原视频；请先删除处理后视频。",
                    WORKFLOW_ERROR_DELETE_PROCESSED_EXISTS,
                    "PROCESSED_VIDEO_EXISTS",
                    {
                        "videoId": source_video_id,
                        "processedMaterialId": processed_material.get("id"),
                    },
                )

    deleted_files = _delete_material_files(record)
    cursor.execute("DELETE FROM file_records WHERE id = %s AND owner_user_id = %s", (file_id, owner_user_id))
    sync_result = _sync_youtube_video_after_material_delete(cursor, record)
    return {
        "id": record["id"],
        "filename": record["filename"],
        "deletedFiles": deleted_files,
        "sync": sync_result,
    }


def delete_material_records(file_ids, owner_user_id):
    init_database_tables()
    results = []
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        for file_id in file_ids:
            try:
                result = delete_material_record(cursor, file_id, owner_user_id)
                results.append({"id": file_id, "success": True, "data": result})
            except WorkflowConflictError as exc:
                results.append({
                    "id": file_id,
                    "success": False,
                    "message": str(exc),
                    "errorCode": exc.error_code,
                    "errorType": exc.error_type,
                })
            except Exception as exc:
                results.append({"id": file_id, "success": False, "message": str(exc)})
        conn.commit()
    return {
        "total": len(file_ids),
        "success": sum(1 for item in results if item.get("success")),
        "failed": sum(1 for item in results if not item.get("success")),
        "items": results,
    }


def _delete_youtube_download_materials_for_video(
    cursor,
    video_id,
    owner_user_id,
    video_row=None,
    deferred_file_records=None,
):
    patterns = (f'%%"videoId"%%{video_id}%%', f'%%"sourceVideoId"%%{video_id}%%')
    cursor.execute(f'''
    SELECT {_FILE_RECORD_COLUMNS} FROM file_records
    WHERE source_type = 'youtube_download' AND owner_user_id = %s
      AND (source_video_id = %s OR (source_video_id IS NULL AND (metadata ILIKE %s OR metadata ILIKE %s)))
    ORDER BY upload_time DESC, id DESC
    ''', (owner_user_id, video_id, *patterns))
    records = [dict(row) for row in cursor.fetchall()]

    deleted = []
    for record in records:
        if deferred_file_records is None:
            files = _delete_material_files(record)
        else:
            deferred_file_records.append(record)
            files = []
        deleted.append({
            "id": record.get("id"),
            "filename": record.get("filename"),
            "files": files,
        })
        cursor.execute(
            "DELETE FROM file_records WHERE id = %s AND owner_user_id = %s",
            (record.get("id"), owner_user_id),
        )

    downloaded_file_path = (video_row or {}).get("downloaded_file_path") or ""
    if downloaded_file_path and not any(str(_material_file_path(record)) == downloaded_file_path for record in records):
        extra_record = {
            "source_type": "youtube_download",
            "file_path": downloaded_file_path,
            "storage_key": downloaded_file_path,
        }
        if deferred_file_records is None:
            files = _delete_material_files(extra_record)
        else:
            deferred_file_records.append(extra_record)
            files = []
        deleted.append({
            "id": None,
            "filename": Path(downloaded_file_path).name,
            "files": files,
        })

    return deleted


def _sync_youtube_video_after_material_delete(cursor, deleted_record):
    source_type = deleted_record.get("source_type") or ""
    video_id = _material_source_video_id(deleted_record)
    owner_user_id = deleted_record.get("owner_user_id")
    if not video_id or source_type not in {"youtube_processed", "youtube_download"}:
        return None

    sync_result = {
        "videoId": video_id,
        "sourceType": source_type,
        "changed": False,
    }
    remaining = _find_latest_youtube_material(cursor, video_id, source_type, owner_user_id)
    remaining_path = str(_material_file_path(remaining)) if remaining else ""

    if source_type == "youtube_processed":
        sync_result.update(_sync_youtube_processed_state(cursor, video_id, owner_user_id))
        if not sync_result.get("analysisCleared"):
            sync_result.update(_clear_youtube_analysis_state(cursor, video_id, owner_user_id))
    elif source_type == "youtube_download":
        if remaining:
            cursor.execute('''
            UPDATE youtube_videos
            SET download_status = 1,
                downloaded_file_path = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE video_id = %s AND owner_user_id = %s
            ''', (remaining_path, video_id, owner_user_id))
            sync_result.update({
                "changed": cursor.rowcount > 0,
                "downloadStatus": 1,
                "downloadedFilePath": remaining_path,
            })
        else:
            cursor.execute('''
            UPDATE youtube_videos
            SET download_status = 0,
                downloaded_file_path = '',
                updated_at = CURRENT_TIMESTAMP
            WHERE video_id = %s AND owner_user_id = %s
            ''', (video_id, owner_user_id))
            sync_result.update({
                "changed": cursor.rowcount > 0,
                "downloadStatus": 0,
                "downloadedFilePath": "",
            })

    cursor.execute(
        "SELECT * FROM youtube_videos WHERE video_id = %s AND owner_user_id = %s",
        (video_id, owner_user_id),
    )
    row = cursor.fetchone()
    if row:
        sync_result["video"] = _row_to_youtube_video(row)
    return sync_result


def verify_youtube_file_consistency(owner_user_id):
    init_database_tables()
    summary = {
        "checkedVideos": 0,
        "fixedDownloadStatus": 0,
        "fixedProcessStatus": 0,
        "removedMaterialRecords": 0,
        "issues": [],
    }
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()

        cursor.execute(f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE owner_user_id = %s", (owner_user_id,))
        for row in cursor.fetchall():
            record = dict(row)
            source_type = record.get("source_type") or ""
            if source_type not in {"youtube_download", "youtube_processed"}:
                continue
            path = _material_file_path(record)
            if path and path.exists():
                continue
            cursor.execute(
                "DELETE FROM file_records WHERE id = %s AND owner_user_id = %s",
                (record.get("id"), owner_user_id),
            )
            summary["removedMaterialRecords"] += 1
            summary["issues"].append({
                "type": "missing_material_file",
                "materialId": record.get("id"),
                "sourceType": source_type,
                "videoId": _material_source_video_id(record),
                "path": str(path) if path else "",
            })
            _sync_youtube_video_after_material_delete(cursor, record)

        cursor.execute("SELECT * FROM youtube_videos WHERE owner_user_id = %s", (owner_user_id,))
        for row in cursor.fetchall():
            video = dict(row)
            video_id = video.get("video_id") or ""
            summary["checkedVideos"] += 1

            downloaded_file = video.get("downloaded_file_path") or ""
            if int(video.get("download_status") or 0) == 1 and downloaded_file:
                if not Path(downloaded_file).is_file():
                    remaining = _find_latest_youtube_material(
                        cursor, video_id, "youtube_download", owner_user_id
                    )
                    if remaining:
                        remaining_path = str(_material_file_path(remaining) or "")
                        cursor.execute('''
                        UPDATE youtube_videos
                        SET downloaded_file_path = %s, updated_at = CURRENT_TIMESTAMP
                        WHERE video_id = %s AND owner_user_id = %s
                        ''', (remaining_path, video_id, owner_user_id))
                    else:
                        cursor.execute('''
                        UPDATE youtube_videos
                        SET download_status = 0,
                            downloaded_file_path = '',
                            updated_at = CURRENT_TIMESTAMP
                        WHERE video_id = %s AND owner_user_id = %s
                        ''', (video_id, owner_user_id))
                        summary["fixedDownloadStatus"] += 1
                    summary["issues"].append({
                        "type": "missing_downloaded_file",
                        "videoId": video_id,
                        "path": downloaded_file,
                    })

            processed_file = video.get("processed_file_path") or ""
            if int(video.get("translate_status") or 0) in {1, 2} and processed_file:
                if not Path(processed_file).is_file():
                    remaining = _find_latest_youtube_material(
                        cursor, video_id, "youtube_processed", owner_user_id
                    )
                    if remaining:
                        remaining_path = str(_material_file_path(remaining) or "")
                        cursor.execute('''
                        UPDATE youtube_videos
                        SET processed_file_path = %s, updated_at = CURRENT_TIMESTAMP
                        WHERE video_id = %s AND owner_user_id = %s
                        ''', (remaining_path, video_id, owner_user_id))
                    else:
                        cursor.execute('''
                        UPDATE youtube_videos
                        SET translate_status = 0,
                            publish_status = 0,
                            processed_file_path = '',
                            analysis_status = 0,
                            analysis_result = '',
                            publish_draft = '',
                            analysis_updated_at = NULL,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE video_id = %s AND owner_user_id = %s
                        ''', (video_id, owner_user_id))
                        summary["fixedProcessStatus"] += 1
                    summary["issues"].append({
                        "type": "missing_processed_file",
                        "videoId": video_id,
                        "path": processed_file,
                    })

        conn.commit()
    return summary


def _format_duration_label(seconds):
    seconds = int(round(float(seconds or 0)))
    if seconds <= 0:
        return ""
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minute:02d}:{second:02d}"
    return f"{minute}:{second:02d}"


def _material_duration(record, source_video=None, probe_missing=True):
    metadata = record.get("metadata") or {}
    duration = record.get("duration") or metadata.get("duration") or (source_video or {}).get("duration") or ""
    duration_seconds = float(record.get("duration_seconds") or 0)
    if duration:
        return duration, duration_seconds
    if not probe_missing:
        return "", 0

    file_path = _material_file_path(record)
    if not file_path or not file_path.is_file():
        return "", 0

    try:
        duration_seconds = _get_media_duration_seconds(file_path)
    except Exception:
        duration_seconds = 0
    return _format_duration_label(duration_seconds), duration_seconds


def _row_to_material(row, *, source_video=None, cursor=None):
    item = dict(row)
    item["upload_time"] = _material_datetime_text(item.get("upload_time"))
    metadata = _material_metadata(item)
    if not item.get("asset_id"):
        item["asset_id"] = ""
    item["uuid"] = item.get("asset_id") or ""
    item["storage_key"] = item.get("storage_key") or item.get("file_path") or ""
    item["storage_backend"] = item.get("storage_backend") or "local"
    item["source_type"] = item.get("source_type") or "manual_upload"
    item["source_video_id"] = item.get("source_video_id") or ""
    item["status"] = item.get("status") or "ready"
    item["metadata"] = metadata
    if source_video is None and item["source_video_id"]:
        try:
            source_video = _get_youtube_video_record(
                item["source_video_id"],
                item.get("owner_user_id"),
                cursor=cursor,
            )
        except Exception:
            source_video = None

    display_title = metadata.get("title") or (source_video or {}).get("title") or item.get("original_filename") or item.get("filename") or ""
    display_url = metadata.get("url") or (source_video or {}).get("url") or ""
    display_channel = metadata.get("channel") or (source_video or {}).get("channel") or ""
    display_subscribers = metadata.get("subscribers") or (source_video or {}).get("subscribers") or ""
    display_published_at = metadata.get("publishedAt") or (source_video or {}).get("publishedAt") or ""
    video_id = metadata.get("videoId") or item.get("source_video_id") or (source_video or {}).get("id") or ""
    display_thumbnail = metadata.get("thumbnail") or (source_video or {}).get("thumbnail") or _youtube_thumbnail_url(video_id)
    local_thumbnail_path = _local_youtube_thumbnail_path(video_id, item.get("file_path"), metadata)
    duration_label, duration_seconds = _material_duration(item, source_video)
    inferred_language = _infer_subtitle_language_from_filename(item.get("filename")) if item["source_type"] == "youtube_processed" else ""
    subtitle_language = metadata.get("subtitleLanguage") or inferred_language
    language_meta = None
    if subtitle_language:
        subtitle_language, language_meta = _subtitle_language_meta(subtitle_language)

    item["displayTitle"] = display_title
    item["displayUrl"] = display_url
    item["displayChannel"] = display_channel
    item["displaySubscribers"] = _format_subscribers_w(display_subscribers) if display_subscribers else ""
    item["displayPublishedAt"] = display_published_at
    item["displayThumbnail"] = display_thumbnail
    item["localThumbnailPath"] = local_thumbnail_path
    item["duration"] = duration_label
    item["durationSeconds"] = round(float(duration_seconds or 0), 2)
    item["processVersion"] = metadata.get("processVersion") or "translation_v1"
    item["processType"] = "字幕处理/信息烧录" if item["source_type"] == "youtube_processed" else "原视频下载"
    item["subtitleLanguage"] = subtitle_language or ""
    item["subtitleLanguageLabel"] = metadata.get("subtitleLanguageLabel") or (language_meta or {}).get("label") or ""
    item["analysisStatus"] = int((source_video or {}).get("analysisStatus") or 0)
    item["analysisResult"] = {}
    item["publishDraft"] = {}
    if item["source_type"] == "youtube_processed" and video_id:
        try:
            analysis = get_youtube_video_analysis(video_id, item.get("owner_user_id"))
            item["analysisResult"] = analysis.get("result") or {}
            item["publishDraft"] = analysis.get("draft") or {}
        except Exception:
            item["analysisResult"] = {}
            item["publishDraft"] = {}
    return item


def _row_to_material_fast(row, source_video=None, analysis=None, workflow_job=None):
    item = dict(row)
    item["upload_time"] = _material_datetime_text(item.get("upload_time"))
    metadata = _material_metadata(item)
    if not item.get("asset_id"):
        item["asset_id"] = ""
    item["uuid"] = item.get("asset_id") or ""
    item["storage_key"] = item.get("storage_key") or item.get("file_path") or ""
    item["storage_backend"] = item.get("storage_backend") or "local"
    item["source_type"] = item.get("source_type") or "manual_upload"
    item["source_video_id"] = item.get("source_video_id") or metadata.get("videoId") or ""
    item["status"] = item.get("status") or "ready"
    item["metadata"] = metadata

    video = source_video or {}
    display_title = metadata.get("title") or video.get("title") or item.get("original_filename") or item.get("filename") or ""
    display_url = metadata.get("url") or video.get("url") or ""
    display_channel = metadata.get("channel") or video.get("channel") or ""
    display_subscribers = metadata.get("subscribers") or video.get("subscribers") or ""
    display_published_at = metadata.get("publishedAt") or video.get("publishedAt") or ""
    video_id = metadata.get("videoId") or item.get("source_video_id") or video.get("id") or ""
    display_thumbnail = metadata.get("thumbnail") or video.get("thumbnail") or _youtube_thumbnail_url(video_id)
    local_thumbnail_path = _local_youtube_thumbnail_path(video_id, item.get("file_path"), metadata)
    duration_label, duration_seconds = _material_duration(item, video, probe_missing=False)
    inferred_language = _infer_subtitle_language_from_filename(item.get("filename")) if item["source_type"] == "youtube_processed" else ""
    subtitle_language = metadata.get("subtitleLanguage") or inferred_language
    language_meta = None
    if subtitle_language:
        subtitle_language, language_meta = _subtitle_language_meta(subtitle_language)

    item["displayTitle"] = display_title
    item["displayUrl"] = display_url
    item["displayChannel"] = display_channel
    item["displaySubscribers"] = _format_subscribers_w(display_subscribers) if display_subscribers else ""
    item["displayPublishedAt"] = display_published_at
    item["displayThumbnail"] = display_thumbnail
    item["localThumbnailPath"] = local_thumbnail_path
    item["duration"] = duration_label
    item["durationSeconds"] = round(float(duration_seconds or 0), 2)
    item["processVersion"] = metadata.get("processVersion") or "translation_v1"
    item["processType"] = "字幕处理/信息烧录" if item["source_type"] == "youtube_processed" else "原视频下载"
    item["subtitleLanguage"] = subtitle_language or ""
    item["subtitleLanguageLabel"] = metadata.get("subtitleLanguageLabel") or (language_meta or {}).get("label") or ""
    item["analysisStatus"] = int(video.get("analysisStatus") or 0)
    item["analysisResult"] = (analysis or {}).get("result") or {}
    item["publishDraft"] = (analysis or {}).get("draft") or {}
    item["groupId"] = video.get("groupId")
    item["groupName"] = video.get("groupName") or ""
    item["groupIsDefault"] = bool(video.get("groupIsDefault"))
    item["sourceMissing"] = bool(
        item.get("source_type") in {"youtube_processed", "youtube_download"}
        and source_video is None
    )
    return _attach_workflow_job_to_material(item, workflow_job)


def _material_where(params, owner_user_id):
    where = ["owner_user_id = %s"]
    values = [owner_user_id]
    if _exclude_purged_materials(params):
        where.append("COALESCE(NULLIF(status, ''), 'ready') != 'purged'")
    source_type = str(params.get("sourceType") or params.get("source_type") or "").strip()
    video_ids = _split_request_values(params.get("videoIds") or params.get("ids"))
    if source_type == "other":
        where.append("(source_type IS NULL OR source_type NOT IN ('youtube_processed', 'youtube_download'))")
    elif source_type:
        where.append("source_type = %s")
        values.append(source_type)
    if video_ids:
        metadata_conditions = []
        for video_id in video_ids:
            metadata_conditions.extend([
                f'%"videoId": "{video_id}"%',
                f'%"videoId":"{video_id}"%',
                f'%"sourceVideoId": "{video_id}"%',
                f'%"sourceVideoId":"{video_id}"%',
            ])
        where.append(
            f"(source_video_id IN ({_sql_placeholders(video_ids)})"
            f" OR metadata ILIKE {' OR metadata ILIKE '.join('%s' for _ in metadata_conditions)})"
        )
        values.extend(video_ids + metadata_conditions)

    keyword = str(params.get("keyword") or "").strip()
    if keyword:
        like = f"%{keyword}%"
        where.append("""(
            filename ILIKE %s OR original_filename ILIKE %s OR file_path ILIKE %s OR
            storage_key ILIKE %s OR source_video_id ILIKE %s OR metadata ILIKE %s
        )""")
        values.extend([like, like, like, like, like, like])

    group_id = params.get("groupId") or params.get("group_id")
    if group_id not in (None, ""):
        try:
            normalized_group_id = int(group_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("groupId 必须是整数") from exc
        where.append('''EXISTS (
            SELECT 1 FROM youtube_videos source_video
            WHERE source_video.video_id = file_records.source_video_id
              AND source_video.owner_user_id = file_records.owner_user_id
              AND source_video.group_id = %s
        )''')
        values.append(normalized_group_id)

    return (" WHERE " + " AND ".join(where)) if where else "", values


def _exclude_purged_materials(params):
    value = (params or {}).get("excludePurged") or (params or {}).get("exclude_purged") or ""
    return str(value).strip().lower() in {"1", "true", "yes"}


def _material_order_sql(params):
    source_type = str((params or {}).get("sourceType") or (params or {}).get("source_type") or "").strip()
    sort = str((params or {}).get("sort") or "").strip().lower()
    if source_type != "youtube_processed" or sort != "publishstatus":
        return "upload_time DESC, id DESC"
    return """
    CASE
        WHEN EXISTS (
            SELECT 1
            FROM published_youtube_materials AS scheduled_record
            INNER JOIN scheduled_publish_tasks AS scheduled_task
                ON scheduled_task.id = scheduled_record.publish_task_id
               AND scheduled_task.owner_user_id = scheduled_record.owner_user_id
            INNER JOIN scheduled_publish_targets AS scheduled_target
                ON scheduled_target.task_id = scheduled_task.id
               AND scheduled_target.platform_type = scheduled_record.platform_type
            WHERE scheduled_record.video_id = file_records.source_video_id
              AND scheduled_record.owner_user_id = file_records.owner_user_id
              AND scheduled_record.deleted_at IS NULL
              AND scheduled_record.invalidated_at IS NULL
              AND scheduled_task.status IN ('scheduled', 'queued', 'running', 'waiting_existing')
              AND scheduled_target.status IN ('queued', 'running', 'waiting_existing')
        ) THEN 1
        WHEN EXISTS (
            SELECT 1
            FROM published_youtube_materials AS published_record
            WHERE published_record.video_id = file_records.source_video_id
              AND published_record.owner_user_id = file_records.owner_user_id
              AND published_record.deleted_at IS NULL
              AND published_record.invalidated_at IS NULL
              AND COALESCE(NULLIF(published_record.status, ''), 'confirmed') IN ('confirmed', 'reused')
        ) THEN 2
        ELSE 0
    END ASC,
    upload_time DESC,
    id DESC
    """


def _material_summary(cursor, owner_user_id, keyword="", exclude_purged=False):
    where = "WHERE owner_user_id = %s"
    values = [owner_user_id]
    if exclude_purged:
        where += " AND COALESCE(NULLIF(status, ''), 'ready') != 'purged'"
    if keyword:
        like = f"%{keyword}%"
        where += """ AND (
            filename ILIKE %s OR original_filename ILIKE %s OR file_path ILIKE %s OR
            storage_key ILIKE %s OR source_video_id ILIKE %s OR metadata ILIKE %s
        )"""
        values.extend([like, like, like, like, like, like])
    cursor.execute(f'''
    SELECT
        COUNT(*) AS total,
        SUM(CASE WHEN source_type = 'youtube_processed' THEN 1 ELSE 0 END) AS processed,
        SUM(CASE WHEN source_type = 'youtube_download' THEN 1 ELSE 0 END) AS downloaded,
        SUM(CASE WHEN lower(filename) ILIKE '%%.mp4'
                  OR lower(filename) ILIKE '%%.avi'
                  OR lower(filename) ILIKE '%%.mov'
                  OR lower(filename) ILIKE '%%.wmv'
                  OR lower(filename) ILIKE '%%.flv'
                  OR lower(filename) ILIKE '%%.mkv'
                 THEN 1 ELSE 0 END) AS videos,
        SUM(CASE WHEN lower(filename) ILIKE '%%.jpg'
                  OR lower(filename) ILIKE '%%.jpeg'
                  OR lower(filename) ILIKE '%%.png'
                  OR lower(filename) ILIKE '%%.gif'
                  OR lower(filename) ILIKE '%%.bmp'
                  OR lower(filename) ILIKE '%%.webp'
                 THEN 1 ELSE 0 END) AS images,
        SUM(CASE WHEN source_type IS NULL OR source_type NOT IN ('youtube_processed', 'youtube_download') THEN 1 ELSE 0 END) AS other
    FROM file_records
    {where}
    ''', values)
    row = cursor.fetchone()
    return {
        "total": int(row["total"] or 0) if row else 0,
        "processed": int(row["processed"] or 0) if row else 0,
        "downloaded": int(row["downloaded"] or 0) if row else 0,
        "videos": int(row["videos"] or 0) if row else 0,
        "images": int(row["images"] or 0) if row else 0,
        "other": int(row["other"] or 0) if row else 0,
    }


def list_material_records(params=None, owner_user_id=None):
    if owner_user_id is None:
        raise PermissionError("登录用户不能为空")
    init_youtube_video_table()
    params = params or {}
    page = _parse_positive_int(params.get("page"), 1, 1, 100000)
    page_size = _parse_positive_int(params.get("pageSize"), 20, 1, 100)
    offset = (page - 1) * page_size
    exclude_purged = _exclude_purged_materials(params)
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        where_sql, values = _material_where(params, owner_user_id)
        cursor.execute(f"SELECT COUNT(*) AS total FROM file_records{where_sql}", values)
        total = int((cursor.fetchone() or {})["total"] or 0)
        cursor.execute(f'''
        SELECT {_FILE_RECORD_COLUMNS} FROM file_records
        {where_sql}
        ORDER BY {_material_order_sql(params)}
        LIMIT %s OFFSET %s
        ''', values + [page_size, offset])
        rows = cursor.fetchall()
        raw_items = [dict(row) for row in rows]
        video_ids = _clean_unique_list(_material_source_video_id(record) for record in raw_items)

        videos_by_id = {}
        analysis_by_id = {}
        if video_ids:
            cursor.execute(f'''
            SELECT youtube_videos.*,
                   (SELECT name FROM youtube_video_groups WHERE id = youtube_videos.group_id) AS group_name,
                   COALESCE((SELECT is_default FROM youtube_video_groups WHERE id = youtube_videos.group_id), 0) AS group_is_default
            FROM youtube_videos
            WHERE owner_user_id = %s AND video_id IN ({_sql_placeholders(video_ids)})
            ''', [owner_user_id, *video_ids])
            for video_row in cursor.fetchall():
                video = _row_to_youtube_video(video_row)
                videos_by_id[video.get("id")] = video
                analysis_by_id[video.get("id")] = {
                    "result": video.get("analysisResult") or {},
                    "draft": video.get("publishDraft") or {},
                }

        jobs_by_video, jobs_by_video_version = _latest_workflow_jobs_for_videos(cursor, video_ids, owner_user_id)
        items = []
        for row in rows:
            record = dict(row)
            video_id = _material_source_video_id(record)
            source_video = videos_by_id.get(video_id)
            material = _row_to_material_fast(
                row,
                source_video=source_video,
                analysis=analysis_by_id.get(video_id),
            )
            workflow_job = _material_workflow_job(material, jobs_by_video, jobs_by_video_version)
            items.append(_attach_workflow_job_to_material(material, workflow_job))

        return {
            "items": items,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "summary": _material_summary(cursor, owner_user_id, str(params.get("keyword") or "").strip(), exclude_purged),
        }


def _row_to_published_material(row):
    item = dict(row)
    try:
        metadata = json.loads(item.get("metadata") or "{}")
    except (TypeError, ValueError):
        metadata = {}
    return {
        "id": item.get("id"),
        "videoId": item.get("video_id") or "",
        "sourceUrl": item.get("source_url") or "",
        "title": item.get("title") or "",
        "platform": item.get("platform") or "",
        "platformType": int(item.get("platform_type") or 0),
        "assetId": item.get("asset_id") or "",
        "accountCount": int(item.get("account_count") or 0),
        "accountFile": item.get("account_file") or "",
        "materialId": item.get("material_id"),
        "filename": item.get("filename") or "",
        "filesize": float(item.get("filesize") or 0),
        "thumbnail": item.get("thumbnail") or "",
        "channel": item.get("channel") or "",
        "subscribers": item.get("subscribers") or "",
        "sourcePublishedAt": item.get("source_published_at") or "",
        "publishTitle": item.get("publish_title") or "",
        "metadata": metadata,
        "publishTaskId": item.get("publish_task_id") or "",
        "status": item.get("status") or "confirmed",
        "message": item.get("message") or "",
        "durationMs": int(item.get("duration_ms") or 0),
        "accountName": item.get("account_name") or "",
        "accountId": item.get("account_id"),
        "platformWorkId": item.get("platform_work_id") or "",
        "platformWorkUrl": item.get("platform_work_url") or "",
        "deletedAt": item.get("deleted_at") or "",
        "updatedAt": item.get("updated_at") or item.get("published_at") or item.get("created_at") or "",
        "publishedAt": item.get("published_at") or item.get("created_at") or "",
        "createdAt": item.get("created_at") or "",
        "retryOfTaskId": item.get("retry_of_task_id") or "",
        "retryOfRecordId": item.get("retry_of_record_id"),
        "retrySource": item.get("retry_source") or "",
    }


def list_published_youtube_materials(limit=50, record_scope="active", owner_user_id=None):
    init_database_tables()
    limit = max(1, min(int(limit or 50), 200))
    scope = str(record_scope or "active").strip().lower()
    if scope not in {"active", "archived", "all"}:
        raise ValueError("recordScope 必须是 active、archived 或 all")
    where_sql = {
        "active": "record.deleted_at IS NULL AND COALESCE(NULLIF(record.status, ''), 'confirmed') IN ('confirmed', 'reused')",
        "archived": "record.deleted_at IS NOT NULL",
        "all": "1 = 1",
    }[scope]
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        if owner_user_id is not None:
            _reconcile_superseded_publish_records(cursor, owner_user_id)
            conn.commit()
        owner_clause = " AND record.owner_user_id = %s" if owner_user_id is not None else ""
        values = [owner_user_id, limit] if owner_user_id is not None else [limit]
        cursor.execute(f'''
        SELECT record.*, material.asset_id
        FROM published_youtube_materials record
        LEFT JOIN file_records material ON material.id = record.material_id
        WHERE {where_sql}{owner_clause}
        ORDER BY COALESCE(record.published_at, record.updated_at, record.created_at) DESC, record.id DESC
        LIMIT %s
        ''', values)
        return [_row_to_published_material(row) for row in cursor.fetchall()]


def _published_youtube_identity_sets(cursor, owner_user_id):
    cursor.execute('''
    SELECT video_id, source_url FROM published_youtube_materials
    WHERE deleted_at IS NULL
      AND owner_user_id = %s
      AND COALESCE(NULLIF(status, ''), 'confirmed') IN ('confirmed', 'reused')
    ''', (owner_user_id,))
    published_ids = set()
    published_urls = set()
    for row in cursor.fetchall():
        video_id = row["video_id"] or ""
        source_url = row["source_url"] or ""
        extracted_id = _extract_youtube_video_id(source_url)
        if video_id:
            published_ids.add(video_id)
        if extracted_id:
            published_ids.add(extracted_id)
        canonical_url = _canonical_youtube_url(source_url, video_id or extracted_id)
        if canonical_url:
            published_urls.add(canonical_url)
    return published_ids, published_urls


def _archive_published_material(
    cursor,
    material,
    video,
    platform_name,
    published_at,
    publish_title="",
    account_count=0,
    platform_type=0,
    account_file="",
    publish_task_id="",
    status="confirmed",
    message="",
    duration_ms=0,
    account_name="",
    retry_of_task_id="",
    retry_of_record_id=None,
    retry_source="",
    account_id=None,
    platform_work_id="",
    platform_work_url="",
):
    owner_user_id = material.get("owner_user_id") or material.get("ownerUserId") or (video or {}).get("ownerUserId")
    if not owner_user_id:
        raise PermissionError("发布记录缺少素材所有者")
    video_id = material.get("source_video_id") or _material_source_video_id(material) or (video or {}).get("id") or ""
    source_url = _canonical_youtube_url((video or {}).get("url") or material.get("displayUrl") or "", video_id)
    title = (video or {}).get("title") or material.get("displayTitle") or material.get("original_filename") or material.get("filename") or ""
    metadata = {
        "materialMetadata": material.get("metadata") or {},
        "sourceVideo": video or {},
        "archivedFrom": "publish_record",
        "publishTaskId": publish_task_id or "",
    }

    now = _now_iso()
    cursor.execute(
        """
        UPDATE published_youtube_materials
        SET deleted_at = %s, updated_at = %s
        WHERE video_id = %s AND owner_user_id = %s AND platform_type = %s
          AND deleted_at IS NULL AND invalidated_at IS NULL
          AND status IN ('failed', 'timeout')
        """,
        (now, now, video_id, owner_user_id, int(platform_type or 0)),
    )

    def _assert_record_claimable(existing):
        # Lightweight archive fakes and very old rows may omit the status field;
        # 数据库记录必须带当前交付状态；测试替身可能省略该字段。
        if "status" not in existing:
            return
        existing_task_id = str(existing.get("publish_task_id") or "")
        existing_status = str(existing.get("status") or "confirmed")
        same_task = bool(publish_task_id) and existing_task_id == str(publish_task_id)
        retry_context = bool(retry_source or retry_of_record_id or retry_of_task_id)
        retryable_existing = existing_status == "failed" and retry_context
        if same_task or retryable_existing:
            return
        if existing_status == "unknown":
            message = (
                f"该视频此前已提交到{platform_name or platform_type}，但最终发布结果尚待核验。"
                "请先到平台作品管理页确认；为避免重复投稿，系统不会再次提交。"
            )
        elif existing_status in {"pending", "running"}:
            message = f"该视频正在发布到{platform_name or platform_type}，不能重复提交。"
        else:
            message = f"该视频已发布到{platform_name or platform_type}，不能重复发布。"
        raise WorkflowConflictError(
            message,
            "VF-PUBLISH-DUPLICATE-PLATFORM",
            "PUBLISH_DUPLICATE_PLATFORM",
            {
                "videoId": video_id,
                "platformType": int(platform_type or 0),
                "recordId": existing.get("id"),
                "publishTaskId": existing_task_id,
                "status": existing_status,
            },
        )

    cursor.execute(
        """
        SELECT id, publish_task_id, status FROM published_youtube_materials
        WHERE video_id = %s AND owner_user_id = %s
          AND platform_type = %s
          AND deleted_at IS NULL AND invalidated_at IS NULL
        ORDER BY CASE WHEN publish_task_id = %s THEN 0 ELSE 1 END, id DESC
        LIMIT 1
        """,
        (video_id, owner_user_id, int(platform_type or 0), publish_task_id or ""),
    )
    existing = cursor.fetchone()
    if existing and _should_archive_failed_publish_record(existing.get("status")):
        cursor.execute(
            "UPDATE published_youtube_materials SET deleted_at = %s, updated_at = %s WHERE id = %s",
            (_now_iso(), _now_iso(), existing["id"]),
        )
        existing = None
    if existing:
        _assert_record_claimable(existing)
        cursor.execute('''
        UPDATE published_youtube_materials
        SET source_url = %s,
            title = %s,
            platform = %s,
            account_file = %s,
            account_count = %s,
            account_name = %s,
            account_id = %s,
            platform_work_id = COALESCE(NULLIF(%s, ''), platform_work_id),
            platform_work_url = COALESCE(NULLIF(%s, ''), platform_work_url),
            material_id = %s,
            filename = %s,
            file_path = %s,
            filesize = %s,
            thumbnail = %s,
            channel = %s,
            subscribers = %s,
            source_published_at = %s,
            publish_title = %s,
            metadata = %s,
            publish_task_id = %s,
            status = %s,
            message = %s,
            duration_ms = %s,
            retry_of_task_id = %s,
            retry_of_record_id = %s,
            retry_source = %s,
            published_at = CASE WHEN %s = 'confirmed' THEN %s ELSE published_at END,
            updated_at = %s,
            deleted_at = NULL
        WHERE id = %s AND owner_user_id = %s
        ''', (
            source_url,
            title,
            platform_name or "",
            account_file or "",
            int(account_count or 0),
            account_name or "",
            account_id,
            platform_work_id or "",
            platform_work_url or "",
            material.get("id"),
            material.get("filename") or "",
            str(_material_file_path(material) or material.get("file_path") or ""),
            float(material.get("filesize") or 0),
            material.get("displayThumbnail") or (video or {}).get("thumbnail") or "",
            material.get("displayChannel") or (video or {}).get("channel") or "",
            material.get("displaySubscribers") or (video or {}).get("subscribers") or "",
            material.get("displayPublishedAt") or (video or {}).get("publishedAt") or "",
            publish_title or "",
            json.dumps(metadata, ensure_ascii=False, default=str),
            publish_task_id or "",
            status or "confirmed",
            message or "",
            int(duration_ms or 0),
            retry_of_task_id or "",
            retry_of_record_id,
            retry_source or "",
            status or "confirmed",
            published_at,
            published_at,
            existing["id"],
            owner_user_id,
        ))
        return existing["id"]
    cursor.execute('''
    INSERT INTO published_youtube_materials (
        owner_user_id, video_id, source_url, title, platform, platform_type, account_file, account_count, material_id,
        filename, file_path, filesize, thumbnail, channel, subscribers,
        source_published_at, publish_title, metadata, published_at,
        publish_task_id, status, message, duration_ms, account_name, updated_at,
        retry_of_task_id, retry_of_record_id, retry_source, account_id, platform_work_id, platform_work_url
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (owner_user_id, video_id, platform_type, COALESCE(account_id, 0))
    WHERE video_id IS NOT NULL AND video_id != ''
      AND platform_type IS NOT NULL AND platform_type != 0
      AND deleted_at IS NULL AND invalidated_at IS NULL
    DO UPDATE SET updated_at = published_youtube_materials.updated_at
    RETURNING id, publish_task_id, status
    ''', (
        owner_user_id,
        video_id,
        source_url,
        title,
        platform_name or "",
        int(platform_type or 0),
        account_file or "",
        int(account_count or 0),
        material.get("id"),
        material.get("filename") or "",
        str(_material_file_path(material) or material.get("file_path") or ""),
        float(material.get("filesize") or 0),
        material.get("displayThumbnail") or (video or {}).get("thumbnail") or "",
        material.get("displayChannel") or (video or {}).get("channel") or "",
        material.get("displaySubscribers") or (video or {}).get("subscribers") or "",
        material.get("displayPublishedAt") or (video or {}).get("publishedAt") or "",
        publish_title or "",
        json.dumps(metadata, ensure_ascii=False, default=str),
        published_at if (status or "confirmed") == "confirmed" else None,
        publish_task_id or "",
        status or "confirmed",
        message or "",
        int(duration_ms or 0),
        account_name or "",
        published_at,
        retry_of_task_id or "",
        retry_of_record_id,
        retry_source or "",
        account_id,
        platform_work_id or None,
        platform_work_url or "",
    ))
    claimed = cursor.fetchone()
    if isinstance(claimed, (tuple, list)):
        return claimed[0]
    _assert_record_claimable(claimed)
    return claimed["id"]


def register_material(
    source_file,
    *,
    owner_user_id,
    original_filename=None,
    source_type="manual_upload",
    source_video_id="",
    metadata=None,
    copy_to_library=False,
):
    init_database_tables()
    asset_id = uuid.uuid4().hex
    source_path = Path(source_file)
    if copy_to_library:
        target_dir = _ensure_dir(Path(BASE_DIR / "videoFile" / str(int(owner_user_id))))
        suffix = source_path.suffix or ".mp4"
        stored_filename = f"{asset_id}{suffix}"
        storage_key = f"{int(owner_user_id)}/{stored_filename}"
        stored_path = target_dir / stored_filename
        shutil.copy2(source_path, stored_path)
        file_path_value = storage_key
    else:
        stored_path = source_path
        file_path_value = str(source_path)

    metadata_payload = metadata or {}
    duration_seconds = 0
    duration_label = metadata_payload.get("duration") or ""
    if source_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv", ".wmv"}:
        try:
            duration_seconds = _get_media_duration_seconds(stored_path)
            duration_label = duration_label or _format_duration_label(duration_seconds)
        except Exception:
            duration_seconds = 0
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE owner_user_id = %s AND (file_path = %s OR storage_key = %s)",
            (owner_user_id, file_path_value, file_path_value),
        )
        existing = cursor.fetchone()
        if existing:
            return _row_to_material(existing, cursor=cursor)
        cursor.execute('''
        INSERT INTO file_records (
            asset_id, filename, original_filename, filesize, file_path, storage_key,
            storage_backend, source_type, source_video_id, status, duration, duration_seconds, metadata, owner_user_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        ''', (
            asset_id,
            source_path.name,
            original_filename or source_path.name,
            round(float(stored_path.stat().st_size) / (1024 * 1024), 2),
            file_path_value,
            file_path_value,
            "local",
            source_type,
            source_video_id or "",
            "ready",
            duration_label,
            round(float(duration_seconds or 0), 2),
            json.dumps(metadata_payload, ensure_ascii=False),
            owner_user_id,
        ))
        conn.commit()
        file_record_id = cursor.fetchone()[0]
        cursor.execute(f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE id = %s AND owner_user_id = %s", (file_record_id, owner_user_id))
        return _row_to_material(cursor.fetchone(), cursor=cursor)


def _youtube_material_metadata(job, stage, file_path):
    target_language, language_meta = _subtitle_language_meta(job.get("subtitleLanguage"))
    thumbnail_path = _local_youtube_thumbnail_path(job.get("videoId"), file_path)
    cover_intro = job.get("coverIntro") if isinstance(job.get("coverIntro"), dict) else {}
    return {
        "stage": stage,
        "videoId": job.get("videoId") or "",
        "url": job.get("url") or "",
        "title": job.get("title") or "",
        "channel": job.get("channel") or "",
        "subscribers": job.get("subscribers") or "",
        "publishedAt": job.get("publishedAt") or "",
        "processVersion": job.get("processVersion") or "translation_v1",
        "subtitleLanguage": target_language,
        "subtitleLanguageLabel": language_meta["label"],
        "subtitleSize": _normalize_subtitle_size(job.get("subtitleSize")),
        "translatorLabel": _normalize_translator_label(job.get("translatorLabel")),
        "thumbnailPath": thumbnail_path,
        "coverTitleApplied": cover_intro.get("title") or "",
        "coverSignatureApplied": cover_intro.get("signature") or "Vidferry",
        "coverIntro": cover_intro,
        "watermarkEnabled": bool(job.get("watermarkEnabled")),
        "watermarkText": (
            _normalize_watermark_text(job.get("watermarkText")) or DEFAULT_WATERMARK_TEXT
            if job.get("watermarkEnabled") else ""
        ),
    }


def _save_processed_video_to_material(file_path, job=None):
    job = job or {}
    material = register_material(
        file_path,
        owner_user_id=job.get("ownerUserId"),
        source_type="youtube_processed",
        source_video_id=job.get("videoId") or "",
        metadata=_youtube_material_metadata(job, "processed", file_path),
        copy_to_library=True,
    )
    video_id = job.get("videoId") or ""
    process_version = job.get("processVersion") or "translation_v1"
    if video_id:
        with _db_connect() as conn:
            conn.row_factory = True
            cursor = conn.cursor()
            replaced = _delete_replaced_processed_materials(
                cursor,
                video_id,
                process_version,
                material.get("id"),
                job.get("ownerUserId"),
            )
            sync_result = _sync_youtube_processed_state(cursor, video_id, job.get("ownerUserId"))
            conn.commit()
        material["replacedMaterials"] = replaced
        material["sync"] = sync_result
    return material


def _register_downloaded_video_material(file_path, job=None):
    job = job or {}
    return register_material(
        file_path,
        owner_user_id=job.get("ownerUserId"),
        source_type="youtube_download",
        source_video_id=job.get("videoId") or "",
        metadata=_youtube_material_metadata(job, "downloaded", file_path),
        copy_to_library=False,
    )


def _validate_publish_processed_files(file_list, owner_user_id=None):
    if not file_list:
        raise ValueError("文件列表不能为空")

    references = [str(item or "").strip() for item in file_list if str(item or "").strip()]
    if len(references) != len(file_list):
        raise ValueError("文件列表包含无效素材")

    if len(references) != 1:
        raise ValueError("发布中心每次只能选择一个处理后视频")
    if owner_user_id is None:
        owner_user_id = _current_account_owner_id()
    if not owner_user_id:
        raise PermissionError("发布素材校验缺少当前用户身份")

    materials = []
    init_database_tables()
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        normalized_paths = []
        for file_reference in references:
            lookup_values = _material_file_lookup_values(file_reference)
            cursor.execute(
                f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE owner_user_id = %s AND (asset_id = %s OR file_path = ANY(%s) OR storage_key = ANY(%s))",
                (owner_user_id, file_reference, lookup_values, lookup_values),
            )
            record = cursor.fetchone()
            if not record:
                raise ValueError("发布素材不存在或不属于当前用户")
            material = _row_to_material(record, cursor=cursor)
            if material.get("source_type") != "youtube_processed":
                raise ValueError("发布中心只支持处理后视频，请先完成字幕处理和兼容转码。")
            resolved_path = _material_file_path(material)
            if not resolved_path or not resolved_path.is_file():
                raise ValueError("处理后视频文件不存在")
            normalized_paths.append(str(resolved_path))
            materials.append(material)
    return normalized_paths, materials


def _should_archive_failed_publish_record(status, retry_context=False):
    # 每次新的发布尝试都创建新记录，失败记录只作为历史保留。
    return str(status or "").lower() in {"failed", "timeout"}


def _reconcile_superseded_publish_records(cursor, owner_user_id, video_id=None):
    """归档已被后续成功尝试覆盖的旧失败记录。"""
    clauses = [
        "stale.owner_user_id = %s",
        "stale.deleted_at IS NULL",
        "stale.invalidated_at IS NULL",
        "stale.status IN ('failed', 'timeout')",
    ]
    filter_values = [int(owner_user_id)]
    if video_id:
        clauses.append("stale.video_id = %s")
        filter_values.append(str(video_id))
    now = _now_iso()
    cursor.execute(
        """
        UPDATE published_youtube_materials AS stale
        SET deleted_at = %s, updated_at = %s
        WHERE {where_sql}
          AND EXISTS (
              SELECT 1
              FROM published_youtube_materials AS newer
              WHERE newer.owner_user_id = stale.owner_user_id
                AND newer.video_id = stale.video_id
                AND newer.platform_type = stale.platform_type
                AND newer.deleted_at IS NULL
                AND newer.invalidated_at IS NULL
                AND newer.status IN ('confirmed', 'reused')
                AND newer.id > stale.id
          )
        """.format(where_sql=" AND ".join(clauses)),
        [now, now, *filter_values],
    )
    return int(cursor.rowcount or 0)


def _resolve_publish_reservation_status(current_status, parent_kind, parent_status, target_status=""):
    current = str(current_status or "confirmed").lower()
    if current == "uncertain":
        return "uncertain"
    if parent_kind == "missing":
        return "failed" if current == "queued" else "uncertain"
    target = str(target_status or parent_status or "").lower()
    if target in {"queued", "running"}:
        return target
    if target in {"failed", "cancelled"}:
        return "failed"
    if target in {"confirmed", "reused"}:
        return "confirmed"
    if target == "uncertain":
        return "uncertain"
    return "uncertain" if current == "running" else "failed"


def _publish_parent_reservation_status(cursor, publish_task_id, platform_type):
    task_id = str(publish_task_id or "")
    if not task_id:
        return "missing", "", ""
    cursor.execute("SELECT status FROM publish_dispatch_jobs WHERE id = %s", (task_id,))
    dispatch = cursor.fetchone()
    if dispatch:
        cursor.execute(
            "SELECT status FROM publish_dispatch_targets WHERE job_id = %s AND platform_type = %s ORDER BY id DESC LIMIT 1",
            (task_id, int(platform_type or 0)),
        )
        target = cursor.fetchone()
        return "dispatch", dispatch.get("status") or "", (target or {}).get("status") or ""
    cursor.execute("SELECT status FROM scheduled_publish_tasks WHERE id = %s", (task_id,))
    scheduled = cursor.fetchone()
    if scheduled:
        cursor.execute(
            "SELECT status FROM scheduled_publish_targets WHERE task_id = %s AND platform_type = %s ORDER BY id DESC LIMIT 1",
            (task_id, int(platform_type or 0)),
        )
        target = cursor.fetchone()
        return "scheduled", scheduled.get("status") or "", (target or {}).get("status") or ""
    return "missing", "", ""


def _reconcile_publish_material_records(cursor, video_id=None, platform_type=None, owner_user_id=None):
    clauses = [
        "deleted_at IS NULL",
        "COALESCE(NULLIF(status, ''), 'confirmed') IN ('queued', 'running')",
    ]
    values = []
    if video_id:
        clauses.append("video_id = %s")
        values.append(video_id)
    if platform_type:
        clauses.append("platform_type = %s")
        values.append(int(platform_type))
    if owner_user_id is not None:
        clauses.append("owner_user_id = %s")
        values.append(int(owner_user_id))
    cursor.execute(
        "SELECT id, video_id, platform_type, status, publish_task_id, owner_user_id FROM published_youtube_materials WHERE "
        + " AND ".join(clauses) + " ORDER BY id",
        values,
    )
    changed = []
    for row in cursor.fetchall():
        current = row.get("status") or "confirmed"
        parent_kind, parent_status, target_status = _publish_parent_reservation_status(
            cursor, row.get("publish_task_id"), row.get("platform_type")
        )
        resolved = _resolve_publish_reservation_status(current, parent_kind, parent_status, target_status)
        if resolved == current:
            continue
        message = (
            "发布父任务已失败，已释放占位"
            if resolved == "failed"
            else "发布结果未知，保留占位等待核验"
            if resolved == "uncertain"
            else "发布父任务已完成，已同步平台状态"
        )
        cursor.execute(
            "UPDATE published_youtube_materials SET status = %s, message = %s, updated_at = %s WHERE id = %s AND status = %s",
            (resolved, message, _now_iso(), row["id"], current),
        )
        if cursor.rowcount:
            changed.append({"id": row["id"], "videoId": row.get("video_id") or "", "status": resolved})
    for item in changed:
        _sync_video_publish_status_from_records(cursor, item["videoId"], row.get("owner_user_id"))
    return changed


def _assert_publish_targets_available(material, targets):
    video_id = material.get("source_video_id") or _material_source_video_id(material)
    owner_user_id = material.get("owner_user_id")
    if not video_id:
        raise ValueError("发布素材未绑定视频线索，无法校验平台发布状态")
    if owner_user_id is None:
        raise PermissionError("发布素材缺少 owner")

    init_database_tables()
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        _reconcile_publish_material_records(cursor, video_id, owner_user_id=owner_user_id)
        for target in targets:
            platform_type = int(target.get("platformType") or 0)
            cursor.execute(
                """
                SELECT id, publish_task_id, status FROM published_youtube_materials
                WHERE video_id = %s AND platform_type = %s AND owner_user_id = %s
                  AND deleted_at IS NULL
                  AND invalidated_at IS NULL
                  AND COALESCE(NULLIF(status, ''), 'confirmed') IN ('queued', 'running', 'confirmed', 'uncertain')
                LIMIT 1
                """,
                (video_id, platform_type, owner_user_id),
            )
            existing = cursor.fetchone()
            if existing:
                existing_status = str(existing.get("status") or "success")
                if existing_status == "unknown":
                    message = (
                        f"该视频此前已提交到{platform_name(platform_type)}，但最终发布结果尚待核验。"
                        "请先到平台作品管理页确认；为避免重复投稿，系统不会再次提交。"
                    )
                elif existing_status in {"pending", "running"}:
                    message = f"该视频正在发布到{platform_name(platform_type)}，不能重复提交。"
                else:
                    message = f"该视频已发布到{platform_name(platform_type)}，不能重复发布。"
                raise WorkflowConflictError(
                    message,
                    "VF-PUBLISH-DUPLICATE-PLATFORM",
                    "PUBLISH_DUPLICATE_PLATFORM",
                    {
                        "videoId": video_id,
                        "platformType": platform_type,
                        "recordId": existing.get("id") if existing else None,
                        "publishTaskId": (existing.get("publish_task_id") or "") if existing else "",
                        "status": (existing.get("status") or "confirmed") if existing else "confirmed",
                    },
                )
    return video_id


def _publish_duplicate_skip_message(status):
    return _publish_duplicate_decision(status)[1]


def _publish_duplicate_decision(status):
    status = str(status or "confirmed").lower()
    if status == "confirmed":
        return "reused", "此前已确认发布，本次复用已有结果"
    if status == "uncertain":
        return "uncertain", "上一轮发布结果待核验，本次未重新提交"
    return "waiting_existing", "已有发布任务进行中，未重复提交"


def _mark_published_materials(
    file_list,
    platform_type=None,
    title="",
    account_count=0,
    account_file="",
    publish_task_id="",
    status="confirmed",
    message="发布成功",
    duration_ms=0,
    account_name="",
    retry_of_task_id="",
    retry_of_record_id=None,
    retry_source="",
    account_id=None,
    platform_work_id="",
    platform_work_url="",
    owner_user_id=None,
):
    if not file_list:
        return []
    if owner_user_id is None:
        raise PermissionError("发布记录必须传入 owner")

    platform_name_value = platform_name(platform_type)
    published_at = _now_iso()
    updated = []

    init_database_tables()
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        for file_path in file_list:
            lookup_values = _material_file_lookup_values(file_path)
            cursor.execute(
                f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE owner_user_id = %s AND (file_path = ANY(%s) OR storage_key = ANY(%s))",
                (owner_user_id, lookup_values, lookup_values),
            )
            record = cursor.fetchone()
            if not record:
                continue
            try:
                material = _row_to_material(record, cursor=cursor)
            except TypeError as exc:
                if "unexpected keyword argument 'cursor'" not in str(exc):
                    raise
                material = _row_to_material(record)
            video_id = material.get("source_video_id") or _material_source_video_id(material)
            if not video_id:
                continue

            try:
                video = _get_youtube_video_record(video_id, owner_user_id, cursor=cursor) or {}
            except TypeError as exc:
                if "unexpected keyword argument 'cursor'" not in str(exc):
                    raise
                video = _get_youtube_video_record(video_id, owner_user_id) or {}
            _archive_published_material(
                cursor,
                material,
                video,
                platform_name_value,
                published_at,
                publish_title=title,
                account_count=account_count,
                platform_type=platform_type,
                account_file=account_file,
                publish_task_id=publish_task_id,
                status=status,
                message=message,
                duration_ms=duration_ms,
                account_name=account_name,
                retry_of_task_id=retry_of_task_id,
                retry_of_record_id=retry_of_record_id,
                retry_source=retry_source,
                account_id=account_id,
                platform_work_id=platform_work_id,
                platform_work_url=platform_work_url,
            )
            if status == "confirmed":
                cursor.execute(
                    """
                    UPDATE youtube_videos
                    SET publish_status = 1, updated_at = %s
                    WHERE video_id = %s AND owner_user_id = %s
                    """,
                    (published_at, video_id, owner_user_id),
                )
            cursor.execute(
                """
                UPDATE youtube_workflow_jobs
                SET step = 'publish',
                    message = %s,
                    publish_command = %s,
                    updated_at = %s
                WHERE video_id = %s AND owner_user_id = %s
                """,
                (
                    "发布中心已确认平台发布" if status == "confirmed" else f"发布中心记录平台状态：{message or status}",
                    f"platform={platform_name_value}; title={title}; accounts={account_count}; status={status}",
                    published_at,
                    video_id,
                    owner_user_id,
                ),
            )
            updated.append(video_id)
        conn.commit()
    return updated


def reserve_publish_tasks_pending(tasks, *, cursor=None, skip_duplicates=False):
    """Atomically reserve every target in a publish request before platform calls."""
    if not tasks:
        return []

    init_database_tables()
    if cursor is None:
        with _db_connect() as conn:
            conn.row_factory = True
            return reserve_publish_tasks_pending(tasks, cursor=conn.cursor(), skip_duplicates=skip_duplicates)
    published_at = _now_iso()
    updated = []
    for task in tasks:
        owner_user_id = task.get("ownerUserId")
        if owner_user_id is None:
            raise PermissionError("发布任务必须传入 owner")
        file_list = task.get("fileList") or []
        platform_type = task.get("platformType")
        platform_name_value = platform_name(platform_type)
        for file_path in file_list:
            lookup_values = _material_file_lookup_values(file_path)
            cursor.execute(
                f"SELECT {_FILE_RECORD_COLUMNS} FROM file_records WHERE owner_user_id = %s AND (file_path = ANY(%s) OR storage_key = ANY(%s))",
                (owner_user_id, lookup_values, lookup_values),
            )
            record = cursor.fetchone()
            if not record:
                continue
            material = _row_to_material(record, cursor=cursor)
            video_id = material.get("source_video_id") or _material_source_video_id(material)
            if not video_id:
                continue
            _reconcile_publish_material_records(cursor, video_id, platform_type, owner_user_id)
            cursor.execute(
                """
                SELECT id, publish_task_id, status FROM published_youtube_materials
                WHERE video_id = %s AND platform_type = %s AND owner_user_id = %s
                  AND COALESCE(account_id, 0) = COALESCE(%s, 0)
                  AND deleted_at IS NULL
                  AND invalidated_at IS NULL
                  AND COALESCE(NULLIF(status, ''), 'confirmed') IN ('queued', 'running', 'confirmed', 'uncertain')
                ORDER BY id DESC LIMIT 1
                """,
                (video_id, int(platform_type or 0), owner_user_id, task.get("accountId")),
            )
            existing = cursor.fetchone()
            if existing:
                existing_status = str(existing.get("status") or "confirmed")
                if (
                    str(existing.get("publish_task_id") or "") == str(task.get("publishTaskId") or "")
                    and existing_status in {"queued", "running"}
                ):
                    updated.append({
                        "videoId": video_id,
                        "recordId": existing.get("id"),
                        "platformType": platform_type,
                        "status": "queued",
                    })
                    continue
                if not skip_duplicates:
                    raise WorkflowConflictError(
                        f"该视频已发布或正在发布到{platform_name(platform_type)}，不能重复发布到同一平台。",
                        "VF-PUBLISH-DUPLICATE-PLATFORM",
                        "PUBLISH_DUPLICATE_PLATFORM",
                        {
                            "videoId": video_id,
                            "platformType": int(platform_type or 0),
                            "recordId": existing.get("id"),
                            "publishTaskId": existing.get("publish_task_id") or "",
                            "status": existing_status,
                        },
                    )
                updated.append({
                    "videoId": video_id,
                    "platformType": platform_type,
                    "status": _publish_duplicate_decision(existing_status)[0],
                    "message": _publish_duplicate_decision(existing_status)[1],
                    "historyRecordId": existing.get("id"),
                    "historyStatus": existing_status,
                })
                continue
            cursor.execute(
                """
                SELECT id, account_name, status FROM published_youtube_materials
                WHERE video_id = %s AND platform_type = %s AND owner_user_id = %s
                  AND COALESCE(account_id, 0) != COALESCE(%s, 0)
                  AND deleted_at IS NULL AND invalidated_at IS NULL
                  AND status IN ('confirmed', 'reused')
                ORDER BY published_at DESC, id DESC LIMIT 1
                """,
                (video_id, int(platform_type or 0), owner_user_id, task.get("accountId")),
            )
            cross_account = cursor.fetchone()
            if cross_account and not task.get("confirmCrossAccountRisk"):
                raise WorkflowConflictError(
                    f"该视频曾发布到同一平台的账号“{cross_account.get('account_name') or '历史账号'}”，可能触发同内容风控；确认后才能继续。",
                    "VF-PUBLISH-CROSS-ACCOUNT-CONFIRMATION",
                    "PUBLISH_CROSS_ACCOUNT_CONFIRMATION",
                    {"videoId": video_id, "platformType": int(platform_type or 0), "recordId": cross_account.get("id")},
                )
            video = _get_youtube_video_record(video_id, owner_user_id, cursor=cursor) or {}
            record_id = _archive_published_material(
                cursor,
                material,
                video,
                platform_name_value,
                published_at,
                publish_title=task.get("title") or "",
                account_count=task.get("accountCount") or 0,
                platform_type=platform_type,
                account_file=task.get("accountFile") or "",
                publish_task_id=task.get("publishTaskId") or "",
                status="queued",
                message="等待发布",
                account_name=task.get("accountName") or "",
                retry_of_task_id=task.get("retryOfTaskId") or "",
                retry_of_record_id=task.get("retryOfRecordId"),
                retry_source=task.get("retrySource") or "",
                account_id=task.get("accountId"),
            )
            updated.append({"videoId": video_id, "recordId": record_id, "platformType": platform_type, "status": "queued"})
    return updated


def _active_success_publish_count(cursor, video_id, owner_user_id):
    if not video_id:
        return 0
    cursor.execute('''
    SELECT COUNT(*) AS total
    FROM published_youtube_materials
    WHERE video_id = %s AND owner_user_id = %s
      AND deleted_at IS NULL
      AND COALESCE(NULLIF(status, ''), 'confirmed') IN ('confirmed', 'reused')
    ''', (video_id, owner_user_id))
    row = cursor.fetchone()
    return int((row or {})["total"] or 0)


def _sync_video_publish_status_from_records(cursor, video_id, owner_user_id):
    if not video_id:
        return 0
    success_count = _active_success_publish_count(cursor, video_id, owner_user_id)
    cursor.execute('''
    UPDATE youtube_videos
    SET publish_status = %s, updated_at = %s
    WHERE video_id = %s AND owner_user_id = %s
    ''', (1 if success_count else 0, _now_iso(), video_id, owner_user_id))
    return 1 if success_count else 0


def _strip_publish_title_meta(value=""):
    return str(value or "").split("; description=", 1)[0].strip()


def _publish_record_time(record):
    return record.get("updatedAt") or record.get("publishedAt") or record.get("createdAt") or ""


def _publish_task_status(targets):
    return aggregate_publish_status(targets)


def _publish_task_summary(targets):
    summary = {status: 0 for status in PUBLISH_TARGET_STATUSES}
    summary["total"] = len(targets)
    for target in targets:
        status = str(target.get("status") or "confirmed")
        if status in summary:
            summary[status] += 1
    return summary


def _row_to_publish_task(task_id, targets):
    first = targets[0] if targets else {}
    targets = sorted(targets, key=lambda item: (int(item.get("platformType") or 0), int(item.get("id") or 0)))
    task_time = max((_publish_record_time(item) for item in targets), default="")
    chinese_title = (
        _strip_publish_title_meta(first.get("publishTitle"))
        or (first.get("metadata") or {}).get("publishTitle")
        or (first.get("metadata") or {}).get("title")
        or first.get("filename")
        or "未命名发布任务"
    )
    english_title = first.get("title") or first.get("filename") or first.get("sourceUrl") or "暂无英文标题"
    overall_status = _publish_task_status(targets)
    retry_targets = [item for item in targets if item.get("status") == "failed"]
    has_uncertain = any(item.get("status") == "uncertain" for item in targets)
    can_retry = bool(retry_targets) and not has_uncertain and overall_status not in PUBLISH_ACTIVE_TARGET_STATUSES and not first.get("retrySource")
    for target in retry_targets:
        target["retryable"] = can_retry
    return {
        "taskId": task_id,
        "videoId": first.get("videoId") or "",
        "chineseTitle": chinese_title,
        "englishTitle": english_title,
        "filesize": first.get("filesize") or 0,
        "thumbnail": first.get("thumbnail") or "",
        "sourceUrl": first.get("sourceUrl") or "",
        "publishedAt": task_time,
        "overallStatus": overall_status,
        "summary": _publish_task_summary(targets),
        "targets": targets,
        "retryTargets": retry_targets,
        "canRetry": can_retry,
    }


def list_publish_tasks(limit=20, owner_user_id=None):
    init_database_tables()
    limit = max(1, min(int(limit or 20), 100))
    fetch_limit = max(limit * 8, 80)
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        if owner_user_id is not None:
            _reconcile_superseded_publish_records(cursor, owner_user_id)
            conn.commit()
        where_sql = "deleted_at IS NULL"
        values = [fetch_limit]
        if owner_user_id is not None:
            where_sql += " AND owner_user_id = %s"
            values = [owner_user_id, fetch_limit]
        cursor.execute(f'''
        SELECT * FROM published_youtube_materials
        WHERE {where_sql}
        ORDER BY COALESCE(updated_at, published_at, created_at) DESC, id DESC
        LIMIT %s
        ''', values)
        grouped = {}
        for row in cursor.fetchall():
            record = _row_to_published_material(row)
            task_id = record.get("publishTaskId") or f"legacy:{record.get('videoId') or record.get('sourceUrl') or record.get('id')}"
            grouped.setdefault(task_id, []).append(record)
        tasks = [_row_to_publish_task(task_id, targets) for task_id, targets in grouped.items()]
        tasks.sort(key=lambda item: item.get("publishedAt") or "", reverse=True)
        return tasks[:limit]


def _refresh_publish_dispatch_job_status(cursor, publish_task_id):
    if not publish_task_id:
        return ""
    cursor.execute("SELECT status FROM publish_dispatch_jobs WHERE id = %s", (publish_task_id,))
    if not cursor.fetchone():
        return ""
    cursor.execute("SELECT status FROM publish_dispatch_targets WHERE job_id = %s", (publish_task_id,))
    status = aggregate_publish_status([{"status": row.get("status")} for row in cursor.fetchall()])
    cursor.execute(
        "UPDATE publish_dispatch_jobs SET status = %s, message = %s, finished_at = %s, updated_at = %s WHERE id = %s",
        (status, "已释放待核验发布占位" if status == "failed" else "部分平台结果仍待核验", _now_iso(), _now_iso(), publish_task_id),
    )
    return status


def _refresh_scheduled_publish_task_status(cursor, publish_task_id):
    if not publish_task_id:
        return ""
    cursor.execute("SELECT status FROM scheduled_publish_tasks WHERE id = %s", (publish_task_id,))
    if not cursor.fetchone():
        return ""
    cursor.execute("SELECT status FROM scheduled_publish_targets WHERE task_id = %s", (publish_task_id,))
    status = aggregate_publish_status([{"status": row.get("status")} for row in cursor.fetchall()])
    cursor.execute(
        "UPDATE scheduled_publish_tasks SET status = %s, message = %s, finished_at = %s, updated_at = %s WHERE id = %s",
        (status, "已释放未知发布占位" if status == "failed" else "部分平台结果仍待核验", _now_iso(), _now_iso(), publish_task_id),
    )
    return status


def _uncertain_publish_resolution(decision):
    normalized = str(decision or "").strip().lower()
    if normalized == "confirmed":
        return "confirmed", "已人工确认平台已发布"
    if normalized == "failed":
        return "failed", "已确认平台未发布，释放本地占位"
    raise ValueError("decision 必须是 confirmed 或 failed")


def _sync_manually_resolved_workflow_publish(record, owner_user_id):
    publish_task_id = str(record.get("publish_task_id") or "")
    if not publish_task_id:
        return
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, source, source_ref_id, video_id, owner_user_id FROM publish_dispatch_jobs WHERE id = %s AND owner_user_id = %s",
            (publish_task_id, owner_user_id),
        )
        job = cursor.fetchone()
        if not job or job.get("source") != "workflow":
            return
        cursor.execute(
            "SELECT platform_type, status, message, duration_ms FROM publish_dispatch_targets WHERE job_id = %s ORDER BY id",
            (publish_task_id,),
        )
        results = [{
            "platformType": int(item.get("platform_type") or 0),
            "platformName": platform_name(item.get("platform_type")),
            "status": item.get("status") or "failed",
            "message": item.get("message") or "",
            "durationMs": int(item.get("duration_ms") or 0),
        } for item in cursor.fetchall()]
    status = aggregate_publish_status(results)
    message = publish_status_label(status)
    workflow_status, workflow_step = workflow_status_from_dispatch(status)
    update_youtube_workflow_job(
        job["source_ref_id"],
        status=workflow_status,
        step=workflow_step,
        message=message,
        progress=100,
        speed="",
        eta="",
    )
    finish_open_workflow_events(job["source_ref_id"], workflow_status, message)
    if status == "confirmed":
        update_youtube_video_artifacts(job.get("video_id") or "", owner_user_id, publish_status=1)


def resolve_uncertain_publish_record(
    record_id,
    decision,
    reason="",
    platform_work_url="",
    owner_user_id=None,
):
    owner_user_id = owner_user_id or _current_account_owner_id()
    resolved_status, default_message = _uncertain_publish_resolution(decision)
    init_database_tables()
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM published_youtube_materials WHERE id = %s AND owner_user_id = %s",
            (int(record_id), owner_user_id),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError("发布记录不存在")
        record = dict(row)
        if (record.get("status") or "") != "uncertain":
            raise WorkflowConflictError(
                "只有待核验的发布记录可以处理。",
                "VF-PUBLISH-RECORD-NOT-UNKNOWN",
                "PUBLISH_RECORD_NOT_UNKNOWN",
                {"recordId": int(record_id), "status": record.get("status") or ""},
            )
        now = _now_iso()
        message = default_message
        if str(reason or "").strip():
            message += f"：{str(reason).strip()[:200]}"
        cursor.execute(
            """
            UPDATE published_youtube_materials
            SET status = %s,
                message = %s,
                platform_work_url = CASE WHEN %s = 'confirmed' AND NULLIF(%s, '') IS NOT NULL THEN %s ELSE platform_work_url END,
                published_at = CASE WHEN %s = 'confirmed' THEN COALESCE(published_at, %s) ELSE published_at END,
                updated_at = %s
            WHERE id = %s AND owner_user_id = %s AND status = 'uncertain'
            """,
            (
                resolved_status,
                message,
                resolved_status,
                str(platform_work_url or "").strip(),
                str(platform_work_url or "").strip(),
                resolved_status,
                now,
                now,
                int(record_id),
                owner_user_id,
            ),
        )
        if not cursor.rowcount:
            raise WorkflowConflictError(
                "发布记录状态已变化，请刷新后重试。",
                "VF-PUBLISH-RECORD-STATE-CHANGED",
                "PUBLISH_RECORD_STATE_CHANGED",
                {"recordId": int(record_id)},
            )
        publish_task_id = record.get("publish_task_id") or ""
        if publish_task_id:
            cursor.execute(
                "UPDATE publish_dispatch_targets SET status = %s, message = %s, finished_at = %s, updated_at = %s WHERE job_id = %s AND platform_type = %s AND status = 'uncertain'",
                (resolved_status, message, now, now, publish_task_id, int(record.get("platform_type") or 0)),
            )
            if not _refresh_publish_dispatch_job_status(cursor, publish_task_id):
                cursor.execute(
                    "UPDATE scheduled_publish_targets SET status = %s, message = %s, finished_at = %s, updated_at = %s WHERE task_id = %s AND platform_type = %s AND status = 'uncertain'",
                    (resolved_status, message, now, now, publish_task_id, int(record.get("platform_type") or 0)),
                )
                _refresh_scheduled_publish_task_status(cursor, publish_task_id)
        publish_status = _sync_video_publish_status_from_records(cursor, record.get("video_id") or "", owner_user_id)
        conn.commit()
        record.update({
            "status": resolved_status,
            "message": message,
            "updated_at": now,
            "published_at": record.get("published_at") or (now if resolved_status == "confirmed" else ""),
            "platform_work_url": str(platform_work_url or "").strip() or record.get("platform_work_url") or "",
        })
    _sync_manually_resolved_workflow_publish(record, owner_user_id)
    backend_logger.info(
        "publish uncertain result resolved : record_id = %s | decision = %s | status = %s",
        int(record_id), str(decision or "").strip().lower(), resolved_status,
    )
    return {
        "record": _row_to_published_material(record),
        "videoId": record.get("video_id") or "",
        "publishStatus": publish_status,
        "message": message,
    }


def release_unknown_publish_record(record_id, reason="", owner_user_id=None):
    return resolve_uncertain_publish_record(
        record_id,
        "failed",
        reason=reason,
        owner_user_id=owner_user_id,
    )


def delete_publish_target_record(record_id, owner_user_id=None):
    owner_user_id = owner_user_id or _current_account_owner_id()
    init_database_tables()
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM published_youtube_materials WHERE id = %s AND owner_user_id = %s",
            (record_id, owner_user_id),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError("发布记录不存在")
        record = dict(row)
        status = record.get("status") or "confirmed"
        if status in {"queued", "running"}:
            raise WorkflowConflictError(
                "发布中或等待发布的记录不能删除。",
                "VF-PUBLISH-RECORD-ACTIVE",
                "PUBLISH_RECORD_ACTIVE",
                {"recordId": record_id, "status": status},
            )
        if status in {"confirmed", "reused"}:
            raise WorkflowConflictError(
                "已确认的发布记录不可删除；如平台记录有误，请由管理员作废并填写原因。",
                "VF-PUBLISH-RECORD-IMMUTABLE",
                "PUBLISH_RECORD_IMMUTABLE",
                {"recordId": record_id, "status": status},
            )
        if status == "uncertain":
            raise WorkflowConflictError(
                "待核验发布记录不能直接删除，请先确认平台未发布并释放占位。",
                "VF-PUBLISH-RECORD-UNKNOWN",
                "PUBLISH_RECORD_UNKNOWN",
                {"recordId": record_id, "status": status},
            )

        now = _now_iso()
        cursor.execute('''
        UPDATE published_youtube_materials
        SET deleted_at = %s, updated_at = %s
        WHERE id = %s AND owner_user_id = %s
        ''', (now, now, record_id, owner_user_id))
        publish_status = _sync_video_publish_status_from_records(cursor, record.get("video_id") or "", owner_user_id)
        conn.commit()
        record["deleted_at"] = now
        record["updated_at"] = now
        return {
            "record": _row_to_published_material(record),
            "videoId": record.get("video_id") or "",
            "publishStatus": publish_status,
            "message": "已删除本地发布记录，平台上的已发布视频不会被删除。",
        }


def invalidate_publish_target_record(record_id, reason, admin_user_id):
    reason = clean_display_text(reason).strip()
    if not reason:
        raise ValueError("作废原因不能为空")
    init_database_tables()
    with _db_connect() as conn:
        conn.row_factory = True
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM published_youtube_materials WHERE id = %s", (record_id,))
        row = cursor.fetchone()
        if not row:
            raise LookupError("发布记录不存在")
        record = dict(row)
        if record.get("invalidated_at"):
            raise WorkflowConflictError(
                "发布记录已作废。",
                "VF-PUBLISH-RECORD-INVALIDATED",
                "PUBLISH_RECORD_INVALIDATED",
                {"recordId": record_id},
            )
        now = _now_iso()
        cursor.execute('''
        UPDATE published_youtube_materials
        SET invalidated_at = %s, invalidated_by_user_id = %s, invalidation_reason = %s, updated_at = %s
        WHERE id = %s
        ''', (now, admin_user_id, reason[:500], now, record_id))
        _sync_video_publish_status_from_records(cursor, record.get("video_id") or "", record.get("owner_user_id"))
        return {"recordId": record_id, "videoId": record.get("video_id") or "", "invalidatedAt": now}

