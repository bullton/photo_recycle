"""Offline unit tests for US-24 U2-Net-P saliency segmentation and FilterBar model row."""

from __future__ import annotations

import threading
import urllib.error
from pathlib import Path

import numpy as np
import pytest

from photo_recycle.config import SALIENCY_MODEL_FILENAME, get_saliency_model_urls
from photo_recycle.core.ai import saliency as saliency_mod
from photo_recycle.core.ai.saliency import (
    U2NetPSaliencyDetector,
    download_saliency_model,
    extract_subject_from_saliency_mask,
)
from photo_recycle.core.focus_detector import detect_smart_focus, refine_focus_in_box


def test_extract_subject_from_saliency_mask_and_flat_rejection() -> None:
    # Flat zero / low-contrast / full-frame masks are rejected
    assert extract_subject_from_saliency_mask(np.zeros((100, 100), dtype=np.float32)) is None
    assert extract_subject_from_saliency_mask(np.full((100, 100), 0.15, dtype=np.float32)) is None
    assert extract_subject_from_saliency_mask(np.full((100, 100), 0.90, dtype=np.float32)) is None

    # Clear centered foreground block with a tiny stray dot
    mask = np.zeros((200, 200), dtype=np.float32)
    mask[60:140, 80:160] = 0.92
    mask[5:10, 5:10] = 0.95  # tiny outlier smaller than min_area_ratio
    res = extract_subject_from_saliency_mask(mask)
    assert res is not None
    box, clean_mask = res
    x0, y0, x1, y1 = box
    assert 0.38 <= x0 <= 0.42
    assert 0.28 <= y0 <= 0.32
    assert 0.78 <= x1 <= 0.82
    assert 0.68 <= y1 <= 0.72
    assert clean_mask.shape == mask.shape
    assert clean_mask.dtype == np.float32
    # Stray corner dot must be zeroed out in the clean mask
    assert float(clean_mask[7, 7]) == 0.0
    assert float(clean_mask[100, 120]) > 0.9


def test_refine_focus_in_box_honors_foreground_mask_over_sharp_background() -> None:
    rng = np.random.default_rng(7)
    # 300x300 smooth canvas inside box (0.1, 0.1, 0.9, 0.9)
    rgb = np.full((300, 300, 3), 128, dtype=np.uint8)
    # Sharp 4px-block checkerboard in upper-left background corner (survives 3x3 Gaussian blur)
    yy, xx = np.indices((80, 80))
    cb = (((yy // 4) + (xx // 4)) % 2) * 255
    rgb[40:120, 40:120] = cb[:, :, None].astype(np.uint8)
    # Realistic sharp foreground subject patch in lower-right area (slightly lower contrast than bg)
    yy2, xx2 = np.indices((70, 70))
    fg_cb = ((((yy2 // 4) + (xx2 // 4)) % 2) * 140 + 55).astype(np.uint8)
    rgb[180:250, 180:250] = fg_cb[:, :, None]

    box = (0.1, 0.1, 0.9, 0.9)
    # Without foreground_mask, sharp background checkerboard wins
    bg_x, bg_y = refine_focus_in_box(rgb, box, upper_bias=False, foreground_mask=None)
    assert bg_x < 0.55 and bg_y < 0.55

    # With foreground_mask isolating only the lower-right subject, focus moves onto the subject
    fg_mask = np.zeros((300, 300), dtype=np.float32)
    fg_mask[180:250, 180:250] = 1.0
    fg_x, fg_y = refine_focus_in_box(rgb, box, upper_bias=False, foreground_mask=fg_mask)
    assert fg_x > 0.55 and fg_y > 0.55


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._offset = 0
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._payload):
            return b""
        if size is None or size < 0:
            chunk = self._payload[self._offset :]
            self._offset = len(self._payload)
            return chunk
        chunk = self._payload[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk


def test_download_saliency_model_fallback_cleanup_and_singleton_reset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHOTO_RECYCLE_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("PHOTO_RECYCLE_HF_ENDPOINT", "https://custom.hf.local")
    urls = get_saliency_model_urls()
    assert urls[0] == "https://custom.hf.local/nfa04/u2netp-onnx/resolve/main/u2netp.onnx"

    # Missing model: lightweight is_available() is False, detect_subject() returns None
    detector = U2NetPSaliencyDetector(tmp_path / SALIENCY_MODEL_FILENAME)
    assert detector.is_available() is False
    assert detector.detect_subject(np.zeros((64, 64, 3), dtype=np.uint8)) is None

    # Allow tiny payload without allocating 3MB
    monkeypatch.setattr(saliency_mod, "_MIN_SALIENCY_MODEL_BYTES", 16)
    payload = b"FAKE_U2NETP_ONNX_PAYLOAD_0123456789"
    calls: list[str] = []

    def _fake_urlopen(url: str, timeout: float = 20.0):  # noqa: ARG001
        calls.append(url)
        if len(calls) == 1:
            raise urllib.error.URLError("primary down")
        return _FakeResponse(payload)

    monkeypatch.setattr(saliency_mod.urllib.request, "urlopen", _fake_urlopen)

    reset_called = False
    singleton = saliency_mod.get_saliency_detector()
    orig_reset = singleton.reset_load_state

    def _spy_reset() -> None:
        nonlocal reset_called
        reset_called = True
        orig_reset()

    monkeypatch.setattr(singleton, "reset_load_state", _spy_reset)

    progress_events: list[tuple[int, int]] = []
    dest = tmp_path / SALIENCY_MODEL_FILENAME
    out = download_saliency_model(
        dest,
        progress_cb=lambda dl, total: progress_events.append((dl, total)),
    )
    assert out == dest
    assert dest.read_bytes() == payload
    assert len(calls) == 2
    assert progress_events and progress_events[-1] == (len(payload), len(payload))
    assert reset_called is True
    assert not dest.with_suffix(".onnx.tmp").exists()

    # Cancellation cleans up temporary file
    cancel_evt = threading.Event()
    cancel_evt.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        download_saliency_model(dest, url="https://mirror.example/u2netp.onnx", cancel_event=cancel_evt)
    assert not dest.with_suffix(".onnx.tmp").exists()


def test_detect_smart_focus_uses_u2netp_saliency_with_cv_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rgb = np.full((240, 240, 3), 120, dtype=np.uint8)
    # Sharp background distractor inside the saliency box (upper-left)
    cb = (np.indices((50, 50)).sum(axis=0) % 2) * 255
    rgb[50:100, 50:100] = cb[:, :, None].astype(np.uint8)
    # Foreground texture inside lower-right
    rng = np.random.default_rng(42)
    fg = rng.integers(60, 200, size=(60, 60, 1), dtype=np.uint8)
    rgb[130:190, 130:190] = np.repeat(fg, 3, axis=2)

    sal_mask = np.zeros((240, 240), dtype=np.float32)
    sal_mask[130:190, 130:190] = 1.0
    sal_box = (0.2, 0.2, 0.85, 0.85)

    class _HitDetector:
        def detect_subject(self, _rgb: np.ndarray):
            return sal_box, sal_mask

    class _MissDetector:
        def detect_subject(self, _rgb: np.ndarray):
            return None

    monkeypatch.setattr("photo_recycle.core.focus_detector.is_vision_available", lambda: False)
    monkeypatch.setattr("photo_recycle.core.focus_detector.is_ai_backend_available", lambda: False)
    monkeypatch.setattr("photo_recycle.core.focus_detector.get_saliency_detector", lambda: _HitDetector())

    res = detect_smart_focus(rgb, enable_vision=False, enable_yolo=False)
    assert res.source == "u2netp_saliency"
    assert res.label == "主体"
    assert res.box == sal_box
    assert res.x > 0.5 and res.y > 0.5

    # When U2-Net-P returns None, seamlessly fall back to cv_saliency
    monkeypatch.setattr("photo_recycle.core.focus_detector.get_saliency_detector", lambda: _MissDetector())
    monkeypatch.setattr(
        "photo_recycle.core.focus_detector.detect_salient_subject_box",
        lambda _rgb: (0.25, 0.25, 0.75, 0.75),
    )
    fallback = detect_smart_focus(rgb, enable_vision=False, enable_yolo=False)
    assert fallback.source == "cv_saliency"
    assert fallback.label == "主体"


def test_filter_bar_saliency_model_button_states_and_signal(qtbot) -> None:
    from photo_recycle.ui.filter_bar import FilterBar

    bar = FilterBar()
    qtbot.addWidget(bar)

    # Not downloaded
    bar.refresh_saliency_model_status(False)
    assert bar.btn_saliency_model.isEnabled() is True
    assert "4.4MB" in bar.btn_saliency_model.text()

    with qtbot.waitSignal(bar.download_saliency_model_requested, timeout=1000):
        bar.btn_saliency_model.click()

    # Downloading with progress
    bar.refresh_saliency_model_status(False, downloading=True, progress_pct=65)
    assert bar.btn_saliency_model.isEnabled() is False
    assert "65%" in bar.btn_saliency_model.text()

    # Ready
    bar.refresh_saliency_model_status(True)
    assert bar.btn_saliency_model.isEnabled() is False
    assert "已就绪" in bar.btn_saliency_model.text()

    # Existing buttons remain intact
    for attr in (
        "btn_yolo_model",
        "btn_face_model",
        "btn_bird_eye_model",
        "btn_animal_eye_model",
    ):
        assert hasattr(bar, attr)
