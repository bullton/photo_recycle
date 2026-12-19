"""Tests for lazy left folder browser, non-recursive default scanning, and instant history display."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui import folder_tree as folder_tree_module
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


class _FakeMenu:
    created: list["_FakeMenu"] = []

    def __init__(self, *_args, **_kwargs) -> None:
        self.labels: list[str] = []
        self._actions: dict[str, object] = {}
        _FakeMenu.created.append(self)

    def addAction(self, text=None):
        from PySide6.QtGui import QAction

        action = QAction(text, None)
        self.labels.append(text)
        self._actions[text] = action
        return action

    def addSeparator(self) -> None:
        return None

    def exec(self, *_args, **_kwargs) -> None:
        return None

    def trigger(self, label: str) -> None:
        self._actions[label].trigger()


def test_force_reanalyze_directory_reprocesses_unchanged_and_preserves_review_status(
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    db, cache = db_and_cache
    root = tmp_path / "force_root"
    root.mkdir()
    sibling = root / "Sibling"
    sibling.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=1), root / "a.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=2), root / "b.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=3), sibling / "c.jpg")

    scanner = PhotoScanner(db, cache, QualityThresholds())

    first = scanner.scan_directory(root, workers_override=2, target_dir=root, recursive=False)
    assert first.processed == 2
    assert first.skipped_unchanged == 0

    rid = db.list_roots()[0].id
    before = db.query_photos(FilterCriteria(root_id=rid, dir_path=str(root), include_subdirs=False))
    by_name = {r.filename: r for r in before}
    assert set(by_name) == {"a.jpg", "b.jpg"}
    db.set_review_status([by_name["a.jpg"].id], ReviewStatus.KEEP)
    db.set_review_status([by_name["b.jpg"].id], ReviewStatus.REJECT)

    unchanged = scanner.scan_directory(root, workers_override=2, target_dir=root, recursive=False)
    assert unchanged.processed == 0
    assert unchanged.skipped_unchanged == 2

    save_calls: list[str] = []
    original_save = cache.save_rgb

    def spy_save(key: str, rgb) -> None:
        save_calls.append(key)
        original_save(key, rgb)

    monkeypatch.setattr(cache, "save_rgb", spy_save)

    forced = scanner.scan_directory(
        root, workers_override=2, target_dir=root, recursive=False, force=True
    )
    assert forced.processed == 2
    assert forced.skipped_unchanged == 0
    assert len(save_calls) == 2

    after = db.query_photos(FilterCriteria(root_id=rid, dir_path=str(root), include_subdirs=False))
    after_by_name = {r.filename: r for r in after}
    assert set(after_by_name) == {"a.jpg", "b.jpg"}
    assert after_by_name["a.jpg"].id == by_name["a.jpg"].id
    assert after_by_name["b.jpg"].id == by_name["b.jpg"].id
    assert after_by_name["a.jpg"].review_status == ReviewStatus.KEEP
    assert after_by_name["b.jpg"].review_status == ReviewStatus.REJECT

    forced_again = scanner.scan_directory(
        root, workers_override=2, target_dir=root, recursive=False, force=True
    )
    assert forced_again.processed == 2
    assert forced_again.skipped_unchanged == 0


def test_ui_force_reanalyze_from_folder_tree_and_filter_bar(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    db, cache = db_and_cache
    root = tmp_path / "menu_root"
    day1 = root / "Day1"
    day2 = root / "Day2"
    for d in (root, day1, day2):
        d.mkdir(parents=True, exist_ok=True)
    save_rgb_as_jpg(make_sharp_rgb(seed=10), day1 / "d1.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=11), day2 / "d2.jpg")

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    win.open_root_folder(root)
    fp = win.folder_panel

    request_calls: list[tuple[Path, bool, bool]] = []
    scan_calls: list[tuple[Path, bool, bool]] = []

    def fake_request_folder(root_dir, target_dir, recursive, *, force=False) -> None:
        request_calls.append((Path(target_dir), recursive, force))

    def fake_start_scan(path, *, target_dir=None, recursive=True, force=False) -> None:
        scan_calls.append((Path(target_dir or path), recursive, force))

    monkeypatch.setattr(win, "_request_folder_scan", fake_request_folder)
    monkeypatch.setattr(win, "start_scan_for_path", fake_start_scan)

    btn = win.filter_bar.btn_force_reanalyze
    assert btn is not None
    btn.trigger()
    assert request_calls[-1] == (root.resolve(), False, True)

    assert fp.select_folder_by_path(day1, emit_signal=True) is True
    qtbot.waitUntil(btn.isEnabled, timeout=2000)
    btn.trigger()
    assert request_calls[-1] == (day1.resolve(), False, True)

    win.filter_bar.set_scanning_state(active=True)
    assert btn.isEnabled() is False
    win.filter_bar.set_scanning_state(active=False)
    assert btn.isEnabled() is True

    monkeypatch.setattr(folder_tree_module, "QMenu", _FakeMenu)
    _FakeMenu.created.clear()
    fp._on_context_menu(QPoint(-1, -1))
    single_menu = _FakeMenu.created[-1]
    assert "强制重新分析当前文件夹" in single_menu.labels
    assert "强制重新分析当前文件夹（含全部子目录）" in single_menu.labels
    single_menu.trigger("强制重新分析当前文件夹")
    assert request_calls[-1] == (day1.resolve(), False, True)

    fp._on_context_menu(QPoint(-1, -1))
    single_menu = _FakeMenu.created[-1]
    single_menu.trigger("强制重新分析当前文件夹（含全部子目录）")
    assert request_calls[-1] == (day1.resolve(), True, True)

    assert len(fp.select_folders_by_paths([day1, day2])) == 2
    fp._on_context_menu(QPoint(-1, -1))
    multi_menu = _FakeMenu.created[-1]
    assert "强制重新分析选中的 2 个文件夹" in multi_menu.labels
    assert "强制重新分析选中的 2 个文件夹（含全部子目录）" in multi_menu.labels
    multi_menu.trigger("强制重新分析选中的 2 个文件夹")
    assert scan_calls[-1][1] is False
    assert scan_calls[-1][2] is True
    assert scan_calls[-1][0].name in {"Day1", "Day2"}

    fp._on_context_menu(QPoint(-1, -1))
    multi_menu = _FakeMenu.created[-1]
    multi_menu.trigger("强制重新分析选中的 2 个文件夹（含全部子目录）")
    assert scan_calls[-1][1] is True
    assert scan_calls[-1][2] is True

    btn.trigger()
    assert scan_calls[-1][1] is False
    assert scan_calls[-1][2] is True
    win.close()


def test_force_reanalyze_without_target_prompts_directory_and_status(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    db, cache = db_and_cache
    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)

    prompted: list[bool] = []
    monkeypatch.setattr(win, "_on_browse_dir", lambda: prompted.append(True))
    win.filter_bar.btn_force_reanalyze.trigger()
    assert prompted == [True]

    root = tmp_path / "status_root"
    root.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=20), root / "status.jpg")
    win.open_root_folder(root)

    win.start_scan_for_path(root, target_dir=root, recursive=False, force=True)
    assert "正在强制重新分析" in win.filter_bar.lbl_scan_status.text()
    qtbot.waitUntil(lambda: win._scan_thread is None, timeout=5000)
    win.close()
