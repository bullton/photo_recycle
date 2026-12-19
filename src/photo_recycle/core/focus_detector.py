"""4-tier camera-grade subject & focus recognition cascade (Apple Vision + YOLO ONNX + Sharpness)."""

from __future__ import annotations

import math

import cv2
import numpy as np

from photo_recycle.core.ai import detect_ai_focus_candidates, is_ai_backend_available
from photo_recycle.core.quality import find_focus_center
from photo_recycle.core.vision_ai import detect_vision_focus_candidates, is_vision_available
from photo_recycle.core.yolo_detector import (
    UPPER_FOCUS_CLASS_IDS,
    get_yolo_detector,
    select_primary_detection,
)
from photo_recycle.models.types import FocusResult, VisionMetrics


def refine_focus_in_box(
    rgb: np.ndarray,
    box: tuple[float, float, float, float],
    *,
    upper_bias: bool = False,
) -> tuple[float, float]:
    """
    Find the sharpest focal point inside a normalized bounding box (x0, y0, x1, y1).
    Uses a gentle upper-center bias for living subjects (birds, animals, people) so focus locks near eyes/heads.
    """
    h, w = rgb.shape[:2]
    if h == 0 or w == 0:
        return 0.5, 0.5

    x0_n, y0_n, x1_n, y1_n = box
    x0 = max(0, min(w - 1, int(round(x0_n * w))))
    x1 = max(x0 + 1, min(w, int(round(x1_n * w))))
    y0 = max(0, min(h - 1, int(round(y0_n * h))))
    y1 = max(y0 + 1, min(h, int(round(y1_n * h))))

    bw = x1 - x0
    bh = y1 - y0
    default_y = y0_n + (y1_n - y0_n) * (0.35 if upper_bias else 0.50)
    default_x = (x0_n + x1_n) * 0.50
    if bw < 48 or bh < 48:
        return round(max(0.05, min(0.95, default_x)), 4), round(max(0.05, min(0.95, default_y)), 4)

    roi = rgb[y0:y1, x0:x1]
    gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY) if roi.ndim == 3 else roi
    rh, rw = gray.shape[:2]
    max_dim = max(rh, rw)
    if max_dim > 360:
        scale = 360.0 / float(max_dim)
        work = cv2.resize(
            gray,
            (max(12, int(round(rw * scale))), max(12, int(round(rh * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = gray

    wh, ww = work.shape[:2]
    grid = 6
    lap = cv2.Laplacian(work, cv2.CV_32F)
    energy = lap * lap
    ys = np.linspace(0, wh, grid + 1, dtype=int)
    xs = np.linspace(0, ww, grid + 1, dtype=int)

    scores = np.zeros((grid, grid), dtype=np.float64)
    centers_x = np.zeros((grid, grid), dtype=np.float64)
    centers_y = np.zeros((grid, grid), dtype=np.float64)
    target_ry = 0.35 if upper_bias else 0.50

    for r in range(grid):
        ry0, ry1 = int(ys[r]), int(ys[r + 1])
        if ry1 <= ry0:
            continue
        cy = (ry0 + ry1) / (2.0 * wh)
        for c in range(grid):
            rx0, rx1 = int(xs[c]), int(xs[c + 1])
            if rx1 <= rx0:
                continue
            cx = (rx0 + rx1) / (2.0 * ww)
            tile_e = float(energy[ry0:ry1, rx0:rx1].mean())
            d2 = (cx - 0.5) ** 2 + (cy - target_ry) ** 2
            prior = 0.72 + 0.28 * math.exp(-d2 / 0.22)
            scores[r, c] = tile_e * prior
            centers_x[r, c] = cx
            centers_y[r, c] = cy

    max_val = float(scores.max())
    if max_val < 10.0:
        return round(max(0.05, min(0.95, default_x)), 4), round(max(0.05, min(0.95, default_y)), 4)

    pr, pc = np.unravel_index(int(np.argmax(scores)), scores.shape)
    total_w = 0.0
    wx_sum = 0.0
    wy_sum = 0.0
    thresh = 0.5 * max_val
    for r in range(max(0, pr - 1), min(grid - 1, pr + 1) + 1):
        for c in range(max(0, pc - 1), min(grid - 1, pc + 1) + 1):
            sc = float(scores[r, c])
            if sc >= thresh:
                total_w += sc
                wx_sum += sc * float(centers_x[r, c])
                wy_sum += sc * float(centers_y[r, c])

    if total_w <= 0.0:
        return round(max(0.05, min(0.95, default_x)), 4), round(max(0.05, min(0.95, default_y)), 4)

    local_x = wx_sum / total_w
    local_y = wy_sum / total_w
    full_x = max(0.05, min(0.95, x0_n + local_x * (x1_n - x0_n)))
    full_y = max(0.05, min(0.95, y0_n + local_y * (y1_n - y0_n)))
    return round(full_x, 4), round(full_y, 4)


def _pick_best_saliency_box(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float] | None:
    best: tuple[float, float, float, float] | None = None
    best_score = -1.0
    for box in boxes:
        x0, y0, x1, y1 = box
        area = max(0.0, (x1 - x0) * (y1 - y0))
        if area < 0.002:
            continue
        cx = (x0 + x1) * 0.5
        cy = (y0 + y1) * 0.5
        d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
        score = math.sqrt(area) * (0.7 + 0.3 * math.exp(-d2 / 0.25))
        if score > best_score:
            best_score = score
            best = box
    return best


def detect_smart_focus(
    rgb: np.ndarray,
    *,
    vision_metrics: VisionMetrics | None = None,
    enable_vision: bool = True,
    enable_yolo: bool = True,
) -> FocusResult:
    """
    Detect focus target and point in normalized [0, 1] top-left coordinates:
      1. Apple Vision Eye-AF / Face landmarks
      2. YOLOv8n COCO 80-class objects (bird, plane, car, boat, animal, etc.) + sharpness refinement
      3. Apple Vision pets (cat/dog) or salient foreground + sharpness refinement
      4. OpenCV Laplacian sharpness peak / image center fallback
    """
    vm = vision_metrics
    if vm is None and enable_vision:
        if is_vision_available():
            vm = detect_vision_focus_candidates(rgb)
        elif is_ai_backend_available():
            vm = detect_ai_focus_candidates(rgb)

    # Tier 1: Human Eye / Face
    if vm is not None and vm.eye_focus is not None:
        return vm.eye_focus

    # Tier 2: YOLO 80-class common objects
    if enable_yolo:
        det = select_primary_detection(get_yolo_detector().detect(rgb))
        if det is not None:
            upper = det.class_id in UPPER_FOCUS_CLASS_IDS
            fx, fy = refine_focus_in_box(rgb, det.box, upper_bias=upper)
            return FocusResult(
                x=fx,
                y=fy,
                label=det.label,
                source="yolo",
                confidence=det.confidence,
                box=det.box,
            )

    # Tier 3: Apple Vision Pets & Saliency fallback
    if vm is not None:
        if vm.animal_boxes:
            best_animal = max(
                vm.animal_boxes,
                key=lambda item: item[1] * math.sqrt(max(1e-4, (item[2][2] - item[2][0]) * (item[2][3] - item[2][1]))),
            )
            lbl, conf, box = best_animal
            fx, fy = refine_focus_in_box(rgb, box, upper_bias=True)
            return FocusResult(
                x=fx,
                y=fy,
                label=lbl,
                source="vision_animal",
                confidence=conf,
                box=box,
            )

        sal_box = _pick_best_saliency_box(vm.saliency_boxes)
        if sal_box is not None:
            fx, fy = refine_focus_in_box(rgb, sal_box, upper_bias=False)
            return FocusResult(
                x=fx,
                y=fy,
                label="主体",
                source="vision_saliency",
                confidence=0.70,
                box=sal_box,
            )

    # Tier 4: OpenCV sharpness / center fallback
    fx, fy = find_focus_center(rgb)
    if abs(fx - 0.5) > 1e-4 or abs(fy - 0.5) > 1e-4:
        return FocusResult(x=fx, y=fy, label="锐度焦点", source="sharpness", confidence=0.50)
    return FocusResult(x=0.5, y=0.5, label="中心", source="center", confidence=0.0)
