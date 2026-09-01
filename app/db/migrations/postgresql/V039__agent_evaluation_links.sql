CREATE TABLE IF NOT EXISTS agent_evaluation_links (
    id BIGSERIAL PRIMARY KEY,
    trace_id TEXT NOT NULL UNIQUE,
    root_observation_id TEXT NOT NULL DEFAULT '',
    owner_user_id BIGINT NOT NULL,
    session_id TEXT NOT NULL DEFAULT '',
    agent_run_id TEXT NOT NULL DEFAULT '',
    proposal_id TEXT NOT NULL DEFAULT '',
    workflow_job_id TEXT NOT NULL DEFAULT '',
    dispatch_job_id TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_agent_evaluation_links_owner_run
    ON agent_evaluation_links (owner_user_id, agent_run_id)
    WHERE agent_run_id <> '';

CREATE INDEX IF NOT EXISTS idx_agent_evaluation_links_workflow
    ON agent_evaluation_links (workflow_job_id)
    WHERE workflow_job_id <> '';

CREATE INDEX IF NOT EXISTS idx_agent_evaluation_links_dispatch
    ON agent_evaluation_links (dispatch_job_id)
    WHERE dispatch_job_id <> '';
