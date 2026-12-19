"""End-to-end tests for incremental scanner, resumability, threshold re-evaluation, and queries."""

from __future__ import annotations

from pathlib import Path

from photo_recycle.config import QualityThresholds
from photo_recycle.core.quality import evaluate_defects
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import DefectFlag, FilterCriteria
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from tests.conftest import (
    make_blurred_rgb,
    make_lenscap_rgb,
    make_overexposed_rgb,
    make_sharp_rgb,
    save_rgb_as_jpg,
)


def test_scanner_incremental_and_live_threshold_recompute(
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "library"
    lib.mkdir()

    p_sharp = save_rgb_as_jpg(make_sharp_rgb(seed=1), lib / "sharp.jpg")
    p_blur = save_rgb_as_jpg(make_blurred_rgb(), lib / "blur.jpg")
    p_over = save_rgb_as_jpg(make_overexposed_rgb(), lib / "over.jpg")
    p_dark = save_rgb_as_jpg(make_lenscap_rgb(), lib / "dark.jpg")
    # AppleDouble file that must be ignored
    (lib / "._sharp.jpg").write_bytes(b"junk")

    scanner = PhotoScanner(db, cache, QualityThresholds())
    prog1 = scanner.scan_directory(lib, workers_override=2)
    assert prog1.phase == "done"
    assert prog1.discovered_total == 4
    assert prog1.processed == 4
    assert prog1.skipped_unchanged == 0
    assert prog1.errors == 0

    counts = db.get_category_counts()
    assert counts["all"] == 4
    assert counts["blurry"] >= 1
    assert counts["exposure"] >= 2
    assert counts["suspect"] >= 3

    # Second scan without file changes must skip all 4 files
    prog2 = scanner.scan_directory(lib, workers_override=2)
    assert prog2.discovered_total == 4
    assert prog2.processed == 0
    assert prog2.skipped_unchanged == 4

    # Modify one file and add a new burst pair -> only 2 processed
    save_rgb_as_jpg(make_sharp_rgb(seed=2), p_blur)
    save_rgb_as_jpg(make_sharp_rgb(seed=1), lib / "sharp_copy.jpg")
    prog3 = scanner.scan_directory(lib, workers_override=2)
    assert prog3.discovered_total == 5
    assert prog3.processed == 2
    assert prog3.skipped_unchanged == 3

    # Duplicate/burst clustering should link sharp.jpg and sharp_copy.jpg
    burst_rows = db.query_photos(FilterCriteria(category="burst"))
    assert len(burst_rows) == 1
    assert burst_rows[0].defect_flags & (DefectFlag.BURST_REDUNDANT | DefectFlag.EXACT_DUPLICATE)

    # Live threshold adjustment without rescanning
    strict_th = QualityThresholds(blur_sharpness_threshold=99.0)
    updated = db.recompute_defects_with_thresholds(None, strict_th, evaluate_defects)
    assert updated >= 1
    strict_blurry = db.query_photos(FilterCriteria(category="blurry"))
    assert len(strict_blurry) >= 2

    # Remove one file and ensure stale DB entry is pruned
    p_dark.unlink()
    prog4 = scanner.scan_directory(lib, workers_override=2)
    assert prog4.discovered_total == 4
    assert db.get_category_counts()["all"] == 4


def test_scanner_cancel_exits_promptly(
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "cancel_lib"
    lib.mkdir()
    for i in range(25):
        save_rgb_as_jpg(make_sharp_rgb(seed=i + 1), lib / f"IMG_{i:02d}.jpg")

    scanner = PhotoScanner(db, cache, QualityThresholds())

    def _on_prog(p) -> None:
        if p.phase == "analyzing" and p.processed >= 5:
            scanner.cancel()

    prog = scanner.scan_directory(lib, workers_override=2, on_progress=_on_prog)
    assert prog.phase == "cancelled"
    assert prog.processed < 25
