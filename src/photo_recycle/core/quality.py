"""Image quality metrics, bokeh-safe block Top-K sharpness, exposure & perceptual hashes."""

from __future__ import annotations

import math

import cv2
import numpy as np

from photo_recycle.config import QualityThresholds
from photo_recycle.models.types import DefectFlag, QualityMetrics


def compute_dhash(gray: np.ndarray) -> int:
    """Compute 64-bit difference hash (9x8 horizontal gradient)."""
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    diff = small[:, 1:] > small[:, :-1]
    bits = diff.flatten()
    val = 0
    for b in bits:
        val = (val << 1) | int(b)
    return val


def compute_phash(gray: np.ndarray) -> int:
    """Compute 64-bit DCT perceptual hash (32x32 -> top-left 8x8)."""
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(small)
    low = dct[:8, :8].flatten()
    # Exclude DC component [0] when computing median
    ac = low[1:]
    med = float(np.median(ac))
    bits = low > med
    val = 0
    for b in bits:
        val = (val << 1) | int(b)
    return val


def is_safe_shutter_risk(
    focal_length_mm: float | None,
    exposure_time_sec: float | None,
) -> bool:
    """Return True when shutter speed is slower than the 1/focal_length handheld rule."""
    if focal_length_mm is None or exposure_time_sec is None:
        return False
    if focal_length_mm <= 0 or exposure_time_sec <= 0:
        return False
    safe_limit = 1.0 / max(15.0, focal_length_mm)
    return exposure_time_sec > safe_limit * 1.05


def compute_block_top_k_sharpness(
    gray: np.ndarray,
    iso_value: int | None = None,
    high_iso_threshold: int = 3200,
) -> tuple[float, float, float]:
    """
    Compute 8x8 block-wise Top-15% sharpness to avoid false blurry flags on bokeh portraits.
    Applies mild denoising for high-ISO shots so sensor grain is not mistaken for sharp edges.

    Returns (sharpness_score_0_100, laplacian_top_k, tenengrad_top_k).
    """
    h, w = gray.shape[:2]
    if max(h, w) > 800:
        scale = 800.0 / float(max(h, w))
        new_w = max(8, int(round(w * scale)))
        new_h = max(8, int(round(h * scale)))
        work = cv2.resize(gray, (new_w, new_h), interpolation=cv2.INTER_AREA)
    else:
        work = gray

    if iso_value is not None and iso_value >= high_iso_threshold:
        work = cv2.medianBlur(work, 3)
        if iso_value >= 12800:
            work = cv2.GaussianBlur(work, (3, 3), 0.75)

    wh, ww = work.shape[:2]
    grid = 8 if min(wh, ww) >= 64 else 4

    lap_map = cv2.Laplacian(work, cv2.CV_64F)
    gx = cv2.Sobel(work, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(work, cv2.CV_64F, 0, 1, ksize=3)
    grad_sq = gx * gx + gy * gy

    ys = np.linspace(0, wh, grid + 1, dtype=int)
    xs = np.linspace(0, ww, grid + 1, dtype=int)

    lap_vals: list[float] = []
    ten_vals: list[float] = []
    for r in range(grid):
        y0, y1 = int(ys[r]), int(ys[r + 1])
        if y1 <= y0:
            continue
        for c in range(grid):
            x0, x1 = int(xs[c]), int(xs[c + 1])
            if x1 <= x0:
                continue
            lap_vals.append(float(lap_map[y0:y1, x0:x1].var()))
            ten_vals.append(float(grad_sq[y0:y1, x0:x1].mean()))

    if not lap_vals:
        return 0.0, 0.0, 0.0

    k = max(1, int(round(len(lap_vals) * 0.15)))
    lap_vals.sort(reverse=True)
    ten_vals.sort(reverse=True)

    lap_top_k = sum(lap_vals[:k]) / k
    ten_top_k = sum(ten_vals[:k]) / k

    lap_norm = 100.0 * lap_top_k / (lap_top_k + 180.0)
    ten_norm = 100.0 * ten_top_k / (ten_top_k + 2500.0)
    sharpness_score = round(0.55 * lap_norm + 0.45 * ten_norm, 2)
    return sharpness_score, round(lap_top_k, 2), round(ten_top_k, 2)


def compute_roi_sharpness(
    gray: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
    iso_value: int | None = None,
    high_iso_threshold: int = 3200,
) -> float | None:
    """Compute maximum sharpness score (0..100) across detected face ROI bounding boxes."""
    if not boxes:
        return None
    best: float | None = None
    h, w = gray.shape[:2]
    for x0, y0, x1, y1 in boxes:
        cx0 = max(0, min(w - 1, x0))
        cy0 = max(0, min(h - 1, y0))
        cx1 = max(cx0 + 1, min(w, x1))
        cy1 = max(cy0 + 1, min(h, y1))
        if (cx1 - cx0) < 16 or (cy1 - cy0) < 16:
            continue
        roi = gray[cy0:cy1, cx0:cx1]
        if iso_value is not None and iso_value >= high_iso_threshold:
            roi = cv2.medianBlur(roi, 3)
        lap_var = float(cv2.Laplacian(roi, cv2.CV_64F).var())
        gx = cv2.Sobel(roi, cv2.CV_64F, 1, 0, ksize=3)
        gy = cv2.Sobel(roi, cv2.CV_64F, 0, 1, ksize=3)
        ten_val = float((gx * gx + gy * gy).mean())
        lap_norm = 100.0 * lap_var / (lap_var + 180.0)
        ten_norm = 100.0 * ten_val / (ten_val + 2500.0)
        sc = round(0.55 * lap_norm + 0.45 * ten_norm, 2)
        if best is None or sc > best:
            best = sc
    return best


def find_focus_center(rgb: np.ndarray) -> tuple[float, float]:
    """
    Estimate normalized (x, y) focus point in [0.05, 0.95] from sharpest 12x12 tile neighborhood.
    Returns (0.5, 0.5) when the frame is uniformly sharp, blurry, or flat.
    """
    if rgb.size == 0:
        return 0.5, 0.5

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) if rgb.ndim == 3 else rgb
    h, w = gray.shape[:2]
    if h == 0 or w == 0:
        return 0.5, 0.5

    max_dim = max(h, w)
    if max_dim > 480:
        scale = 480.0 / float(max_dim)
        work = cv2.resize(
            gray,
            (max(8, int(round(w * scale))), max(8, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = gray

    wh, ww = work.shape[:2]
    grid = 12 if min(wh, ww) >= 72 else 6
    lap = cv2.Laplacian(work, cv2.CV_32F)
    energy = lap * lap

    ys = np.linspace(0, wh, grid + 1, dtype=int)
    xs = np.linspace(0, ww, grid + 1, dtype=int)

    scores = np.zeros((grid, grid), dtype=np.float64)
    centers_x = np.zeros((grid, grid), dtype=np.float64)
    centers_y = np.zeros((grid, grid), dtype=np.float64)

    for r in range(grid):
        y0, y1 = int(ys[r]), int(ys[r + 1])
        if y1 <= y0:
            continue
        cy = (y0 + y1) / (2.0 * wh)
        for c in range(grid):
            x0, x1 = int(xs[c]), int(xs[c + 1])
            if x1 <= x0:
                continue
            cx = (x0 + x1) / (2.0 * ww)
            tile_energy = float(energy[y0:y1, x0:x1].mean())
            d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
            prior = 0.78 + 0.22 * math.exp(-d2 / 0.18)
            edge_weight = 0.85 if (r in (0, grid - 1) or c in (0, grid - 1)) else 1.0
            scores[r, c] = tile_energy * prior * edge_weight
            centers_x[r, c] = cx
            centers_y[r, c] = cy

    max_val = float(scores.max())
    med_val = float(np.median(scores))
    if max_val < 12.0 or (med_val > 1e-6 and max_val < med_val * 1.35):
        return 0.5, 0.5

    pr, pc = np.unravel_index(int(np.argmax(scores)), scores.shape)
    r0, r1 = max(0, pr - 1), min(grid - 1, pr + 1)
    c0, c1 = max(0, pc - 1), min(grid - 1, pc + 1)

    total_w = 0.0
    wx_sum = 0.0
    wy_sum = 0.0
    thresh = 0.5 * max_val
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            sc = float(scores[r, c])
            if sc >= thresh:
                total_w += sc
                wx_sum += sc * float(centers_x[r, c])
                wy_sum += sc * float(centers_y[r, c])

    if total_w <= 0.0:
        return 0.5, 0.5

    fx = max(0.05, min(0.95, wx_sum / total_w))
    fy = max(0.05, min(0.95, wy_sum / total_w))
    return round(fx, 4), round(fy, 4)


def evaluate_defects(
    sharpness_score: float,
    overexposed_ratio: float,
    underexposed_ratio: float,
    mean_luma: float,
    luma_std: float,
    entropy: float,
    thresholds: QualityThresholds,
    existing_flags: int = 0,
    *,
    safe_shutter_risk: bool = False,
    aesthetic_score: float | None = None,
    is_utility: bool = False,
    face_count: int = 0,
    face_quality: float | None = None,
    face_sharpness: float | None = None,
    min_eye_openness: float | None = None,
) -> tuple[int, float]:
    """
    Compute defect bitmask and overall 0-100 quality score from CV + EXIF + Apple Vision signals.
    Preserves existing clustering flags (BURST_REDUNDANT / EXACT_DUPLICATE).
    """
    cluster_mask = int(DefectFlag.BURST_REDUNDANT | DefectFlag.EXACT_DUPLICATE)
    flags = existing_flags & cluster_mask

    is_dark = mean_luma <= thresholds.dark_mean_luma_max and luma_std <= thresholds.dark_luma_std_max
    is_solid = entropy <= thresholds.solid_entropy_max and luma_std <= thresholds.solid_luma_std_max

    if is_dark:
        flags |= int(DefectFlag.DARK_OR_LENSCAP)
    elif is_solid:
        flags |= int(DefectFlag.LOW_INFO_SOLID)

    if (
        overexposed_ratio >= thresholds.overexposed_ratio_threshold
        and mean_luma >= thresholds.overexposed_mean_luma_min
    ):
        flags |= int(DefectFlag.OVEREXPOSED)

    if (
        not is_dark
        and underexposed_ratio >= thresholds.underexposed_ratio_threshold
        and mean_luma <= thresholds.underexposed_mean_luma_max
    ):
        flags |= int(DefectFlag.UNDEREXPOSED)

    effective_blur_th = (
        thresholds.blur_sharpness_threshold * 1.25
        if safe_shutter_risk
        else thresholds.blur_sharpness_threshold
    )
    if not is_dark and not is_solid and sharpness_score < effective_blur_th:
        flags |= int(DefectFlag.BLURRY)

    if face_count > 0:
        if (
            (face_quality is not None and face_quality < thresholds.face_quality_min)
            or (face_sharpness is not None and face_sharpness < thresholds.face_sharpness_min)
        ):
            flags |= int(DefectFlag.FACE_BLURRY)
        if min_eye_openness is not None and min_eye_openness < thresholds.eye_openness_min:
            flags |= int(DefectFlag.EYES_CLOSED)

    if (
        (aesthetic_score is not None and aesthetic_score < thresholds.aesthetic_min_score)
        or (is_utility and (aesthetic_score is None or aesthetic_score < 0.25))
    ):
        flags |= int(DefectFlag.UTILITY_OR_LOW_AESTHETIC)

    # Composite quality score (0..100)
    penalty = 0.0
    if flags & DefectFlag.DARK_OR_LENSCAP:
        penalty += 55.0
    if flags & DefectFlag.LOW_INFO_SOLID:
        penalty += 45.0
    if flags & DefectFlag.OVEREXPOSED:
        penalty += 35.0 * min(1.0, overexposed_ratio / max(0.01, thresholds.overexposed_ratio_threshold))
    if flags & DefectFlag.UNDEREXPOSED:
        penalty += 30.0 * min(1.0, underexposed_ratio / max(0.01, thresholds.underexposed_ratio_threshold))
    if flags & DefectFlag.EYES_CLOSED:
        penalty += 22.0
    if flags & DefectFlag.FACE_BLURRY:
        penalty += 25.0
    if flags & DefectFlag.UTILITY_OR_LOW_AESTHETIC:
        penalty += 20.0 if is_utility else 14.0

    contrast_score = min(100.0, (luma_std / 60.0) * 100.0) * 0.20
    sharp_contrib = sharpness_score * 0.80
    aesthetic_adj = (aesthetic_score * 10.0) if aesthetic_score is not None else 0.0
    score = max(0.0, min(100.0, sharp_contrib + contrast_score + aesthetic_adj - penalty))

    if flags & DefectFlag.BLURRY:
        score = min(score, 45.0)
    if flags & (DefectFlag.DARK_OR_LENSCAP | DefectFlag.LOW_INFO_SOLID):
        score = min(score, 15.0)

    return flags, round(score, 1)


def analyze_image_quality(
    rgb: np.ndarray,
    thresholds: QualityThresholds | None = None,
    *,
    iso_value: int | None = None,
    safe_shutter_risk: bool = False,
) -> QualityMetrics:
    """Analyze decoded RGB uint8 image and return complete quality metrics + hashes."""
    th = thresholds or QualityThresholds()
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    sharpness_score, lap_top_k, ten_top_k = compute_block_top_k_sharpness(
        gray,
        iso_value=iso_value,
        high_iso_threshold=th.high_iso_denoise_threshold,
    )

    hist = cv2.calcHist([gray], [0], None, [256], [0, 256]).flatten()
    total_px = float(gray.shape[0] * gray.shape[1]) or 1.0
    overexposed_ratio = float(hist[250:].sum() / total_px)
    underexposed_ratio = float(hist[:6].sum() / total_px)
    mean_luma = float(gray.mean())
    luma_std = float(gray.std())

    probs = hist[hist > 0] / total_px
    entropy = float(-np.sum(probs * np.log2(probs))) if probs.size > 0 else 0.0

    # 64-bin normalized histogram (0..1000 integers) for lightweight DB storage & UI rendering
    hist64 = hist.reshape(64, 4).sum(axis=1)
    peak = float(hist64.max()) or 1.0
    hist_norm = [int(round((v / peak) * 1000.0)) for v in hist64]

    dhash_val = compute_dhash(gray)
    phash_val = compute_phash(gray)

    defect_flags, quality_score = evaluate_defects(
        sharpness_score=sharpness_score,
        overexposed_ratio=overexposed_ratio,
        underexposed_ratio=underexposed_ratio,
        mean_luma=mean_luma,
        luma_std=luma_std,
        entropy=entropy,
        thresholds=th,
        existing_flags=0,
        safe_shutter_risk=safe_shutter_risk,
    )

    return QualityMetrics(
        sharpness_score=sharpness_score,
        laplacian_top_k=lap_top_k,
        tenengrad_top_k=ten_top_k,
        overexposed_ratio=round(overexposed_ratio, 4),
        underexposed_ratio=round(underexposed_ratio, 4),
        mean_luma=round(mean_luma, 2),
        luma_std=round(luma_std, 2),
        entropy=round(entropy, 3),
        histogram=hist_norm,
        dhash=f"{dhash_val:016x}",
        phash=f"{phash_val:016x}",
        quality_score=quality_score,
        defect_flags=defect_flags,
    )
