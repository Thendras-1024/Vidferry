CREATE TABLE IF NOT EXISTS agent_workflow_runs (
    id TEXT PRIMARY KEY,
    owner_user_id BIGINT NOT NULL,
    session_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    proposal_key TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    idempotency_key TEXT NOT NULL UNIQUE,
    error_reason TEXT DEFAULT '',
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP WITHOUT TIME ZONE,
    finished_at TIMESTAMP WITHOUT TIME ZONE,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_workflow_steps (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_workflow_runs(id) ON DELETE CASCADE,
    owner_user_id BIGINT NOT NULL,
    ordinal INTEGER NOT NULL,
    kind TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    video_id TEXT DEFAULT '',
    workflow_job_id TEXT DEFAULT '',
    candidate_analysis_job_id TEXT DEFAULT '',
    retry_of_step_id TEXT DEFAULT '',
    idempotency_key TEXT NOT NULL UNIQUE,
    error_reason TEXT DEFAULT '',
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_agent_workflow_runs_owner_updated
    ON agent_workflow_runs(owner_user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_workflow_steps_run_ordinal
    ON agent_workflow_steps(run_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_agent_workflow_steps_workflow_job
    ON agent_workflow_steps(workflow_job_id);

ALTER TABLE youtube_workflow_jobs
    ADD COLUMN IF NOT EXISTS control_state TEXT NOT NULL DEFAULT '';

ALTER TABLE candidate_analysis_jobs
    ADD COLUMN IF NOT EXISTS control_state TEXT NOT NULL DEFAULT '';
