"""Tests for app-directory runtime cache and cross-computer portable pure-metadata index."""

from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

from PySide6.QtCore import Qt

from photo_recycle.config import (
    PORTABLE_DATA_DIR_NAME,
    PORTABLE_INDEX_FILENAME,
    QualityThresholds,
    get_app_dir,
    get_cache_dir,
)
from photo_recycle.core.formats import discover_directory_assets, is_ignored_entry
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.portable_index import export_root_portable_index
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.main_window import MainWindow
from photo_recycle.ui.photo_model import ThumbnailRole
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def test_default_cache_dir_lives_inside_app_directory(monkeypatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_CACHE_DIR", raising=False)
    app_dir = get_app_dir()
    cache_dir = get_cache_dir()
    assert cache_dir == app_dir / "data"
    assert cache_dir.is_dir()


def test_portable_data_dir_ignored_by_discovery(tmp_path: Path) -> None:
    assert is_ignored_entry(PORTABLE_DATA_DIR_NAME) is True
    lib = tmp_path / "lib"
    lib.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=1), lib / "A.jpg")
    data_dir = lib / PORTABLE_DATA_DIR_NAME
    data_dir.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=2), data_dir / "should_ignore.jpg")

    assets, subdirs = discover_directory_assets(lib)
    assert [a.filename for a in assets] == ["A.jpg"]
    assert subdirs == []


def test_cross_computer_portable_index_zero_rescan_and_lazy_thumbs(
    qtbot,
    tmp_path: Path,
) -> None:
    # --- Computer A ---
    cache_a_dir = tmp_path / "computer_a_data"
    db_a = PhotoDatabase(cache_a_dir / "photo_recycle.db")
    cache_a = ThumbCache(cache_a_dir)

    lib_a = tmp_path / "mac_mount" / "Trip2026"
    day1_a = lib_a / "Day1"
    day2_a = lib_a / "Day2"
    day1_a.mkdir(parents=True)
    day2_a.mkdir(parents=True)
    save_rgb_as_jpg(make_sharp_rgb(seed=11), day1_a / "P1.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=22), day2_a / "P2.jpg")

    scanner_a = PhotoScanner(db_a, cache_a, QualityThresholds(enable_yolo_focus=False))
    prog_a = scanner_a.scan_directory(lib_a, workers_override=2)
    assert prog_a.processed == 2

    rows_a = db_a.query_photos(FilterCriteria(sort_by="name_asc"))
    assert [r.filename for r in rows_a] == ["P1.jpg", "P2.jpg"]
    db_a.set_review_status([rows_a[0].id], ReviewStatus.KEEP)
    db_a.set_review_status([rows_a[1].id], ReviewStatus.REJECT)

    root_id_a = db_a.list_roots()[0].id
    exported = export_root_portable_index(db_a, root_id_a, lib_a)
    assert exported is not None and exported.is_file()
    assert exported == lib_a / PORTABLE_DATA_DIR_NAME / PORTABLE_INDEX_FILENAME

    # Verify exported metadata contains ONLY pure relative paths (NO absolute path strings, NO thumbs)
    raw_text = gzip.decompress(exported.read_bytes()).decode("utf-8")
    assert str(lib_a.resolve()) not in raw_text
    assert str(cache_a_dir) not in raw_text
    payload = json.loads(raw_text)
    assert {p["rel_path"] for p in payload["photos"]} == {"Day1/P1.jpg", "Day2/P2.jpg"}
    db_a.close()

    # --- Simulate moving photo drive to Computer B (different mount path + brand-new empty DB & cache) ---
    lib_b = tmp_path / "win_drive_z" / "Trip2026_Moved"
    shutil.copytree(lib_a, lib_b)

    cache_b_dir = tmp_path / "computer_b_data"
    db_b = PhotoDatabase(cache_b_dir / "photo_recycle.db")
    cache_b = ThumbCache(cache_b_dir)

    win_b = MainWindow(db=db_b, thumb_cache=cache_b)
    win_b.show()
    qtbot.addWidget(win_b)

    # Opening moved photo root auto-imports pure metadata immediately
    win_b.open_root_folder(lib_b)
    assert "免重扫" in win_b.filter_bar.lbl_scan_status.text()
    assert win_b.folder_panel.folder_status(lib_b) == "full"
    assert win_b.folder_panel.folder_status(lib_b / "Day1") == "full"
    assert win_b.folder_panel.folder_status(lib_b / "Day2") == "full"

    imported_rows = db_b.query_photos(FilterCriteria(sort_by="name_asc"))
    assert len(imported_rows) == 2
    assert imported_rows[0].filename == "P1.jpg"
    assert imported_rows[0].review_status == ReviewStatus.KEEP
    assert imported_rows[1].filename == "P2.jpg"
    assert imported_rows[1].review_status == ReviewStatus.REJECT
    # Computer B starts with NO cached thumbnail yet
    assert cache_b.exists(imported_rows[0].thumb_key) is False

    # Clicking Day1 incrementally skips re-analysis (processed == 0, skipped_unchanged == 1)
    assert win_b.folder_panel.select_folder_by_path(lib_b / "Day1", emit_signal=True) is True
    qtbot.waitUntil(lambda: win_b._scan_thread is None, timeout=5000)
    assert "无需重复分析" in win_b.filter_bar.lbl_scan_status.text()

    # Lazy thumbnail builder generates WebP on demand when model requests ThumbnailRole
    idx0 = win_b.model.index(0, 0)
    _ = win_b.model.data(idx0, ThumbnailRole)
    qtbot.waitUntil(lambda: cache_b.exists(imported_rows[0].thumb_key), timeout=5000)

    # Close cleanly & verify pure metadata remains intact without any stray absolute paths
    assert win_b.close() is True
    raw_after = gzip.decompress((lib_b / PORTABLE_DATA_DIR_NAME / PORTABLE_INDEX_FILENAME).read_bytes()).decode("utf-8")
    assert str(lib_b.resolve()) not in raw_after
    db_b.close()


def test_portable_export_merges_separate_subroots_and_omits_feature_vec(
    qtbot,
    monkeypatch,
    tmp_path: Path,
) -> None:
    from PySide6.QtWidgets import QMessageBox

    cache_dir = tmp_path / "cache"
    db = PhotoDatabase(cache_dir / "photo_recycle.db")
    cache = ThumbCache(cache_dir)

    parent = tmp_path / "archive"
    sub = parent / "OldShoot"
    parent.mkdir()
    sub.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=3), parent / "top.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=4), sub / "old.jpg")

    scanner = PhotoScanner(db, cache, QualityThresholds(enable_yolo_focus=False))
    # Scan sub FIRST as its own separate root_id, then scan parent non-recursively
    scanner.scan_directory(sub, workers_override=2, target_dir=sub, recursive=False)
    scanner.scan_directory(parent, workers_override=2, target_dir=parent, recursive=False)

    roots = {r.path: r.id for r in db.list_roots()}
    parent_rid = roots[str(parent.resolve())]
    sub_rid = roots[str(sub.resolve())]
    assert parent_rid != sub_rid

    # Populate bulky feature_vec on sub record and ensure export strips it while preserving derived metrics
    old_rec = db.query_photos(FilterCriteria(root_id=sub_rid))[0]
    with db._lock:
        db._conn.execute(
            "UPDATE photos SET feature_vec = ?, aesthetic_score = 0.42, focus_label = '鸟' WHERE id = ?",
            (b"\x01" * 1536, old_rec.id),
        )
        db._conn.commit()

    exported = export_root_portable_index(db, parent_rid, parent)
    assert exported is not None and exported.is_file()
    payload = json.loads(gzip.decompress(exported.read_bytes()).decode("utf-8"))
    by_rel = {p["rel_path"]: p for p in payload["photos"]}
    assert set(by_rel.keys()) == {"top.jpg", "OldShoot/old.jpg"}
    assert "feature_vec_b64" not in by_rel["OldShoot/old.jpg"]
    assert abs(by_rel["OldShoot/old.jpg"]["aesthetic_score"] - 0.42) < 1e-4
    assert by_rel["OldShoot/old.jpg"]["focus_label"] == "鸟"

    # Verify FilterBar manual sync action emits signal without blocking on modal QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_kw: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_kw: QMessageBox.StandardButton.Ok)
    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    hits: list[bool] = []
    win.filter_bar.sync_portable_requested.connect(lambda: hits.append(True))
    win.filter_bar.btn_sync_portable.trigger()
    assert hits == [True]
    win.close()
    db.close()
