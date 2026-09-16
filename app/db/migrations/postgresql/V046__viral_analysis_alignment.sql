ALTER TABLE viral_analysis_batches
    ADD COLUMN IF NOT EXISTS analysis_mode TEXT NOT NULL DEFAULT 'metadata_only';

ALTER TABLE viral_analysis_items
    ADD COLUMN IF NOT EXISTS analysis_mode TEXT NOT NULL DEFAULT 'metadata_only',
    ADD COLUMN IF NOT EXISTS analysis_version TEXT NOT NULL DEFAULT 'viral-v2',
    ADD COLUMN IF NOT EXISTS keep_status TEXT NOT NULL DEFAULT 'candidate',
    ADD COLUMN IF NOT EXISTS rank INTEGER,
    ADD COLUMN IF NOT EXISTS recommendation_level TEXT NOT NULL DEFAULT 'observe';

CREATE INDEX IF NOT EXISTS idx_viral_analysis_items_batch_rank
    ON viral_analysis_items(batch_id, rank NULLS LAST, id);

CREATE TABLE IF NOT EXISTS viral_import_proposals (
    id TEXT PRIMARY KEY,
    owner_user_id BIGINT NOT NULL,
    batch_id TEXT NOT NULL REFERENCES viral_analysis_batches(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    item_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'pending',
    expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_viral_import_proposals_owner_status
    ON viral_import_proposals(owner_user_id, status, created_at DESC);
