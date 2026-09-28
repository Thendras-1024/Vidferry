from app.backend.runtime import create_backend_module


def test_transcript_cleanup_can_be_deferred_until_after_commit(tmp_path):
    backend = create_backend_module("youtube_deletion_consistency_test")
    transcript = tmp_path / "transcript.json"
    transcript.write_text("{}", encoding="utf-8")

    deferred = backend._delete_youtube_transcript_cache(
        {"video_id": "video-1", "transcript_file_path": str(transcript)},
        delete_files=False,
    )

    assert deferred == [str(transcript)]
    assert transcript.exists()
