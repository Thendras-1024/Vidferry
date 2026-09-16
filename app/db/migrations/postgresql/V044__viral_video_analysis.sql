CREATE TABLE IF NOT EXISTS viral_analysis_batches (
    id TEXT PRIMARY KEY,
    owner_user_id BIGINT NOT NULL,
    entry_type TEXT NOT NULL,
    keyword TEXT NOT NULL,
    filters_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'pending_analysis',
    scanned_count INTEGER NOT NULL DEFAULT 0,
    analyzed_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITHOUT TIME ZONE
);

CREATE INDEX IF NOT EXISTS idx_viral_analysis_batches_owner_created
    ON viral_analysis_batches(owner_user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS viral_analysis_items (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES viral_analysis_batches(id) ON DELETE CASCADE,
    owner_user_id BIGINT NOT NULL,
    video_id TEXT NOT NULL,
    source_url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL DEFAULT '',
    thumbnail TEXT NOT NULL DEFAULT '',
    metadata_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    analysis_status TEXT NOT NULL DEFAULT 'pending',
    selected_for_analysis BOOLEAN NOT NULL DEFAULT FALSE,
    transcript_source TEXT,
    transcript_language TEXT,
    transcript_hash TEXT,
    transcript_expires_at TIMESTAMP WITHOUT TIME ZONE,
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    failure_reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(owner_user_id, batch_id, video_id)
);

CREATE INDEX IF NOT EXISTS idx_viral_analysis_items_owner_status
    ON viral_analysis_items(owner_user_id, analysis_status, updated_at DESC);

CREATE TABLE IF NOT EXISTS viral_transcripts (
    item_id TEXT PRIMARY KEY REFERENCES viral_analysis_items(id) ON DELETE CASCADE,
    owner_user_id BIGINT NOT NULL,
    language TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    transcript TEXT NOT NULL,
    transcript_hash TEXT NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_viral_transcripts_expiry
    ON viral_transcripts(expires_at);

CREATE TABLE IF NOT EXISTS viral_transcript_cleanup_tasks (
    id BIGSERIAL PRIMARY KEY,
    item_id TEXT NOT NULL,
    owner_user_id BIGINT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    error_reason TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_viral_transcript_cleanup_tasks_retry
    ON viral_transcript_cleanup_tasks(status, next_retry_at);
