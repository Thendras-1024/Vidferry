ALTER TABLE youtube_video_groups
    ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
