"""Tests for lazy left folder browser, non-recursive default scanning, and instant history display."""

from __future__ import annotations

from pathlib import Path

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def test_non_recursive_vs_recursive_scanner_preserves_sibling_folders(
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    root = tmp_path / "nas_root"
    sub1 = root / "2025_Trip"
    sub2 = root / "2025_Trip_Extra"
    root.mkdir()
    sub1.mkdir()
    sub2.mkdir()

    save_rgb_as_jpg(make_sharp_rgb(seed=1), root / "a.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=2), sub1 / "b.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=3), sub2 / "c.jpg")

    scanner = PhotoScanner(db, cache, QualityThresholds())

    # 1. Scan only root (non-recursive)
    p1 = scanner.scan_directory(root, workers_override=2, target_dir=root, recursive=False)
    assert p1.discovered_total == 1
    assert p1.processed == 1
    assert db.get_category_counts()["all"] == 1

    # 2. Scan only sub1 (non-recursive) -> must preserve root/a.jpg!
    p2 = scanner.scan_directory(root, workers_override=2, target_dir=sub1, recursive=False)
    assert p2.discovered_total == 1
    assert p2.processed == 1
    assert db.get_category_counts()["all"] == 2

    # 3. Directory-scoped FilterCriteria queries
    roots = db.list_roots()
    rid = roots[0].id
    only_root = db.query_photos(FilterCriteria(root_id=rid, dir_path=str(root), include_subdirs=False))
    assert [r.filename for r in only_root] == ["a.jpg"]

    with_subs = db.query_photos(FilterCriteria(root_id=rid, dir_path=str(root), include_subdirs=True))
    assert {r.filename for r in with_subs} == {"a.jpg", "b.jpg"}

    # Ensure underscore LIKE escaping keeps sub1 isolated from sub2 even if scanned
    only_sub1 = db.query_photos(FilterCriteria(root_id=rid, dir_path=str(sub1), include_subdirs=True))
    assert [r.filename for r in only_sub1] == ["b.jpg"]

    # 4. Re-scanning sub1 skips unchanged files without redundant decode
    p3 = scanner.scan_directory(root, workers_override=2, target_dir=sub1, recursive=False)
    assert p3.processed == 0
    assert p3.skipped_unchanged == 1

    # 5. Recursive scan from root analyzes only un-scanned sub2/c.jpg
    p4 = scanner.scan_directory(root, workers_override=2, target_dir=root, recursive=True)
    assert p4.discovered_total == 3
    assert p4.processed == 1
    assert p4.skipped_unchanged == 2


def test_ui_folder_tree_lazy_load_and_click_workflow(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    root = tmp_path / "photo_root"
    sub1 = root / "Day1"
    sub2 = root / "Day2"
    root.mkdir()
    sub1.mkdir()
    sub2.mkdir()

    save_rgb_as_jpg(make_sharp_rgb(seed=10), root / "top.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=11), sub1 / "d1.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=12), sub2 / "d2.jpg")

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    assert win.folder_panel.chk_include_subdirs.isChecked() is False

    # 1. Opening root loads ONLY directory structure (no scan started, empty photo grid)
    win.open_root_folder(root)
    assert win._scan_thread is None
    assert win.model.rowCount() == 0

    # 2. Clicking Day1 scans ONLY Day1 (non-recursive)
    assert win.folder_panel.select_folder_by_path(sub1, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None and win.model.rowCount() == 1, timeout=5000)
    assert win.model.record_at(0).filename == "d1.jpg"

    # 3. Clicking root scans ONLY root (non-recursive), showing top.jpg
    assert win.folder_panel.select_folder_by_path(root, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None and win.model.rowCount() == 1, timeout=5000)
    assert win.model.record_at(0).filename == "top.jpg"

    # 4. Checking "包含子目录" includes sub1 & scans remaining sub2
    win.folder_panel.chk_include_subdirs.setChecked(True)
    qtbot.waitUntil(lambda: win._scan_thread is None and win.model.rowCount() == 3, timeout=5000)
    win.close()

    # 5. Re-open window: clicking already-analyzed Day2 shows historical data immediately and skips re-analysis
    win2 = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win2)
    assert win2.folder_panel.chk_include_subdirs.isChecked() is False
    assert win2.folder_panel.select_folder_by_path(sub2, emit_signal=True) is True
    # Historical record appears immediately from SQLite
    assert win2.model.rowCount() == 1
    assert win2.model.record_at(0).filename == "d2.jpg"
    qtbot.waitUntil(lambda: win2._scan_thread is None, timeout=5000)
    assert "无需重复分析" in win2.filter_bar.lbl_scan_status.text()
    win2.close()


def test_folder_tree_star_status_indicators(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    root = tmp_path / "star_root"
    day1 = root / "Day1"
    day2 = root / "Day2"
    day2_raw = day2 / "Raw"
    empty_dir = root / "EmptyDir"
    for d in (root, day1, day2, day2_raw, empty_dir):
        d.mkdir(parents=True, exist_ok=True)

    save_rgb_as_jpg(make_sharp_rgb(seed=10), day1 / "d1.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=11), day2 / "d2.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=12), day2_raw / "r1.jpg")

    win = MainWindow(db=db_and_cache[0], thumb_cache=db_and_cache[1])
    qtbot.addWidget(win)
    fp = win.folder_panel

    # 1. Open root lazily -> all folders have status 'none' and null icon
    win.open_root_folder(root)
    for folder in (root, day1, day2, empty_dir):
        assert fp.folder_status(folder) == "none"
        item = fp._path_to_item[str(folder.resolve())]
        assert item.icon(0).isNull() is True

    # 2. Scan Day1 -> Day1 becomes 'full' (green star), root becomes 'partial' (half-red/half-green)
    assert fp.select_folder_by_path(day1, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None, timeout=5000)
    assert fp.folder_status(day1) == "full"
    assert fp.folder_status(root) == "partial"
    assert fp.folder_status(day2) == "none"
    assert fp.folder_status(empty_dir) == "none"
    assert fp._path_to_item[str(day1.resolve())].icon(0).isNull() is False
    assert fp._path_to_item[str(root.resolve())].icon(0).isNull() is False

    # 3. Scan Day2 non-recursively while Day2 is collapsed -> Day2 is 'partial' because Day2/Raw is unanalyzed
    assert fp.select_folder_by_path(day2, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None, timeout=5000)
    assert fp.folder_status(day2) == "partial"

    # 4. Scan Day2/Raw -> Day2/Raw becomes 'full' AND parent Day2 automatically upgrades to 'full'
    assert fp.select_folder_by_path(day2_raw, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None, timeout=5000)
    assert fp.folder_status(day2_raw) == "full"
    assert fp.folder_status(day2) == "full"

    # 5. Scan EmptyDir (0 photos) -> still becomes 'full'
    assert fp.select_folder_by_path(empty_dir, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None, timeout=5000)
    assert fp.folder_status(empty_dir) == "full"

    # 6. Scan root non-recursively -> since all subdirs are now 'full', root upgrades to 'full'
    assert fp.select_folder_by_path(root, emit_signal=True) is True
    qtbot.waitUntil(lambda: win._scan_thread is None, timeout=5000)
    assert fp.folder_status(root) == "full"
    win.close()

    # 7. Re-open fresh MainWindow -> star states persist immediately from SQLite
    win2 = MainWindow(db=db_and_cache[0], thumb_cache=db_and_cache[1])
    qtbot.addWidget(win2)
    for folder in (root, day1, day2, empty_dir):
        assert win2.folder_panel.folder_status(folder) == "full"
    win2.close()
