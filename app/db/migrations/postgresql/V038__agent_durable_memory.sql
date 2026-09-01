ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS owner_user_id BIGINT;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS scope_type TEXT NOT NULL DEFAULT 'user';

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS source_type TEXT NOT NULL DEFAULT 'legacy';

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS source_session_id TEXT NOT NULL DEFAULT '';

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS source_message_id BIGINT;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active';

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS verified_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS usage_count INTEGER NOT NULL DEFAULT 0;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;

ALTER TABLE agent_memory_items
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP WITHOUT TIME ZONE;

UPDATE agent_memory_items
SET status = 'legacy', source_type = 'legacy', scope_type = 'legacy'
WHERE owner_user_id IS NULL;

CREATE INDEX IF NOT EXISTS idx_agent_memory_owner_active
    ON agent_memory_items (owner_user_id, memory_type, updated_at DESC, id DESC)
    WHERE status = 'active' AND deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_agent_memory_owner_status
    ON agent_memory_items (owner_user_id, status, updated_at DESC, id DESC)
    WHERE deleted_at IS NULL;
