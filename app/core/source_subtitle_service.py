"""原视频字幕烧制与遮罩决策。"""

from __future__ import annotations

import base64
import importlib.util
import logging
import math
import subprocess
import tempfile
import time
from pathlib import Path

from app.config import (
    LLM_TIMEOUT,
    MULTIMODAL_LLM_API_KEY,
    MULTIMODAL_LLM_BASE_URL,
    MULTIMODAL_LLM_MODEL,
    YOUTUBE_PROCESSED_DIR,
    get_llm_config_status,
)
from app.core.llm_harness import call_json_contract
from app.core.errors import LLMContractError, LLMRequestError
from app.utils.ffmpeg_util import _resolve_ffmpeg_command


SOURCE_SUBTITLE_ANALYSIS_VERSION = 6
SOURCE_SUBTITLE_SAMPLE_COUNT = 12
SOURCE_SUBTITLE_CANDIDATE_COUNT = SOURCE_SUBTITLE_SAMPLE_COUNT * 4
SOURCE_SUBTITLE_MONTAGE_TILE_COUNT = 4
SOURCE_SUBTITLE_SPEECH_PADDING_SECONDS = 0.25
SOURCE_SUBTITLE_MERGE_GAP_SECONDS = 0.1
SOURCE_SUBTITLE_END_GUARD_SECONDS = 0.1
SOURCE_SUBTITLE_FRAME_WIDTH = 960
SOURCE_SUBTITLE_MONTAGE_TILE_WIDTH = 480
SOURCE_SUBTITLE_MONTAGE_TILE_HEIGHT = 270
SOURCE_SUBTITLE_MONTAGE_CROP_RATIO = 0.45
SOURCE_SUBTITLE_FIRST_MAX_TOKENS = 3000
SOURCE_SUBTITLE_RETRY_MAX_TOKENS = 6000

_logger = logging.getLogger("vidferry.backend")


def _round_source_subtitle_timestamp(value, start, end):
    if abs(float(end) - float(start)) < 1e-9:
        return round(float(start), 2)
    timestamp = round(float(value), 2)
    if timestamp < start:
        timestamp = math.ceil(start * 100) / 100
    if timestamp > end:
        timestamp = math.floor(end * 100) / 100
    return round(timestamp, 2)


def _source_subtitle_speech_ranges(duration, segments):
    duration = max(0.1, float(duration or 0.1))
    safe_end = max(0.0, duration - SOURCE_SUBTITLE_END_GUARD_SECONDS)
    ranges = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        try:
            start = max(0.0, min(duration, float(segment.get("start"))))
            end = max(0.0, min(safe_end, float(segment.get("end"))))
        except (TypeError, ValueError):
            continue
        if end > start:
            ranges.append((start, end))
    ranges.sort()
    merged = []
    for start, end in ranges:
        if merged and start <= merged[-1][1] + SOURCE_SUBTITLE_MERGE_GAP_SECONDS:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _source_subtitle_interior_ranges(duration, segments):
    ranges = _source_subtitle_speech_ranges(duration, segments)
    interior = []
    for start, end in ranges:
        padding = min(SOURCE_SUBTITLE_SPEECH_PADDING_SECONDS, (end - start) / 2)
        inner_start = start + padding
        inner_end = end - padding
        if inner_end <= inner_start:
            center = (start + end) / 2
            interior.append((center, center))
        else:
            interior.append((inner_start, inner_end))
    return interior


def _source_subtitle_timestamps(duration, segments=None, count=SOURCE_SUBTITLE_CANDIDATE_COUNT):
    ranges = _source_subtitle_interior_ranges(duration, segments)
    count = max(2, int(count or SOURCE_SUBTITLE_CANDIDATE_COUNT))
    weights = [max(end - start, 0.01) for start, end in ranges]
    total = sum(weights)
    if total <= 0:
        return []
    targets = [total * (index + 0.5) / count for index in range(count)]
    timestamps = []
    for target in targets:
        elapsed = 0.0
        for (start, end), weight in zip(ranges, weights):
            length = end - start
            if target <= elapsed + weight or (start, end) == ranges[-1]:
                if length <= 0:
                    value = start
                else:
                    value = start + length * max(0.0, min(1.0, (target - elapsed) / weight))
                timestamps.append(_round_source_subtitle_timestamp(value, start, end))
                break
            elapsed += weight
    return list(dict.fromkeys(timestamps))


def _source_subtitle_sampling_summary(duration, segments, timestamps=None, layout="montage4"):
    ranges = _source_subtitle_speech_ranges(duration, segments)
    return {
        "source": "asr_speech_ranges",
        "speechRangeCount": len(ranges),
        "speechDurationSeconds": round(sum(end - start for start, end in ranges), 2),
        "sampleCount": len(timestamps or []),
        "candidateFrameCount": SOURCE_SUBTITLE_CANDIDATE_COUNT if layout == "montage4" else SOURCE_SUBTITLE_SAMPLE_COUNT,
        "inputImageCount": SOURCE_SUBTITLE_SAMPLE_COUNT,
        "inputLayout": layout,
        "montageTileCount": SOURCE_SUBTITLE_MONTAGE_TILE_COUNT if layout == "montage4" else 1,
        "cropRatio": SOURCE_SUBTITLE_MONTAGE_CROP_RATIO if layout == "montage4" else 0,
        "speechPaddingSeconds": SOURCE_SUBTITLE_SPEECH_PADDING_SECONDS,
        "mergeGapSeconds": SOURCE_SUBTITLE_MERGE_GAP_SECONDS,
    }


def source_subtitle_evidence_dir(job_id):
    return Path(YOUTUBE_PROCESSED_DIR) / f"{str(job_id or '').strip()}_source_subtitle_audit"


def _compose_source_subtitle_montages(frame_items, output_dir=None, crop_ratio=SOURCE_SUBTITLE_MONTAGE_CROP_RATIO, tile_width=SOURCE_SUBTITLE_MONTAGE_TILE_WIDTH, tile_height=SOURCE_SUBTITLE_MONTAGE_TILE_HEIGHT):
    if len(frame_items) < SOURCE_SUBTITLE_MONTAGE_TILE_COUNT or len(frame_items) % SOURCE_SUBTITLE_MONTAGE_TILE_COUNT:
        raise ValueError("原视频字幕拼图输入帧数必须是 4 的倍数")
    ffmpeg = _resolve_ffmpeg_command()
    temporary_dir = tempfile.TemporaryDirectory(prefix="vidferry-source-subtitle-montage-") if output_dir is None else None
    montage_dir = Path(temporary_dir.name) if temporary_dir else Path(output_dir)
    montage_dir.mkdir(parents=True, exist_ok=True)
    font_candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    font_path = next((path for path in font_candidates if path.is_file()), None)
    for stale_frame in montage_dir.glob("frame_*.jpg"):
        stale_frame.unlink(missing_ok=True)
    montages = []
    try:
        for montage_index in range(len(frame_items) // SOURCE_SUBTITLE_MONTAGE_TILE_COUNT):
            items = frame_items[montage_index * SOURCE_SUBTITLE_MONTAGE_TILE_COUNT:(montage_index + 1) * SOURCE_SUBTITLE_MONTAGE_TILE_COUNT]
            inputs = []
            filters = []
            for tile_index, item in enumerate(items):
                inputs.extend(["-i", str(item["path"])])
                label = f"f{int(item['frameIndex']):02d}"
                escaped_label = label.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
                crop = f"crop=iw:ih*{float(crop_ratio):.4f}:0:ih*(1-{float(crop_ratio):.4f})," if crop_ratio else ""
                drawtext = ""
                if font_path:
                    escaped_font = str(font_path).replace("\\", "/").replace(":", "\\:")
                    drawtext = f"drawtext=fontfile='{escaped_font}':text='{escaped_label}':x=8:y=8:fontcolor=white:fontsize=18:box=1:boxcolor=black@0.55"
                chain = f"{crop}scale={int(tile_width)}:{int(tile_height)}"
                if drawtext:
                    chain += "," + drawtext
                filters.append(
                    f"[{tile_index}:v]{chain}[tile{tile_index}]"
                )
            layout = f"0_0|{int(tile_width)}_0|0_{int(tile_height)}|{int(tile_width)}_{int(tile_height)}"
            filters.append("[tile0][tile1][tile2][tile3]xstack=inputs=4:layout=" + layout + "[montage]")
            output_path = montage_dir / f"frame_{montage_index + 1}.jpg"
            command = [
                ffmpeg, "-y", *inputs,
                "-filter_complex", ";".join(filters),
                "-map", "[montage]", "-frames:v", "1", str(output_path),
            ]
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if not output_path.is_file() or output_path.stat().st_size <= 0:
                raise RuntimeError(f"原视频字幕拼图未生成 : frame = {output_path.name}")
            source_frames = [
                {"frameIndex": int(item["frameIndex"]), "timestampSeconds": float(item["timestampSeconds"])}
                for item in items
            ]
            montages.append({
                "frameIndex": montage_index + 1,
                "timestampSeconds": source_frames[0]["timestampSeconds"],
                "sourceFrames": source_frames,
                "dataUrl": "data:image/jpeg;base64," + base64.b64encode(output_path.read_bytes()).decode("ascii"),
                "assetName": output_path.name if output_dir is not None else "",
            })
    finally:
        if temporary_dir is not None:
            temporary_dir.cleanup()
    return montages


def _extract_source_subtitle_frames(video_path, timestamps, evidence_dir=None, *, layout="individual"):
    ffmpeg = _resolve_ffmpeg_command()
    timestamps = list(timestamps or [])
    if layout == "montage4" and len(timestamps) % SOURCE_SUBTITLE_MONTAGE_TILE_COUNT:
        raise ValueError("原视频字幕拼图采样帧数必须是 4 的倍数")
    temporary_dir = tempfile.TemporaryDirectory(prefix="vidferry-source-subtitles-")
    candidate_dir = Path(temporary_dir.name) / "candidates"
    candidate_dir.mkdir(parents=True, exist_ok=True)
    output_dir = Path(evidence_dir) if evidence_dir is not None else None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for stale_frame in output_dir.glob("frame_*.jpg"):
            stale_frame.unlink(missing_ok=True)
    try:
        frame_items = []
        for index, timestamp in enumerate(timestamps, start=1):
            frame_path = candidate_dir / f"frame_{index}.jpg"
            command = [
                ffmpeg, "-y", "-ss", f"{timestamp:.2f}", "-i", str(video_path),
                "-frames:v", "1", "-vf", f"scale='min({SOURCE_SUBTITLE_FRAME_WIDTH},iw)':-2", str(frame_path),
            ]
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if not frame_path.is_file() or frame_path.stat().st_size <= 0:
                raise RuntimeError(f"原视频字幕帧文件未生成 : frame = {index}")
            frame_items.append({"frameIndex": index, "timestampSeconds": timestamp, "path": frame_path})
        if layout == "montage4":
            frames = _compose_source_subtitle_montages(frame_items, output_dir=output_dir)
        else:
            frames = [
                {
                    "frameIndex": item["frameIndex"],
                    "timestampSeconds": item["timestampSeconds"],
                    "dataUrl": "data:image/jpeg;base64," + base64.b64encode(item["path"].read_bytes()).decode("ascii"),
                    "assetName": f"frame_{item['frameIndex']}.jpg" if output_dir is not None else "",
                }
                for item in frame_items
            ]
            if output_dir is not None:
                for item in frame_items:
                    (output_dir / f"frame_{item['frameIndex']}.jpg").write_bytes(item["path"].read_bytes())
    finally:
        temporary_dir.cleanup()
    if len(frames) < 2:
        raise RuntimeError("原视频字幕识别未能抽取至少两帧")
    return frames


def validate_source_subtitle_result(value, _frame_count=None):
    if not isinstance(value, dict) or set(value) != {"classification", "reason"}:
        raise ValueError("原视频字幕决策返回字段不合法")
    classification = str(value.get("classification") or "").strip()
    if classification not in {"zh", "non_zh", "none"}:
        raise ValueError("classification 必须是 zh、non_zh 或 none")
    reason = str(value.get("reason") or "").strip()
    if not reason:
        raise ValueError("reason 不能为空")
    return {
        "classification": classification,
        "reason": reason[:500],
    }


def resolve_source_subtitle_decision(mode, classification="unknown", requested_mask=False):
    mode = str(mode or "legacy").strip()
    classification = str(classification or "unknown").strip()
    if mode == "legacy":
        return None
    if mode == "original":
        return {"translationEnabled": False, "subtitleMaskEnabled": False, "effectiveAction": "original"}
    if mode == "force_burn":
        mask = bool(requested_mask)
        return {
            "translationEnabled": True,
            "subtitleMaskEnabled": mask,
            "effectiveAction": "mask_and_burn" if mask else "burn",
        }
    if classification == "zh":
        return {"translationEnabled": False, "subtitleMaskEnabled": False, "effectiveAction": "original_zh"}
    if classification == "none":
        return {"translationEnabled": True, "subtitleMaskEnabled": False, "effectiveAction": "burn"}
    if classification == "non_zh":
        return {"translationEnabled": True, "subtitleMaskEnabled": True, "effectiveAction": "mask_and_burn"}
    return {
        "translationEnabled": True,
        "subtitleMaskEnabled": True,
        "effectiveAction": "mask_and_burn",
    }


def _source_subtitle_analysis(
    mode,
    classification,
    reason,
    status,
    elapsed_seconds=0,
    requested_mask=False,
    fallback_translation_enabled=None,
    attempts=None,
    evidence_frames=None,
    runtime=None,
    sampling=None,
    fallback_source="",
    fallback_reason="",
    confidence="",
    confidence_score=None,
    confidence_reasons=None,
    ocr=None,
):
    decision = resolve_source_subtitle_decision(
        mode,
        classification=classification,
        requested_mask=requested_mask,
    )
    burn_subtitles = bool((decision or {}).get("translationEnabled"))
    subtitle_mask_enabled = bool((decision or {}).get("subtitleMaskEnabled"))
    if decision is None and fallback_translation_enabled is not None:
        burn_subtitles = bool(fallback_translation_enabled)
        subtitle_mask_enabled = bool(requested_mask and burn_subtitles)
    result = {
        "analysisVersion": SOURCE_SUBTITLE_ANALYSIS_VERSION,
        "status": status,
        "classification": classification,
        "burnSubtitles": burn_subtitles,
        "subtitleMaskEnabled": subtitle_mask_enabled,
        "reason": str(reason or "")[:500],
        "decision": decision,
        "elapsedSeconds": round(float(elapsed_seconds or 0), 2),
        "attempts": attempts or [],
        "evidenceFrames": evidence_frames or [],
        "runtime": runtime or {},
        "sampling": sampling or {},
    }
    if fallback_source:
        result["fallbackSource"] = fallback_source
    if fallback_reason:
        result["fallbackReason"] = str(fallback_reason)[:500]
    if confidence:
        result["confidence"] = confidence
    if confidence_score is not None:
        result["confidenceScore"] = round(float(confidence_score), 4)
    if confidence_reasons:
        result["confidenceReasons"] = list(confidence_reasons)[:8]
    if ocr:
        result["ocr"] = ocr
    if status == "degraded" and classification == "unknown" and fallback_source in {"ocr", "conservative"}:
        result["decision"] = {
            "translationEnabled": True,
            "subtitleMaskEnabled": False,
            "effectiveAction": "burn",
        }
        result["burnSubtitles"] = True
        result["subtitleMaskEnabled"] = False
    return result


def _source_subtitle_system_prompt():
    return (
        "你是视频原字幕识别器。只识别承担对白作用、位置稳定且随时间变化的字幕；"
        "忽略水印、招牌、弹幕、标题和界面文字。"
        "先确认文字是否是随时间变化的对白字幕，再判断对白语言。"
        "只要存在非中文对白字幕，即使同时存在中文对白，也返回 non_zh；"
        "只有在没有可确认的原视频对白字幕时才返回 none。"
        "只返回 JSON，不要返回 Markdown。"
        "参考示例："
        "观察到画面底部位置稳定、随镜头推进而更换的简体中文字幕，返回 "
        '{"classification":"zh","reason":"检测到位置稳定且随时间变化的中文对白字幕"}；'
        "观察到画面底部位置稳定、随对白更换的英文或韩文字幕，返回 "
        '{"classification":"non_zh","reason":"检测到非中文对白字幕"}；'
        "观察到只有固定角标、水印、标题、招牌、弹幕或界面文字，没有对白字幕，返回 "
        '{"classification":"none","reason":"未发现原视频对白字幕"}；'
        "中文对白和非中文对白同时出现时，返回 "
        '{"classification":"non_zh","reason":"存在非中文对白字幕"}。'
    )


def _source_subtitle_user_prompt(frame_count, montage=False):
    if montage:
        return (
            f"分析以下按时间排序的 {frame_count} 张 2×2 拼图。每张图片包含 4 个按时间顺序排列的子帧，"
            "子帧顺序为左上、右上、左下、右下；请综合全部子帧判断原视频对白字幕。"
            "返回 classification(zh/non_zh/none) 和 reason。"
            "中文对白字幕返回 zh；存在非中文对白字幕时返回 non_zh；没有原视频对白字幕时返回 none。"
        )
    return (
        f"分析以下按时间排序的 {frame_count} 帧。返回 classification(zh/non_zh/none) 和 reason。"
        "中文对白字幕返回 zh；存在非中文对白字幕时返回 non_zh；没有原视频对白字幕时返回 none。"
    )


def _source_subtitle_messages(frames, retry_reason=""):
    montage = any(frame.get("sourceFrames") for frame in frames)
    prompt = _source_subtitle_user_prompt(len(frames), montage=montage)
    if retry_reason:
        prompt += (
            " 上一次检查失败，失败原因如下；请重新检查全部视频帧并只返回合法 JSON："
            f" {str(retry_reason)[:500]}"
        )
    content = [{"type": "text", "text": prompt}]
    for frame in frames:
        if frame.get("sourceFrames"):
            mapping = ", ".join(
                f"f{int(item['frameIndex']):02d}"
                for item in frame["sourceFrames"]
            )
            label = f"montageIndex={frame['frameIndex']}, sourceFrames=[{mapping}]"
        else:
            label = f"frameIndex={frame['frameIndex']}"
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": frame["dataUrl"]}})
    return [
        {"role": "system", "content": _source_subtitle_system_prompt()},
        {"role": "user", "content": content},
    ]


def _run_source_subtitle_attempt(job, video_path, duration, telemetry, max_tokens, retry_reason="", asr_segments=None):
    timestamps = _source_subtitle_timestamps(duration, asr_segments, count=SOURCE_SUBTITLE_CANDIDATE_COUNT)
    if len(timestamps) < 2:
        raise RuntimeError("ASR 语音区间不足以抽取至少两帧")
    evidence_dir = source_subtitle_evidence_dir((job or {}).get("id"))
    input_layout = "montage4"
    try:
        try:
            frames = _extract_source_subtitle_frames(video_path, timestamps, evidence_dir, layout=input_layout)
        except TypeError:
            # 兼容测试或外部扩展仍使用旧的三参数抽帧函数。
            frames = _extract_source_subtitle_frames(video_path, timestamps, evidence_dir)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as montage_exc:
        _logger.warning(
            "source subtitle montage fallback : job_id = %s | error_type = %s | reason = %s",
            (job or {}).get("id") or "-", type(montage_exc).__name__, str(montage_exc)[:300],
        )
        timestamps = _source_subtitle_timestamps(duration, asr_segments, count=SOURCE_SUBTITLE_SAMPLE_COUNT)
        if len(timestamps) < 2:
            raise RuntimeError("ASR 语音区间不足以抽取至少两帧") from montage_exc
        input_layout = "individual"
        frames = _extract_source_subtitle_frames(video_path, timestamps, evidence_dir, layout=input_layout)
    result, usage, _ = call_json_contract(
        messages=_source_subtitle_messages(frames, retry_reason),
        contract_id="source_subtitle_analysis",
        validator=validate_source_subtitle_result,
        model=MULTIMODAL_LLM_MODEL,
        api_key=MULTIMODAL_LLM_API_KEY,
        base_url=MULTIMODAL_LLM_BASE_URL,
        timeout=LLM_TIMEOUT,
        temperature=0.1,
        max_tokens=max_tokens,
        max_attempts=1,
        prompt_version="source-subtitle-v4",
        telemetry=telemetry,
        profile_channel="multimodal",
    )
    return result, usage, [
        {
            "frameIndex": frame["frameIndex"],
            "timestampSeconds": frame["timestampSeconds"],
            "assetName": frame.get("assetName") or f"frame_{frame['frameIndex']}.jpg",
            **({"sourceFrames": frame["sourceFrames"]} if frame.get("sourceFrames") else {}),
        }
        for frame in frames
    ]


def _source_subtitle_runtime(multimodal=None, frames_available=False):
    return {
        "provider": "openai-compatible" if MULTIMODAL_LLM_BASE_URL else "",
        "model": str(MULTIMODAL_LLM_MODEL or ""),
        "multimodalConfigured": bool(MULTIMODAL_LLM_API_KEY and MULTIMODAL_LLM_BASE_URL and MULTIMODAL_LLM_MODEL),
        "multimodalReady": bool((multimodal or {}).get("ready")),
        "visionReady": bool((multimodal or {}).get("visionReady")),
        "frameExtractor": "ffmpeg",
        "framesAvailable": bool(frames_available),
    }


def _run_source_subtitle_ocr_fallback(job, video_path, duration, asr_segments, sampling, fallback_reason):
    from .source_subtitle_ocr import analyze_source_subtitle_ocr

    ocr_started = time.monotonic()
    _logger.info(
        "source subtitle ocr fallback started : job_id = %s | reason_type = %s | frame_count = %s",
        (job or {}).get("id") or "-", type(fallback_reason).__name__ if isinstance(fallback_reason, Exception) else "multimodal_unavailable", SOURCE_SUBTITLE_SAMPLE_COUNT,
    )
    try:
        if (
            getattr(analyze_source_subtitle_ocr, "__module__", "") == "app.core.source_subtitle_ocr"
            and importlib.util.find_spec("paddleocr") is None
        ):
            raise RuntimeError("本地 OCR 可选依赖未安装")
        timestamps = _source_subtitle_timestamps(duration, asr_segments, count=SOURCE_SUBTITLE_SAMPLE_COUNT)
        evidence_dir = source_subtitle_evidence_dir((job or {}).get("id") or "unknown")
        try:
            frames = _extract_source_subtitle_frames(video_path, timestamps, evidence_dir, layout="individual")
        except TypeError as exc:
            # Keep compatibility with the legacy three-argument extractor hook.
            if "layout" not in str(exc):
                raise
            frames = _extract_source_subtitle_frames(video_path, timestamps, evidence_dir)
        result = analyze_source_subtitle_ocr(frames)
        classification = result.get("classification") or "unknown"
        confidence = result.get("confidence") or "low"
        decision = resolve_source_subtitle_decision("auto", classification)
        if confidence != "high" or classification not in {"zh", "non_zh"} or not result.get("textChanges"):
            classification = "unknown"
            confidence = "low"
            decision = {"translationEnabled": True, "subtitleMaskEnabled": False, "effectiveAction": "burn"}
        sampling = dict(sampling or {})
        sampling.update({"sampleCount": len(frames), "inputLayout": "individual", "inputImageCount": len(frames), "candidateFrameCount": len(frames)})
        analysis = _source_subtitle_analysis(
            "auto", classification, result.get("confidenceReasons", ["本地 OCR 降级判断"])[0], "degraded",
            time.monotonic() - ocr_started, attempts=[{"attempt": "ocr", "status": "success", "maxTokens": 0}],
            evidence_frames=[{"frameIndex": frame["frameIndex"], "timestampSeconds": frame["timestampSeconds"], "assetName": frame.get("assetName") or f"frame_{frame['frameIndex']}.jpg"} for frame in frames],
            runtime={**_source_subtitle_runtime({}, True), "fallbackSource": "ocr"}, sampling=sampling,
            fallback_source="ocr", fallback_reason=str(fallback_reason)[:500], confidence=confidence,
            confidence_score=result.get("confidenceScore"), confidence_reasons=result.get("confidenceReasons"), ocr=result.get("ocr"),
        )
        analysis["decision"] = decision
        analysis["burnSubtitles"] = bool(decision["translationEnabled"])
        analysis["subtitleMaskEnabled"] = bool(decision["subtitleMaskEnabled"])
        _logger.info(
            "source subtitle ocr fallback completed : job_id = %s | status = degraded | classification = %s | confidence = %s | duration_ms = %s",
            (job or {}).get("id") or "-", classification, confidence, round((time.monotonic() - ocr_started) * 1000, 2),
        )
        return analysis, {}
    except Exception as exc:
        _logger.exception(
            "source subtitle ocr fallback failed : job_id = %s | error_type = %s | duration_ms = %s",
            (job or {}).get("id") or "-", type(exc).__name__, round((time.monotonic() - ocr_started) * 1000, 2),
        )
        return None, exc


def analyze_source_subtitles(job, video_path, duration, telemetry=None, asr_segments=None):
    mode = str((job or {}).get("subtitleMode") or "legacy")
    requested_mask = bool((job or {}).get("subtitleMaskEnabled"))
    if mode != "auto":
        return _source_subtitle_analysis(
            mode,
            "unknown",
            "当前字幕模式无需执行 LLM 判断",
            "skipped",
            requested_mask=requested_mask,
            fallback_translation_enabled=(job or {}).get("translationEnabled", True),
            runtime=_source_subtitle_runtime(),
        ), {}

    started_at = time.monotonic()
    sampling = _source_subtitle_sampling_summary(
        duration, asr_segments,
        _source_subtitle_timestamps(duration, asr_segments, count=SOURCE_SUBTITLE_CANDIDATE_COUNT),
    )
    if len(_source_subtitle_timestamps(duration, asr_segments, count=SOURCE_SUBTITLE_CANDIDATE_COUNT)) < 2:
        reason = "ASR 未提供足够语音时间范围，跳过原视频字幕视觉判断"
        _logger.info(
            "source subtitle analysis skipped : job_id = %s | reason = %s | speech_range_count = %s",
            (job or {}).get("id") or "-", reason, sampling["speechRangeCount"],
        )
        return _source_subtitle_analysis(
            mode,
            "none",
            reason,
            "skipped",
            time.monotonic() - started_at,
            attempts=[],
            runtime=_source_subtitle_runtime(),
            sampling=sampling,
        ), {}
    multimodal = (get_llm_config_status() or {}).get("multimodal") or {}
    attempts = []
    if not (MULTIMODAL_LLM_API_KEY and MULTIMODAL_LLM_BASE_URL and MULTIMODAL_LLM_MODEL):
        reason = "未配置多模态模型"
        _logger.warning("source subtitle analysis unavailable : job_id = %s | reason = %s", (job or {}).get("id") or "-", reason)
        ocr_result, _ocr_error = _run_source_subtitle_ocr_fallback(job, video_path, duration, asr_segments, sampling, reason)
        if ocr_result:
            return ocr_result, {}
        return _source_subtitle_analysis(mode, "unknown", reason, "degraded", time.monotonic() - started_at, attempts=attempts, runtime=_source_subtitle_runtime(multimodal), fallback_source="conservative", fallback_reason=reason), {}
    if not multimodal.get("ready") or not multimodal.get("visionReady"):
        reason = multimodal.get("message") or "多模态模型不支持图片输入"
        _logger.warning("source subtitle analysis unavailable : job_id = %s | reason = %s", (job or {}).get("id") or "-", reason)
        ocr_result, _ocr_error = _run_source_subtitle_ocr_fallback(job, video_path, duration, asr_segments, sampling, reason)
        if ocr_result:
            return ocr_result, {}
        return _source_subtitle_analysis(mode, "unknown", reason, "degraded", time.monotonic() - started_at, attempts=attempts, runtime=_source_subtitle_runtime(multimodal), fallback_source="conservative", fallback_reason=reason), {}
    evidence_frames = []
    try:
        result, usage, evidence_frames = _run_source_subtitle_attempt(
            job, video_path, duration, telemetry, SOURCE_SUBTITLE_FIRST_MAX_TOKENS,
            asr_segments=asr_segments,
        )
        sampling["sampleCount"] = len(evidence_frames)
        sampling["inputLayout"] = "montage4" if any(frame.get("sourceFrames") for frame in evidence_frames) else "individual"
        sampling["inputImageCount"] = len(evidence_frames)
        sampling["candidateFrameCount"] = sum(len(frame.get("sourceFrames") or []) for frame in evidence_frames) or len(evidence_frames)
        attempts.append({"attempt": 1, "status": "success", "maxTokens": SOURCE_SUBTITLE_FIRST_MAX_TOKENS})
        return _source_subtitle_analysis(
            mode,
            result["classification"],
            result["reason"],
            "success",
            time.monotonic() - started_at,
            attempts=attempts,
            evidence_frames=evidence_frames,
            runtime=_source_subtitle_runtime(multimodal, True),
            sampling=sampling,
        ), usage
    except (LLMContractError, LLMRequestError, OSError, TimeoutError, subprocess.SubprocessError) as first_exc:
        first_reason = f"{first_exc.__class__.__name__}: {str(first_exc)[:500]}"
        attempts.append({"attempt": 1, "status": "failed", "maxTokens": SOURCE_SUBTITLE_FIRST_MAX_TOKENS, "reason": first_reason})
        _logger.warning(
            "source subtitle analysis attempt failed : job_id = %s | attempt = 1 | error_type = %s | reason = %s",
            (job or {}).get("id") or "-", type(first_exc).__name__, first_reason,
        )
        try:
            result, usage, evidence_frames = _run_source_subtitle_attempt(
                job,
                video_path,
                duration,
                telemetry,
                SOURCE_SUBTITLE_RETRY_MAX_TOKENS,
                retry_reason=first_reason,
                asr_segments=asr_segments,
            )
            sampling["sampleCount"] = len(evidence_frames)
            sampling["inputLayout"] = "montage4" if any(frame.get("sourceFrames") for frame in evidence_frames) else "individual"
            sampling["inputImageCount"] = len(evidence_frames)
            sampling["candidateFrameCount"] = sum(len(frame.get("sourceFrames") or []) for frame in evidence_frames) or len(evidence_frames)
            attempts.append({"attempt": 2, "status": "success", "maxTokens": SOURCE_SUBTITLE_RETRY_MAX_TOKENS})
            return _source_subtitle_analysis(
                mode,
                result["classification"],
                result["reason"],
                "success",
                time.monotonic() - started_at,
                attempts=attempts,
                evidence_frames=evidence_frames,
                runtime=_source_subtitle_runtime(multimodal, True),
                sampling=sampling,
            ), usage
        except (LLMContractError, LLMRequestError, OSError, TimeoutError, subprocess.SubprocessError) as retry_exc:
            reason = f"首次检查失败 : {first_reason}；二次检查失败 : {retry_exc.__class__.__name__}: {str(retry_exc)[:300]}"
            attempts.append({"attempt": 2, "status": "failed", "maxTokens": SOURCE_SUBTITLE_RETRY_MAX_TOKENS, "reason": f"{retry_exc.__class__.__name__}: {str(retry_exc)[:300]}"})
            _logger.warning(
                "source subtitle analysis attempt failed : job_id = %s | attempt = 2 | error_type = %s | reason = %s",
                (job or {}).get("id") or "-", type(retry_exc).__name__, reason,
                exc_info=True,
            )
        ocr_result, _ocr_error = _run_source_subtitle_ocr_fallback(
            job, video_path, duration, asr_segments, sampling, reason,
        )
        if ocr_result:
            ocr_result["attempts"] = attempts + ocr_result.get("attempts", [])
            return ocr_result, {}
        return _source_subtitle_analysis(
            mode,
            "unknown",
            reason,
            "degraded",
            time.monotonic() - started_at,
            attempts=attempts,
            evidence_frames=evidence_frames,
            runtime=_source_subtitle_runtime(multimodal, bool(evidence_frames)),
            sampling=sampling,
            fallback_source="conservative",
            fallback_reason=reason,
        ), {}
