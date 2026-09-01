CREATE TABLE IF NOT EXISTS agent_video_selections (
    owner_user_id BIGINT NOT NULL,
    video_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (owner_user_id, video_id),
    UNIQUE (owner_user_id, position)
);

CREATE INDEX IF NOT EXISTS idx_agent_video_selections_owner_position
    ON agent_video_selections(owner_user_id, position);
