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
    rank_detections,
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


def test_yolo_person_crop_refines_to_human_eye_focus(monkeypatch) -> None:
    rgb = make_sharp_rgb(w=800, h=600, seed=31)
    captured_crops: list[tuple[int, ...]] = []

    class _DummyPersonDetector:
        def detect(self, _rgb):
            return [
                YoloDetection(
                    class_id=0,
                    label="人物",
                    confidence=0.93,
                    box=(0.20, 0.10, 0.60, 0.90),
                    priority_weight=1.10,
                )
            ]

    def fake_ai_focus(crop: np.ndarray):
        captured_crops.append(crop.shape)
        return VisionMetrics(
            eye_focus=FocusResult(
                x=0.40,
                y=0.30,
                label="人眼",
                source="vision_eye",
                confidence=0.88,
            )
        )

    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _DummyPersonDetector())
    monkeypatch.setattr(focus_detector, "is_vision_available", lambda: False)
    monkeypatch.setattr(focus_detector, "is_ai_backend_available", lambda: True)
    monkeypatch.setattr(focus_detector, "detect_ai_focus_candidates", fake_ai_focus)

    result = focus_detector.detect_smart_focus(
        rgb,
        vision_metrics=VisionMetrics(),
        enable_vision=False,
        enable_yolo=True,
    )

    assert result.source == "roi_eye"
    assert result.label == "人眼"
    assert captured_crops and captured_crops[0][0] < 600 and captured_crops[0][1] < 800
    assert abs(result.x - 0.352) < 0.02
    assert abs(result.y - 0.256) < 0.02


def test_salient_subject_and_in_focus_plane_refinement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _NoU2Net:
        def detect_subject(self, _rgb):
            return None

    monkeypatch.setattr(focus_detector, "get_saliency_detector", lambda: _NoU2Net())
    width, height = 800, 600
    image = make_blurred_rgb(w=width, h=height, seed=5)
    sharp = make_sharp_rgb(w=width, h=height, seed=6)
    top, bottom, left, right = 150, 450, 200, 600
    image[top:bottom, left:right] = sharp[top:bottom, left:right]

    box = focus_detector.detect_salient_subject_box(image)
    assert box is not None
    assert box[0] <= left / width + 0.05
    assert box[2] >= right / width - 0.05
    assert box[1] <= top / height + 0.05
    assert box[3] >= bottom / height - 0.05

    result = focus_detector.detect_smart_focus(
        image,
        vision_metrics=None,
        enable_vision=False,
        enable_yolo=False,
    )
    assert result.source == "cv_saliency"
    assert result.label == "主体"
    assert left / width <= result.x <= right / width
    assert top / height <= result.y <= bottom / height
    assert focus_detector.detect_salient_subject_box(make_solid_rgb()) is None

    center = focus_detector.detect_smart_focus(
        make_solid_rgb(),
        vision_metrics=None,
        enable_vision=False,
        enable_yolo=False,
    )
    assert center.source == "center" and (center.x, center.y) == (0.5, 0.5)


def test_refine_focus_in_box_ignores_sharp_background_corners() -> None:
    image = make_blurred_rgb(w=600, h=600, seed=7)
    sharp = make_sharp_rgb(w=600, h=600, seed=8)
    for y0 in (0, 480):
        for x0 in (0, 480):
            image[y0 : y0 + 120, x0 : x0 + 120] = sharp[y0 : y0 + 120, x0 : x0 + 120]
    image[255:345, 255:345] = sharp[255:345, 255:345]

    fx, fy = focus_detector.refine_focus_in_box(image, (0.0, 0.0, 1.0, 1.0))
    assert abs(fx - 0.5) <= 0.16
    assert abs(fy - 0.5) <= 0.16

    solid_x, solid_y = focus_detector.refine_focus_in_box(
        make_solid_rgb(), (0.0, 0.0, 1.0, 1.0)
    )
    assert (solid_x, solid_y) == (0.5, 0.5)


def test_face_model_button_and_inspector_100_percent_focus_centering(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    import photo_recycle.core.scanner as scanner_mod
    import photo_recycle.ui.filter_bar as filter_bar_mod
    import photo_recycle.ui.main_window as main_window_mod
    from photo_recycle.ui.main_window import MainWindow

    models_dir = tmp_path / "models"
    models_dir.mkdir()

    monkeypatch.setattr(main_window_mod, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(filter_bar_mod, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(main_window_mod, "is_vision_available", lambda: False)
    monkeypatch.setattr(filter_bar_mod, "is_vision_available", lambda: False)
    monkeypatch.setattr(filter_bar_mod, "is_ai_backend_available", lambda: True)
    monkeypatch.setattr(filter_bar_mod, "get_ai_backend_label", lambda: "ONNX 人像")

    db, cache = db_and_cache
    lib = tmp_path / "face_focus_lib"
    lib.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=41), lib / "FACE.jpg")
    monkeypatch.setattr(
        scanner_mod,
        "detect_smart_focus",
        lambda *_args, **_kwargs: FocusResult(
            x=0.33,
            y=0.27,
            label="人眼",
            source="roi_eye",
            confidence=0.9,
        ),
    )
    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    win.show()
    qtbot.addWidget(win)

    btn = win.filter_bar.btn_face_model
    assert not btn.isHidden()
    assert btn.isEnabled()
    assert "下载人像眼部模型" in btn.text()
    emitted: list[bool] = []
    win.filter_bar.download_face_model_requested.connect(lambda: emitted.append(True))
    win.filter_bar.download_face_model_requested.disconnect(
        win._on_download_face_model_requested
    )
    btn.click()
    assert emitted == [True]

    (models_dir / main_window_mod.YUNET_MODEL_FILENAME).write_bytes(b"placeholder")
    win._on_download_face_model_requested()
    assert btn.isHidden()
    assert win.filter_bar.chk_apple_vision.isEnabled()
    assert "ONNX 人像" in win.filter_bar.chk_apple_vision.text()

    qtbot.waitUntil(lambda: win.inspector._full_res_loaded_for_id is not None, timeout=5000)
    assert abs(win.inspector.loupe_100.focus_norm[0] - 0.33) < 0.08
    assert abs(win.inspector.loupe_100.focus_norm[1] - 0.27) < 0.08
    win.close()


def test_rank_detections_prefers_in_focus_subject_over_blurred_foreground() -> None:
    rgb = make_blurred_rgb(w=800, h=600, seed=11).copy()
    sharp = make_sharp_rgb(w=800, h=600, seed=22)
    # Crisp subject on the right half; blurred foreground on the left half
    rgb[180:420, 460:700] = sharp[180:420, 460:700]

    blurred_det = YoloDetection(
        class_id=14,
        label="鸟",
        confidence=0.80,
        box=(0.08, 0.15, 0.46, 0.85),
        priority_weight=1.35,
    )
    sharp_det = YoloDetection(
        class_id=14,
        label="鸟",
        confidence=0.72,
        box=(0.575, 0.30, 0.875, 0.70),
        priority_weight=1.35,
    )

    # Without rgb, legacy unweighted formula picks the larger/higher-conf blurred foreground box
    unweighted = rank_detections([blurred_det, sharp_det], rgb=None)
    assert unweighted[0] is blurred_det
    assert select_primary_detection([blurred_det, sharp_det]) is blurred_det

    # With rgb, sharpness weighting promotes the crisp in-focus subject to rank 0
    weighted = rank_detections([blurred_det, sharp_det], rgb=rgb)
    assert weighted[0] is sharp_det
    assert select_primary_detection([blurred_det, sharp_det], rgb=rgb) is sharp_det


def test_detect_smart_focus_falls_through_top_k_candidates_for_eye(monkeypatch) -> None:
    rgb = make_sharp_rgb(w=640, h=480, seed=19)
    top1 = YoloDetection(
        class_id=14,
        label="鸟",
        confidence=0.92,
        box=(0.15, 0.15, 0.50, 0.80),
        priority_weight=1.35,
    )
    top2 = YoloDetection(
        class_id=14,
        label="鸟",
        confidence=0.78,
        box=(0.55, 0.20, 0.85, 0.75),
        priority_weight=1.35,
    )
    attempted_boxes: list[tuple[float, float, float, float]] = []

    class _DummyTwoBirdDetector:
        def detect(self, _rgb):
            return [top1, top2]

    class _DummyBirdEyeDetector:
        def detect_eye(self, _rgb, box):
            attempted_boxes.append(box)
            if box == top1.box:
                return None
            if box == top2.box:
                return (0.72, 0.34, 0.91)
            return None

    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _DummyTwoBirdDetector())
    monkeypatch.setattr(focus_detector, "get_bird_eye_detector", lambda: _DummyBirdEyeDetector())

    result = focus_detector.detect_smart_focus(
        rgb,
        vision_metrics=VisionMetrics(),
        enable_vision=False,
        enable_yolo=True,
    )
    assert attempted_boxes == [top1.box, top2.box]
    assert result.source == "bird_eye_onnx"
    assert result.label == "鸟眼"
    assert result.box == top2.box
    assert abs(result.x - 0.72) < 1e-4
    assert abs(result.y - 0.34) < 1e-4
    assert abs(result.confidence - 0.91) < 1e-4


def test_yolo_detect_with_crop_fallback_recovers_small_subject(monkeypatch) -> None:
    rgb = make_sharp_rgb(w=1000, h=800, seed=29)
    detector = YoloObjectDetector()
    monkeypatch.setattr(detector, "_ensure_loaded", lambda: True)

    # Case A: Full-image detection returns empty -> triggers exactly one crop fallback at conf_thresh=0.20
    calls: list[tuple[tuple[int, int], float]] = []

    def fake_detect_empty_then_hit(img: np.ndarray, *, conf_thresh: float = 0.28) -> list[YoloDetection]:
        calls.append((img.shape[:2], conf_thresh))
        if len(calls) == 1:
            return []
        return [
            YoloDetection(
                class_id=14,
                label="鸟",
                confidence=0.24,
                box=(0.25, 0.25, 0.75, 0.75),
                priority_weight=1.35,
            )
        ]

    monkeypatch.setattr(detector, "detect", fake_detect_empty_then_hit)
    recovered = detector.detect_with_crop_fallback(
        rgb,
        conf_thresh=0.28,
        crop_conf_thresh=0.20,
        focus_hint=(0.5, 0.5),
    )
    assert len(calls) == 2
    assert calls[0] == ((800, 1000), 0.28)
    assert calls[1][1] == 0.20
    assert len(recovered) == 1
    # Crop is 550x440 centered at (500, 400): x in [225, 775], y in [180, 620]
    # Box (0.25, 0.25, 0.75, 0.75) inside crop -> full [0.3625, 0.3625, 0.6375, 0.6375]
    expected_box = (0.3625, 0.3625, 0.6375, 0.6375)
    for got, exp in zip(recovered[0].box, expected_box, strict=True):
        assert abs(got - exp) < 0.01

    # Case B: Full-image detection succeeds -> crop fallback is NOT triggered (only 1 call)
    single_calls: list[float] = []

    def fake_detect_immediate_hit(_img: np.ndarray, *, conf_thresh: float = 0.28) -> list[YoloDetection]:
        single_calls.append(conf_thresh)
        return [
            YoloDetection(
                class_id=14,
                label="鸟",
                confidence=0.88,
                box=(0.3, 0.3, 0.6, 0.6),
                priority_weight=1.35,
            )
        ]

    monkeypatch.setattr(detector, "detect", fake_detect_immediate_hit)
    immediate = detector.detect_with_crop_fallback(rgb, conf_thresh=0.28, crop_conf_thresh=0.20)
    assert single_calls == [0.28]
    assert len(immediate) == 1
    assert immediate[0].box == (0.3, 0.3, 0.6, 0.6)


def test_inspector_full_res_refines_coarse_focus_only_on_tier_upgrade(
    qtbot,
    monkeypatch,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    import photo_recycle.ui.inspector_panel as inspector_mod
    from PySide6.QtCore import Qt
    from photo_recycle.ui.inspector_panel import InspectorPanel, _focus_label_tier

    # AC-1: Tier grading verification
    assert _focus_label_tier("人眼") == 3
    assert _focus_label_tier("鸟眼") == 3
    assert _focus_label_tier("猫眼") == 3
    assert _focus_label_tier("狗眼") == 3
    assert _focus_label_tier("鸟") == 2
    assert _focus_label_tier("人物") == 2
    assert _focus_label_tier("汽车") == 2
    assert _focus_label_tier("主体") == 1
    assert _focus_label_tier("中心") == 0
    assert _focus_label_tier("锐度焦点") == 0
    assert _focus_label_tier("自动焦点") == 0
    assert _focus_label_tier("") == 0

    db, cache = db_and_cache
    lib = tmp_path / "refine_lib"
    lib.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(w=900, h=600, seed=51), lib / "BIRD_REFINE.jpg")

    import photo_recycle.core.scanner as scanner_mod

    monkeypatch.setattr(
        scanner_mod,
        "detect_smart_focus",
        lambda *_args, **_kwargs: FocusResult(x=0.30, y=0.30, label="鸟", source="yolo", confidence=0.80),
    )
    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    rec = db.query_photos(FilterCriteria())[0]
    assert (rec.focus_label or "") == "鸟"

    panel = InspectorPanel(cache)
    panel.resize(480, 640)
    panel.show()
    qtbot.addWidget(panel)

    # AC-1: Default show_photo must NOT invoke detect_smart_focus even for coarse/Tier 2 focus
    emitted: list[tuple[int, float, float, str]] = []
    panel.focus_detected.connect(lambda pid, fx, fy, lbl: emitted.append((pid, fx, fy, lbl)))
    show_calls: list[int] = []

    def fail_on_show(*_args, **_kwargs):
        show_calls.append(1)
        raise AssertionError("detect_smart_focus must not run automatically on show_photo")

    monkeypatch.setattr(inspector_mod, "detect_smart_focus", fail_on_show)
    panel.show_photo(rec, position=1, total=1)
    qtbot.waitUntil(lambda: panel._full_res_loaded_for_id == rec.id, timeout=5000)
    assert show_calls == []
    assert emitted == []
    assert "100% 焦点 · 鸟" in panel.lbl_focus_status.text()
    assert panel.btn_refine_focus.isEnabled() is True
    assert panel.btn_refine_focus.text() == "精修焦点"

    # AC-2 Case 1: Manual refine upgrades Tier 2 ("鸟") -> Tier 3 ("鸟眼") and emits focus_detected
    refine_shapes: list[tuple[int, int]] = []

    def fake_upgrade(img: np.ndarray, *_args, **_kwargs) -> FocusResult:
        refine_shapes.append(img.shape[:2])
        return FocusResult(x=0.42, y=0.25, label="鸟眼", source="bird_eye_onnx", confidence=0.92)

    monkeypatch.setattr(inspector_mod, "detect_smart_focus", fake_upgrade)
    qtbot.mouseClick(panel.btn_refine_focus, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(
        lambda: panel._refining_photo_id is None and panel.btn_refine_focus.isEnabled(),
        timeout=5000,
    )

    assert len(refine_shapes) == 1
    assert max(refine_shapes[0]) <= 2048
    assert "100% 焦点 · 鸟眼" in panel.lbl_focus_status.text()
    assert abs(panel.loupe_100.focus_norm[0] - 0.42) < 0.08
    assert abs(panel.loupe_100.focus_norm[1] - 0.25) < 0.08
    assert len(emitted) == 1
    assert emitted[0][0] == rec.id
    assert emitted[0][3] == "鸟眼"
    assert panel.btn_refine_focus.text() == "精修焦点"

    # AC-2 Case 2 & 3: Manual refine on Tier 2 ("鸟") with lower/equal tier ("中心", "鸟") keeps old focus and does NOT emit
    for downgrade_label, downgrade_xy in (("中心", (0.50, 0.50)), ("鸟", (0.75, 0.75))):
        rec.focus_x = 0.30
        rec.focus_y = 0.30
        rec.focus_label = "鸟"
        emitted.clear()
        panel._full_res_loaded_for_id = None
        monkeypatch.setattr(inspector_mod, "detect_smart_focus", fail_on_show)
        panel.show_photo(rec, position=1, total=1)
        qtbot.waitUntil(lambda: panel._full_res_loaded_for_id == rec.id, timeout=5000)

        monkeypatch.setattr(
            inspector_mod,
            "detect_smart_focus",
            lambda *_args, _lbl=downgrade_label, _xy=downgrade_xy, **_kwargs: FocusResult(
                x=_xy[0], y=_xy[1], label=_lbl, source="test", confidence=0.70
            ),
        )
        assert panel.refine_current_focus() is True
        qtbot.waitUntil(
            lambda: panel._refining_photo_id is None and panel.btn_refine_focus.isEnabled(),
            timeout=5000,
        )

        assert "100% 焦点 · 鸟" in panel.lbl_focus_status.text()
        assert "已精修" in panel.lbl_focus_status.text()
        assert abs(panel.loupe_100.focus_norm[0] - 0.30) < 0.08
        assert abs(panel.loupe_100.focus_norm[1] - 0.30) < 0.08
        assert emitted == []
        assert panel.btn_refine_focus.text() == "精修焦点"

    panel.shutdown()
    panel.close()


def test_inspector_skips_full_res_refine_when_eye_focus_already_cached(
    qtbot,
    monkeypatch,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    import photo_recycle.core.scanner as scanner_mod
    import photo_recycle.ui.inspector_panel as inspector_mod
    from photo_recycle.ui.inspector_panel import InspectorPanel

    db, cache = db_and_cache
    lib = tmp_path / "eye_cached_lib"
    lib.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(w=800, h=600, seed=61), lib / "EYE_CACHED.jpg")

    monkeypatch.setattr(
        scanner_mod,
        "detect_smart_focus",
        lambda *_args, **_kwargs: FocusResult(x=0.35, y=0.28, label="人眼", source="vision_eye", confidence=0.95),
    )
    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    rec = db.query_photos(FilterCriteria())[0]

    panel = InspectorPanel(cache)
    panel.resize(480, 640)
    panel.show()
    qtbot.addWidget(panel)

    calls: list[int] = []

    def fail_if_called(*_args, **_kwargs):
        calls.append(1)
        raise AssertionError("detect_smart_focus must not be called on default show_photo")

    monkeypatch.setattr(inspector_mod, "detect_smart_focus", fail_if_called)
    emitted: list[tuple[int, float, float, str]] = []
    panel.focus_detected.connect(lambda pid, fx, fy, lbl: emitted.append((pid, fx, fy, lbl)))

    for eye_label in ("人眼", "鸟眼", "锐度焦点"):
        rec.focus_x = 0.35
        rec.focus_y = 0.28
        rec.focus_label = eye_label
        panel._full_res_loaded_for_id = None
        panel.show_photo(rec, position=1, total=1)
        qtbot.waitUntil(lambda: panel._full_res_loaded_for_id == rec.id, timeout=5000)
        assert f"100% 焦点 · {eye_label}" in panel.lbl_focus_status.text()

    # AC-1: Even when cached focus is completely missing (None), show_photo makes 0 AI calls
    rec.focus_x = None
    rec.focus_y = None
    rec.focus_label = ""
    panel._full_res_loaded_for_id = None
    panel.show_photo(rec, position=1, total=1)
    qtbot.waitUntil(lambda: panel._full_res_loaded_for_id == rec.id, timeout=5000)
    assert "100% 焦点 · 自动焦点" in panel.lbl_focus_status.text()
    assert abs(panel.loupe_100.focus_norm[0] - 0.5) < 0.05
    assert abs(panel.loupe_100.focus_norm[1] - 0.5) < 0.05

    assert calls == []
    assert emitted == []

    panel.shutdown()
    panel.close()
