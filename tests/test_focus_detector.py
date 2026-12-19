"""Tests for hybrid A+B subject & focus recognition (Apple Vision Eye-AF + YOLOv8n ONNX + sharpness fallback)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from photo_recycle.config import QualityThresholds
from photo_recycle.core import focus_detector
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.core.vision_ai import (
    _pick_best_eye_focus,
    _vision_landmark_to_image_norm,
)
from photo_recycle.core.yolo_detector import (
    COCO_ZH_LABELS,
    YoloDetection,
    YoloObjectDetector,
    _decode_yolo_output,
    _letterbox,
    select_primary_detection,
)
from photo_recycle.models.types import FilterCriteria, FocusResult, VisionMetrics
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_blurred_rgb, make_sharp_rgb, make_solid_rgb, save_rgb_as_jpg


def test_vision_eye_landmark_conversion_and_sharpest_eye_selection() -> None:
    # Bottom-left bbox: x=0.2, y=0.3, w=0.4, h=0.4 -> center landmark (0.5, 0.5) => top-left (0.4, 0.5)
    ix, iy = _vision_landmark_to_image_norm(0.2, 0.3, 0.4, 0.4, 0.5, 0.5)
    assert abs(ix - 0.4) < 1e-6
    assert abs(iy - 0.5) < 1e-6

    # Synthesize grayscale image where right eye (0.65, 0.35) is textured/sharp and left eye (0.35, 0.35) is blurred
    gray = np.full((400, 400), 120, dtype=np.uint8)
    sharp_patch = make_sharp_rgb(w=200, h=200, seed=7)[40:120, 40:120, 0]
    gray[100:180, 220:300] = sharp_patch  # centered around (260/400=0.65, 140/400=0.35)

    res = _pick_best_eye_focus(
        gray,
        [{"box": (0.25, 0.20, 0.75, 0.80), "eyes": [(0.35, 0.35), (0.65, 0.35)]}],
    )
    assert res is not None
    assert res.label == "人眼"
    assert res.source == "vision_eye"
    assert abs(res.x - 0.65) < 0.02
    assert abs(res.y - 0.35) < 0.02


def test_yolo_letterbox_decode_nms_and_subject_priority() -> None:
    # 1. Letterbox preserves 16:9 aspect ratio in 640x640
    img = np.zeros((360, 640, 3), dtype=np.uint8)
    padded, scale, pad_x, pad_y = _letterbox(img, 640, 640)
    assert padded.shape == (640, 640, 3)
    assert abs(scale - 1.0) < 1e-6
    assert pad_x == 0 and pad_y == 140

    # 2. Construct fake YOLOv8 (1, 84, 3) output with bird(14), airplane(4), chair(56)
    out = np.zeros((1, 84, 3), dtype=np.float32)
    # Candidate 0: bird centered at (320, 320) size 120x100 in letterbox => normalized (0.5, 0.5)
    out[0, :4, 0] = [320.0, 320.0, 120.0, 100.0]
    out[0, 4 + 14, 0] = 0.85
    # Candidate 1: overlapping duplicate bird box suppressed by NMS
    out[0, :4, 1] = [322.0, 319.0, 118.0, 98.0]
    out[0, 4 + 14, 1] = 0.60
    # Candidate 2: airplane on right side
    out[0, :4, 2] = [520.0, 220.0, 100.0, 80.0]
    out[0, 4 + 4, 2] = 0.78

    dets = _decode_yolo_output(out, orig_w=640, orig_h=360, scale=scale, pad_x=pad_x, pad_y=pad_y)
    assert len(dets) == 2
    labels = {d.label for d in dets}
    assert labels == {"鸟", "飞机"}

    # Check common subject labels in COCO map
    for cid, expected in ((14, "鸟"), (4, "飞机"), (2, "汽车"), (8, "船"), (15, "猫"), (16, "狗")):
        assert COCO_ZH_LABELS[cid] == expected

    # Priority ranking should favor bird over smaller off-center chair with slightly higher raw conf
    bird_det = YoloDetection(class_id=14, label="鸟", confidence=0.72, box=(0.3, 0.3, 0.7, 0.7), priority_weight=1.35)
    chair_det = YoloDetection(class_id=56, label="椅子", confidence=0.78, box=(0.05, 0.05, 0.25, 0.25), priority_weight=0.85)
    chosen = select_primary_detection([chair_det, bird_det])
    assert chosen is not None and chosen.label == "鸟"


def test_yolo_detector_graceful_degradation_when_model_missing(tmp_path: Path) -> None:
    detector = YoloObjectDetector(model_path=tmp_path / "does_not_exist.onnx")
    assert detector.is_available() is False
    assert detector.detect(make_sharp_rgb(w=320, h=240)) == []


def test_4_tier_focus_cascade_priority_and_box_refinement(monkeypatch) -> None:
    # Build image with crisp textured patch inside bird box upper half (~(0.28, 0.22))
    rgb = make_blurred_rgb(w=600, h=400, seed=3).copy()
    sharp = make_sharp_rgb(w=600, h=400, seed=8)
    rgb[40:140, 120:220] = sharp[40:140, 120:220]

    # Tier 1: eye_focus wins over YOLO
    class _DummyDetector:
        def detect(self, _rgb):
            return [YoloDetection(class_id=14, label="鸟", confidence=0.90, box=(0.15, 0.08, 0.45, 0.75), priority_weight=1.35)]

    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _DummyDetector())
    vm_with_eye = VisionMetrics(eye_focus=FocusResult(x=0.62, y=0.31, label="人眼", source="vision_eye", confidence=0.95))
    r1 = focus_detector.detect_smart_focus(rgb, vision_metrics=vm_with_eye, enable_vision=False, enable_yolo=True)
    assert r1.source == "vision_eye" and r1.label == "人眼"

    # Tier 2: without eye_focus, YOLO bird wins and refines focus to sharp bird-head sub-region
    r2 = focus_detector.detect_smart_focus(rgb, vision_metrics=VisionMetrics(), enable_vision=False, enable_yolo=True)
    assert r2.source == "yolo" and r2.label == "鸟"
    assert 0.15 <= r2.x <= 0.45 and 0.08 <= r2.y <= 0.45

    # Tier 3: without YOLO, Apple Vision animal & saliency fallbacks activate in order
    vm_animal = VisionMetrics(animal_boxes=[("猫", 0.92, (0.2, 0.2, 0.6, 0.8))])
    r3a = focus_detector.detect_smart_focus(rgb, vision_metrics=vm_animal, enable_vision=False, enable_yolo=False)
    assert r3a.source == "vision_animal" and r3a.label == "猫"

    vm_sal = VisionMetrics(saliency_boxes=[(0.25, 0.25, 0.75, 0.75)])
    r3b = focus_detector.detect_smart_focus(rgb, vision_metrics=vm_sal, enable_vision=False, enable_yolo=False)
    assert r3b.source == "vision_saliency" and r3b.label == "主体"

    # Tier 4: pure solid image falls back to center
    r4 = focus_detector.detect_smart_focus(make_solid_rgb(), vision_metrics=None, enable_vision=False, enable_yolo=False)
    assert r4.source == "center" and r4.label == "中心" and (r4.x, r4.y) == (0.5, 0.5)


def test_scanner_persists_focus_label_and_inspector_displays_it(
    qtbot,
    monkeypatch,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "bird_shoot"
    lib.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(w=800, h=600, seed=15), lib / "BIRD_01.jpg")

    # Mock detect_smart_focus during scan so test is deterministic regardless of Apple Vision sandbox
    import photo_recycle.core.scanner as scanner_mod

    monkeypatch.setattr(
        scanner_mod,
        "detect_smart_focus",
        lambda *_args, **_kwargs: FocusResult(x=0.38, y=0.29, label="鸟", source="yolo", confidence=0.91),
    )

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    rows = db.query_photos(FilterCriteria())
    assert len(rows) == 1
    assert abs((rows[0].focus_x or 0.0) - 0.38) < 1e-4
    assert abs((rows[0].focus_y or 0.0) - 0.29) < 1e-4
    assert rows[0].focus_label == "鸟"

    win = MainWindow(db=db, thumb_cache=cache)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.inspector._full_res_loaded_for_id is not None, timeout=5000)

    assert "100% 焦点 · 鸟" in win.inspector.lbl_focus_status.text()
    assert abs(win.inspector.loupe_100.focus_norm[0] - 0.38) < 0.08
    assert abs(win.inspector.loupe_100.focus_norm[1] - 0.29) < 0.08
    win.close()
