"""本地 OCR 原视频字幕降级判断。"""

from __future__ import annotations

import base64
import hashlib
import importlib.metadata
import json
import re
import threading

OCR_ENGINE_NAME = "paddleocr"
OCR_LANGUAGE = "ch"
OCR_SUBTITLE_BAND_RATIO = 0.55
OCR_MIN_BOX_CONFIDENCE = 0.45
OCR_HIGH_CONFIDENCE = 0.72
OCR_MEDIUM_CONFIDENCE = 0.45
OCR_MIN_STABLE_FRAMES = 2
OCR_MIN_TEXT_CHARS = 2
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_LETTER_RE = re.compile(r"[A-Za-z\u3400-\u4dbf\u4e00-\u9fff]")
_OCR_INSTANCE = None
_OCR_LOCK = threading.Lock()


def _engine_version():
    try:
        return importlib.metadata.version(OCR_ENGINE_NAME)
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"


def _load_engine():
    global _OCR_INSTANCE
    if _OCR_INSTANCE is not None:
        return _OCR_INSTANCE
    with _OCR_LOCK:
        if _OCR_INSTANCE is not None:
            return _OCR_INSTANCE
        try:
            from paddleocr import PaddleOCR
        except ImportError as exc:
            raise RuntimeError("本地 OCR 未安装，请安装可选依赖 paddleocr 和 paddlepaddle") from exc
        options = {
            "lang": OCR_LANGUAGE,
            "device": "cpu",
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
        }
        try:
            _OCR_INSTANCE = PaddleOCR(**options)
        except TypeError:
            _OCR_INSTANCE = PaddleOCR(lang=OCR_LANGUAGE, use_angle_cls=False, use_gpu=False)
    return _OCR_INSTANCE


def _decode_frame(data_url):
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("本地 OCR 需要安装 opencv-python 和 numpy") from exc
    value = str(data_url or "")
    if "," not in value:
        raise ValueError("OCR 输入图片格式不合法")
    encoded = value.split(",", 1)[1]
    image = cv2.imdecode(np.frombuffer(base64.b64decode(encoded), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError("OCR 输入图片无法解码")
    return image


def _as_dict(value):
    if isinstance(value, dict):
        return value
    for name in ("json", "to_dict"):
        method = getattr(value, name, None)
        if callable(method):
            try:
                result = method()
            except Exception:
                continue
        else:
            result = method
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except (TypeError, ValueError):
                continue
        if isinstance(result, dict):
            return result
    return {}


def _box_center(box):
    to_list = getattr(box, "tolist", None)
    if callable(to_list):
        box = to_list()
    if not isinstance(box, (list, tuple)):
        return 0.5, 0.5
    points = []
    for point in box:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            try:
                points.append((float(point[0]), float(point[1])))
            except (TypeError, ValueError):
                pass
    if not points:
        return 0.5, 0.5
    return sum(point[0] for point in points) / len(points), sum(point[1] for point in points) / len(points)


def _normalise_results(raw):
    values = list(raw) if isinstance(raw, (list, tuple)) else [raw]
    records = []
    for item in values:
        payload = _as_dict(item)
        texts = payload.get("rec_texts") or payload.get("texts") or []
        scores = payload.get("rec_scores") or payload.get("scores") or []
        boxes = payload.get("rec_polys") or payload.get("dt_polys") or payload.get("boxes") or []
        if texts:
            for index, text in enumerate(texts):
                score = scores[index] if index < len(scores) else 0.0
                box = boxes[index] if index < len(boxes) else []
                try:
                    score = float(score)
                except (TypeError, ValueError):
                    score = 0.0
                records.append({"text": str(text or "").strip(), "score": score, "box": box})
            continue
        if isinstance(item, (list, tuple)):
            for entry in item:
                if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                    continue
                box, result = entry[0], entry[1]
                if isinstance(result, (list, tuple)):
                    text, score = (result[0] if result else ""), (result[1] if len(result) > 1 else 0.0)
                else:
                    text, score = result, 0.0
                try:
                    score = float(score)
                except (TypeError, ValueError):
                    score = 0.0
                records.append({"text": str(text or "").strip(), "score": score, "box": box})
    return [item for item in records if item["text"]]


def _recognise(engine, image):
    if callable(getattr(engine, "predict", None)):
        return _normalise_results(engine.predict(image))
    return _normalise_results(engine.ocr(image, cls=False))


def _language_counts(records):
    chinese = latin = other = total = 0
    confidence = []
    for item in records:
        text = item["text"]
        chars = _LETTER_RE.findall(text)
        total += len(chars)
        chinese += len(_HAN_RE.findall(text))
        latin += len(_LATIN_RE.findall(text))
        other += max(0, len(chars) - len(_HAN_RE.findall(text)) - len(_LATIN_RE.findall(text)))
        confidence.append(item["score"])
    return {
        "chinese": chinese,
        "latin": latin,
        "other": other,
        "total": total,
        "meanConfidence": sum(confidence) / len(confidence) if confidence else 0.0,
    }


def _frame_result(engine, frame):
    image = _decode_frame(frame.get("dataUrl"))
    height = image.shape[0]
    crop = image[int(height * OCR_SUBTITLE_BAND_RATIO):]
    full_records = [item for item in _recognise(engine, image) if item["score"] >= OCR_MIN_BOX_CONFIDENCE]
    band_records = [item for item in _recognise(engine, crop) if item["score"] >= OCR_MIN_BOX_CONFIDENCE and len(item["text"]) >= OCR_MIN_TEXT_CHARS]
    languages = _language_counts(band_records)
    return {
        "frameIndex": int(frame.get("frameIndex") or 0),
        "textBoxCount": len(full_records),
        "subtitleBandBoxCount": len(band_records),
        "recognizedCharacterCount": languages["total"],
        "meanConfidence": round(languages["meanConfidence"], 4),
        "languageCounts": languages,
        "positionCenters": [_box_center(item.get("box"))[0] for item in band_records],
        "textFingerprint": hashlib.sha256(
            "\x1f".join(sorted(item["text"] for item in band_records)).encode("utf-8")
        ).hexdigest(),
    }


def _stable_position_score(results):
    centers = [center for result in results for center in result.get("positionCenters") or []]
    if len(centers) < OCR_MIN_STABLE_FRAMES:
        return 0.0
    spread = max(centers) - min(centers)
    return max(0.0, min(1.0, 1.0 - spread / 0.35))


def analyze_source_subtitle_ocr(frames):
    """Use local OCR to classify subtitle frames without retaining raw OCR text."""
    frames = list(frames or [])
    if not frames:
        raise ValueError("OCR 没有可用视频帧")
    engine = _load_engine()
    results = [_frame_result(engine, frame) for frame in frames]
    candidates = [item for item in results if item["subtitleBandBoxCount"] > 0]
    coverage = len(candidates) / len(results)
    aggregate = {"chinese": 0, "latin": 0, "other": 0, "total": 0, "meanConfidence": 0.0}
    confidence_values = []
    for item in candidates:
        for key in ("chinese", "latin", "other", "total"):
            aggregate[key] += item["languageCounts"][key]
        confidence_values.append(item["meanConfidence"])
    if confidence_values:
        aggregate["meanConfidence"] = sum(confidence_values) / len(confidence_values)
    language_total = aggregate["chinese"] + aggregate["latin"] + aggregate["other"]
    chinese_ratio = aggregate["chinese"] / language_total if language_total else 0.0
    non_chinese_ratio = (aggregate["latin"] + aggregate["other"]) / language_total if language_total else 0.0
    stable = coverage >= OCR_MIN_STABLE_FRAMES / len(results)
    position_score = _stable_position_score(candidates)
    language_stability = max(chinese_ratio, non_chinese_ratio) if language_total else 0.0
    text_changes = len({item["textFingerprint"] for item in candidates}) >= 2
    score = (
        aggregate["meanConfidence"] * 0.4
        + coverage * 0.25
        + position_score * 0.2
        + language_stability * 0.15
    )
    if not candidates:
        classification = "none"
        score = 0.9
        reasons = ["未在字幕区域检测到稳定文字"]
    elif not stable or language_total == 0:
        classification = "unknown"
        reasons = ["字幕候选不足以形成稳定语言判断"]
    elif not text_changes:
        classification = "unknown"
        reasons = ["字幕区域文字未随时间变化，可能是水印或固定标题"]
    elif non_chinese_ratio >= 0.2:
        classification = "non_zh"
        reasons = ["字幕区域存在稳定非中文字符"]
    elif chinese_ratio >= 0.5:
        classification = "zh"
        reasons = ["字幕区域存在稳定中文字符"]
    else:
        classification = "unknown"
        reasons = ["OCR 语言比例不稳定"]
    confidence = "high" if score >= OCR_HIGH_CONFIDENCE else "medium" if score >= OCR_MEDIUM_CONFIDENCE else "low"
    if classification == "unknown":
        confidence = "low"
    return {
        "classification": classification,
        "confidence": confidence,
        "confidenceScore": round(max(0.0, min(1.0, score)), 4),
        "confidenceReasons": reasons,
        "textChanges": text_changes,
        "ocr": {
            "engine": OCR_ENGINE_NAME,
            "engineVersion": _engine_version(),
            "frameCount": len(frames),
            "subtitleCandidateFrameCount": len(candidates),
            "meanConfidence": round(aggregate["meanConfidence"], 4),
            "languageScores": {"zh": round(chinese_ratio, 4), "non_zh": round(non_chinese_ratio, 4)},
            "frameResults": results,
        },
    }
