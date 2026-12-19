"""Tests for CUB-200 bird-eye and RTMPose AP-10K mammal-eye ONNX focus backends."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest

from photo_recycle.core import focus_detector
from photo_recycle.core.ai import animal_eye
from photo_recycle.core.ai.animal_eye import (
    AnimalEyeDetector,
    BirdEyeDetector,
    decode_bird_keypoints,
    decode_simcc_animal_eyes,
)
from photo_recycle.core.yolo_detector import YoloDetection
from photo_recycle.models.types import VisionMetrics
from photo_recycle.ui.filter_bar import FilterBar
from tests.conftest import make_blurred_rgb, make_sharp_rgb


def _sharp_patch(gray: np.ndarray, cx: int, cy: int, half: int = 12) -> None:
    rng = np.random.default_rng(9)
    sharp = rng.integers(0, 256, size=(half * 2, half * 2), dtype=np.uint8)
    gray[cy - half : cy + half, cx - half : cx + half] = sharp


def test_decode_bird_keypoints_picks_sharpest_visible_eye_and_maps_box() -> None:
    crop_gray = np.full((100, 100), 110, dtype=np.uint8)
    _sharp_patch(crop_gray, 75, 40)

    coords = np.array([[[0.25, 0.40], [0.75, 0.40], [0.50, 0.85]]], dtype=np.float32)
    vis = np.array([[0.95, 0.96, 0.90]], dtype=np.float32)
    eye = decode_bird_keypoints(coords, vis, crop_gray, (0.20, 0.10, 0.60, 0.70))
    assert eye is not None
    norm_x, norm_y, confidence = eye
    assert abs(norm_x - 0.50) < 0.02
    assert abs(norm_y - 0.34) < 0.02
    assert confidence >= 0.95

    only_left = np.array([[1.0, 0.0]], dtype=np.float32)
    left_eye = decode_bird_keypoints(
        np.array([[[0.25, 0.40], [0.75, 0.40], [0.50, 0.85]]], dtype=np.float32),
        only_left,
        crop_gray,
        (0.20, 0.10, 0.60, 0.70),
    )
    assert left_eye is not None and abs(left_eye[0] - 0.30) < 0.02

    assert (
        decode_bird_keypoints(
            coords,
            np.array([[0.05, 0.04, 0.02]], dtype=np.float32),
            crop_gray,
            (0.20, 0.10, 0.60, 0.70),
        )
        is None
    )


def test_decode_simcc_animal_eyes_picks_sharpest_eye_and_maps_affine() -> None:
    full_gray = np.full((100, 100), 100, dtype=np.uint8)
    _sharp_patch(full_gray, 60, 40)

    simcc_x = np.zeros((1, 17, 512), dtype=np.float32)
    simcc_y = np.zeros((1, 17, 512), dtype=np.float32)
    simcc_x[0, 0, 128] = 0.95
    simcc_x[0, 1, 384] = 0.97
    simcc_y[0, 0, 128] = 0.95
    simcc_y[0, 1, 128] = 0.97

    eye = decode_simcc_animal_eyes(
        simcc_x,
        simcc_y,
        (50.0, 50.0),
        (40.0, 40.0),
        (256, 256),
        full_gray,
    )
    assert eye is not None
    norm_x, norm_y, confidence = eye
    assert abs(norm_x - 0.60) < 0.03
    assert abs(norm_y - 0.40) < 0.03
    assert confidence > 0.9

    invisible = np.zeros((1, 17, 512), dtype=np.float32)
    assert (
        decode_simcc_animal_eyes(
            invisible,
            invisible,
            (50.0, 50.0),
            (40.0, 40.0),
            (256, 256),
            full_gray,
        )
        is None
    )


def test_download_bird_and_animal_eye_models_fallback_zip_extract_and_reset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(animal_eye, "_MIN_BIRD_MODEL_BYTES", 128)
    monkeypatch.setattr(animal_eye, "_MIN_ANIMAL_MODEL_BYTES", 128)
    models_dir = tmp_path / "models"
    models_dir.mkdir()

    bird_payload = tmp_path / "bird_source.onnx"
    bird_payload.write_bytes(b"B" * 4096)
    zip_payload = tmp_path / "animal_source.zip"
    with zipfile.ZipFile(zip_payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("../evil.onnx", b"not-used")
        archive.writestr("rtmpose/end2end.onnx", b"A" * 8192)
    bad_url = (tmp_path / "missing.onnx").as_uri()

    bird_reset: list[bool] = []

    class _BirdStub:
        def reset_load_state(self) -> None:
            bird_reset.append(True)

    animal_reset: list[bool] = []

    class _AnimalStub:
        def reset_load_state(self) -> None:
            animal_reset.append(True)

    monkeypatch.setattr(animal_eye, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(animal_eye, "_DEFAULT_BIRD", _BirdStub())
    monkeypatch.setattr(animal_eye, "_DEFAULT_ANIMAL", _AnimalStub())
    monkeypatch.setattr(
        animal_eye,
        "get_bird_eye_model_urls",
        lambda: [bad_url, bird_payload.as_uri()],
    )
    monkeypatch.setattr(
        animal_eye,
        "get_animal_eye_model_urls",
        lambda: [bad_url, zip_payload.as_uri()],
    )

    bird_progress: list[tuple[int, int]] = []
    bird_target = animal_eye.download_bird_eye_model(
        dest_path=models_dir / animal_eye.BIRD_EYE_MODEL_FILENAME,
        progress_cb=lambda done, total: bird_progress.append((done, total)),
    )
    assert bird_target.is_file() and bird_target.stat().st_size == 4096
    assert bird_progress and bird_progress[-1][0] == 4096
    assert bird_reset == [True]

    animal_target = animal_eye.download_animal_eye_model(
        dest_path=models_dir / animal_eye.ANIMAL_EYE_MODEL_FILENAME
    )
    assert animal_target.is_file()
    assert animal_target.read_bytes() == b"A" * 8192
    assert animal_reset == [True]
    assert not list(models_dir.glob("*.zip.tmp"))
    assert not list(models_dir.glob("*.onnx.tmp"))

    missing_bird = BirdEyeDetector(model_path=tmp_path / "absent.onnx")
    missing_animal = AnimalEyeDetector(model_path=tmp_path / "absent.onnx")
    assert missing_bird.is_available() is False
    assert missing_animal.is_available() is False
    rgb = make_sharp_rgb(w=320, h=240)
    assert missing_bird.detect_eye(rgb, (0.2, 0.2, 0.8, 0.8)) is None
    assert missing_animal.detect_eye(rgb, (0.2, 0.2, 0.8, 0.8)) is None


def test_detect_smart_focus_routes_bird_and_mammal_to_eye_onnx_with_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rgb = make_blurred_rgb(w=600, h=400, seed=13)

    class _YoloStub:
        def __init__(self, det: YoloDetection) -> None:
            self.det = det

        def detect(self, _rgb):
            return [self.det]

    class _EyeStub:
        def __init__(self, result: tuple[float, float, float] | None) -> None:
            self.result = result

        def detect_eye(self, _rgb, _box):
            return self.result

    bird_det = YoloDetection(
        class_id=14,
        label="鸟",
        confidence=0.91,
        box=(0.30, 0.12, 0.55, 0.60),
        priority_weight=1.35,
    )
    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _YoloStub(bird_det))
    monkeypatch.setattr(
        focus_detector,
        "get_bird_eye_detector",
        lambda: _EyeStub((0.42, 0.25, 0.88)),
    )
    monkeypatch.setattr(
        focus_detector,
        "get_animal_eye_detector",
        lambda: _EyeStub((0.70, 0.30, 0.80)),
    )
    bird_result = focus_detector.detect_smart_focus(
        rgb, vision_metrics=VisionMetrics(), enable_vision=False, enable_yolo=True
    )
    assert bird_result.source == "bird_eye_onnx"
    assert bird_result.label == "鸟眼"
    assert (bird_result.x, bird_result.y) == (0.42, 0.25)

    mammal_det = YoloDetection(
        class_id=15,
        label="猫",
        confidence=0.89,
        box=(0.25, 0.18, 0.60, 0.70),
        priority_weight=1.25,
    )
    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _YoloStub(mammal_det))
    mammal_result = focus_detector.detect_smart_focus(
        rgb, vision_metrics=VisionMetrics(), enable_vision=False, enable_yolo=True
    )
    assert mammal_result.source == "animal_eye_onnx"
    assert mammal_result.label == "猫眼"

    monkeypatch.setattr(
        focus_detector,
        "get_bird_eye_detector",
        lambda: _EyeStub(None),
    )
    monkeypatch.setattr(
        focus_detector,
        "get_animal_eye_detector",
        lambda: _EyeStub(None),
    )
    fallback_result = focus_detector.detect_smart_focus(
        rgb,
        vision_metrics=VisionMetrics(),
        enable_vision=False,
        enable_yolo=True,
    )
    assert fallback_result.source == "yolo" and fallback_result.label == "猫"

    monkeypatch.setattr(
        focus_detector,
        "get_animal_eye_detector",
        lambda: _EyeStub((0.70, 0.30, 0.80)),
    )
    monkeypatch.setattr(
        focus_detector,
        "get_yolo_detector",
        lambda: _YoloStub(
            YoloDetection(class_id=4, label="飞机", confidence=0.9, box=(0.1, 0.1, 0.9, 0.9))
        ),
    )
    vision_animal = focus_detector.detect_smart_focus(
        rgb,
        vision_metrics=VisionMetrics(animal_boxes=[("狗", 0.9, (0.20, 0.20, 0.70, 0.80))]),
        enable_vision=False,
        enable_yolo=False,
    )
    assert vision_animal.source == "animal_eye_onnx"
    assert vision_animal.label == "狗眼"


def test_filter_bar_bird_and_animal_eye_model_buttons_and_signals(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import photo_recycle.ui.filter_bar as filter_bar_mod

    models_dir = tmp_path / "ui_models"
    models_dir.mkdir()
    monkeypatch.setattr(filter_bar_mod, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(filter_bar_mod, "is_vision_available", lambda: False)

    bar = FilterBar()
    qtbot.addWidget(bar)

    assert "下载鸟眼模型" in bar.btn_bird_eye_model.text()
    assert "下载动物眼模型" in bar.btn_animal_eye_model.text()
    assert bar.btn_bird_eye_model.isEnabled()
    assert bar.btn_animal_eye_model.isEnabled()

    bird_signals: list[bool] = []
    animal_signals: list[bool] = []
    bar.download_bird_eye_model_requested.connect(lambda: bird_signals.append(True))
    bar.download_animal_eye_model_requested.connect(lambda: animal_signals.append(True))
    bar.btn_bird_eye_model.click()
    bar.btn_animal_eye_model.click()
    assert bird_signals == [True]
    assert animal_signals == [True]

    bar.refresh_bird_eye_model_status(False, downloading=True, progress_pct=25)
    assert "25%" in bar.btn_bird_eye_model.text()
    assert not bar.btn_bird_eye_model.isEnabled()
    bar.refresh_bird_eye_model_status(True)
    assert "已就绪" in bar.btn_bird_eye_model.text()
    assert not bar.btn_bird_eye_model.isEnabled()

    bar.refresh_animal_eye_model_status(True)
    assert "已就绪" in bar.btn_animal_eye_model.text()
    assert not bar.btn_animal_eye_model.isEnabled()
