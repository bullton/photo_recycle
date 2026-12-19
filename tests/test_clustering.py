"""Tests for duplicate detection, burst time-window clustering, and best-frame selection."""

from __future__ import annotations

from photo_recycle.config import QualityThresholds
from photo_recycle.core.clustering import cluster_photos
from photo_recycle.core.quality import analyze_image_quality
from photo_recycle.models.types import DefectFlag, PhotoRecord
from tests.conftest import make_blurred_rgb, make_sharp_rgb


def _make_rec(
    pid: int,
    filename: str,
    capture_ts: float,
    rgb,
    *,
    is_raw: bool = False,
    pair_key: str = "",
    dir_path: str = "/photos/trip",
) -> PhotoRecord:
    m = analyze_image_quality(rgb)
    return PhotoRecord(
        id=pid,
        root_id=1,
        path=f"{dir_path}/{filename}",
        dir_path=dir_path,
        filename=filename,
        stem=filename.rsplit(".", 1)[0],
        ext="." + filename.rsplit(".", 1)[1].lower(),
        is_raw=is_raw,
        file_size=5_000_000 if is_raw else 2_000_000,
        mtime_ns=int(capture_ts * 1e9),
        capture_ts=capture_ts,
        width=800,
        height=600,
        pair_key=pair_key,
        sharpness_score=m.sharpness_score,
        quality_score=m.quality_score,
        defect_flags=m.defect_flags,
        dhash=m.dhash,
        phash=m.phash,
    )


def test_burst_clustering_picks_sharpest_best() -> None:
    sharp_rgb = make_sharp_rgb(seed=10)
    soft_rgb = make_blurred_rgb(ksize=9, seed=10)  # slightly blurred burst frame
    very_blur_rgb = make_blurred_rgb(ksize=31, seed=10)

    r1 = _make_rec(1, "IMG_001.JPG", 1000.0, soft_rgb)
    r2 = _make_rec(2, "IMG_002.JPG", 1000.5, sharp_rgb)
    r3 = _make_rec(3, "IMG_003.JPG", 1001.0, very_blur_rgb)
    # Unrelated shot 30 seconds later with different scene
    r4 = _make_rec(4, "IMG_004.JPG", 1030.0, make_sharp_rgb(seed=77))

    updates = cluster_photos([r1, r2, r3, r4], QualityThresholds())
    by_id = {pid: (gid, best, flags) for gid, best, flags, pid in updates}

    assert 1 in by_id and 2 in by_id and 3 in by_id
    gid1, best1, flags1 = by_id[1]
    gid2, best2, flags2 = by_id[2]
    gid3, best3, flags3 = by_id[3]

    assert gid1 == gid2 == gid3 and gid1 is not None
    assert best2 == 1 and not (flags2 & DefectFlag.BURST_REDUNDANT)
    assert best1 == 0 and (flags1 & DefectFlag.BURST_REDUNDANT)
    assert best3 == 0 and (flags3 & DefectFlag.BURST_REDUNDANT)
    # Unrelated single shot must not be grouped
    assert 4 not in by_id


def test_raw_plus_jpg_pair_not_clustered_as_duplicate() -> None:
    rgb = make_sharp_rgb(seed=22)
    pair_key = "/photos/trip\0IMG_1000"
    raw_rec = _make_rec(10, "IMG_1000.CR3", 2000.0, rgb, is_raw=True, pair_key=pair_key)
    jpg_rec = _make_rec(11, "IMG_1000.JPG", 2000.0, rgb, is_raw=False, pair_key=pair_key)

    updates = cluster_photos([raw_rec, jpg_rec], QualityThresholds())
    assert updates == []
