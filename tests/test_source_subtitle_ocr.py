import pytest
import numpy as np

from app.core import source_subtitle_ocr as ocr


def _frames(count=4):
    return [{"frameIndex": index, "dataUrl": "data:image/jpeg;base64,ignored"} for index in range(1, count + 1)]


class _FakeEngine:
    def __init__(self, text, score=0.95):
        self.text = text
        self.score = score

    def predict(self, _image):
        return [{
            "rec_texts": [self.text],
            "rec_scores": [self.score],
            "rec_polys": [[[20, 20], [180, 20], [180, 50], [20, 50]]],
        }]


class _ChangingFakeEngine(_FakeEngine):
    def __init__(self, text):
        super().__init__(text)
        self.calls = 0

    def predict(self, _image):
        self.calls += 1
        return [{
            "rec_texts": [f"{self.text} {self.calls}"],
            "rec_scores": [self.score],
            "rec_polys": [[[20, 20], [180, 20], [180, 50], [20, 50]]],
        }]


@pytest.mark.parametrize("text,expected", [("这是中文对白", "zh"), ("English subtitle", "non_zh")])
def test_ocr_classifies_stable_subtitle_language(monkeypatch, text, expected):
    monkeypatch.setattr(ocr, "_decode_frame", lambda _data: np.zeros((100, 200, 3), dtype=np.uint8))
    monkeypatch.setattr(ocr, "_load_engine", lambda: _ChangingFakeEngine(text))
    result = ocr.analyze_source_subtitle_ocr(_frames())
    assert result["classification"] == expected
    assert result["confidence"] == "high"
    assert result["ocr"]["frameCount"] == 4
    assert result["ocr"]["subtitleCandidateFrameCount"] == 4
    assert "text" not in result["ocr"]["frameResults"][0]


def test_ocr_rejects_fixed_text_as_possible_watermark(monkeypatch):
    monkeypatch.setattr(ocr, "_decode_frame", lambda _data: np.zeros((100, 200, 3), dtype=np.uint8))
    monkeypatch.setattr(ocr, "_load_engine", lambda: _FakeEngine("固定水印"))

    result = ocr.analyze_source_subtitle_ocr(_frames())

    assert result["classification"] == "unknown"
    assert result["textChanges"] is False


def test_ocr_returns_none_when_no_text(monkeypatch):
    monkeypatch.setattr(ocr, "_decode_frame", lambda _data: np.zeros((100, 200, 3), dtype=np.uint8))
    monkeypatch.setattr(ocr, "_load_engine", lambda: _FakeEngine("", 0.95))
    result = ocr.analyze_source_subtitle_ocr(_frames())
    assert result["classification"] == "none"
    assert result["confidence"] == "high"
