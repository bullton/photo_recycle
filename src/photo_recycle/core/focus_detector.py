"""4-tier camera-grade subject & focus recognition cascade (Apple Vision + YOLO ONNX + Sharpness)."""

from __future__ import annotations

import math

import cv2
import numpy as np

from photo_recycle.core.aircraft_focus import AIRPLANE_CLASS_ID, detect_aircraft_focus
from photo_recycle.core.ai import detect_ai_focus_candidates, is_ai_backend_available
from photo_recycle.core.ai.animal_eye import get_animal_eye_detector, get_bird_eye_detector
from photo_recycle.core.ai.saliency import get_saliency_detector
from photo_recycle.core.quality import find_focus_center
from photo_recycle.core.vision_ai import detect_vision_focus_candidates, is_vision_available
from photo_recycle.core.yolo_detector import (
    UPPER_FOCUS_CLASS_IDS,
    get_yolo_detector,
    rank_detections,
)
from photo_recycle.models.types import FocusResult, VisionMetrics

_PERSON_CLASS_ID = 0
BIRD_CLASS_ID: int = 14
MAMMAL_EYE_CLASS_IDS: frozenset[int] = frozenset({15, 16, 17, 18, 19, 20, 21, 22, 23})


def _clamp_norm(value: float) -> float:
    return max(0.05, min(0.95, float(value)))


def _detect_eye_in_person_box(
    rgb: np.ndarray,
    box: tuple[float, float, float, float],
) -> FocusResult | None:
    """Crop the upper 65% of a YOLO person box and refine to the sharpest eye."""
    h, w = rgb.shape[:2]
    if h <= 0 or w <= 0:
        return None
    x0_n, y0_n, x1_n, y1_n = box
    x0 = max(0, min(w - 1, int(round(x0_n * w))))
    x1 = max(x0 + 1, min(w, int(round(x1_n * w))))
    y0 = max(0, min(h - 1, int(round(y0_n * h))))
    y1 = max(y0 + 1, min(h, int(round(y1_n * h))))
    bw = x1 - x0
    bh = y1 - y0
    if bw < 32 or bh < 32:
        return None

    ex0 = max(0, int(round(x0 - 0.10 * bw)))
    ex1 = min(w, int(round(x1 + 0.10 * bw)))
    ey0 = y0
    ey1 = min(h, int(round(y0 + 0.65 * bh)))
    if ex1 - ex0 < 32 or ey1 - ey0 < 32:
        return None

    crop = rgb[ey0:ey1, ex0:ex1]
    vm: VisionMetrics | None = None
    if is_vision_available():
        vm = detect_vision_focus_candidates(crop)
    elif is_ai_backend_available():
        vm = detect_ai_focus_candidates(crop)
    if vm is None or vm.eye_focus is None:
        return None

    eye = vm.eye_focus
    cw = float(ex1 - ex0)
    ch = float(ey1 - ey0)
    fx = _clamp_norm((ex0 + eye.x * cw) / float(w))
    fy = _clamp_norm((ey0 + eye.y * ch) / float(h))
    return FocusResult(
        x=round(fx, 4),
        y=round(fy, 4),
        label="人眼",
        source="roi_eye",
        confidence=eye.confidence,
        box=box,
    )


def _focus_from_onnx_eye(
    rgb: np.ndarray,
    box: tuple[float, float, float, float],
    detector,
    *,
    label: str,
    source: str,
) -> FocusResult | None:
    try:
        eye = detector.detect_eye(rgb, box)
    except Exception:  # noqa: BLE001 - ONNX eye detection must never break the cascade
        return None
    if eye is None:
        return None
    fx, fy, confidence = eye
    return FocusResult(
        x=_clamp_norm(fx),
        y=_clamp_norm(fy),
        label=label,
        source=source,
        confidence=float(confidence),
        box=box,
    )


def detect_salient_subject_box(
    rgb: np.ndarray,
) -> tuple[float, float, float, float] | None:
    """Detect a generic foreground subject using Lab color contrast + gradient density."""
    if rgb is None or rgb.size == 0:
        return None
    h, w = rgb.shape[:2]
    if h < 32 or w < 32:
        return None

    scale = min(1.0, 320.0 / float(max(h, w)))
    if scale < 1.0:
        work = cv2.resize(
            rgb,
            (max(32, int(round(w * scale))), max(32, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = rgb
    if work.ndim == 2:
        work_rgb = cv2.cvtColor(work, cv2.COLOR_GRAY2RGB)
    else:
        work_rgb = work

    gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
    if float(gray.std()) < 2.0:
        return None

    lab = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab_blur = cv2.GaussianBlur(lab, (0, 0), 3.0)
    color_diff = np.linalg.norm(lab - lab_blur, axis=2)
    color_diff = cv2.GaussianBlur(color_diff, (0, 0), 2.0)

    gray_f = gray.astype(np.float32)
    gx = cv2.Sobel(gray_f, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_f, cv2.CV_32F, 0, 1, ksize=3)
    grad = cv2.magnitude(gx, gy)
    grad = cv2.GaussianBlur(grad, (0, 0), 2.0)

    def _normalize(values: np.ndarray) -> np.ndarray:
        peak = float(np.percentile(values, 99))
        if peak <= 1e-6:
            return np.zeros_like(values)
        return np.clip(values / peak, 0.0, 1.0)

    saliency = 0.55 * _normalize(color_diff) + 0.45 * _normalize(grad)
    rh, rw = saliency.shape[:2]
    yy, xx = np.mgrid[0:rh, 0:rw]
    cx = (xx + 0.5) / float(rw)
    cy = (yy + 0.5) / float(rh)
    d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
    saliency *= 0.78 + 0.22 * np.exp(-d2 / 0.35)

    max_val = float(saliency.max())
    if max_val < 0.18 or float(saliency.std()) < 0.02:
        return None

    threshold = max(0.16, float(np.percentile(saliency, 88)))
    mask = (saliency >= threshold).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    num, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    total = float(rh * rw)
    best_box: tuple[float, float, float, float] | None = None
    best_score = 0.0
    for idx in range(1, num):
        bx, by, bw, bh, area = (int(v) for v in stats[idx][:5])
        if area < total * 0.01:
            continue
        center_x = (bx + bw * 0.5) / float(rw)
        center_y = (by + bh * 0.5) / float(rh)
        center_bonus = 0.75 + 0.25 * math.exp(
            -(((center_x - 0.5) ** 2 + (center_y - 0.5) ** 2) / 0.5)
        )
        score = float(area) * center_bonus
        if score > best_score:
            best_score = score
            best_box = (
                bx / float(rw),
                by / float(rh),
                (bx + bw) / float(rw),
                (by + bh) / float(rh),
            )

    if best_box is None:
        return None
    x0, y0, x1, y1 = best_box
    if (x1 - x0) * (y1 - y0) > 0.98:
        return None
    return (
        max(0.0, min(1.0, x0)),
        max(0.0, min(1.0, y0)),
        max(0.0, min(1.0, x1)),
        max(0.0, min(1.0, y1)),
    )


def refine_focus_in_box(
    rgb: np.ndarray,
    box: tuple[float, float, float, float],
    *,
    upper_bias: bool = False,
    foreground_mask: np.ndarray | None = None,
) -> tuple[float, float]:
    """
    Find the sharpest focal point inside a normalized bounding box (x0, y0, x1, y1).
    Fuses Tenengrad and Laplacian energy on a 10x10/12x12 grid, attenuates rectangle
    corners with an elliptical mask, and applies a gentle upper-center prior for
    living subjects so focus locks near eyes/heads.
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
        return round(_clamp_norm(default_x), 4), round(_clamp_norm(default_y), 4)

    roi = rgb[y0:y1, x0:x1]
    gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY) if roi.ndim == 3 else roi
    rh, rw = gray.shape[:2]
    max_dim = max(rh, rw)
    if max_dim > 480:
        scale = 480.0 / float(max_dim)
        work = cv2.resize(
            gray,
            (max(12, int(round(rw * scale))), max(12, int(round(rh * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = gray
    work = cv2.GaussianBlur(work, (3, 3), 0)

    wh, ww = work.shape[:2]
    mask_work: np.ndarray | None = None
    if foreground_mask is not None:
        fm = np.asarray(foreground_mask, dtype=np.float32)
        if fm.ndim == 2 and fm.size > 0:
            mh, mw = fm.shape[:2]
            mx0 = max(0, min(mw - 1, int(round(x0_n * mw))))
            mx1 = max(mx0 + 1, min(mw, int(round(x1_n * mw))))
            my0 = max(0, min(mh - 1, int(round(y0_n * mh))))
            my1 = max(my0 + 1, min(mh, int(round(y1_n * mh))))
            mask_roi = fm[my0:my1, mx0:mx1]
            if mask_roi.size > 0:
                mask_work = np.clip(
                    cv2.resize(mask_roi, (ww, wh), interpolation=cv2.INTER_LINEAR),
                    0.0,
                    1.0,
                ).astype(np.float32)
    grid = 12 if max(wh, ww) >= 160 else 10
    work_f = work.astype(np.float32)
    gx = cv2.Sobel(work_f, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(work_f, cv2.CV_32F, 0, 1, ksize=3)
    tenengrad = gx * gx + gy * gy
    lap = cv2.Laplacian(work_f, cv2.CV_32F)
    laplacian = lap * lap

    ten_peak = float(np.percentile(tenengrad, 99))
    lap_peak = float(np.percentile(laplacian, 99))
    ten_norm = tenengrad / ten_peak if ten_peak > 1e-6 else np.zeros_like(tenengrad)
    lap_norm = laplacian / lap_peak if lap_peak > 1e-6 else np.zeros_like(laplacian)
    energy = 0.6 * ten_norm + 0.4 * lap_norm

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
            ellipse = ((cx - 0.5) / 0.5) ** 2 + ((cy - 0.5) / 0.5) ** 2
            corner_weight = math.exp(-0.9 * max(0.0, ellipse - 0.35))
            score = tile_e * prior * corner_weight
            if mask_work is not None:
                tile_mask_mean = float(mask_work[ry0:ry1, rx0:rx1].mean())
                score *= 0.08 + 0.92 * tile_mask_mean
            scores[r, c] = score
            centers_x[r, c] = cx
            centers_y[r, c] = cy

    max_val = float(scores.max())
    if max_val < 1e-4:
        return round(_clamp_norm(default_x), 4), round(_clamp_norm(default_y), 4)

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
        return round(_clamp_norm(default_x), 4), round(_clamp_norm(default_y), 4)

    local_x = wx_sum / total_w
    local_y = wy_sum / total_w
    full_x = _clamp_norm(x0_n + local_x * (x1_n - x0_n))
    full_y = _clamp_norm(y0_n + local_y * (y1_n - y0_n))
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
        detector = get_yolo_detector()
        raw_dets = (
            detector.detect_with_crop_fallback(rgb)
            if hasattr(detector, "detect_with_crop_fallback")
            else detector.detect(rgb)
        )
        ranked = rank_detections(raw_dets, rgb)
        for det in ranked[:3]:
            if det.class_id == _PERSON_CLASS_ID and (
                is_vision_available() or is_ai_backend_available()
            ):
                roi_eye = _detect_eye_in_person_box(rgb, det.box)
                if roi_eye is not None:
                    return roi_eye
            if det.class_id == BIRD_CLASS_ID:
                bird_eye = _focus_from_onnx_eye(
                    rgb,
                    det.box,
                    get_bird_eye_detector(),
                    label="鸟眼",
                    source="bird_eye_onnx",
                )
                if bird_eye is not None:
                    return bird_eye
            elif det.class_id in MAMMAL_EYE_CLASS_IDS:
                animal_eye = _focus_from_onnx_eye(
                    rgb,
                    det.box,
                    get_animal_eye_detector(),
                    label=f"{det.label}眼",
                    source="animal_eye_onnx",
                )
                if animal_eye is not None:
                    return animal_eye
        if ranked:
            primary = ranked[0]
            if primary.class_id == AIRPLANE_CLASS_ID:
                aircraft_focus = detect_aircraft_focus(rgb, primary.box)
                if aircraft_focus is not None:
                    return aircraft_focus
            upper = primary.class_id in UPPER_FOCUS_CLASS_IDS
            fx, fy = refine_focus_in_box(rgb, primary.box, upper_bias=upper)
            return FocusResult(
                x=fx,
                y=fy,
                label=primary.label,
                source="yolo",
                confidence=primary.confidence,
                box=primary.box,
            )

    # Tier 3: Apple Vision Pets & Saliency fallback
    if vm is not None:
        if vm.animal_boxes:
            best_animal = max(
                vm.animal_boxes,
                key=lambda item: item[1] * math.sqrt(max(1e-4, (item[2][2] - item[2][0]) * (item[2][3] - item[2][1]))),
            )
            lbl, conf, box = best_animal
            vision_animal_eye = _focus_from_onnx_eye(
                rgb,
                box,
                get_animal_eye_detector(),
                label=f"{lbl}眼",
                source="animal_eye_onnx",
            )
            if vision_animal_eye is not None:
                return vision_animal_eye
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

    # Tier 3c: cross-platform generic salient-subject fallback (U2-Net-P -> OpenCV)
    try:
        sal_res = get_saliency_detector().detect_subject(rgb)
    except Exception:  # noqa: BLE001 - saliency model failure must fall back cleanly
        sal_res = None
    if sal_res is not None:
        sal_box, sal_mask = sal_res
        fx, fy = refine_focus_in_box(rgb, sal_box, upper_bias=False, foreground_mask=sal_mask)
        return FocusResult(
            x=fx,
            y=fy,
            label="主体",
            source="u2netp_saliency",
            confidence=0.80,
            box=sal_box,
        )

    cv_box = detect_salient_subject_box(rgb)
    if cv_box is not None:
        fx, fy = refine_focus_in_box(rgb, cv_box, upper_bias=False)
        return FocusResult(
            x=fx,
            y=fy,
            label="主体",
            source="cv_saliency",
            confidence=0.65,
            box=cv_box,
        )

    # Tier 4: OpenCV sharpness / center fallback
    fx, fy = find_focus_center(rgb)
    if abs(fx - 0.5) > 1e-4 or abs(fy - 0.5) > 1e-4:
        return FocusResult(x=fx, y=fy, label="锐度焦点", source="sharpness", confidence=0.50)
    return FocusResult(x=0.5, y=0.5, label="中心", source="center", confidence=0.0)
