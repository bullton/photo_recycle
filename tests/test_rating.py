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


def test_ui_star_rating_edit_persists_to_disk_and_syncs_inspect_dialog(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "ui_star_edit"
    lib.mkdir()

    p1 = save_rgb_as_jpg(make_sharp_rgb(seed=10), lib / "EDIT_01.jpg")
    p2 = save_rgb_as_jpg(make_sharp_rgb(seed=20), lib / "EDIT_02.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    assert win.model.rowCount() == 2

    win.grid_view.select_single_row(0)
    first_rec = win.model.record_at(0)
    second_rec = win.model.record_at(1)
    assert first_rec is not None and second_rec is not None
    first_path = Path(first_rec.path)
    second_path = Path(second_rec.path)

    # Open standalone inspect dialog alongside MainWindow
    inspect_dlg = win.open_photo_inspect(0)
    assert inspect_dlg is not None

    # 1. Click 4th star in InspectorPanel -> writes real metadata to disk + syncs DB/model/inspect_dlg
    win.inspector.star_rating._star_buttons[3].click()
    assert extract_star_rating(first_path) == 4
    assert db.get_photos_by_ids([first_rec.id])[0].rating == 4
    assert win.model.record_at(0).rating == 4  # type: ignore[union-attr]
    assert win.inspector.star_rating.rating() == 4
    assert inspect_dlg.star_rating.rating() == 4

    # 2. Click 5th star in PhotoInspectDialog -> writes disk + syncs MainWindow & InspectorPanel
    inspect_dlg.star_rating._star_buttons[4].click()
    assert extract_star_rating(first_path) == 5
    assert db.get_photos_by_ids([first_rec.id])[0].rating == 5
    assert win.model.record_at(0).rating == 5  # type: ignore[union-attr]
    assert win.inspector.star_rating.rating() == 5

    # 3. Re-clicking current star (5th star) clears rating to 0
    inspect_dlg.star_rating._star_buttons[4].click()
    assert extract_star_rating(first_path) == 0
    assert db.get_photos_by_ids([first_rec.id])[0].rating == 0
    assert win.inspector.star_rating.rating() == 0
    assert inspect_dlg.star_rating.rating() == 0

    # 4. Open PhotoCompareDialog and click left/right star widgets
    cmp_dlg = win.open_list_compare(start_photo_id=first_rec.id)
    assert cmp_dlg is not None
    cmp_dlg.left_star_rating._star_buttons[2].click()   # 3 stars on left
    cmp_dlg.right_star_rating._star_buttons[1].click()  # 2 stars on right
    assert extract_star_rating(first_path) == 3
    assert extract_star_rating(second_path) == 2
    assert db.get_photos_by_ids([first_rec.id])[0].rating == 3
    assert db.get_photos_by_ids([second_rec.id])[0].rating == 2
    assert cmp_dlg.left_star_rating.rating() == 3
    assert cmp_dlg.right_star_rating.rating() == 2

    # External sync via MainWindow.set_photos_rating refreshes open compare dialog
    ok, errs = win.set_photos_rating([first_rec.id], 4)
    assert ok == 1 and not errs
    assert cmp_dlg.left_star_rating.rating() == 4

    assert p1.exists() and p2.exists()
    win.close()


def test_ui_batch_star_rating_and_write_error_isolation(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    import photo_recycle.ui.main_window as mw_mod

    db, cache = db_and_cache
    lib = tmp_path / "ui_batch_star"
    lib.mkdir()

    save_rgb_as_jpg(make_sharp_rgb(seed=1), lib / "BATCH_01.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=2), lib / "BATCH_02.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=3), lib / "BATCH_03.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    records = win.model.all_records()
    assert len(records) == 3
    ids = [r.id for r in records]

    # Batch rate all 3 photos to 3 stars
    ok, errs = win.set_photos_rating(ids, 3)
    assert ok == 3
    assert errs == []
    for rec in records:
        assert extract_star_rating(Path(rec.path)) == 3
        assert db.get_photos_by_ids([rec.id])[0].rating == 3

    # Simulate PermissionError on the middle photo while updating all 3 to 5 stars
    fail_path = Path(records[1].path).resolve()
    real_writer = mw_mod.write_star_rating

    def _flaky_writer(photo_path: Path, rating: int, *, sidecars=(), paired_path: str = ""):
        if Path(photo_path).resolve() == fail_path:
            raise PermissionError("read-only media")
        return real_writer(photo_path, rating, sidecars=sidecars, paired_path=paired_path)

    monkeypatch.setattr(mw_mod, "write_star_rating", _flaky_writer)

    ok2, errs2 = win.set_photos_rating(ids, 5)
    assert ok2 == 2
    assert len(errs2) == 1
    assert records[1].filename in errs2[0]
    assert "read-only media" in errs2[0]

    # Sibling photos updated to 5; failing photo strictly untouched at 3
    assert db.get_photos_by_ids([records[0].id])[0].rating == 5
    assert db.get_photos_by_ids([records[1].id])[0].rating == 3
    assert db.get_photos_by_ids([records[2].id])[0].rating == 5
    assert extract_star_rating(Path(records[0].path)) == 5
    assert extract_star_rating(Path(records[1].path)) == 3
    assert extract_star_rating(Path(records[2].path)) == 5

    # D-1 regression: clicking StarRatingWidget on failing photo rolls back UI in all 3 views
    from PySide6.QtWidgets import QMessageBox

    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, msg: warnings.append(msg))
    win.grid_view.select_single_row(1)  # records[1], currently 3 stars in DB
    inspect_dlg = win.open_photo_inspect(1)
    assert inspect_dlg is not None

    win.inspector.star_rating._star_buttons[4].click()  # attempt 5 -> fails
    assert win.inspector.star_rating.rating() == 3
    assert inspect_dlg.star_rating.rating() == 3

    inspect_dlg.star_rating._star_buttons[0].click()  # attempt 1 -> fails
    assert inspect_dlg.star_rating.rating() == 3
    assert win.inspector.star_rating.rating() == 3

    # Opening compare dialog closes inspect dialog by design; test compare rollback separately
    cmp_dlg = win.open_list_compare(start_photo_id=records[1].id)
    assert cmp_dlg is not None
    cmp_dlg.left_star_rating._star_buttons[3].click()  # attempt 4 -> fails
    assert cmp_dlg.left_star_rating.rating() == 3
    assert win.inspector.star_rating.rating() == 3
    assert len(warnings) == 3

    win.close()


def test_ui_paired_raw_jpg_rating_syncs_both_db_and_model(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "ui_paired_star"
    lib.mkdir()

    jpg = save_rgb_as_jpg(make_sharp_rgb(seed=77), lib / "PAIR_01.jpg")
    cr3 = lib / "PAIR_01.cr3"
    cr3.write_bytes(b"FAKE_RAW_HEADER_" + (b"\x00" * 1024))

    # Register paired RAW + JPG directly in DB (skipping rawpy decode of synthetic RAW)
    import os
    from photo_recycle.core.win_fs import normalize_display_path
    from photo_recycle.models.types import PhotoRecord, VolumeInfo

    vol = VolumeInfo(
        mount_point=normalize_display_path(lib),
        fs_type="local",
        is_network=False,
        supports_trash=True,
        recommended_workers=2,
    )
    root_id = db.get_or_create_root(normalize_display_path(lib), vol)
    jpg_st = os.stat(jpg)
    raw_st = os.stat(cr3)
    pair_key = "pair_01"

    raw_rec = PhotoRecord(
        id=0,
        root_id=root_id,
        path=normalize_display_path(cr3),
        dir_path=normalize_display_path(lib),
        filename=cr3.name,
        stem=cr3.stem,
        ext=".cr3",
        is_raw=True,
        file_size=raw_st.st_size,
        mtime_ns=raw_st.st_mtime_ns,
        capture_ts=0.0,
        width=640,
        height=480,
        pair_key=pair_key,
        paired_path=normalize_display_path(jpg),
    )
    jpg_rec = PhotoRecord(
        id=0,
        root_id=root_id,
        path=normalize_display_path(jpg),
        dir_path=normalize_display_path(lib),
        filename=jpg.name,
        stem=jpg.stem,
        ext=".jpg",
        is_raw=False,
        file_size=jpg_st.st_size,
        mtime_ns=jpg_st.st_mtime_ns,
        capture_ts=0.0,
        width=640,
        height=480,
        pair_key=pair_key,
        paired_path=normalize_display_path(cr3),
    )
    db.upsert_photos_batch([raw_rec, jpg_rec])

    rows = db.query_photos(FilterCriteria(hide_paired_jpg=False))
    by_name = {r.filename: r for r in rows}
    raw_id = by_name["PAIR_01.cr3"].id
    jpg_id = by_name["PAIR_01.jpg"].id

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    win.filter_bar.chk_hide_paired_jpg.setChecked(False)
    win.refresh_grid()
    assert win.model.rowCount() == 2

    # Rate RAW to 4 stars -> must update XMP sidecar, paired JPG embedded XMP, both DB rows & model
    ok, errs = win.set_photos_rating([raw_id], 4)
    assert ok == 1
    assert errs == []
    xmp = lib / "PAIR_01.xmp"
    assert xmp.is_file()
    assert extract_star_rating(cr3, sidecars=[str(xmp)]) == 4
    assert extract_star_rating(jpg) == 4

    new_jpg_st = os.stat(jpg)
    db_raw = db.get_photos_by_ids([raw_id])[0]
    db_jpg = db.get_photos_by_ids([jpg_id])[0]
    assert db_raw.rating == 4
    assert db_jpg.rating == 4
    assert db_jpg.file_size == new_jpg_st.st_size
    assert db_jpg.mtime_ns == new_jpg_st.st_mtime_ns

    model_by_id = {r.id: r for r in win.model.all_records()}
    assert model_by_id[raw_id].rating == 4
    assert model_by_id[jpg_id].rating == 4

    # Clear RAW back to 0 -> paired JPG DB row, model row & disk XMP all clear to 0
    ok2, errs2 = win.set_photos_rating([raw_id], 0)
    assert ok2 == 1 and errs2 == []
    assert extract_star_rating(cr3, sidecars=[str(xmp)]) == 0
    assert extract_star_rating(jpg) == 0
    assert db.get_photos_by_ids([raw_id])[0].rating == 0
    assert db.get_photos_by_ids([jpg_id])[0].rating == 0
    model_by_id2 = {r.id: r for r in win.model.all_records()}
    assert model_by_id2[raw_id].rating == 0
    assert model_by_id2[jpg_id].rating == 0

    win.close()
