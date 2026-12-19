"""Tests for bokeh-safe Block Top-K sharpness, exposure, and defect classification."""

from __future__ import annotations

from photo_recycle.config import QualityThresholds
from photo_recycle.core.quality import analyze_image_quality, find_focus_center
from photo_recycle.models.types import DefectFlag
from tests.conftest import (
    make_blurred_rgb,
    make_bokeh_portrait_rgb,
    make_lenscap_rgb,
    make_overexposed_rgb,
    make_sharp_rgb,
    make_solid_rgb,
    make_underexposed_rgb,
)


def test_sharp_vs_blurry_and_bokeh_protection() -> None:
    th = QualityThresholds()
    sharp_m = analyze_image_quality(make_sharp_rgb(), th)
    blur_m = analyze_image_quality(make_blurred_rgb(), th)
    bokeh_m = analyze_image_quality(make_bokeh_portrait_rgb(), th)

    assert sharp_m.sharpness_score >= 60.0
    assert not (sharp_m.defect_flags & DefectFlag.BLURRY)
    assert sharp_m.quality_score > blur_m.quality_score

    assert blur_m.defect_flags & DefectFlag.BLURRY
    assert blur_m.sharpness_score < th.blur_sharpness_threshold

    # Crucial: 80% blurred bokeh background + sharp center subject must NOT trigger BLURRY
    assert not (bokeh_m.defect_flags & DefectFlag.BLURRY)
    assert bokeh_m.sharpness_score >= 45.0


def test_exposure_dark_and_solid_defects() -> None:
    th = QualityThresholds()

    over_m = analyze_image_quality(make_overexposed_rgb(), th)
    assert over_m.defect_flags & DefectFlag.OVEREXPOSED

    under_m = analyze_image_quality(make_underexposed_rgb(), th)
    assert under_m.defect_flags & DefectFlag.UNDEREXPOSED

    dark_m = analyze_image_quality(make_lenscap_rgb(), th)
    assert dark_m.defect_flags & DefectFlag.DARK_OR_LENSCAP
    assert dark_m.quality_score <= 15.0

    solid_m = analyze_image_quality(make_solid_rgb(), th)
    assert solid_m.defect_flags & DefectFlag.LOW_INFO_SOLID
    assert solid_m.quality_score <= 15.0


def test_perceptual_hashes_differ_for_distinct_images() -> None:
    m1 = analyze_image_quality(make_sharp_rgb(seed=1))
    m2 = analyze_image_quality(make_sharp_rgb(seed=2))
    assert len(m1.dhash) == 16
    assert len(m1.phash) == 16
    # Identical image yields identical hash
    m1_dup = analyze_image_quality(make_sharp_rgb(seed=1))
    assert m1.dhash == m1_dup.dhash
    assert m1.phash == m1_dup.phash
    assert m1.dhash != m2.dhash or m1.phash != m2.phash


def test_find_focus_center_tracks_sharp_subject_and_falls_back_to_center() -> None:
    # Flat solid image -> center (0.5, 0.5)
    assert find_focus_center(make_solid_rgb()) == (0.5, 0.5)

    # Blurred background with crisp textured patch around upper-left (0.25, 0.25)
    base = make_blurred_rgb(seed=7).copy()
    sharp = make_sharp_rgb(seed=19)
    h, w = base.shape[:2]
    y0, y1 = int(h * 0.15), int(h * 0.35)
    x0, x1 = int(w * 0.15), int(w * 0.35)
    base[y0:y1, x0:x1] = sharp[y0:y1, x0:x1]

    fx, fy = find_focus_center(base)
    assert abs(fx - 0.25) <= 0.15
    assert abs(fy - 0.25) <= 0.15
