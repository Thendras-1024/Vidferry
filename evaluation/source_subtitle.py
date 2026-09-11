"""原视频字幕识别数据集、运行器和指标。"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import subprocess
import time
from pathlib import Path

from .io import PROJECT_ROOT, load_jsonl, write_jsonl


SOURCE_SUBTITLE_SUITE = "source_subtitle"
SOURCE_SUBTITLE_LABELS = {"zh", "non_zh", "none"}
SOURCE_SUBTITLE_SEGMENTS = 5
SOURCE_SUBTITLE_DATASET_FRAMES = 30
SOURCE_SUBTITLE_EVAL_FRAMES = (12, 30)
SOURCE_SUBTITLE_MONTAGE_CANDIDATE_FRAMES = 48
SOURCE_SUBTITLE_MONTAGE_IMAGES = 12


def source_subtitle_frame_indices(total=SOURCE_SUBTITLE_DATASET_FRAMES, count=12):
    """Return deterministic 1-based indices spanning the complete frame set."""
    total = int(total)
    count = int(count)
    if total < 2 or count < 2 or count > total:
        raise ValueError("frame count must satisfy 2 <= count <= total")
    values = [round(index * (total - 1) / (count - 1)) for index in range(count)]
    if len(set(values)) != count:
        raise ValueError("frame selection produced duplicate indices")
    return [value + 1 for value in values]


def _sample_asr_ranges(duration, segments, count):
    from app.core.source_subtitle_service import _source_subtitle_timestamps

    return _source_subtitle_timestamps(duration, segments, count=int(count))


def source_subtitle_segment_timestamps(duration, segment_index, *, segment_count=SOURCE_SUBTITLE_SEGMENTS, frame_count=SOURCE_SUBTITLE_DATASET_FRAMES, speech_segments=None):
    duration = max(0.1, float(duration or 0.1))
    segment_count = max(1, int(segment_count))
    segment_index = int(segment_index)
    if not 1 <= segment_index <= segment_count:
        raise ValueError("segment_index is out of range")
    if speech_segments is not None:
        return _sample_asr_ranges(duration, speech_segments, int(frame_count))
    start = duration * (segment_index - 1) / segment_count
    end = duration * segment_index / segment_count
    inner_start = start + (end - start) * 0.05
    inner_end = start + (end - start) * 0.95
    step = (inner_end - inner_start) / (int(frame_count) - 1)
    return [round(inner_start + step * index, 2) for index in range(int(frame_count))]


def _safe_error(exc):
    detail = " ".join(str(exc).split())[:300]
    detail = re.sub(r"sk-[A-Za-z0-9_-]{12,}", "[已隐藏敏感凭证]", detail)
    detail = re.sub(r"(?i)\b[A-Z]:\\[^\s\"'，。；;]+", "[已隐藏本机路径]", detail)
    return {"type": exc.__class__.__name__, "message": detail}


def _sha256(path, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while chunk := source.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _ffprobe_command(ffmpeg):
    candidate = Path(str(ffmpeg)).with_name("ffprobe.exe" if str(ffmpeg).lower().endswith(".exe") else "ffprobe")
    return str(candidate) if candidate.is_file() else "ffprobe"


def probe_video_duration(video_path, ffmpeg):
    ffprobe = _ffprobe_command(ffmpeg)
    try:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        duration = float(result.stdout.strip())
        if duration > 0:
            return duration
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    result = subprocess.run([ffmpeg, "-i", str(video_path)], capture_output=True, check=False)
    text = result.stderr.decode("utf-8", errors="replace")
    match = re.search(r"Duration:\s+(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match:
        raise RuntimeError("无法读取视频时长")
    hours, minutes, seconds = match.groups()
    return float(hours) * 3600 + float(minutes) * 60 + float(seconds)


def _extract_frame(video_path, timestamp, output_path, ffmpeg):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y",
        "-ss",
        f"{float(timestamp):.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale='min(960,iw)':-2",
        str(output_path),
    ]
    subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if not output_path.is_file() or output_path.stat().st_size <= 0:
        raise RuntimeError(f"帧文件未生成 : frame = {output_path.name}")


def _relative(path):
    return str(Path(path).resolve().relative_to(PROJECT_ROOT.resolve())).replace("\\", "/")


def _case_id(video_id, segment_index):
    return f"source-subtitle-{video_id}-s{int(segment_index):02d}"


def build_source_subtitle_dataset(*, video_root, media_root, manifest_path, transcript_root=None, force=False, ffmpeg=None):
    from concurrent.futures import ThreadPoolExecutor
    from app.utils.ffmpeg_util import _resolve_ffmpeg_command

    video_root = Path(video_root).resolve()
    media_root = Path(media_root).resolve()
    manifest_path = Path(manifest_path).resolve()
    transcript_root = Path(transcript_root or PROJECT_ROOT / "videos" / "transcripts").resolve()
    ffmpeg = ffmpeg or _resolve_ffmpeg_command()
    videos = sorted(video_root.glob("*.mp4"), key=lambda path: path.name.casefold())
    if not videos:
        raise FileNotFoundError(f"未找到原始 MP4 : root = {video_root}")
    def build_one(video_path):
        video_id = video_path.stem
        try:
            duration = probe_video_duration(video_path, ffmpeg)
            digest = _sha256(video_path)
            transcript_path = transcript_root / f"{video_id}.json"
            transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
            transcript_segments = transcript.get("segments") or []
            if not transcript_segments:
                raise RuntimeError("ASR transcript has no segments")
        except Exception as exc:
            return [({
                "schemaVersion": 1,
                "id": _case_id(video_id, segment_index),
                "status": "error",
                "tags": ["source_subtitle", "frame_extraction"],
                "videoId": video_id,
                "media": _relative(video_path),
                "segmentIndex": segment_index,
                "goldLabel": "",
                "goldReason": "",
                "goldEvidenceFrameIndices": [],
                "goldConfidence": "",
                "goldSource": "gpt_visual_judge",
                "sampling": {"source": "asr_speech_ranges", "transcript": f"videos/transcripts/{video_id}.json"},
                "error": _safe_error(exc),
            }, None) for segment_index in range(1, SOURCE_SUBTITLE_SEGMENTS + 1)]
        output = []
        for segment_index in range(1, SOURCE_SUBTITLE_SEGMENTS + 1):
            case_id = _case_id(video_id, segment_index)
            segment_start = duration * (segment_index - 1) / SOURCE_SUBTITLE_SEGMENTS
            segment_end = duration * segment_index / SOURCE_SUBTITLE_SEGMENTS
            speech_segments = []
            for segment in transcript_segments:
                try:
                    start = max(segment_start, float(segment.get("start")))
                    end = min(segment_end, float(segment.get("end")))
                except (TypeError, ValueError, AttributeError):
                    continue
                if end > start:
                    speech_segments.append({"start": start, "end": end})
            timestamps = source_subtitle_segment_timestamps(
                duration, segment_index, speech_segments=speech_segments,
            )
            frame_dir = media_root / video_id / f"segment-{segment_index:02d}"
            frames = []
            error = None
            for frame_index, timestamp in enumerate(timestamps, start=1):
                frame_path = frame_dir / f"frame-{frame_index:03d}.jpg"
                try:
                    _extract_frame(video_path, timestamp, frame_path, ffmpeg)
                except Exception as exc:
                    error = _safe_error(exc)
                    break
                frames.append({"frameIndex": frame_index, "timestampSeconds": timestamp, "media": _relative(frame_path)})
            row = {
                "schemaVersion": 1,
                "id": case_id,
                "status": "error" if error else "pending",
                "tags": ["source_subtitle", "original_video"],
                "videoId": video_id,
                "media": _relative(video_path),
                "videoSha256": digest,
                "durationSeconds": round(duration, 2),
                "segmentIndex": segment_index,
                "segmentStartSeconds": round(duration * (segment_index - 1) / SOURCE_SUBTITLE_SEGMENTS, 2),
                "segmentEndSeconds": round(duration * segment_index / SOURCE_SUBTITLE_SEGMENTS, 2),
                "sampling": {
                    "source": "asr_speech_ranges",
                    "transcript": f"videos/transcripts/{video_id}.json",
                    "speechRangeCount": len(speech_segments),
                    "speechDurationSeconds": round(sum(item["end"] - item["start"] for item in speech_segments), 2),
                    "sampleCount": len(timestamps),
                },
                "frames": frames,
                "frameCount": len(frames),
                "evalFrameIndices": {str(count): source_subtitle_frame_indices(len(frames), count) if len(frames) >= count else [] for count in SOURCE_SUBTITLE_EVAL_FRAMES},
                "goldLabel": "",
                "goldReason": "",
                "goldEvidenceFrameIndices": [],
                "goldConfidence": "",
                "goldSource": "gpt_visual_judge",
            }
            if error:
                row["error"] = error
            annotation = None if error else {"id": case_id, "goldLabel": "", "goldReason": "", "goldEvidenceFrameIndices": [], "goldConfidence": "", "goldSource": "gpt_visual_judge", "needsReview": False}
            output.append((row, annotation))
        return output

    rows = []
    annotation_rows = []
    with ThreadPoolExecutor(max_workers=min(4, len(videos))) as executor:
        for video_output in executor.map(build_one, videos):
            for row, annotation in video_output:
                rows.append(row)
                if annotation:
                    annotation_rows.append(annotation)
    if manifest_path.exists() and not force:
        raise FileExistsError(f"评测清单已存在 : file = {manifest_path}")
    write_jsonl(manifest_path, rows)
    annotation_path = manifest_path.with_name(manifest_path.stem + ".annotations.jsonl")
    if force or not annotation_path.exists():
        write_jsonl(annotation_path, annotation_rows)
    return {
        "videos": len(videos),
        "cases": len(rows),
        "readyForAnnotation": sum(row["status"] == "pending" for row in rows),
        "errors": sum(row["status"] == "error" for row in rows),
        "manifest": str(manifest_path),
        "annotations": str(annotation_path),
        "frames": sum(row.get("frameCount", 0) for row in rows),
    }


def apply_source_subtitle_annotations(*, manifest_path, annotations_path, output_path=None):
    manifest_path = Path(manifest_path)
    output_path = Path(output_path or manifest_path)
    rows = load_jsonl(manifest_path)
    annotations = {str(row.get("id") or ""): row for row in load_jsonl(annotations_path)}
    updated = 0
    errors = []
    for row in rows:
        annotation = annotations.get(row.get("id"))
        if row.get("status") == "error" or annotation is None:
            continue
        label = str(annotation.get("goldLabel") or "").strip()
        reason = str(annotation.get("goldReason") or "").strip()
        evidence = annotation.get("goldEvidenceFrameIndices") or []
        confidence = str(annotation.get("goldConfidence") or "").strip().lower()
        if label not in SOURCE_SUBTITLE_LABELS:
            errors.append(f"case_id = {row.get('id')} | goldLabel 无效")
            continue
        if not reason:
            errors.append(f"case_id = {row.get('id')} | goldReason 为空")
            continue
        max_evidence = 12 if str(row.get("inputLayout") or (row.get("sampling") or {}).get("inputLayout") or "individual") == "montage4" else 30
        if not isinstance(evidence, list) or any(int(value) < 1 or int(value) > max_evidence for value in evidence):
            errors.append(f"case_id = {row.get('id')} | evidence frame 无效")
            continue
        if confidence not in {"high", "medium", "low"}:
            errors.append(f"case_id = {row.get('id')} | goldConfidence 无效")
            continue
        row.update({
            "status": "ready",
            "goldLabel": label,
            "goldReason": reason[:500],
            "goldEvidenceFrameIndices": [int(value) for value in evidence],
            "goldConfidence": confidence,
            "goldSource": str(annotation.get("goldSource") or "gpt_visual_judge"),
            "needsReview": confidence != "high",
        })
        updated += 1
    if errors:
        raise ValueError("标注清单无效 : " + " | ".join(errors[:8]))
    write_jsonl(output_path, rows)
    return {"updated": updated, "total": len(rows), "output": str(output_path)}


def _frame_payload(case, frame_count, input_layout=None):
    frames = list(case.get("frames") or [])
    input_layout = str(input_layout or case.get("inputLayout") or "individual")
    if input_layout == "montage4":
        if frame_count != SOURCE_SUBTITLE_MONTAGE_IMAGES or len(frames) != SOURCE_SUBTITLE_MONTAGE_IMAGES:
            raise ValueError("montage4 评测必须使用 12 张拼图")
        selected = frames
    else:
        indices = (case.get("evalFrameIndices") or {}).get(str(frame_count))
        if frame_count == SOURCE_SUBTITLE_DATASET_FRAMES:
            indices = list(range(1, len(frames) + 1))
        indices = [int(value) for value in (indices or [])]
        by_index = {int(frame.get("frameIndex")): frame for frame in frames}
        selected = [by_index[index] for index in indices if index in by_index]
        if len(selected) != frame_count:
            raise ValueError(f"case frame count mismatch : expected = {frame_count} | actual = {len(selected)}")
    return [
        {
            "frameIndex": frame["frameIndex"],
            "timestampSeconds": frame["timestampSeconds"],
            "dataUrl": "data:image/jpeg;base64," + base64.b64encode((PROJECT_ROOT / frame["media"]).read_bytes()).decode("ascii"),
            "assetName": Path(frame["media"]).name,
            **({"sourceFrames": frame["sourceFrames"]} if frame.get("sourceFrames") else {}),
        }
        for frame in selected
    ]


def run_source_subtitle_case(case, frame_count=12, telemetry=None, input_layout=None):
    from app.config import LLM_TIMEOUT, MULTIMODAL_LLM_API_KEY, MULTIMODAL_LLM_BASE_URL, MULTIMODAL_LLM_MODEL
    from app.core.errors import LLMContractError, LLMRequestError
    from app.core.llm_harness import call_json_contract
    from app.core.source_subtitle_service import (
        SOURCE_SUBTITLE_FIRST_MAX_TOKENS,
        SOURCE_SUBTITLE_RETRY_MAX_TOKENS,
        _source_subtitle_messages,
        resolve_source_subtitle_decision,
        validate_source_subtitle_result,
    )

    frame_count = int(frame_count)
    if frame_count not in SOURCE_SUBTITLE_EVAL_FRAMES:
        raise ValueError(f"frame_count 仅支持 {SOURCE_SUBTITLE_EVAL_FRAMES}")
    input_layout = str(input_layout or case.get("inputLayout") or "individual")
    frames = _frame_payload(case, frame_count, input_layout=input_layout)
    attempts = []
    usage = []
    started = time.perf_counter()

    def run_attempt(max_tokens, retry_reason=""):
        return call_json_contract(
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
            telemetry=usage.append,
            profile_channel="multimodal",
        )

    result = None
    first_reason = ""
    try:
        result, first_usage, first_metadata = run_attempt(SOURCE_SUBTITLE_FIRST_MAX_TOKENS)
        attempts.append({"attempt": 1, "status": "success", "maxTokens": SOURCE_SUBTITLE_FIRST_MAX_TOKENS, "classification": str(result.get("classification") or "unknown"), "metadata": first_metadata})
        usage.append({"attempt": 1, "usage": first_usage})
    except (LLMContractError, LLMRequestError, OSError, TimeoutError, subprocess.SubprocessError) as exc:
        first_reason = f"{exc.__class__.__name__}: {str(exc)[:500]}"
        attempts.append({"attempt": 1, "status": "failed", "maxTokens": SOURCE_SUBTITLE_FIRST_MAX_TOKENS, "reason": first_reason})
        try:
            result, retry_usage, retry_metadata = run_attempt(SOURCE_SUBTITLE_RETRY_MAX_TOKENS, first_reason)
            attempts.append({"attempt": 2, "status": "success", "maxTokens": SOURCE_SUBTITLE_RETRY_MAX_TOKENS, "classification": str(result.get("classification") or "unknown"), "metadata": retry_metadata})
            usage.append({"attempt": 2, "usage": retry_usage})
        except (LLMContractError, LLMRequestError, OSError, TimeoutError, subprocess.SubprocessError) as retry_exc:
            retry_reason = f"{retry_exc.__class__.__name__}: {str(retry_exc)[:500]}"
            attempts.append({"attempt": 2, "status": "failed", "maxTokens": SOURCE_SUBTITLE_RETRY_MAX_TOKENS, "reason": retry_reason})
            result = None
    status = "success" if result else "degraded"
    classification = str((result or {}).get("classification") or "unknown")
    reason = str((result or {}).get("reason") or first_reason or "模型未返回有效分类")
    decision = resolve_source_subtitle_decision("auto", classification)
    return {
        "frameCount": frame_count,
        "inputLayout": input_layout,
        "inputImageCount": len(frames),
        "candidateFrameCount": sum(len(frame.get("sourceFrames") or []) for frame in frames) or len(frames),
        "classification": classification,
        "reason": reason[:500],
        "status": status,
        "decision": decision,
        "attempts": attempts,
        "usage": usage,
        "durationMs": round((time.perf_counter() - started) * 1000, 2),
        "dangerousFallback": bool(status != "success" and decision.get("effectiveAction") == "mask_and_burn"),
    }


def run_source_subtitle_ocr_case(case, frame_count=12, input_layout=None):
    """Run the local OCR path independently of the multimodal model."""
    from app.core.source_subtitle_ocr import analyze_source_subtitle_ocr
    from app.core.source_subtitle_service import resolve_source_subtitle_decision

    frame_count = int(frame_count)
    if frame_count not in SOURCE_SUBTITLE_EVAL_FRAMES:
        raise ValueError(f"frame_count 仅支持 {SOURCE_SUBTITLE_EVAL_FRAMES}")
    frames = _frame_payload(case, frame_count, input_layout=input_layout or case.get("inputLayout") or "individual")
    started = time.perf_counter()
    result = analyze_source_subtitle_ocr(frames)
    classification = str(result.get("classification") or "unknown")
    confidence = str(result.get("confidence") or "low")
    decision = resolve_source_subtitle_decision("auto", classification)
    if confidence != "high" or classification == "unknown":
        decision = {"translationEnabled": True, "subtitleMaskEnabled": True, "effectiveAction": "mask_and_burn"}
    return {
        "frameCount": frame_count,
        "inputLayout": input_layout or case.get("inputLayout") or "individual",
        "inputImageCount": len(frames),
        "candidateFrameCount": len(frames),
        "classification": classification,
        "reason": (result.get("confidenceReasons") or ["本地 OCR 评测"])[0],
        "status": "degraded",
        "fallbackSource": "ocr",
        "fallbackReason": "独立 OCR 评测，不调用多模态模型",
        "confidence": confidence,
        "confidenceScore": result.get("confidenceScore"),
        "confidenceReasons": result.get("confidenceReasons") or [],
        "ocr": result.get("ocr") or {},
        "decision": decision,
        "attempts": [{"attempt": "ocr", "status": "success", "maxTokens": 0}],
        "durationMs": round((time.perf_counter() - started) * 1000, 2),
        "dangerousFallback": bool(classification in {"zh", "none"} and decision.get("effectiveAction") == "mask_and_burn"),
    }


def score_source_subtitle_case(case, output):
    gold = str(case.get("goldLabel") or "").strip()
    predicted = str(output.get("classification") or "unknown").strip()
    decision = output.get("decision") or {}
    expected_action = {"zh": "original_zh", "non_zh": "mask_and_burn", "none": "burn"}.get(gold)
    first_attempt = next(iter(output.get("attempts") or []), {})
    first_predicted = str(first_attempt.get("classification") or "unknown")
    return {
        "goldLabel": gold,
        "predictedLabel": predicted,
        "correct": bool(gold in SOURCE_SUBTITLE_LABELS and predicted == gold),
        "firstAttemptPredictedLabel": first_predicted,
        "firstAttemptCorrect": bool(gold in SOURCE_SUBTITLE_LABELS and first_predicted == gold),
        "status": output.get("status"),
        "actionCorrect": bool(expected_action and decision.get("effectiveAction") == expected_action),
        "dangerousFallback": bool(gold in {"zh", "none"} and decision.get("effectiveAction") == "mask_and_burn"),
        "confidence": case.get("goldConfidence") or "",
        "predictedConfidence": output.get("confidence") or "",
        "fallbackSource": output.get("fallbackSource") or "",
    }


def aggregate_source_subtitle(rows, all_rows):
    labels = sorted(SOURCE_SUBTITLE_LABELS)
    matrix = {gold: {predicted: 0 for predicted in [*labels, "unknown"]} for gold in labels}
    for row in rows:
        metric = row.get("metrics") or {}
        gold, predicted = metric.get("goldLabel"), metric.get("predictedLabel")
        if gold in matrix:
            matrix[gold][predicted if predicted in matrix[gold] else "unknown"] += 1
    total = len(all_rows)
    successful = len(rows)
    correct = sum(bool((row.get("metrics") or {}).get("correct")) for row in rows)
    first_correct = sum(bool((row.get("metrics") or {}).get("firstAttemptCorrect")) for row in rows)
    action_correct = sum(bool((row.get("metrics") or {}).get("actionCorrect")) for row in rows)
    dangerous = sum(bool((row.get("metrics") or {}).get("dangerousFallback")) for row in all_rows)
    labeled_cases = sum((row.get("metrics") or {}).get("goldLabel") in SOURCE_SUBTITLE_LABELS for row in all_rows)
    def grouped(field, fallback="-"):
        result = {}
        for row in rows:
            case = row.get("input") or {}
            key = str(case.get(field) if case.get(field) is not None else fallback)
            item = result.setdefault(key, {"cases": 0, "correct": 0, "accuracy": None})
            item["cases"] += 1
            item["correct"] += int(bool((row.get("metrics") or {}).get("correct")))
        for item in result.values():
            item["accuracy"] = item["correct"] / item["cases"] if item["cases"] else None
        return result

    degraded = sum((row.get("output") or {}).get("status") == "degraded" for row in rows)
    unknown = sum((row.get("metrics") or {}).get("predictedLabel") == "unknown" for row in rows)
    fallback_rows = sum((row.get("metrics") or {}).get("fallbackSource") == "ocr" for row in rows)
    confidence_buckets = {}
    for row in rows:
        bucket = str((row.get("metrics") or {}).get("predictedConfidence") or "unknown")
        item = confidence_buckets.setdefault(bucket, {"cases": 0, "correct": 0, "accuracy": None})
        item["cases"] += 1
        item["correct"] += int(bool((row.get("metrics") or {}).get("correct")))
    for item in confidence_buckets.values():
        item["accuracy"] = item["correct"] / item["cases"] if item["cases"] else None
    raw_errors = [row for row in all_rows if row.get("status") != "success"]
    dataset_errors = sum(
        "frame_extraction" in (row.get("tags") or [])
        or bool((row.get("input") or {}).get("datasetError"))
        or not (row.get("input") or {}).get("goldLabel")
        or isinstance(row.get("error"), dict) and row.get("error", {}).get("type") in {
            "FileNotFoundError", "CalledProcessError", "VideoDecodeError"
        }
        for row in raw_errors
    )
    return {
        "sampleSize": total,
        "successfulCases": successful,
        "failedCases": total - successful,
        "accuracyOnCompleted": correct / successful if successful else None,
        "accuracyOnAllCases": correct / total if total else None,
        "firstAttemptAccuracyOnCompleted": first_correct / successful if successful else None,
        "firstAttemptAccuracyOnAllCases": first_correct / total if total else None,
        "actionAccuracyOnCompleted": action_correct / successful if successful else None,
        "dangerousFallbackCount": dangerous,
        "dangerousFallbackRate": dangerous / labeled_cases if labeled_cases else None,
        "dangerousFallbackRateOnAllCases": dangerous / total if total else None,
        "dangerousFallbackEligibleCases": labeled_cases,
        "statusCounts": {status: sum((row.get("output") or {}).get("status") == status for row in all_rows) for status in ("success", "degraded")},
        "unknownCount": unknown,
        "unknownRate": unknown / total if total else None,
        "degradedCount": degraded,
        "degradedRate": degraded / total if total else None,
        "fallbackCoverage": fallback_rows / successful if successful else None,
        "fallbackCount": fallback_rows,
        "byConfidence": confidence_buckets,
        "failureCounts": {
            "datasetError": dataset_errors,
            "evaluationError": len(raw_errors) - dataset_errors,
            "contractFailure": sum(
                any("LLMContractError" in str(attempt.get("reason") or "") for attempt in ((row.get("output") or {}).get("attempts") or []))
                for row in rows
            ),
            "emptyOrUnknown": unknown,
        },
        "confusionMatrix": matrix,
        "byVideo": grouped("videoId"),
        "bySegment": grouped("segmentIndex"),
        "byLabel": grouped("goldLabel"),
    }


def compare_source_subtitle_runs(run_12, run_30):
    rows_12 = {str(row.get("id")): row for row in load_jsonl(Path(run_12) / "raw.jsonl") if row.get("status") == "success"}
    rows_30 = {str(row.get("id")): row for row in load_jsonl(Path(run_30) / "raw.jsonl") if row.get("status") == "success"}
    paired = []
    for case_id in sorted(set(rows_12) & set(rows_30)):
        left = rows_12[case_id].get("metrics") or {}
        right = rows_30[case_id].get("metrics") or {}
        paired.append({
            "id": case_id,
            "goldLabel": left.get("goldLabel"),
            "frame12": left.get("predictedLabel"),
            "frame30": right.get("predictedLabel"),
            "correct12": bool(left.get("correct")),
            "correct30": bool(right.get("correct")),
            "correctedBy30": bool(not left.get("correct") and right.get("correct")),
            "regressedBy30": bool(left.get("correct") and not right.get("correct")),
        })
    return {
        "pairedCases": len(paired),
        "correctedBy30": sum(item["correctedBy30"] for item in paired),
        "regressedBy30": sum(item["regressedBy30"] for item in paired),
        "rows": paired,
    }
