import pytest

from evaluation.io import validate_manifest
from evaluation.source_subtitle import (
    aggregate_source_subtitle,
    run_source_subtitle_ocr_case,
    score_source_subtitle_case,
    source_subtitle_frame_indices,
    source_subtitle_segment_timestamps,
    _frame_payload,
)
from app.core.source_subtitle_service import _source_subtitle_messages


def test_source_subtitle_sampling_is_deterministic_and_non_overlapping():
    first = source_subtitle_segment_timestamps(100, 1)
    second = source_subtitle_segment_timestamps(100, 2)
    assert len(first) == len(set(first)) == 30
    assert len(second) == len(set(second)) == 30
    assert first[-1] < second[0]
    assert source_subtitle_frame_indices(30, 12) == [1, 4, 6, 9, 12, 14, 17, 19, 22, 25, 27, 30]


def test_source_subtitle_asr_sampling_stays_in_speech_ranges():
    timestamps = source_subtitle_segment_timestamps(
        100,
        1,
        frame_count=12,
        speech_segments=[{"start": 10, "end": 20}, {"start": 40, "end": 50}],
    )
    assert len(timestamps) == 12
    assert all(10 <= timestamp <= 20 or 40 <= timestamp <= 50 for timestamp in timestamps)


def test_source_subtitle_metrics_expose_dangerous_fallback():
    case = {"goldLabel": "zh", "goldConfidence": "high"}
    output = {
        "classification": "unknown",
        "status": "degraded",
        "decision": {"effectiveAction": "mask_and_burn"},
    }
    score = score_source_subtitle_case(case, output)
    assert score["correct"] is False
    assert score["dangerousFallback"] is True


def test_source_subtitle_aggregate_reports_confusion_and_dangerous_rate():
    rows = [
        {"id": "a", "status": "success", "input": {"videoId": "v1"}, "output": {"status": "success"}, "metrics": {"goldLabel": "zh", "predictedLabel": "zh", "correct": True, "actionCorrect": True, "dangerousFallback": False}},
        {"id": "b", "status": "success", "input": {"videoId": "v1"}, "output": {"status": "degraded"}, "metrics": {"goldLabel": "none", "predictedLabel": "unknown", "correct": False, "actionCorrect": False, "dangerousFallback": True}},
    ]
    result = aggregate_source_subtitle(rows, rows)
    assert result["accuracyOnAllCases"] == pytest.approx(0.5)
    assert result["dangerousFallbackCount"] == 1
    assert result["confusionMatrix"]["none"]["unknown"] == 1


def test_source_subtitle_manifest_validation_requires_gold_and_30_frames(tmp_path):
    media = tmp_path / "video.mp4"
    media.write_bytes(b"video")
    frames = []
    for index in range(1, 31):
        frame = tmp_path / f"frame-{index:03d}.jpg"
        frame.write_bytes(b"frame")
        frames.append({"frameIndex": index, "timestampSeconds": index, "media": str(frame)})
    case = {
        "schemaVersion": 1,
        "id": "source-subtitle-v-s01",
        "status": "ready",
        "videoId": "v",
        "media": str(media),
        "frames": frames,
        "evalFrameIndices": {"12": [1, 4, 6, 9, 12, 14, 17, 19, 22, 25, 27, 30]},
        "goldLabel": "none",
        "goldReason": "未发现对白字幕",
        "goldConfidence": "high",
    }
    errors = validate_manifest([case], "source_subtitle", system="vision")
    assert any("media must be project-relative" in item for item in errors)


def test_source_subtitle_payload_and_prompt_use_selected_frame_count(tmp_path, monkeypatch):
    import evaluation.source_subtitle as source

    monkeypatch.setattr(source, "PROJECT_ROOT", tmp_path)
    frames = []
    for index in range(1, 31):
        path = tmp_path / "frames" / f"frame-{index:03d}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"jpeg")
        frames.append({"frameIndex": index, "timestampSeconds": float(index), "media": str(path.relative_to(tmp_path)).replace("\\", "/")})
    case = {"frames": frames, "evalFrameIndices": {"12": source_subtitle_frame_indices(30, 12)}}
    selected = _frame_payload(case, 12)
    messages = _source_subtitle_messages(selected)
    image_parts = [part for part in messages[1]["content"] if part.get("type") == "image_url"]
    assert len(selected) == len(image_parts) == 12


def test_source_subtitle_ocr_runner_marks_degraded_and_conservative_action(tmp_path, monkeypatch):
    import evaluation.source_subtitle as source

    monkeypatch.setattr(source, "PROJECT_ROOT", tmp_path)
    frames = []
    for index in range(1, 13):
        path = tmp_path / f"frame-{index:03d}.jpg"
        path.write_bytes(b"jpeg")
        frames.append({"frameIndex": index, "timestampSeconds": float(index), "media": str(path.relative_to(tmp_path)).replace("\\", "/")})
    case = {"frames": frames, "evalFrameIndices": {"12": list(range(1, 13))}, "inputLayout": "individual"}
    monkeypatch.setattr("app.core.source_subtitle_ocr.analyze_source_subtitle_ocr", lambda _frames: {
        "classification": "unknown", "confidence": "low", "confidenceScore": 0.2,
        "confidenceReasons": ["字幕候选不足"], "ocr": {"engine": "paddleocr"},
    })
    result = run_source_subtitle_ocr_case(case, frame_count=12)
    assert result["status"] == "degraded"
    assert result["fallbackSource"] == "ocr"
    assert result["decision"]["effectiveAction"] == "mask_and_burn"


def test_source_subtitle_aggregate_reports_fallback_coverage_and_confidence():
    rows = [{"status": "success", "input": {}, "output": {"status": "degraded"}, "metrics": {
        "goldLabel": "none", "predictedLabel": "none", "correct": True, "actionCorrect": True,
        "dangerousFallback": False, "fallbackSource": "ocr", "predictedConfidence": "high",
    }}]
    result = aggregate_source_subtitle(rows, rows)
    assert result["fallbackCoverage"] == 1
    assert result["byConfidence"]["high"]["accuracy"] == 1
