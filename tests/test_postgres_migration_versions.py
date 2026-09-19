from pathlib import Path

from app.db.schema import _migration_paths


def test_postgresql_migration_versions_are_unique():
    paths = _migration_paths()
    versions = [int(path.name[1:].split("__", 1)[0]) for path in paths]

    assert len(versions) == len(set(versions))


def test_candidate_analysis_repair_migration_is_after_merged_stream():
    migration = Path("app/db/migrations/postgresql/V031__repair_candidate_analysis_jobs.sql")

    assert migration.exists()
    assert "CREATE TABLE IF NOT EXISTS candidate_analysis_jobs" in migration.read_text(encoding="utf-8")


def test_agent_workflow_migration_adds_control_to_all_supported_jobs():
    content = Path("app/db/migrations/postgresql/V045__agent_workflow_state_machine.sql").read_text(encoding="utf-8")

    assert "ALTER TABLE youtube_workflow_jobs" in content
    assert "ALTER TABLE candidate_analysis_jobs" in content
    assert content.count("ADD COLUMN IF NOT EXISTS control_state") == 2


def test_candidate_analysis_ownership_migration_backfills_and_indexes_owner_scope():
    migration = Path("app/db/migrations/postgresql/V047__candidate_analysis_ownership.sql")
    content = migration.read_text(encoding="utf-8")
    assert "owner_user_id BIGINT" in content
    assert "UPDATE candidate_analysis_jobs" in content
    assert "agent_sessions" in content
    assert "idx_candidate_analysis_jobs_owner_session_created" in content
    assert "idx_candidate_analysis_jobs_owner_video_version_status" in content


def test_phone_auto_registration_migration_adds_profile_and_challenge_fields():
    migration = Path("app/db/migrations/postgresql/V032__phone_auto_registration.sql")

    assert migration.exists()
    content = migration.read_text(encoding="utf-8")
    assert "avatar_url" in content
    assert "idempotency_key_hash" in content


def test_agent_video_selection_migration_is_user_scoped():
    migration = Path("app/db/migrations/postgresql/V041__agent_video_selections.sql")

    assert migration.exists()
    content = migration.read_text(encoding="utf-8")
    assert "PRIMARY KEY (owner_user_id, video_id)" in content
    assert "UNIQUE (owner_user_id, position)" in content


def test_video_group_description_migration_adds_optional_description():
    migration = Path("app/db/migrations/postgresql/V043__youtube_video_group_description.sql")

    assert migration.exists()
    content = migration.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT ''" in content
