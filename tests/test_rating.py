"""Tests for XMP/EXIF star rating extraction, schema migration, filtering, and UI."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from photo_recycle.config import QualityThresholds
from photo_recycle.core.decoder import _percent_to_stars, extract_star_rating
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def test_extract_star_rating_xmp_sidecar_and_embedded(tmp_path: Path) -> None:
    jpg = save_rgb_as_jpg(make_sharp_rgb(seed=1), tmp_path / "A.jpg")
    xmp = tmp_path / "A.xmp"

    # Attribute form
    xmp.write_text('<x:xmpmeta><rdf:Description xmp:Rating="4"/></x:xmpmeta>', encoding="utf-8")
    assert extract_star_rating(jpg, sidecars=[str(xmp)]) == 4

    # Element form
    xmp.write_text("<x:xmpmeta><xmp:Rating>5</xmp:Rating></x:xmpmeta>", encoding="utf-8")
    assert extract_star_rating(jpg, sidecars=[str(xmp)]) == 5

    # Lightroom reject (-1) clamps to 0
    xmp.write_text('<x:xmpmeta><rdf:Description xmp:Rating="-1"/></x:xmpmeta>', encoding="utf-8")
    assert extract_star_rating(jpg, sidecars=[str(xmp)]) == 0

    # Embedded XMP inside binary tail (> 256 KB)
    big = tmp_path / "embedded.cr3"
    big.write_bytes((b"\x00" * 300_000) + b'<x:xmpmeta><xmp:Rating>3</xmp:Rating></x:xmpmeta>')
    assert extract_star_rating(big) == 3

    # EXIF RatingPercent mapping
    assert _percent_to_stars(99) == 5
    assert _percent_to_stars(75) == 4
    assert _percent_to_stars(50) == 3
    assert _percent_to_stars(25) == 2
    assert _percent_to_stars(1) == 1
    assert _percent_to_stars(0) == 0


def test_scanner_rating_sync_burst_priority_and_keep_protection(
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "rated_shoot"
    lib.mkdir()

    # Duplicate/burst pair where frame1 is 4-star (via XMP) and frame2 is 0-star
    p1 = save_rgb_as_jpg(make_sharp_rgb(seed=11), lib / "IMG_001.jpg")
    (lib / "IMG_001.xmp").write_text('<x:xmpmeta><rdf:Description xmp:Rating="4"/></x:xmpmeta>', encoding="utf-8")
    _p2 = save_rgb_as_jpg(make_sharp_rgb(seed=11), lib / "IMG_002.jpg")

    # 5-star photo via embedded XMP packet appended after JPEG data
    p3 = save_rgb_as_jpg(make_sharp_rgb(seed=33), lib / "IMG_003.jpg")
    with open(p3, "ab") as f:
        f.write(b"<x:xmpmeta><xmp:Rating>5</xmp:Rating></x:xmpmeta>")

    # 0-star unrated photo
    p4 = save_rgb_as_jpg(make_sharp_rgb(seed=44), lib / "IMG_004.jpg")

    scanner = PhotoScanner(db, cache, QualityThresholds())
    prog = scanner.scan_directory(lib, workers_override=2)
    assert prog.phase == "done"
    assert prog.discovered_total == 4

    # Burst clustering must choose 4-star IMG_001 as best
    all_rows = db.query_photos(FilterCriteria(sort_by="rating_desc"))
    assert [r.filename for r in all_rows[:2]] == ["IMG_003.jpg", "IMG_001.jpg"]
    assert all_rows[0].rating == 5
    assert all_rows[1].rating == 4
    assert all_rows[1].is_burst_best is True

    # Rating filters
    assert len(db.query_photos(FilterCriteria(rating_filter="rated"))) == 2
    assert len(db.query_photos(FilterCriteria(rating_filter="5"))) == 1
    assert len(db.query_photos(FilterCriteria(rating_filter="4+"))) == 2
    assert len(db.query_photos(FilterCriteria(rating_filter="unrated"))) == 2

    # One-click keep for rated photos protects them from non-kept cleanup
    kept_cnt = db.mark_rated_as_keep(min_rating=1)
    assert kept_cnt == 2
    non_kept = db.get_non_kept_photo_ids()
    assert len(non_kept) == 2
    non_kept_names = {r.filename for r in db.get_photos_by_ids(non_kept)}
    assert non_kept_names == {"IMG_002.jpg", "IMG_004.jpg"}
    assert p1.exists() and p4.exists()


def test_legacy_db_migration_backfills_rating_without_rescan(tmp_path: Path, monkeypatch) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setenv("PHOTO_RECYCLE_CACHE_DIR", str(cache_dir))

    lib = tmp_path / "legacy_lib"
    lib.mkdir()
    jpg = save_rgb_as_jpg(make_sharp_rgb(seed=7), lib / "LEGACY_01.jpg")
    (lib / "LEGACY_01.xmp").write_text('<x:xmpmeta><rdf:Description xmp:Rating="5"/></x:xmpmeta>', encoding="utf-8")

    st = jpg.stat()
    cache = ThumbCache(cache_dir)
    tkey = cache.make_key(str(jpg.resolve()), int(st.st_mtime_ns), int(st.st_size))
    cache.save_rgb(tkey, make_sharp_rgb(seed=7))

    # Create a legacy schema DB lacking rating / rating_checked columns
    db_path = cache_dir / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE scan_roots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL UNIQUE,
            volume_type TEXT NOT NULL DEFAULT '',
            is_network INTEGER NOT NULL DEFAULT 0,
            last_scan_ts REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            root_id INTEGER NOT NULL REFERENCES scan_roots(id) ON DELETE CASCADE,
            path TEXT NOT NULL UNIQUE,
            dir_path TEXT NOT NULL,
            filename TEXT NOT NULL,
            stem TEXT NOT NULL,
            ext TEXT NOT NULL,
            is_raw INTEGER NOT NULL DEFAULT 0,
            file_size INTEGER NOT NULL DEFAULT 0,
            mtime_ns INTEGER NOT NULL DEFAULT 0,
            capture_ts REAL NOT NULL DEFAULT 0,
            width INTEGER NOT NULL DEFAULT 0,
            height INTEGER NOT NULL DEFAULT 0,
            camera_model TEXT NOT NULL DEFAULT '',
            exif_json TEXT NOT NULL DEFAULT '{}',
            pair_key TEXT NOT NULL DEFAULT '',
            paired_path TEXT NOT NULL DEFAULT '',
            sidecars_json TEXT NOT NULL DEFAULT '[]',
            sharpness_score REAL NOT NULL DEFAULT 0,
            laplacian_top_k REAL NOT NULL DEFAULT 0,
            tenengrad_top_k REAL NOT NULL DEFAULT 0,
            overexposed_ratio REAL NOT NULL DEFAULT 0,
            underexposed_ratio REAL NOT NULL DEFAULT 0,
            mean_luma REAL NOT NULL DEFAULT 0,
            luma_std REAL NOT NULL DEFAULT 0,
            entropy REAL NOT NULL DEFAULT 0,
            histogram_json TEXT NOT NULL DEFAULT '[]',
            quality_score REAL NOT NULL DEFAULT 0,
            defect_flags INTEGER NOT NULL DEFAULT 0,
            dhash TEXT NOT NULL DEFAULT '',
            phash TEXT NOT NULL DEFAULT '',
            burst_group_id INTEGER,
            is_burst_best INTEGER NOT NULL DEFAULT 0,
            review_status TEXT NOT NULL DEFAULT 'unreviewed',
            thumb_key TEXT NOT NULL DEFAULT '',
            scan_status TEXT NOT NULL DEFAULT 'done',
            error_msg TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.execute("INSERT INTO scan_roots (path) VALUES (?)", (str(lib.resolve()),))
    conn.execute(
        """
        INSERT INTO photos (
            root_id, path, dir_path, filename, stem, ext, file_size, mtime_ns,
            thumb_key, scan_status, review_status
        ) VALUES (1, ?, ?, 'LEGACY_01.jpg', 'LEGACY_01', '.jpg', ?, ?, ?, 'done', 'unreviewed')
        """,
        (str(jpg.resolve()), str(lib.resolve()), int(st.st_size), int(st.st_mtime_ns), tkey),
    )
    conn.commit()
    conn.close()

    # Opening PhotoDatabase migrates schema; incremental scan skips pixel decode and backfills rating=5
    db = PhotoDatabase(db_path)
    try:
        scanner = PhotoScanner(db, cache, QualityThresholds())
        prog = scanner.scan_directory(lib, workers_override=2)
        assert prog.processed == 0
        assert prog.skipped_unchanged == 1
        rows = db.query_photos(FilterCriteria())
        assert len(rows) == 1
        assert rows[0].rating == 5
    finally:
        db.close()


def test_ui_rating_filter_and_inspector_display(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "ui_rated"
    lib.mkdir()

    _p1 = save_rgb_as_jpg(make_sharp_rgb(seed=1), lib / "STAR_01.jpg")
    (lib / "STAR_01.xmp").write_text('<x:xmpmeta><rdf:Description xmp:Rating="4"/></x:xmpmeta>', encoding="utf-8")
    _p2 = save_rgb_as_jpg(make_sharp_rgb(seed=2), lib / "PLAIN_02.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    assert win.model.rowCount() == 2

    # Filter to >= 4 stars
    idx_4 = win.filter_bar.combo_rating.findData("4+")
    assert idx_4 >= 0
    win.filter_bar.combo_rating.setCurrentIndex(idx_4)
    assert win.model.rowCount() == 1
    assert "★★★★☆ (4星)" in win.inspector.lbl_quality.text()

    # Mark rated photos as KEEP via DB action
    win.filter_bar.combo_rating.setCurrentIndex(0)
    assert db.mark_rated_as_keep() == 1
    win.refresh_grid()
    assert len(db.query_photos(FilterCriteria(category="keep"))) == 1

    win.close()
