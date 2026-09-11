from pathlib import Path

import pytest

from app.core import source_subtitle_service
from app.core.errors import LLMContractError


def _enable_multimodal(monkeypatch):
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_API_KEY", "test")
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_MODEL", "vision-test")
    monkeypatch.setattr(
        source_subtitle_service,
        "get_llm_config_status",
        lambda: {"multimodal": {"ready": True, "visionReady": True}},
    )


def _frames():
    return [
        {"frameIndex": index, "timestampSeconds": float(index), "dataUrl": "data:image/jpeg;base64,test"}
        for index in range(1, 4)
    ]


def _asr_segments():
    return [{"start": 0.0, "end": 12.0, "text": "spoken"}]


def test_auto_masks_non_chinese_source_subtitles(monkeypatch):
    _enable_multimodal(monkeypatch)
    captured = {}
    monkeypatch.setattr(source_subtitle_service, "_extract_source_subtitle_frames", lambda *_args: _frames())

    def call_json_contract(**kwargs):
        captured.update(kwargs)
        return {
            "classification": "non_zh",
            "reason": "检测到韩语对白字幕",
        }, {}, {}

    monkeypatch.setattr(source_subtitle_service, "call_json_contract", call_json_contract)

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )

    assert analysis["analysisVersion"] == 6
    assert analysis["status"] == "success"
    assert analysis["burnSubtitles"] is True
    assert analysis["subtitleMaskEnabled"] is True
    assert analysis["decision"]["effectiveAction"] == "mask_and_burn"
    assert analysis["classification"] == "non_zh"
    assert analysis["attempts"] == [{"attempt": 1, "status": "success", "maxTokens": 3000}]
    assert analysis["runtime"]["visionReady"] is True
    assert "bbox" not in captured["messages"][1]["content"][0]["text"]
    assert captured["prompt_version"] == "source-subtitle-v4"
    system_prompt = captured["messages"][0]["content"]
    assert "参考示例" in system_prompt
    assert '"classification":"zh"' in system_prompt
    assert '"classification":"non_zh"' in system_prompt
    assert '"classification":"none"' in system_prompt


def test_auto_does_not_call_ocr_when_multimodal_succeeds(monkeypatch):
    _enable_multimodal(monkeypatch)
    monkeypatch.setattr(source_subtitle_service, "_extract_source_subtitle_frames", lambda *_args: _frames())
    monkeypatch.setattr(
        source_subtitle_service,
        "_run_source_subtitle_ocr_fallback",
        lambda *_args: (_ for _ in ()).throw(AssertionError("OCR must not run after model success")),
    )
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: ({"classification": "none", "reason": "未发现原视频对白字幕"}, {}, {}),
    )
    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )
    assert analysis["status"] == "success"
    assert "fallbackSource" not in analysis


def test_source_subtitle_timestamps_cover_only_merged_asr_ranges():
    timestamps = source_subtitle_service._source_subtitle_timestamps(
        60,
        [
            {"start": 10, "end": 20},
            {"start": 18, "end": 25},
            {"start": 40, "end": 45},
            {"start": -4, "end": 1},
            {"start": "bad", "end": 2},
        ],
    )

    assert len(timestamps) == 48
    assert all(10.25 <= timestamp <= 24.75 or 40.25 <= timestamp <= 44.75 or 0 <= timestamp <= 0.75 for timestamp in timestamps)
    assert timestamps == sorted(set(timestamps))


def test_source_subtitle_timestamp_rounding_stays_inside_range():
    timestamps = source_subtitle_service._source_subtitle_timestamps(
        10,
        [{"start": 1.005, "end": 1.015}, {"start": 8.995, "end": 9.005}],
        count=12,
    )

    assert timestamps[0] == 1.01
    assert timestamps[-1] == 9.0
    assert all(1.005 <= timestamp <= 1.015 or 8.995 <= timestamp <= 9.005 for timestamp in timestamps)


def test_source_subtitle_timestamps_leave_decode_guard_at_video_end():
    timestamps = source_subtitle_service._source_subtitle_timestamps(
        10,
        [{"start": 9.0, "end": 10.0}],
        count=12,
    )

    assert timestamps[-1] <= 9.9


def test_auto_skips_vision_when_asr_has_no_valid_speech(monkeypatch):
    _enable_multimodal(monkeypatch)
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("LLM must not be called")),
    )
    monkeypatch.setattr(
        source_subtitle_service,
        "_extract_source_subtitle_frames",
        lambda *_args: (_ for _ in ()).throw(AssertionError("frames must not be extracted")),
    )

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"},
        "source.mp4",
        60,
        asr_segments=[{"start": 10, "end": 10}, {"start": "bad", "end": 20}],
    )

    assert analysis["status"] == "skipped"
    assert analysis["classification"] == "none"
    assert analysis["sampling"]["source"] == "asr_speech_ranges"
    assert analysis["sampling"]["speechRangeCount"] == 0
    assert analysis["sampling"]["sampleCount"] == 0
    assert analysis["sampling"]["candidateFrameCount"] == 48
    assert analysis["sampling"]["inputLayout"] == "montage4"


def test_auto_skips_vision_without_multimodal_when_asr_is_empty(monkeypatch):
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_API_KEY", "")
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_BASE_URL", "")
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_MODEL", "")
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("LLM must not be called")),
    )

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=[],
    )

    assert analysis["status"] == "skipped"
    assert analysis["classification"] == "none"


def test_auto_passes_asr_ranges_to_frame_extraction(monkeypatch):
    _enable_multimodal(monkeypatch)
    captured = {}

    def extract_frames(_video_path, timestamps, _evidence_dir):
        captured["timestamps"] = timestamps
        return _frames()

    monkeypatch.setattr(source_subtitle_service, "_extract_source_subtitle_frames", extract_frames)
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: ({"classification": "none", "reason": "未发现原视频对白字幕"}, {}, {}),
    )
    segments = [{"start": 5, "end": 8}, {"start": 30, "end": 34}]

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=segments,
    )

    assert analysis["status"] == "success"
    assert analysis["sampling"]["source"] == "asr_speech_ranges"
    assert all(5 <= timestamp <= 8 or 30 <= timestamp <= 34 for timestamp in captured["timestamps"])


def test_auto_rechecks_with_new_frames_and_failure_reason(monkeypatch):
    _enable_multimodal(monkeypatch)
    extracted = []
    calls = []

    def extract_frames(*_args):
        extracted.append(True)
        return _frames()

    def call_json_contract(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise LLMContractError("source_subtitle", ["第一次契约校验失败"])
        return {"classification": "non_zh", "reason": "第二次检查确认韩语字幕"}, {}, {}

    monkeypatch.setattr(source_subtitle_service, "_extract_source_subtitle_frames", extract_frames)
    monkeypatch.setattr(source_subtitle_service, "call_json_contract", call_json_contract)

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )

    assert len(extracted) == 2
    assert len(calls) == 2
    assert calls[0]["max_tokens"] == 3000
    assert calls[0]["max_attempts"] == 1
    assert calls[1]["max_tokens"] == 6000
    assert calls[1]["max_attempts"] == 1
    retry_text = calls[1]["messages"][1]["content"][0]["text"]
    assert "第一次契约校验失败" in retry_text
    assert analysis["status"] == "success"
    assert analysis["classification"] == "non_zh"
    assert analysis["subtitleMaskEnabled"] is True
    assert [item["status"] for item in analysis["attempts"]] == ["failed", "success"]


def test_auto_degrades_after_second_check_failure(monkeypatch):
    _enable_multimodal(monkeypatch)
    extracted = []
    calls = []

    monkeypatch.setattr(
        source_subtitle_service,
        "_extract_source_subtitle_frames",
        lambda *_args: extracted.append(True) or _frames(),
    )

    def call_json_contract(**kwargs):
        calls.append(kwargs)
        raise LLMContractError("source_subtitle", [f"失败第 {len(calls)} 次"])

    monkeypatch.setattr(source_subtitle_service, "call_json_contract", call_json_contract)

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )

    assert len(extracted) == 2
    assert len(calls) == 2
    assert analysis["status"] == "degraded"
    assert analysis["classification"] == "unknown"
    assert analysis["subtitleMaskEnabled"] is False
    assert analysis["decision"]["effectiveAction"] == "burn"
    assert "失败第 2 次" in analysis["reason"]
    assert [item["status"] for item in analysis["attempts"]] == ["failed", "failed"]


def test_auto_uses_ocr_once_when_multimodal_is_unavailable(monkeypatch):
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_API_KEY", "")
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_BASE_URL", "")
    monkeypatch.setattr(source_subtitle_service, "MULTIMODAL_LLM_MODEL", "")
    calls = []

    def fallback(*args):
        calls.append(args)
        return ({
            "status": "degraded", "classification": "non_zh", "fallbackSource": "ocr",
            "confidence": "high", "confidenceScore": 0.88,
            "decision": {"effectiveAction": "mask_and_burn"},
        }, {})

    monkeypatch.setattr(source_subtitle_service, "_run_source_subtitle_ocr_fallback", fallback)
    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )
    assert len(calls) == 1
    assert analysis["status"] == "degraded"
    assert analysis["fallbackSource"] == "ocr"
    assert analysis["decision"]["effectiveAction"] == "mask_and_burn"


def test_source_subtitle_frames_persist_to_task_evidence_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(source_subtitle_service, "YOUTUBE_PROCESSED_DIR", tmp_path)
    monkeypatch.setattr(source_subtitle_service, "_resolve_ffmpeg_command", lambda: "ffmpeg")

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"frame")

    monkeypatch.setattr(source_subtitle_service.subprocess, "run", fake_run)
    frames = source_subtitle_service._extract_source_subtitle_frames(
        "source.mp4", [1, 2, 3], source_subtitle_service.source_subtitle_evidence_dir("job-1"),
    )

    assert [frame["assetName"] for frame in frames] == ["frame_1.jpg", "frame_2.jpg", "frame_3.jpg"]
    assert (tmp_path / "job-1_source_subtitle_audit" / "frame_1.jpg").is_file()


def test_source_subtitle_montage_contains_four_source_frames(monkeypatch, tmp_path):
    monkeypatch.setattr(source_subtitle_service, "_resolve_ffmpeg_command", lambda: "ffmpeg")
    calls = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        Path(command[-1]).write_bytes(b"montage")

    monkeypatch.setattr(source_subtitle_service.subprocess, "run", fake_run)
    items = [
        {"frameIndex": index, "timestampSeconds": float(index), "path": tmp_path / f"candidate-{index}.jpg"}
        for index in range(1, 5)
    ]
    for item in items:
        item["path"].write_bytes(b"frame")
    frames = source_subtitle_service._compose_source_subtitle_montages(items, output_dir=tmp_path)

    assert len(frames) == 1
    assert [item["frameIndex"] for item in frames[0]["sourceFrames"]] == [1, 2, 3, 4]
    filter_text = calls[0][calls[0].index("-filter_complex") + 1]
    assert "crop=iw:ih*0.4500" in filter_text
    assert "xstack=inputs=4:layout=0_0|480_0|0_270|480_270" in filter_text
    assert "1.00s" not in filter_text


def test_source_subtitle_messages_use_twelve_montages():
    frames = [
        {
            "frameIndex": index,
            "timestampSeconds": float(index),
            "dataUrl": "data:image/jpeg;base64,test",
            "sourceFrames": [
                {"frameIndex": index * 4 - offset, "timestampSeconds": float(index * 4 - offset)}
                for offset in range(3, -1, -1)
            ],
        }
        for index in range(1, 13)
    ]
    messages = source_subtitle_service._source_subtitle_messages(frames)
    content = messages[1]["content"]
    assert sum(item["type"] == "image_url" for item in content) == 12
    assert "2×2" in content[0]["text"]
    assert "sourceFrames" in content[1]["text"]
    assert "@" not in content[1]["text"]
    assert "timestamp" not in " ".join(item["text"] for item in content if item["type"] == "text")


def test_source_subtitle_individual_messages_keep_index_without_timestamp():
    frames = [
        {
            "frameIndex": 1,
            "timestampSeconds": 12.34,
            "dataUrl": "data:image/jpeg;base64,test",
        },
    ]
    content = source_subtitle_service._source_subtitle_messages(frames)[1]["content"]
    labels = [item["text"] for item in content if item["type"] == "text"]
    assert labels[1] == "frameIndex=1"
    assert "12.34" not in " ".join(labels)


def test_auto_burns_without_mask_when_source_subtitles_are_absent(monkeypatch):
    _enable_multimodal(monkeypatch)
    monkeypatch.setattr(source_subtitle_service, "_extract_source_subtitle_frames", lambda *_args: _frames())
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: ({"classification": "none", "reason": "未发现原视频对白字幕"}, {}, {}),
    )

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )

    assert analysis["burnSubtitles"] is True
    assert analysis["subtitleMaskEnabled"] is False
    assert analysis["decision"]["effectiveAction"] == "burn"


def test_auto_keeps_chinese_source_subtitles(monkeypatch):
    _enable_multimodal(monkeypatch)
    monkeypatch.setattr(source_subtitle_service, "_extract_source_subtitle_frames", lambda *_args: _frames())
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: ({"classification": "zh", "reason": "原视频已经是中文字幕"}, {}, {}),
    )

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments(),
    )

    assert analysis["burnSubtitles"] is False
    assert analysis["subtitleMaskEnabled"] is False
    assert analysis["decision"]["effectiveAction"] == "original_zh"


def test_auto_degrades_to_burn_without_mask(monkeypatch):
    _enable_multimodal(monkeypatch)
    monkeypatch.setattr(source_subtitle_service, "get_llm_config_status", lambda: {"multimodal": {"ready": False}})

    analysis, _usage = source_subtitle_service.analyze_source_subtitles(
        {"id": "job-1", "subtitleMode": "auto"}, "source.mp4", 60,
        asr_segments=_asr_segments(),
    )

    assert analysis["status"] == "degraded"
    assert analysis["classification"] == "unknown"
    assert analysis["burnSubtitles"] is True
    assert analysis["subtitleMaskEnabled"] is False
    assert analysis["decision"]["effectiveAction"] == "burn"


def test_force_burn_and_original_skip_llm(monkeypatch):
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("LLM must not be called")),
    )

    forced, _ = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "force_burn", "subtitleMaskEnabled": True}, "source.mp4", 60,
    )
    original, _ = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "original", "subtitleMaskEnabled": True}, "source.mp4", 60,
    )

    assert forced["status"] == "skipped"
    assert forced["decision"]["effectiveAction"] == "mask_and_burn"
    assert original["status"] == "skipped"
    assert original["decision"]["effectiveAction"] == "original"


def test_legacy_keeps_existing_processing_flags(monkeypatch):
    monkeypatch.setattr(
        source_subtitle_service,
        "call_json_contract",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("LLM must not be called")),
    )

    analysis, _ = source_subtitle_service.analyze_source_subtitles(
        {"subtitleMode": "legacy", "translationEnabled": True, "subtitleMaskEnabled": True},
        "source.mp4",
        60,
    )

    assert analysis["burnSubtitles"] is True
    assert analysis["subtitleMaskEnabled"] is True
    assert analysis["decision"] is None


def test_source_subtitle_contract_requires_known_classification():
    assert source_subtitle_service.validate_source_subtitle_result({
        "classification": "zh",
        "reason": "原视频已经是中文字幕",
    })["classification"] == "zh"

    try:
        source_subtitle_service.validate_source_subtitle_result({
            "classification": "other",
            "reason": "无效组合",
        })
    except ValueError as exc:
        assert "classification" in str(exc)
    else:
        raise AssertionError("unknown classification must be rejected")


def test_source_subtitle_unknown_internal_error_is_not_degraded(monkeypatch):
    _enable_multimodal(monkeypatch)
    monkeypatch.setattr(source_subtitle_service, "_run_source_subtitle_attempt", lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyError("classification")))
    with pytest.raises(KeyError, match="classification"):
        source_subtitle_service.analyze_source_subtitles({"subtitleMode": "auto"}, "source.mp4", 60, asr_segments=_asr_segments())
