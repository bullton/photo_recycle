"""Deterministic unit tests for US-27 aircraft contour mask & pose-aware focus engine."""

from __future__ import annotations

import cv2
import numpy as np

from photo_recycle.core import focus_detector
from photo_recycle.core.aircraft_focus import (
    AIRCRAFT_PART_LABELS,
    AIRPLANE_CLASS_ID,
    detect_aircraft_focus,
    estimate_aircraft_view,
    extract_aircraft_mask,
)
from photo_recycle.core.yolo_detector import YoloDetection
from photo_recycle.models.types import VisionMetrics
from photo_recycle.ui.inspector_panel import _focus_label_tier


def _make_sky(w: int = 640, h: int = 400) -> np.ndarray:
    """Create a calm blue sky background."""
    img = np.empty((h, w, 3), dtype=np.uint8)
    img[:, :, 0] = 155
    img[:, :, 1] = 195
    img[:, :, 2] = 235
    return img


def _draw_side_left_airliner(img: np.ndarray, *, with_livery: bool = True) -> tuple[float, float, float, float]:
    """Draw a white side-view airliner facing left with tall right tail, dark cockpit & livery."""
    # Fuselage rectangle
    cv2.rectangle(img, (120, 210), (500, 270), (242, 244, 248), thickness=-1)
    # Tapered streamlined nose cone on the left
    nose_pts = np.array([[60, 246], [120, 210], [120, 270]], dtype=np.int32)
    cv2.fillConvexPoly(img, nose_pts, (242, 244, 248))
    # Tall vertical stabilizer on the right (tail)
    tail_pts = np.array([[430, 210], [490, 95], [520, 95], [505, 210]], dtype=np.int32)
    cv2.fillConvexPoly(img, tail_pts, (220, 224, 232))
    # Slight lower wing fairing
    cv2.ellipse(img, (320, 270), (55, 14), 0, 0, 180, (205, 210, 218), thickness=-1)
    # High-contrast dark cockpit windshield near the nose (front upper)
    cockpit_pts = np.array([[108, 228], [148, 216], [156, 230], [116, 234]], dtype=np.int32)
    cv2.fillConvexPoly(img, cockpit_pts, (24, 30, 42))
    # Crisp livery lettering stripes & window row on front-middle fuselage
    if with_livery:
        for x in range(175, 305, 14):
            cv2.rectangle(img, (x, 226), (x + 8, 246), (22, 58, 128), thickness=-1)
            cv2.rectangle(img, (x + 2, 248), (x + 7, 256), (30, 34, 42), thickness=-1)

    h, w = img.shape[:2]
    return (50 / w, 85 / h, 535 / w, 295 / h)


def _draw_front_aircraft(img: np.ndarray) -> tuple[float, float, float, float]:
    """Draw a symmetrical head-on aircraft silhouette with thin wings & dark center cockpit window."""
    # Wide thin horizontal wings
    cv2.rectangle(img, (90, 215), (550, 235), (236, 238, 242), thickness=-1)
    # Engine nacelles under wings (symmetrical)
    cv2.circle(img, (215, 242), 14, (80, 86, 94), thickness=-1)
    cv2.circle(img, (425, 242), 14, (80, 86, 94), thickness=-1)
    # Tall vertical stabilizer behind center fuselage
    cv2.rectangle(img, (310, 120), (330, 185), (225, 228, 234), thickness=-1)
    # Central round fuselage
    cv2.ellipse(img, (320, 222), (48, 52), 0, 0, 360, (244, 246, 250), thickness=-1)
    # Prominent dark center-upper cockpit windshield
    cv2.rectangle(img, (292, 192), (348, 212), (18, 24, 34), thickness=-1)
    # Bright crisp divider frame inside windshield
    cv2.line(img, (320, 192), (320, 212), (220, 226, 234), 2)
    cv2.line(img, (306, 192), (306, 212), (220, 226, 234), 1)
    cv2.line(img, (334, 192), (334, 212), (220, 226, 234), 1)

    h, w = img.shape[:2]
    return (80 / w, 110 / h, 560 / w, 285 / h)


def _draw_rear_fighter_afterburner(img: np.ndarray) -> tuple[float, float, float, float, tuple[int, int]]:
    """Draw a rear-view fighter jet with metallic exhaust nozzle and blazing afterburner flame."""
    # Darker dusk sky for strong afterburner contrast
    img[:, :, 0] = 65
    img[:, :, 1] = 85
    img[:, :, 2] = 120
    # Wide fighter wings + vertical tails
    wing_pts = np.array([[130, 230], [510, 230], [470, 212], [170, 212]], dtype=np.int32)
    cv2.fillConvexPoly(img, wing_pts, (125, 132, 142))
    cv2.fillConvexPoly(img, np.array([[268, 210], [282, 140], [292, 140], [288, 210]], dtype=np.int32), (118, 125, 136))
    cv2.fillConvexPoly(img, np.array([[352, 210], [348, 140], [358, 140], [372, 210]], dtype=np.int32), (118, 125, 136))
    # Rear fuselage body
    cv2.ellipse(img, (320, 224), (62, 34), 0, 0, 360, (132, 138, 148), thickness=-1)
    # Bright metallic outer nozzle rim & dark neutral inner nozzle ring
    nozzle_center = (320, 226)
    cv2.circle(img, nozzle_center, 26, (185, 190, 198), thickness=-1)
    cv2.circle(img, nozzle_center, 21, (38, 40, 44), thickness=-1)
    # Blazing orange-red afterburner ring with incandescent yellow-white core inside nozzle
    cv2.circle(img, nozzle_center, 14, (255, 110, 20), thickness=-1)
    cv2.circle(img, nozzle_center, 8, (255, 244, 175), thickness=-1)

    h, w = img.shape[:2]
    return (115 / w, 130 / h, 525 / w, 275 / h, nozzle_center)


def test_side_aircraft_identifies_nose_side_and_focuses_cockpit_or_livery(monkeypatch) -> None:
    img = _make_sky(640, 400)
    box = _draw_side_left_airliner(img, with_livery=True)

    # Extract mask on expanded ROI and verify view/orientation
    rx0, ry0, rx1, ry1 = 35, 65, 555, 315
    mask = extract_aircraft_mask(img[ry0:ry1, rx0:rx1])
    assert mask is not None
    view, _angle, head_dir = estimate_aircraft_view(mask, img[ry0:ry1, rx0:rx1])
    assert view == "side_left"
    assert head_dir[0] < -0.5

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in AIRCRAFT_PART_LABELS
    assert res.label in {"飞机机头", "飞机座舱", "机身文字"}
    assert res.box == box
    # Focus must land on nose/cockpit/front-middle fuselage (x < 0.52), NOT on right tail (x > 0.67)
    assert 0.08 <= res.x <= 0.52
    assert 0.48 <= res.y <= 0.70

    # Also verify focus_detector Tier 2 routes airplane class_id=4 through detect_aircraft_focus
    class _PlaneYolo:
        def detect(self, _rgb):
            return [
                YoloDetection(
                    class_id=AIRPLANE_CLASS_ID,
                    label="飞机",
                    confidence=0.92,
                    box=box,
                    priority_weight=1.20,
                )
            ]

    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _PlaneYolo())
    cascaded = focus_detector.detect_smart_focus(
        img,
        vision_metrics=VisionMetrics(),
        enable_vision=False,
        enable_yolo=True,
    )
    assert cascaded.source == "aircraft_heuristic"
    assert cascaded.label in {"飞机机头", "飞机座舱", "机身文字"}

    # Small ROI (< 48px) returns None so focus_detector seamlessly falls back to YOLO refine
    assert detect_aircraft_focus(img, (0.1, 0.1, 0.15, 0.18)) is None


def test_front_aircraft_focuses_center_cockpit_window() -> None:
    img = _make_sky(640, 400)
    box = _draw_front_aircraft(img)

    rx0, ry0, rx1, ry1 = 60, 95, 580, 300
    mask = extract_aircraft_mask(img[ry0:ry1, rx0:rx1])
    assert mask is not None
    view, _angle, _head_dir = estimate_aircraft_view(mask, img[ry0:ry1, rx0:rx1])
    assert view == "front"

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in {"飞机座舱", "机头舷窗"}
    # Windshield is centered at x=320/640=0.50, y=202/400=0.505
    assert abs(res.x - 0.50) <= 0.08
    assert abs(res.y - 0.505) <= 0.08


def test_rear_fighter_with_afterburner_focuses_exhaust_nozzle() -> None:
    img = _make_sky(640, 400)
    x0, y0, x1, y1, (nx, ny) = _draw_rear_fighter_afterburner(img)
    box = (x0, y0, x1, y1)

    rx0, ry0, rx1, ry1 = 95, 115, 545, 290
    mask = extract_aircraft_mask(img[ry0:ry1, rx0:rx1])
    assert mask is not None
    view, _angle, _head_dir = estimate_aircraft_view(mask, img[ry0:ry1, rx0:rx1])
    assert view == "rear"

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label == "飞机尾喷口"
    assert abs(res.x - (nx / 640.0)) <= 0.07
    assert abs(res.y - (ny / 400.0)) <= 0.07


def test_aircraft_mask_rejects_sharp_background_clutter() -> None:
    img = _make_sky(640, 400)
    box = _draw_side_left_airliner(img, with_livery=True)

    # Paint harsh high-contrast checkerboard clutter (simulating sharp branches/fences) in sky corners
    cb_size = 70
    yy, xx = np.indices((cb_size, cb_size))
    cb = ((((yy // 4) + (xx // 4)) % 2) * 255).astype(np.uint8)
    cb_rgb = np.stack([cb, cb, cb], axis=2)
    # Place clutter strictly inside the sky corners of the aircraft bounding box (without touching fuselage/tail)
    corners = [(50, 85), (140, 85), (230, 85)]
    for cx, cy in corners:
        img[cy : cy + cb_size, cx : cx + cb_size] = cb_rgb
    # Smaller clutter block in bottom-left sky corner
    img[278:328, 12:82] = cb_rgb[:50, :]
    # Also sharp clutter in far upper-right corner outside tail
    img[65:135, 535:585] = cb_rgb[:, :50]

    # Validate mask excludes cluttered sky corners
    x0 = int(round(box[0] * 640))
    y0 = int(round(box[1] * 400))
    x1 = int(round(box[2] * 640))
    y1 = int(round(box[3] * 400))
    pad_x = int(round(0.08 * (x1 - x0)))
    pad_y = int(round(0.08 * (y1 - y0)))
    roi = img[max(0, y0 - pad_y) : min(400, y1 + pad_y), max(0, x0 - pad_x) : min(640, x1 + pad_x)]
    mask = extract_aircraft_mask(roi)
    assert mask is not None
    # Top-left sky corner of ROI contains clutter; mask must be zeroed there
    assert float(mask[pad_y + 15, pad_x + 15]) < 0.1
    assert float(mask[pad_y + 15, pad_x + 110]) < 0.1

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in AIRCRAFT_PART_LABELS
    # Focus must remain on the aircraft fuselage/cockpit/livery, never pulled into corner clutter
    assert 0.12 <= res.x <= 0.55
    assert 0.48 <= res.y <= 0.70

    # Also verify valid saliency_mask_roi is honored when passed explicitly
    sal = np.zeros(roi.shape[:2], dtype=np.float32)
    sal[60:180, 120:360] = 0.90
    sal_mask = extract_aircraft_mask(roi, saliency_mask_roi=sal)
    assert sal_mask is not None
    assert float(sal_mask[10, 10]) < 0.05
    assert float(sal_mask[120, 240]) > 0.80


def test_inspector_focus_tier_treats_aircraft_parts_as_tier3_upgrade() -> None:
    assert AIRCRAFT_PART_LABELS == {
        "飞机机头",
        "飞机座舱",
        "机头舷窗",
        "机身文字",
        "飞机尾喷口",
        "飞机垂尾",
    }
    for part_label in AIRCRAFT_PART_LABELS:
        assert _focus_label_tier(part_label) == 3

    # Coarse YOLO "飞机" remains Tier 2 so 2048px full-res refinement can upgrade it to Tier 3
    assert _focus_label_tier("飞机") == 2
    assert _focus_label_tier("飞机座舱") > _focus_label_tier("飞机")
    assert _focus_label_tier("人眼") == 3
    assert _focus_label_tier("主体") == 1
    assert _focus_label_tier("中心") == 0
