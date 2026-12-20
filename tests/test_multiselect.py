"""Tests for Shift / Cmd(Ctrl) photo multi-selection and multi-folder batch analysis."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.main_window import MainWindow, deduplicate_scan_folders
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def _click_grid_row(grid, row: int, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> None:
    idx = grid.model().index(row, 0)
    grid.scrollTo(idx)
    rect = grid.visualRect(idx)
    pos = QPointF(rect.center())
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pos,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        modifiers,
    )
    grid.mousePressEvent(ev)


def _selected_rows(grid) -> set[int]:
    return {idx.row() for idx in grid.selectionModel().selectedIndexes()}


def _empty_viewport_point(grid) -> QPointF:
    viewport = grid.viewport()
    for x in range(viewport.width() - 4, 4, -19):
        for y in range(viewport.height() - 4, 4, -19):
            pos = QPointF(x, y)
            if not grid.indexAt(pos.toPoint()).isValid():
                return pos
    raise AssertionError("viewport has no empty point to click")


def _grid_mouse_event(
    kind: QMouseEvent.Type,
    pos: QPointF,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> QMouseEvent:
    return QMouseEvent(kind, pos, pos, button, buttons, modifiers)


def test_photo_grid_shift_range_and_cmd_ctrl_toggle_selection(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "grid_multi"
    lib.mkdir()
    for i in range(6):
        save_rgb_as_jpg(make_sharp_rgb(w=400, h=300, seed=10 + i), lib / f"IMG_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1200, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 6, timeout=3000)

    # 1. Plain click row 1 -> only row 1 selected
    _click_grid_row(win.grid_view, 1)
    assert _selected_rows(win.grid_view) == {1}

    # 2. Shift + Click row 4 -> contiguous linear range {1, 2, 3, 4}
    _click_grid_row(win.grid_view, 4, Qt.KeyboardModifier.ShiftModifier)
    assert _selected_rows(win.grid_view) == {1, 2, 3, 4}
    assert "已选中 4 张" in win.statusBar().currentMessage()

    # 3. Cmd/Ctrl + Click row 2 -> toggles row 2 off -> {1, 3, 4}
    _click_grid_row(win.grid_view, 2, Qt.KeyboardModifier.ControlModifier)
    assert _selected_rows(win.grid_view) == {1, 3, 4}

    # 4. Cmd/Ctrl + Click row 5 -> toggles row 5 on -> {1, 3, 4, 5}
    _click_grid_row(win.grid_view, 5, Qt.KeyboardModifier.ControlModifier)
    assert _selected_rows(win.grid_view) == {1, 3, 4, 5}

    # 5. Shift + Click back to row 3 from new anchor 5 -> {3, 4, 5}
    _click_grid_row(win.grid_view, 3, Qt.KeyboardModifier.ShiftModifier)
    assert _selected_rows(win.grid_view) == {3, 4, 5}

    # 6. Inspector action button marks ALL selected photos
    win.inspector.btn_keep.click()
    kept = [r for r in (win.model.record_at(i) for i in range(6)) if r and r.review_status == ReviewStatus.KEEP]
    assert len(kept) == 3

    # 7. Shift + Arrow keys extend linear selection from anchor
    _click_grid_row(win.grid_view, 0)
    QTest.keyClick(win.grid_view, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(win.grid_view, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert _selected_rows(win.grid_view) == {0, 1, 2}

    # 8. Mark selected via shortcut helper marks all 3 as REJECT
    win._mark_selected(ReviewStatus.REJECT)
    assert len(db.get_rejected_photo_ids()) == 3

    # 9. Cmd/Ctrl + A selects all 6 photos
    QTest.keyClick(win.grid_view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert _selected_rows(win.grid_view) == {0, 1, 2, 3, 4, 5}

    assert win.close() is True


def test_multi_folder_selection_batch_analysis_and_deduplication(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    root = tmp_path / "batch_root"
    day1 = root / "Day1"
    day2 = root / "Day2"
    day3 = root / "Day3"
    day1_sub = day1 / "Selects"
    for d in (root, day1, day2, day3, day1_sub):
        d.mkdir(parents=True, exist_ok=True)

    save_rgb_as_jpg(make_sharp_rgb(seed=1), day1 / "d1.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=2), day2 / "d2.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=3), day3 / "d3.jpg")
    save_rgb_as_jpg(make_sharp_rgb(seed=4), day1_sub / "d1_sub.jpg")

    # Verify recursive folder deduplication helper
    assert deduplicate_scan_folders([day1, day1_sub, day3, day1], recursive=True) == [
        day1.resolve(),
        day3.resolve(),
    ]
    assert deduplicate_scan_folders([day1, day1_sub, day1], recursive=False) == [
        day1.resolve(),
        day1_sub.resolve(),
    ]

    win = MainWindow(db=db_and_cache[0], thumb_cache=db_and_cache[1])
    win.show()
    qtbot.addWidget(win)
    fp = win.folder_panel

    win.open_root_folder(root)
    assert fp.btn_batch_analyze.isEnabled() is False

    # Select Day1 & Day3 together -> no auto-scan triggered mid-selection, button shows (2个)
    selected = fp.select_folders_by_paths([day1, day3])
    assert {p.name for p in selected} == {"Day1", "Day3"}
    assert win._scan_thread is None
    assert "批量分析选中 (2个)" in fp.btn_batch_analyze.text()
    assert fp.btn_batch_analyze.isEnabled() is True

    # Click batch analyze -> both Day1 & Day3 analyzed sequentially, Day2 remains untouched
    fp.btn_batch_analyze.click()
    qtbot.waitUntil(lambda: win._scan_thread is None and not win._scan_queue, timeout=8000)

    assert fp.folder_status(day1) == "partial"  # day1 has unanalyzed child day1_sub
    assert fp.folder_status(day3) == "full"
    assert fp.folder_status(day2) == "none"
    assert fp.folder_status(root) == "partial"

    # Center grid displays combined photos from Day1 & Day3
    filenames = {win.model.record_at(i).filename for i in range(win.model.rowCount())}
    assert filenames == {"d1.jpg", "d3.jpg"}
    assert "批量分析完成" in win.filter_bar.lbl_scan_status.text()

    assert win.close() is True


def _show_grid_window(qtbot, db: PhotoDatabase, cache: ThumbCache, tmp_path: Path) -> MainWindow:
    lib = tmp_path / "grid_empty_click"
    lib.mkdir()
    for i in range(6):
        save_rgb_as_jpg(make_sharp_rgb(w=400, h=300, seed=40 + i), lib / f"IMG_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1200, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 6, timeout=3000)
    return win


def test_empty_gutter_click_does_not_start_rubber_band_selection(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    win = _show_grid_window(qtbot, db_and_cache[0], db_and_cache[1], tmp_path)
    grid = win.grid_view

    # Start from a known single selection.
    _click_grid_row(grid, 1)
    assert _selected_rows(grid) == {1}

    # Pressing the gutter between cards clears the selection instead of arming
    # the rubber band.
    empty = _empty_viewport_point(grid)
    grid.mousePressEvent(_grid_mouse_event(QMouseEvent.Type.MouseButtonPress, empty))
    assert _selected_rows(grid) == set()

    # A drag originating from that empty press must not box-select any cards.
    card_center = QPointF(grid.visualRect(grid.model().index(0, 0)).center())
    grid.mouseMoveEvent(
        _grid_mouse_event(
            QMouseEvent.Type.MouseMove,
            card_center,
            button=Qt.MouseButton.NoButton,
        )
    )
    assert _selected_rows(grid) == set()

    # Normal card clicks still select exactly one photo.
    _click_grid_row(grid, 4)
    assert _selected_rows(grid) == {4}

    # Cmd/Ctrl + empty click keeps the existing selection.
    empty = _empty_viewport_point(grid)
    grid.mousePressEvent(
        _grid_mouse_event(
            QMouseEvent.Type.MouseButtonPress,
            empty,
            Qt.KeyboardModifier.ControlModifier,
        )
    )
    assert _selected_rows(grid) == {4}

    assert win.close() is True
