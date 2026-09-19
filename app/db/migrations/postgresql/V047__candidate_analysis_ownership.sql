ALTER TABLE candidate_analysis_jobs
    ADD COLUMN IF NOT EXISTS owner_user_id BIGINT;

UPDATE candidate_analysis_jobs AS job
SET owner_user_id = session.owner_user_id
FROM agent_sessions AS session
WHERE job.owner_user_id IS NULL
  AND job.session_id IS NOT NULL
  AND job.session_id <> ''
  AND session.id = job.session_id
  AND session.owner_user_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_candidate_analysis_jobs_owner_session_created
    ON candidate_analysis_jobs (owner_user_id, session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_candidate_analysis_jobs_owner_video_version_status
    ON candidate_analysis_jobs (owner_user_id, video_id, analysis_version, status, updated_at DESC);
