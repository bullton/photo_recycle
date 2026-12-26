"""Aircraft contour masking, geometric pose estimation, and part-level focus engine (US-27)."""

from __future__ import annotations

import math

import cv2
import numpy as np

from photo_recycle.core.ai.saliency import get_saliency_detector
from photo_recycle.models.types import FocusResult

AIRPLANE_CLASS_ID: int = 4

AIRCRAFT_PART_LABELS: frozenset[str] = frozenset(
    {
        "飞机机头",
        "飞机座舱",
        "机头舷窗",
        "机身文字",
        "飞机尾喷口",
        "飞机垂尾",
    }
)

_MIN_ROI_DIM: int = 48
_MASK_MIN_AREA_RATIO: float = 0.03
_MASK_MAX_AREA_RATIO: float = 0.96
_SALIENCY_MAX_AREA_RATIO: float = 0.95
_SALIENCY_MIN_PEAK: float = 0.35
_WORK_MAX_DIM: int = 360
_REAR_SHARP_OVERRIDE_RATIO: float = 2.2


def _clamp_norm(value: float) -> float:
    return max(0.05, min(0.95, float(value)))


def _to_rgb_u8(image: np.ndarray) -> np.ndarray | None:
    if image is None or image.size == 0:
        return None
    if image.ndim == 2:
        rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    elif image.ndim == 3 and image.shape[2] >= 3:
        rgb = image[:, :, :3]
    else:
        return None
    if rgb.dtype != np.uint8:
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    return rgb


def _select_dominant_component(
    binary_u8: np.ndarray,
    *,
    min_area_ratio: float = 0.02,
    fill_holes: bool = True,
) -> np.ndarray | None:
    h, w = binary_u8.shape[:2]
    total = float(h * w)
    if total <= 0.0:
        return None

    num, labels, stats, _centroids = cv2.connectedComponentsWithStats(binary_u8, 8)
    if num <= 1:
        return None

    border_px = max(2, min(h, w) // 32)
    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:border_px, :] = True
    border_mask[h - border_px :, :] = True
    border_mask[:, :border_px] = True
    border_mask[:, w - border_px :] = True

    best_idx = -1
    best_score = -1.0
    for idx in range(1, num):
        bx, by, bw, bh, area = (int(v) for v in stats[idx][:5])
        if area <= 0:
            continue
        area_ratio = float(area) / total
        if area_ratio < min_area_ratio or area_ratio > _MASK_MAX_AREA_RATIO:
            continue
        cx = (bx + bw * 0.5) / float(w)
        cy = (by + bh * 0.5) / float(h)
        d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
        center_bonus = 0.25 + 0.75 * math.exp(-d2 / 0.22)

        comp = labels == idx
        border_frac = float(np.count_nonzero(comp & border_mask)) / float(area)
        border_penalty = max(0.18, 1.0 - 1.35 * border_frac)

        score = area_ratio * center_bonus * border_penalty
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx < 0:
        return None

    comp_u8 = (labels == best_idx).astype(np.uint8) * 255
    if fill_holes:
        contours, _ = cv2.findContours(comp_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            filled = np.zeros_like(comp_u8)
            cv2.drawContours(filled, contours, -1, 255, thickness=cv2.FILLED)
            comp_u8 = filled

    final_ratio = float(np.count_nonzero(comp_u8)) / total
    if final_ratio < _MASK_MIN_AREA_RATIO or final_ratio > _MASK_MAX_AREA_RATIO:
        return None
    return comp_u8


def extract_aircraft_mask(
    rgb_roi: np.ndarray,
    *,
    saliency_mask_roi: np.ndarray | None = None,
) -> np.ndarray | None:
    """
    Extract a foreground mask (float32 in [0, 1]) for an aircraft ROI:
    - Prefers a valid saliency_mask_roi (area ratio 0.03..0.95 and peak >= 0.35),
      keeping the dominant component and lightly smoothing.
    - Otherwise computes Lab color distance from the ROI border median background,
      applies Otsu thresholding + morphological close/open, and keeps the largest
      center-weighted foreground component with holes filled.
    - Returns None when area ratio is < 3% or > 96%.
    """
    rgb = _to_rgb_u8(rgb_roi)
    if rgb is None:
        return None
    h, w = rgb.shape[:2]
    if h < 12 or w < 12:
        return None

    if saliency_mask_roi is not None:
        arr = np.asarray(saliency_mask_roi, dtype=np.float32)
        if arr.ndim == 2 and arr.size > 0:
            sal = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=0.0)
            sal = np.clip(sal, 0.0, 1.0)
            if sal.shape != (h, w):
                sal = cv2.resize(sal, (w, h), interpolation=cv2.INTER_LINEAR)
            if float(sal.max()) >= _SALIENCY_MIN_PEAK and float(sal.std()) >= 0.04:
                sal_u8 = np.clip(np.rint(sal * 255.0), 0, 255).astype(np.uint8)
                otsu_t, _ = cv2.threshold(sal_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                thresh = max(0.35, min(0.75, float(otsu_t) / 255.0))
                binary = (sal >= thresh).astype(np.uint8) * 255
                close_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
                open_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
                binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, close_k)
                binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, open_k)
                dom = _select_dominant_component(binary, min_area_ratio=0.025, fill_holes=True)
                if dom is not None:
                    dom_ratio = float(np.count_nonzero(dom)) / float(h * w)
                    if _MASK_MIN_AREA_RATIO <= dom_ratio <= _SALIENCY_MAX_AREA_RATIO:
                        soft = np.clip(sal * (dom > 0).astype(np.float32), 0.0, 1.0)
                        soft = cv2.GaussianBlur(soft, (5, 5), 1.0)
                        soft_ratio = float(np.count_nonzero(soft >= 0.35)) / float(h * w)
                        if _MASK_MIN_AREA_RATIO <= soft_ratio <= _SALIENCY_MAX_AREA_RATIO:
                            return np.clip(soft, 0.0, 1.0).astype(np.float32)

    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    border_w = max(2, min(h, w) // 24)
    border_samples = np.concatenate(
        [
            lab[:border_w, :, :].reshape(-1, 3),
            lab[h - border_w :, :, :].reshape(-1, 3),
            lab[:, :border_w, :].reshape(-1, 3),
            lab[:, w - border_w :, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_median = np.median(border_samples, axis=0)
    diff = np.linalg.norm(lab - bg_median, axis=2)

    peak = float(np.percentile(diff, 98))
    if peak < 10.0:
        return None

    border_diffs = np.linalg.norm(border_samples - bg_median, axis=1)
    bg_med_d = float(np.median(border_diffs))
    bg_mad = 1.4826 * float(np.median(np.abs(border_diffs - bg_med_d)))
    # Robust border-based threshold avoids letting ultra-contrast clutter (e.g. dark twigs/grids)
    # push Otsu above a white/bright fuselage against blue sky.
    bg_thresh = max(14.0, bg_med_d + 4.0 * max(2.5, bg_mad))

    scale_max = max(float(diff.max()), 1e-6)
    diff_u8 = np.clip(np.rint((diff / scale_max) * 255.0), 0, 255).astype(np.uint8)
    diff_u8 = cv2.GaussianBlur(diff_u8, (3, 3), 0)
    otsu_val, _ = cv2.threshold(diff_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    min_abs_diff = max(8.0, 0.16 * peak)
    otsu_thresh = max(float(otsu_val) / 255.0 * scale_max, min_abs_diff)

    k_close_sz = max(5, min(11, (min(h, w) // 28) | 1))
    k_open_sz = max(3, min(7, (min(h, w) // 48) | 1))
    close_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_close_sz, k_close_sz))
    open_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open_sz, k_open_sz))

    candidate_thresholds = (
        [min(otsu_thresh, bg_thresh), otsu_thresh]
        if bg_thresh < otsu_thresh
        else [otsu_thresh]
    )
    for effective_thresh in candidate_thresholds:
        binary = (diff >= effective_thresh).astype(np.uint8) * 255
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, close_k)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, open_k)
        dom = _select_dominant_component(binary, min_area_ratio=0.025, fill_holes=True)
        if dom is not None:
            return (dom > 0).astype(np.float32)
    return None


def _detect_afterburner_masks(
    rgb: np.ndarray,
    fg_bool: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, bool]:
    """
    Detect fiery afterburner flame pixels and adjacent neutral-dark metallic nozzle pixels.
    Returns (flame_mask, nozzle_mask, has_afterburner).
    """
    h, w = fg_bool.shape
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]

    dilate_sz = max(5, (min(h, w) // 18) | 1)
    dilate_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_sz, dilate_sz))
    near_fg = cv2.dilate(fg_bool.astype(np.uint8), dilate_k) > 0

    fiery = (((hue <= 30) | (hue >= 166)) & (sat >= 120) & (val >= 195)) & near_fg
    fiery_dil = cv2.dilate(fiery.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    hot_core = ((hue <= 42) & (val >= 235)) & fiery_dil & near_fg
    flame_mask = fiery | hot_core

    fg_area = max(1, int(np.count_nonzero(fg_bool)))
    flame_area = int(np.count_nonzero(flame_mask))
    if flame_area < max(12, int(fg_area * 0.005)):
        empty = np.zeros((h, w), dtype=bool)
        return empty, empty, False

    adj_sz = max(7, (min(h, w) // 10) | 1)
    adj_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (adj_sz, adj_sz))
    around_flame = cv2.dilate(flame_mask.astype(np.uint8), adj_k) > 0
    dark_metal = fg_bool & (val <= 95) & (sat <= 120)
    nozzle_mask = dark_metal & around_flame
    nozzle_area = int(np.count_nonzero(nozzle_mask))

    has_afterburner = nozzle_area >= max(10, int(fg_area * 0.004))
    return flame_mask, nozzle_mask, has_afterburner


def _detect_rear_nozzle_ring(rgb: np.ndarray, fg_bool: np.ndarray) -> bool:
    """Detect a bright-rimmed dark circular metallic exhaust nozzle in the lower-central mask."""
    ys, xs = np.nonzero(fg_bool)
    if ys.size < 40:
        return False
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    bh = max(1, y1 - y0)
    bw = max(1, x1 - x0)

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    val = hsv[:, :, 2]
    sat = hsv[:, :, 1]
    dark = (fg_bool & (val <= 78) & (sat <= 85)).astype(np.uint8) * 255

    num, labels, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    fg_area = float(ys.size)
    for idx in range(1, num):
        cx0, cy0, cw, ch, area = (int(v) for v in stats[idx][:5])
        if area < max(25.0, fg_area * 0.015) or area > fg_area * 0.35:
            continue
        aspect = float(cw) / max(1.0, float(ch))
        if not (0.68 <= aspect <= 1.45):
            continue
        cy_rel = ((cy0 + ch * 0.5) - y0) / float(bh)
        cx_rel = ((cx0 + cw * 0.5) - x0) / float(bw)
        # Rear exhaust nozzles sit lower-to-mid relative to a front cockpit windshield
        if not (0.36 <= cy_rel <= 0.85 and 0.25 <= cx_rel <= 0.75):
            continue
        comp = (labels == idx).astype(np.uint8)
        contours, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        perim = float(cv2.arcLength(contours[0], True))
        if perim <= 1e-6:
            continue
        circularity = 4.0 * math.pi * float(area) / (perim * perim)
        if circularity < 0.65:
            continue
        ring = (cv2.dilate(comp, np.ones((7, 7), np.uint8)) > 0) & (comp == 0) & fg_bool
        if int(np.count_nonzero(ring)) < 12:
            continue
        mean_core = float(val[comp > 0].mean())
        mean_ring = float(val[ring].mean())
        if mean_ring - mean_core >= 38.0:
            return True
    return False


def _compute_pca_axis(fg_bool: np.ndarray) -> tuple[float, float, float, float, float]:
    """Return (mx, my, ux, uy, axis_angle_rad) with principal axis oriented ux >= 0."""
    ys, xs = np.nonzero(fg_bool)
    mx = float(xs.mean())
    my = float(ys.mean())
    dx = xs.astype(np.float64) - mx
    dy = ys.astype(np.float64) - my
    cov = np.cov(np.vstack([dx, dy]))
    eigvals, eigvecs = np.linalg.eigh(cov)
    major = eigvecs[:, int(np.argmax(eigvals))]
    ux = float(major[0])
    uy = float(major[1])
    if ux < 0.0 or (abs(ux) < 1e-6 and uy < 0.0):
        ux, uy = -ux, -uy
    angle = math.atan2(uy, ux)
    return mx, my, ux, uy, angle


def estimate_aircraft_view(
    mask: np.ndarray,
    rgb_roi: np.ndarray | None = None,
) -> tuple[str, float, tuple[float, float]]:
    """
    Estimate aircraft camera view and nose direction from contour mask PCA and visual cues.
    Returns (view, axis_angle_rad, head_dir_xy) where view is one of:
    "rear", "front", "side_left", "side_right".
    """
    if mask is None or mask.size == 0:
        return "side_right", 0.0, (1.0, 0.0)
    m = np.asarray(mask, dtype=np.float32)
    if m.ndim != 2:
        return "side_right", 0.0, (1.0, 0.0)
    fg_bool = m >= 0.5
    if int(np.count_nonzero(fg_bool)) < 20:
        fg_bool = m >= 0.35
    if int(np.count_nonzero(fg_bool)) < 20:
        return "side_right", 0.0, (1.0, 0.0)

    h, w = fg_bool.shape
    mx, my, ux, uy, axis_angle = _compute_pca_axis(fg_bool)

    rgb: np.ndarray | None = None
    if rgb_roi is not None:
        rgb = _to_rgb_u8(rgb_roi)
        if rgb is not None and rgb.shape[:2] != (h, w):
            rgb = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)

    # 1. Rear view check (afterburner flame + adjacent dark metallic nozzle, or circular nozzle ring)
    if rgb is not None:
        _, _, has_afterburner = _detect_afterburner_masks(rgb, fg_bool)
        if has_afterburner or _detect_rear_nozzle_ring(rgb, fg_bool):
            return "rear", axis_angle, (0.0, 0.0)

    # 2. Front view check (horizontal cross/symmetrical silhouette with thick central fuselage)
    ys, xs = np.nonzero(fg_bool)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    bw = x1 - x0
    bh = y1 - y0
    if bw >= 16 and bh >= 8 and abs(axis_angle) <= math.radians(22.0):
        crop = fg_bool[y0:y1, x0:x1]
        mid_x = bw // 2
        left_area = float(np.count_nonzero(crop[:, :mid_x]))
        right_area = float(np.count_nonzero(crop[:, bw - mid_x :]))
        lr_ratio = left_area / max(1.0, right_area)

        flipped = np.fliplr(crop)
        inter = float(np.count_nonzero(crop & flipped))
        union = float(np.count_nonzero(crop | flipped))
        flip_iou = inter / max(1.0, union)

        col_thick = crop.sum(axis=0).astype(np.float32)
        c_slice = col_thick[int(bw * 0.35) : max(int(bw * 0.35) + 1, int(bw * 0.65))]
        l_slice = col_thick[int(bw * 0.05) : max(int(bw * 0.05) + 1, int(bw * 0.30))]
        r_slice = col_thick[int(bw * 0.70) : max(int(bw * 0.70) + 1, int(bw * 0.95))]
        c_mean = float(c_slice.mean())
        l_mean = float(l_slice.mean())
        r_mean = float(r_slice.mean())
        wing_mean = max(1e-3, 0.5 * (l_mean + r_mean))
        wing_lr = l_mean / max(1e-3, r_mean)

        if (
            0.72 <= lr_ratio <= 1.38
            and flip_iou >= 0.72
            and c_mean / wing_mean >= 1.45
            and c_mean / max(1e-3, l_mean) >= 1.30
            and c_mean / max(1e-3, r_mean) >= 1.30
            and 0.62 <= wing_lr <= 1.62
        ):
            return "front", axis_angle, (0.0, 0.0)

    # 3. Side view: determine nose vs tail via vertical stabilizer protrusion along PCA axis
    vx, vy = -uy, ux
    # Orient up_x, up_y so positive values mean HIGHER in image (smaller y coordinate)
    up_x, up_y = (-vx, -vy) if vy > 0.0 else (vx, vy)

    dx = xs.astype(np.float64) - mx
    dy = ys.astype(np.float64) - my
    proj = dx * ux + dy * uy
    up = dx * up_x + dy * up_y

    p_min = float(proj.min())
    p_max = float(proj.max())
    p_span = max(1e-3, p_max - p_min)
    t = (proj - p_min) / p_span

    neg_mask = t <= 0.25
    pos_mask = t >= 0.75
    mid_mask = (t >= 0.30) & (t <= 0.70)
    if not np.any(neg_mask) or not np.any(pos_mask):
        return "side_right", axis_angle, (round(ux, 4), round(uy, 4))

    mid_top = float(np.percentile(up[mid_mask], 90)) if np.any(mid_mask) else float(np.median(up))
    neg_top = float(np.percentile(up[neg_mask], 97))
    pos_top = float(np.percentile(up[pos_mask], 97))
    neg_span = float(np.percentile(up[neg_mask], 97) - np.percentile(up[neg_mask], 3))
    pos_span = float(np.percentile(up[pos_mask], 97) - np.percentile(up[pos_mask], 3))

    tail_score_neg = 0.65 * max(0.0, neg_top - mid_top) + 0.35 * neg_span
    tail_score_pos = 0.65 * max(0.0, pos_top - mid_top) + 0.35 * pos_span

    if abs(tail_score_pos - tail_score_neg) < 0.04 * p_span:
        # Tie-breaker: pointier nose tip has smaller area in the outer 15%
        neg_tip = int(np.count_nonzero(t <= 0.15))
        pos_tip = int(np.count_nonzero(t >= 0.85))
        tail_is_pos = pos_tip >= neg_tip
    else:
        tail_is_pos = tail_score_pos > tail_score_neg

    if tail_is_pos:
        return "side_left", axis_angle, (round(-ux, 4), round(-uy, 4))
    return "side_right", axis_angle, (round(ux, 4), round(uy, 4))


def _masked_percentile_norm(values: np.ndarray, mask_bool: np.ndarray, pct: float = 99.0) -> np.ndarray:
    fg_vals = values[mask_bool]
    if fg_vals.size == 0:
        return np.zeros_like(values, dtype=np.float32)
    peak = float(np.percentile(fg_vals, pct))
    if peak <= 1e-6:
        return np.zeros_like(values, dtype=np.float32)
    return np.clip(values / peak, 0.0, 1.0).astype(np.float32)


def _weighted_peak(
    score_map: np.ndarray,
    candidate_mask: np.ndarray,
) -> tuple[float, float, float]:
    """Find weighted centroid around peak score within candidate_mask; returns (cx, cy, peak)."""
    masked = np.where(candidate_mask, score_map, -1.0)
    peak = float(masked.max())
    if peak <= 1e-5:
        return -1.0, -1.0, 0.0
    h, w = score_map.shape
    py, px = np.unravel_index(int(np.argmax(masked)), score_map.shape)
    rad = max(3, min(h, w) // 24)
    y0, y1 = max(0, py - rad), min(h, py + rad + 1)
    x0, x1 = max(0, px - rad), min(w, px + rad + 1)
    patch_s = score_map[y0:y1, x0:x1]
    patch_m = candidate_mask[y0:y1, x0:x1] & (patch_s >= peak * 0.65)
    if not np.any(patch_m):
        return float(px), float(py), peak
    ys, xs = np.nonzero(patch_m)
    ws = patch_s[ys, xs]
    w_sum = float(ws.sum())
    if w_sum <= 1e-6:
        return float(px), float(py), peak
    cx = float(x0) + float((xs * ws).sum()) / w_sum
    cy = float(y0) + float((ys * ws).sum()) / w_sum
    return cx, cy, peak


def _try_loaded_saliency_mask(rgb_roi: np.ndarray) -> np.ndarray | None:
    """Use U2NetP saliency ONLY if its ONNX session is already loaded in memory."""
    try:
        detector = get_saliency_detector()
        if getattr(detector, "_session", None) is None:
            return None
        return detector.predict_mask(rgb_roi)
    except Exception:  # noqa: BLE001 - never fail aircraft focus due to optional saliency
        return None


def detect_aircraft_focus_heuristic(
    rgb: np.ndarray,
    box: tuple[float, float, float, float],
    *,
    saliency_mask: np.ndarray | None = None,
) -> FocusResult | None:
    """
    Zero-extra-model aircraft focus heuristic (US-27 Plan A):
    1. Expand box by 8% (returns None when ROI width or height < 48px);
    2. Extract aircraft contour mask (saliency preferred, border-Lab fallback);
    3. Estimate view ("front", "rear", "side_left", "side_right") via PCA + visual cues;
    4. Score interior Tenengrad+Laplacian sharpness fused with view-specific part priors;
    5. Return FocusResult mapped to full-image normalized coords [0.05, 0.95].
    """
    full_rgb = _to_rgb_u8(rgb)
    if full_rgb is None:
        return None
    img_h, img_w = full_rgb.shape[:2]
    if img_h < _MIN_ROI_DIM or img_w < _MIN_ROI_DIM:
        return None

    x0_n, y0_n, x1_n, y1_n = (max(0.0, min(1.0, float(v))) for v in box)
    if x1_n <= x0_n or y1_n <= y0_n:
        return None
    bx0 = int(round(x0_n * img_w))
    bx1 = int(round(x1_n * img_w))
    by0 = int(round(y0_n * img_h))
    by1 = int(round(y1_n * img_h))
    bw = bx1 - bx0
    bh = by1 - by0
    if bw < _MIN_ROI_DIM or bh < _MIN_ROI_DIM:
        return None

    pad_x = int(round(0.08 * bw))
    pad_y = int(round(0.08 * bh))
    rx0 = max(0, bx0 - pad_x)
    ry0 = max(0, by0 - pad_y)
    rx1 = min(img_w, bx1 + pad_x)
    ry1 = min(img_h, by1 + pad_y)
    rw = rx1 - rx0
    rh = ry1 - ry0
    if rw < _MIN_ROI_DIM or rh < _MIN_ROI_DIM:
        return None

    rgb_roi = full_rgb[ry0:ry1, rx0:rx1]

    sal_roi: np.ndarray | None = None
    if saliency_mask is not None:
        sm = np.asarray(saliency_mask, dtype=np.float32)
        if sm.ndim == 2 and sm.size > 0:
            sh, sw = sm.shape
            sx0 = max(0, min(sw - 1, int(round((rx0 / float(img_w)) * sw))))
            sx1 = max(sx0 + 1, min(sw, int(round((rx1 / float(img_w)) * sw))))
            sy0 = max(0, min(sh - 1, int(round((ry0 / float(img_h)) * sh))))
            sy1 = max(sy0 + 1, min(sh, int(round((ry1 / float(img_h)) * sh))))
            sal_roi = sm[sy0:sy1, sx0:sx1]
    else:
        sal_roi = _try_loaded_saliency_mask(rgb_roi)

    mask = extract_aircraft_mask(rgb_roi, saliency_mask_roi=sal_roi)
    if mask is None:
        return None

    # Downscale working copy for fast deterministic feature scoring
    max_dim = max(rh, rw)
    if max_dim > _WORK_MAX_DIM:
        scale = float(_WORK_MAX_DIM) / float(max_dim)
        ww = max(32, int(round(rw * scale)))
        wh = max(32, int(round(rh * scale)))
        work_rgb = cv2.resize(rgb_roi, (ww, wh), interpolation=cv2.INTER_AREA)
        work_mask = cv2.resize(mask, (ww, wh), interpolation=cv2.INTER_LINEAR)
    else:
        work_rgb = rgb_roi
        work_mask = mask
        wh, ww = rh, rw

    fg_bool = work_mask >= 0.5
    if int(np.count_nonzero(fg_bool)) < 30:
        fg_bool = work_mask >= 0.35
    if int(np.count_nonzero(fg_bool)) < 30:
        return None

    view, _axis_angle, head_dir = estimate_aircraft_view(work_mask, work_rgb)

    # Distance-transform interior mask suppresses the outer sky/silhouette edge gradient
    dist = cv2.distanceTransform(fg_bool.astype(np.uint8), cv2.DIST_L2, 3)
    interior = dist >= 2.2
    if int(np.count_nonzero(interior)) < max(30, int(np.count_nonzero(fg_bool) * 0.25)):
        interior = dist >= 1.2
    if int(np.count_nonzero(interior)) < 25:
        interior = fg_bool

    gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gray_s = cv2.GaussianBlur(gray, (3, 3), 0)
    gx = cv2.Sobel(gray_s, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_s, cv2.CV_32F, 0, 1, ksize=3)
    tenengrad = gx * gx + gy * gy
    lap = cv2.Laplacian(gray_s, cv2.CV_32F)
    lap_e = lap * lap

    ten_norm = _masked_percentile_norm(tenengrad, interior)
    lap_norm = _masked_percentile_norm(lap_e, interior)
    sharp_raw = 0.6 * ten_norm + 0.4 * lap_norm
    sharp_smooth = cv2.GaussianBlur(sharp_raw, (5, 5), 1.2)

    fg_luma = gray[fg_bool]
    luma_med = float(np.median(fg_luma))
    luma_std = float(np.std(fg_luma))
    dark_denom = max(35.0, luma_std * 1.8 + 20.0)
    dark_map = np.clip((luma_med - gray_s) / dark_denom, 0.0, 1.0)
    dark_map = cv2.GaussianBlur(dark_map, (5, 5), 1.0)

    # Local contrast detects bright reflective canopies on dark jets as well as dark windshields
    local_mean = cv2.GaussianBlur(gray_s, (9, 9), 2.5)
    local_contrast = _masked_percentile_norm(np.abs(gray_s - local_mean), interior)

    # Interleaved horizontal + vertical gradient density captures fuselage lettering & window bands
    interleaved = np.sqrt(np.abs(gx) * np.abs(gy))
    text_raw = cv2.GaussianBlur(interleaved, (7, 7), 1.8)
    text_map = _masked_percentile_norm(text_raw, interior)

    ys_fg, xs_fg = np.nonzero(fg_bool)
    f_y0, f_y1 = int(ys_fg.min()), int(ys_fg.max()) + 1
    f_x0, f_x1 = int(xs_fg.min()), int(xs_fg.max()) + 1
    fbw = max(1.0, float(f_x1 - f_x0))
    fbh = max(1.0, float(f_y1 - f_y0))

    yy, xx = np.mgrid[0:wh, 0:ww].astype(np.float32)

    chosen_x = -1.0
    chosen_y = -1.0
    label = "飞机座舱"
    confidence = 0.78

    if view == "front":
        x_rel = (xx - f_x0) / fbw
        y_rel = (yy - f_y0) / fbh
        region = interior & (x_rel >= 0.30) & (x_rel <= 0.70) & (y_rel >= 0.10) & (y_rel <= 0.65)
        if int(np.count_nonzero(region)) < 12:
            region = fg_bool & (x_rel >= 0.30) & (x_rel <= 0.70)
        cx_prior = np.exp(-(((x_rel - 0.50) / 0.12) ** 2))
        cy_prior = np.exp(-(((y_rel - 0.36) / 0.22) ** 2))
        score = (0.40 * sharp_smooth + 0.42 * dark_map + 0.18 * local_contrast) * cx_prior * cy_prior
        chosen_x, chosen_y, peak = _weighted_peak(score, region)
        if chosen_x < 0.0:
            return None
        py_i = int(np.clip(round(chosen_y), 0, wh - 1))
        px_i = int(np.clip(round(chosen_x), 0, ww - 1))
        if float(dark_map[py_i, px_i]) >= 0.35 and (py_i - f_y0) / fbh <= 0.50:
            label = "飞机座舱"
        else:
            label = "机头舷窗"
        confidence = min(0.92, 0.72 + 0.20 * peak)

    elif view == "rear":
        flame_mask, nozzle_mask, has_afterburner = _detect_afterburner_masks(work_rgb, fg_bool)
        if has_afterburner:
            # Anchor focus directly on the metallic exhaust nozzle ring adjacent to the flame
            flame_dist = cv2.distanceTransform((~flame_mask).astype(np.uint8), cv2.DIST_L2, 3)
            prox = np.exp(-((flame_dist / max(4.0, min(wh, ww) * 0.06)) ** 2))
            nozzle_score = (0.50 * sharp_smooth + 0.35 * local_contrast + 0.15 * dark_map) * prox
            cx, cy, peak = _weighted_peak(nozzle_score, nozzle_mask)
            if cx >= 0.0:
                chosen_x, chosen_y = cx, cy
                label = "飞机尾喷口"
                confidence = min(0.94, 0.78 + 0.16 * peak)
        if chosen_x < 0.0:
            x_rel = (xx - f_x0) / fbw
            y_rel = (yy - f_y0) / fbh
            center_region = interior & (x_rel >= 0.25) & (x_rel <= 0.75) & (y_rel >= 0.32) & (y_rel <= 0.88)
            tail_region = interior & (y_rel <= 0.34)
            cx_prior = np.exp(-(((x_rel - 0.50) / 0.20) ** 2))
            nozzle_score = (0.45 * sharp_smooth + 0.40 * dark_map + 0.15 * local_contrast) * cx_prior
            tail_score = 0.70 * sharp_smooth + 0.30 * local_contrast
            nx, ny, n_peak = _weighted_peak(nozzle_score, center_region)
            tx, ty, t_peak = _weighted_peak(tail_score, tail_region)
            if nx >= 0.0 and n_peak >= t_peak * 0.75:
                chosen_x, chosen_y = nx, ny
                label = "飞机尾喷口"
                confidence = min(0.90, 0.72 + 0.18 * n_peak)
            elif tx >= 0.0:
                chosen_x, chosen_y = tx, ty
                label = "飞机垂尾"
                confidence = min(0.86, 0.68 + 0.18 * t_peak)
            else:
                return None

    else:
        # Side / oblique view: parameterize t in [0, 1] from NOSE (0) -> TAIL (1)
        hx, hy = head_dir
        h_len = math.hypot(hx, hy)
        if h_len < 1e-6:
            hx, hy = (-1.0, 0.0) if view == "side_left" else (1.0, 0.0)
        else:
            hx, hy = hx / h_len, hy / h_len
        # Tail direction vector is opposite nose direction
        tx_dir, ty_dir = -hx, -hy
        # Perpendicular "up" vector (negative y in image space)
        up_x, up_y = -ty_dir, tx_dir
        if up_y > 0.0:
            up_x, up_y = -up_x, -up_y

        mx = float(xs_fg.mean())
        my = float(ys_fg.mean())
        proj_fg = (xs_fg.astype(np.float32) - mx) * tx_dir + (ys_fg.astype(np.float32) - my) * ty_dir
        p_min = float(proj_fg.min())
        p_max = float(proj_fg.max())
        p_span = max(1e-3, p_max - p_min)
        t_map = ((xx - mx) * tx_dir + (yy - my) * ty_dir - p_min) / p_span

        up_map = (xx - mx) * up_x + (yy - my) * up_y
        mid_up = up_map[interior & (t_map >= 0.30) & (t_map <= 0.70)]
        base_up = float(np.median(mid_up)) if mid_up.size > 0 else float(np.median(up_map[fg_bool]))
        rel_up = up_map - base_up

        # Estimate half-thickness of fuselage for normalizing upper cockpit region
        mid_abs_up = np.abs(rel_up[fg_bool & (t_map >= 0.30) & (t_map <= 0.70)])
        half_thick = max(6.0, float(np.percentile(mid_abs_up, 85)) if mid_abs_up.size > 0 else fbh * 0.25)

        # Measure raw un-normalized sharpness balance between front and rear halves
        front_vals = (tenengrad + lap_e)[interior & (t_map <= 0.48)]
        rear_vals = (tenengrad + lap_e)[interior & (t_map >= 0.55)]
        front_s = float(np.percentile(front_vals, 85)) if front_vals.size >= 10 else 0.0
        rear_s = float(np.percentile(rear_vals, 85)) if rear_vals.size >= 10 else 0.0

        if rear_s > _REAR_SHARP_OVERRIDE_RATIO * max(front_s, 1e-3) and rear_s > 250.0:
            # Defocused nose: gracefully follow the sharply focused tail stabilizer or exhaust
            rear_mask = interior & (t_map >= 0.55)
            rx, ry, r_peak = _weighted_peak(0.75 * sharp_smooth + 0.25 * local_contrast, rear_mask)
            if rx < 0.0:
                return None
            chosen_x, chosen_y = rx, ry
            ry_i = int(np.clip(round(ry), 0, wh - 1))
            rx_i = int(np.clip(round(rx), 0, ww - 1))
            label = "飞机垂尾" if float(rel_up[ry_i, rx_i]) > 0.75 * half_thick else "飞机尾喷口"
            confidence = min(0.88, 0.70 + 0.18 * r_peak)
        else:
            # Candidate A: Cockpit / windshield in front upper fuselage (t in [0.05, 0.36])
            cockpit_mask = (
                interior
                & (t_map >= 0.05)
                & (t_map <= 0.36)
                & (rel_up >= -0.35 * half_thick)
            )
            cockpit_prior = np.exp(-(((t_map - 0.19) / 0.14) ** 2))
            cockpit_score = (
                0.42 * sharp_smooth + 0.40 * dark_map + 0.18 * local_contrast
            ) * cockpit_prior
            ck_x, ck_y, ck_peak = _weighted_peak(cockpit_score, cockpit_mask)

            # Candidate B: Fuselage livery lettering / window band (t in [0.16, 0.50])
            livery_mask = (
                interior
                & (t_map >= 0.16)
                & (t_map <= 0.50)
                & (np.abs(rel_up) <= 0.90 * half_thick)
            )
            livery_prior = np.exp(-(((t_map - 0.32) / 0.16) ** 2))
            livery_score = (0.45 * sharp_smooth + 0.55 * text_map) * livery_prior
            lv_x, lv_y, lv_peak = _weighted_peak(livery_score, livery_mask)

            # Candidate C: Nose tip fallback (t in [0.0, 0.22])
            nose_mask = fg_bool & (t_map <= 0.22)
            ns_x, ns_y, ns_peak = _weighted_peak(0.75 * sharp_smooth + 0.25 * local_contrast, nose_mask)

            # Evaluate dark feature strength at cockpit peak to distinguish cockpit vs lettering
            ck_dark = 0.0
            if ck_x >= 0.0:
                cki_y = int(np.clip(round(ck_y), 0, wh - 1))
                cki_x = int(np.clip(round(ck_x), 0, ww - 1))
                ck_dark = float(dark_map[cki_y, cki_x])

            lv_text = 0.0
            if lv_x >= 0.0:
                lvi_y = int(np.clip(round(lv_y), 0, wh - 1))
                lvi_x = int(np.clip(round(lv_x), 0, ww - 1))
                lv_text = float(text_map[lvi_y, lvi_x])

            if lv_x >= 0.0 and lv_text >= 0.55 and lv_peak > ck_peak * 1.08:
                chosen_x, chosen_y = lv_x, lv_y
                label = "机身文字"
                confidence = min(0.90, 0.72 + 0.18 * lv_peak)
            elif ck_x >= 0.0 and ck_peak >= 0.25:
                chosen_x, chosen_y = ck_x, ck_y
                cki_y = int(np.clip(round(ck_y), 0, wh - 1))
                cki_x = int(np.clip(round(ck_x), 0, ww - 1))
                t_ck = float(t_map[cki_y, cki_x])
                label = "飞机座舱" if (ck_dark >= 0.25 or t_ck >= 0.12) else "飞机机头"
                confidence = min(0.92, 0.74 + 0.18 * ck_peak)
            elif lv_x >= 0.0 and lv_peak >= 0.20:
                chosen_x, chosen_y = lv_x, lv_y
                label = "机身文字"
                confidence = min(0.86, 0.68 + 0.18 * lv_peak)
            elif ns_x >= 0.0:
                chosen_x, chosen_y = ns_x, ns_y
                label = "飞机机头"
                confidence = min(0.82, 0.65 + 0.17 * ns_peak)
            else:
                return None

    # Map working-ROI coordinate -> full-image normalized [0.05, 0.95]
    roi_fx = (chosen_x + 0.5) / float(ww)
    roi_fy = (chosen_y + 0.5) / float(wh)
    full_x = _clamp_norm((rx0 + roi_fx * rw) / float(img_w))
    full_y = _clamp_norm((ry0 + roi_fy * rh) / float(img_h))

    return FocusResult(
        x=round(full_x, 4),
        y=round(full_y, 4),
        label=label,
        source="aircraft_heuristic",
        confidence=round(confidence, 3),
        box=box,
    )


def detect_aircraft_focus(
    rgb: np.ndarray,
    box: tuple[float, float, float, float],
    *,
    saliency_mask: np.ndarray | None = None,
) -> FocusResult | None:
    """
    Unified aircraft focus entry point.
    US-27 delegates to detect_aircraft_focus_heuristic; US-28 will prepend ONNX part routing here.
    """
    return detect_aircraft_focus_heuristic(rgb, box, saliency_mask=saliency_mask)
