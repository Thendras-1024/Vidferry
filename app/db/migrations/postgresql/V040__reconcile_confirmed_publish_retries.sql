WITH corrected_records AS (
    UPDATE published_youtube_materials AS record
    SET publish_task_id = job.id,
        status = 'confirmed',
        message = COALESCE(NULLIF(target.message, ''), '重试发布成功'),
        duration_ms = COALESCE(target.duration_ms, record.duration_ms, 0),
        published_at = COALESCE(target.finished_at, job.finished_at, record.published_at, CURRENT_TIMESTAMP),
        updated_at = CURRENT_TIMESTAMP,
        retry_of_task_id = job.source_ref_id,
        retry_source = 'failed_target'
    FROM publish_dispatch_jobs AS job
    INNER JOIN publish_dispatch_targets AS target
        ON target.job_id = job.id
    WHERE job.source = 'retry'
      AND target.status = 'confirmed'
      AND record.owner_user_id = job.owner_user_id
      AND record.video_id = job.video_id
      AND record.platform_type = target.platform_type
      AND record.publish_task_id = job.source_ref_id
      AND record.status = 'failed'
      AND record.deleted_at IS NULL
      AND record.invalidated_at IS NULL
    RETURNING record.owner_user_id, record.video_id
)
UPDATE youtube_videos AS video
SET publish_status = 1,
    updated_at = CURRENT_TIMESTAMP
WHERE (video.owner_user_id, video.video_id) IN (
    SELECT owner_user_id, video_id FROM corrected_records
);
