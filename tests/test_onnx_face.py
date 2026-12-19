"""Tests for the cross-platform YuNet ONNX face backend and dynamic AI label."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

import photo_recycle.core.focus_detector as focus_mod
import photo_recycle.ui.filter_bar as filter_bar_mod
from photo_recycle.core.ai.onnx_face import OnnxFaceBackend, parse_yunet_faces
from photo_recycle.models.types import FocusResult, VisionMetrics
from photo_recycle.ui.filter_bar import FilterBar
from tests.conftest import make_sharp_rgb


def test_yunet_raw_faces_to_vision_metrics_and_eye_focus() -> None:
    rgb = make_sharp_rgb(800, 600, seed=11)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    faces = np.array(
        [
            [100, 80, 200, 200, 180, 150, 120, 150, 150, 180, 130, 200, 170, 200, 0.90],
            [10, 10, 50, 50, 20, 20, 30, 30, 0, 0, 0, 0, 0, 0, 0.20],
        ],
        dtype=np.float32,
    )

    vm = parse_yunet_faces(faces, 800, 600, gray)

    assert vm.face_count == 1
    assert vm.face_quality == pytest.approx(0.90)
    assert vm.face_sharpness is not None and vm.face_sharpness > 0.0
    assert vm.min_eye_openness is None
    assert vm.eye_focus is not None
    assert vm.eye_focus.label == "人眼"
    assert vm.eye_focus.source == "vision_eye"
    assert 0.0 <= vm.eye_focus.x <= 1.0
    assert 0.0 <= vm.eye_focus.y <= 1.0


def test_onnx_face_graceful_degradation_when_model_missing(tmp_path: Path) -> None:
    backend = OnnxFaceBackend(model_path=tmp_path / "missing_yunet.onnx")

    assert backend.is_available() is False
    assert backend.analyze(make_sharp_rgb()) is None
    assert backend.detect_focus_candidates(make_sharp_rgb()) is None


def test_detect_smart_focus_uses_onnx_face_eye_af_on_windows(monkeypatch) -> None:
    eye = FocusResult(x=0.42, y=0.31, label="人眼", source="vision_eye", confidence=0.95)
    monkeypatch.setattr(focus_mod, "is_vision_available", lambda: False)
    monkeypatch.setattr(focus_mod, "is_ai_backend_available", lambda: True)
    monkeypatch.setattr(
        focus_mod,
        "detect_ai_focus_candidates",
        lambda _rgb: VisionMetrics(eye_focus=eye),
    )

    result = focus_mod.detect_smart_focus(make_sharp_rgb(), enable_vision=True, enable_yolo=False)

    assert result.label == "人眼"
    assert result.source == "vision_eye"
    assert result.x == pytest.approx(0.42)
    assert result.y == pytest.approx(0.31)


def test_filter_bar_shows_cross_platform_ai_label(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHOTO_RECYCLE_MODEL_DIR", str(tmp_path / "models"))
    bar = FilterBar()
    qtbot.addWidget(bar)
    assert hasattr(bar, "chk_apple_vision")

    monkeypatch.setattr(filter_bar_mod, "is_vision_available", lambda: False)
    monkeypatch.setattr(filter_bar_mod, "is_ai_backend_available", lambda: True)
    monkeypatch.setattr(filter_bar_mod, "get_ai_backend_label", lambda: "ONNX 人像")
    bar._thresholds.enable_apple_vision = True
    bar.refresh_ai_backend_status()
    assert bar.chk_apple_vision.text() == "本地 AI 增强 (ONNX 人像)"
    assert bar.chk_apple_vision.isEnabled()
    assert bar.chk_apple_vision.isChecked()

    monkeypatch.setattr(filter_bar_mod, "is_vision_available", lambda: True)
    bar.refresh_ai_backend_status()
    assert bar.chk_apple_vision.text() == "本地 AI 增强 (Apple Vision)"

    monkeypatch.setattr(filter_bar_mod, "is_vision_available", lambda: False)
    monkeypatch.setattr(filter_bar_mod, "is_ai_backend_available", lambda: False)
    bar.refresh_ai_backend_status()
    assert bar.chk_apple_vision.text() == "本地 AI 增强 (未下载模型)"
    assert not bar.chk_apple_vision.isEnabled()
    assert not bar.chk_apple_vision.isChecked()
