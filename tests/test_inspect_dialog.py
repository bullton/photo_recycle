"""Tests for standalone PhotoInspectDialog opened by double-clicking photos in MainWindow."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.inspect_dialog import LAYOUT_MODE_LABELS, PhotoInspectDialog
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def _seed_library(
    db: PhotoDatabase,
    cache: ThumbCache,
    lib_dir: Path,
    count: int = 4,
    *,
    w: int = 640,
    h: int = 480,
) -> None:
    lib_dir.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        save_rgb_as_jpg(make_sharp_rgb(w=w, h=h, seed=50 + i), lib_dir / f"INSP_{i:02d}.jpg")
    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib_dir, workers_override=2)


def test_double_click_opens_and_reuses_photo_inspect_dialog(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    _seed_library(db, cache, tmp_path / "insp_reuse", count=4)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 4, timeout=3000)

    # Double-clicking empty gutter area must NOT open PhotoInspectDialog
    empty_pos = QPoint(win.grid_view.viewport().width() - 4, win.grid_view.viewport().height() - 4)
    assert not win.grid_view.indexAt(empty_pos).isValid()
    qtbot.mouseDClick(win.grid_view.viewport(), Qt.MouseButton.LeftButton, pos=empty_pos)
    assert win._inspect_dialog is None

    # Real mouse double-click on card 0 opens standalone non-modal PhotoInspectDialog on row 0
    idx0 = win.model.index(0, 0)
    card0_center = win.grid_view.visualRect(idx0).center()
    qtbot.mouseDClick(win.grid_view.viewport(), Qt.MouseButton.LeftButton, pos=card0_center)
    dlg = win._inspect_dialog
    assert isinstance(dlg, PhotoInspectDialog)
    assert dlg.isModal() is False
    assert dlg.isVisible() is True
    assert dlg.current_record is not None
    assert dlg.current_record.id == win.model.record_at(0).id

    # Real mouse double-click on card 2 reuses the exact same dialog instance and switches photo
    idx2 = win.model.index(2, 0)
    card2_center = win.grid_view.visualRect(idx2).center()
    qtbot.mouseDClick(win.grid_view.viewport(), Qt.MouseButton.LeftButton, pos=card2_center)
    assert win._inspect_dialog is dlg
    assert dlg.current_record is not None
    assert dlg.current_record.id == win.model.record_at(2).id

    dlg.close()
    assert win.close() is True


def test_inspect_dialog_layout_modes_and_state_preservation(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    _seed_library(db, cache, tmp_path / "insp_layouts", count=3, w=1600, h=1200)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 3, timeout=3000)

    assert len(LAYOUT_MODE_LABELS) == 4

    dlg = win.open_photo_inspect(0)
    assert dlg is not None
    qtbot.addWidget(dlg)

    # Wait for initial full-res decode to finish
    qtbot.waitUntil(lambda: dlg._full_res_pixmap is not None, timeout=5000)
    qtbot.wait(30)

    # Default layout: focus_dominant with focus_box significantly wider than nav_box
    assert dlg.layout_mode == "focus_dominant"
    assert dlg.focus_box.isVisible() is True
    assert dlg.nav_box.isVisible() is True
    assert dlg.quality_box.isVisible() is True
    assert dlg.exif_box.isVisible() is True
    assert dlg.focus_box.width() > dlg.nav_box.width() * 1.8

    # Side pane uses a vertical draggable QSplitter connecting nav / quality / exif
    splitters_fd = dlg.active_splitters
    assert "main" in splitters_fd
    assert "side" in splitters_fd
    assert splitters_fd["side"].orientation() == Qt.Orientation.Vertical
    assert splitters_fd["side"].count() == 3

    # Set custom zoom scale and focus point before switching layouts
    dlg.loupe_100.set_zoom_scale(2.0)
    dlg._on_loupe_point_selected(0.32, 0.68)
    expected_scale = dlg.loupe_100.current_scale
    expected_focus = dlg.loupe_100.focus_norm

    # Customize focus_dominant splitter sizes programmatically
    custom_fd_main = [700, 560]
    custom_fd_side = [200, 260, 260]
    splitters_fd["main"].setSizes(custom_fd_main)
    splitters_fd["side"].setSizes(custom_fd_side)
    qtbot.wait(20)

    # Wrap _dispatch_full_res_task to prove layout switching NEVER re-triggers full-res decode
    with patch.object(dlg, "_dispatch_full_res_task", wraps=dlg._dispatch_full_res_task) as spy_decode:
        # Switch to equal_split: 3 draggable splitters ('main', 'top', 'bottom'), nav & focus ~equal width
        dlg.set_layout_mode("equal_split")
        qtbot.wait(30)
        assert dlg.layout_mode == "equal_split"
        splitters_eq = dlg.active_splitters
        assert {"main", "top", "bottom"}.issubset(splitters_eq.keys())
        assert splitters_eq["main"].orientation() == Qt.Orientation.Vertical
        assert splitters_eq["top"].orientation() == Qt.Orientation.Horizontal
        assert splitters_eq["bottom"].orientation() == Qt.Orientation.Horizontal
        assert abs(dlg.nav_box.width() - dlg.focus_box.width()) <= 40

        # Switch to top_bottom: nav above focus
        dlg.set_layout_mode("top_bottom")
        qtbot.wait(30)
        assert dlg.layout_mode == "top_bottom"
        assert {"main", "left", "right"}.issubset(dlg.active_splitters.keys())
        assert dlg.nav_box.height() < dlg.focus_box.height()

        # Switch to focus_only: quality & exif hidden
        dlg.set_layout_mode("focus_only")
        qtbot.wait(30)
        assert dlg.layout_mode == "focus_only"
        assert dlg.quality_box.isVisible() is False
        assert dlg.exif_box.isVisible() is False
        assert dlg.focus_box.width() > dlg.nav_box.width() * 2.0

        # Switch back to focus_dominant -> custom sizes restored!
        dlg.set_layout_mode("focus_dominant")
        qtbot.wait(30)
        saved_after = dlg.get_saved_layout_sizes()
        assert "focus_dominant" in saved_after
        assert abs(dlg.active_splitters["main"].sizes()[0] - custom_fd_main[0]) <= 20
        assert abs(dlg.active_splitters["main"].sizes()[1] - custom_fd_main[1]) <= 20

        # Zero extra full-res decode tasks triggered across all layout switches
        assert spy_decode.call_count == 0

    # Zoom scale and focus point preserved across all layout switches
    assert abs(dlg.loupe_100.current_scale - expected_scale) < 1e-3
    assert abs(dlg.loupe_100.focus_norm[0] - expected_focus[0]) < 0.05
    assert abs(dlg.loupe_100.focus_norm[1] - expected_focus[1]) < 0.05

    # Reset sizes restores default proportions (focus_dominant: 76:24)
    dlg.reset_layout_sizes()
    qtbot.wait(30)
    assert "focus_dominant" not in dlg.get_saved_layout_sizes()
    assert dlg.focus_box.width() > dlg.nav_box.width() * 2.0

    # Switch to top_bottom, customize, close, and reopen -> remembers layout & custom sizes!
    dlg.set_layout_mode("top_bottom")
    qtbot.wait(20)
    custom_tb_main = [860, 400]
    dlg.active_splitters["main"].setSizes(custom_tb_main)
    dlg.close()

    dlg2 = win.open_photo_inspect(0)
    assert dlg2 is not None
    assert dlg2 is not dlg
    qtbot.addWidget(dlg2)
    qtbot.wait(30)
    assert dlg2.layout_mode == "top_bottom"
    assert abs(dlg2.active_splitters["main"].sizes()[0] - custom_tb_main[0]) <= 25

    dlg2.close()
    assert win.close() is True


def test_inspect_dialog_navigation_triage_sync_and_cancel_loads(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    _seed_library(db, cache, tmp_path / "insp_sync", count=3)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 3, timeout=3000)

    r0 = win.model.record_at(0)
    r1 = win.model.record_at(1)
    r2 = win.model.record_at(2)
    assert r0 is not None and r1 is not None and r2 is not None

    # Pre-set DB statuses before opening dialog
    db.set_review_status([r0.id], ReviewStatus.KEEP)
    db.set_review_status([r1.id], ReviewStatus.REJECT)
    win.refresh_grid()

    dlg = win.open_photo_inspect(0)
    assert dlg is not None
    qtbot.addWidget(dlg)

    # Pre-existing KEEP status preserved on load
    assert dlg.current_record is not None
    assert dlg.current_record.review_status == ReviewStatus.KEEP
    assert "已保留" in dlg.lbl_status.text()

    # Boundary check at index 0
    assert dlg.prev_photo() is False
    assert dlg.current_index == 0

    # Navigate forward to r1 (pre-existing REJECT)
    assert dlg.next_photo() is True
    assert dlg.current_index == 1
    assert dlg.current_record.id == r1.id
    assert dlg.current_record.review_status == ReviewStatus.REJECT
    assert "待删" in dlg.lbl_status.text()

    # Triage r1 -> KEEP inside dialog syncs DB & MainWindow.model live
    dlg._emit_mark(ReviewStatus.KEEP)
    assert db.get_photos_by_ids([r1.id])[0].review_status == ReviewStatus.KEEP
    assert win.model.record_at(1).review_status == ReviewStatus.KEEP
    assert "已保留" in dlg.lbl_status.text()

    # Navigate forward to r2 and mark REJECT, then UNREVIEWED
    assert dlg.next_photo() is True
    assert dlg.current_index == 2
    assert dlg.next_photo() is False  # Boundary check at last item
    assert dlg.current_index == 2

    dlg._emit_mark(ReviewStatus.REJECT)
    assert db.get_photos_by_ids([r2.id])[0].review_status == ReviewStatus.REJECT
    assert win.model.record_at(2).review_status == ReviewStatus.REJECT

    dlg._emit_mark(ReviewStatus.UNREVIEWED)
    assert db.get_photos_by_ids([r2.id])[0].review_status == ReviewStatus.UNREVIEWED
    assert win.model.record_at(2).review_status == ReviewStatus.UNREVIEWED

    # Reverse sync: MainWindow marks r2 REJECT -> dialog refreshes badge
    db.set_review_status([r2.id], ReviewStatus.REJECT)
    win.refresh_grid()
    assert dlg.current_record.review_status == ReviewStatus.REJECT
    assert "待删" in dlg.lbl_status.text()

    # cancel_pending_loads() cleanly stops timer & increments req_id
    prev_req = dlg._req_id
    dlg.cancel_pending_loads()
    assert dlg._full_res_timer.isActive() is False
    assert dlg._req_id > prev_req

    # reject() / Esc path cleanly snapshots custom layout sizes, shuts down threads, and clears handle
    custom_main = [840, 420]
    dlg.active_splitters["main"].setSizes(custom_main)
    dlg.reject()
    assert dlg._shutdown_event.is_set() is True
    assert dlg._full_res_timer.isActive() is False
    assert win._inspect_dialog is None
    assert win._inspect_layout_sizes.get(dlg.layout_mode, {}).get("main") is not None
    assert win.close() is True


def test_inspect_dialog_compare_button_switches_to_pk_mode_with_next_photo(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    from photo_recycle.ui.compare_dialog import PhotoCompareDialog

    db, cache = db_and_cache
    _seed_library(db, cache, tmp_path / "insp_to_pk", count=4)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 4, timeout=3000)

    r0, r1, r2, r3 = (win.model.record_at(i) for i in range(4))

    # 1. Inspect photo at index 1 -> clicking "对比 PK (C)" switches to PK compare with r1 locked & r2 (next) on right
    insp = win.open_photo_inspect(1)
    assert isinstance(insp, PhotoInspectDialog)
    qtbot.addWidget(insp)
    assert insp.btn_compare.isEnabled() is True
    assert "对比 PK" in insp.btn_compare.text()

    qtbot.mouseClick(insp.btn_compare, Qt.MouseButton.LeftButton)
    assert win._inspect_dialog is None
    cmp_dlg = win._compare_dialog
    assert isinstance(cmp_dlg, PhotoCompareDialog)
    assert cmp_dlg.isVisible() is True
    assert cmp_dlg.locked_side == "left"
    assert cmp_dlg.left_id == r1.id
    assert cmp_dlg.right_id == r2.id
    cmp_dlg.close()

    # 2. Inspecting the LAST photo (r3) -> switching to PK mode locks r3 and falls back to previous photo r2
    insp_last = win.open_photo_inspect(3)
    assert isinstance(insp_last, PhotoInspectDialog)
    qtbot.addWidget(insp_last)
    insp_last._emit_compare_pk()
    assert win._inspect_dialog is None
    cmp_last = win._compare_dialog
    assert isinstance(cmp_last, PhotoCompareDialog)
    assert cmp_last.left_id == r3.id
    assert cmp_last.right_id == r2.id
    cmp_last.close()

    # 3. Single-photo dialog disables the compare button cleanly
    solo = PhotoInspectDialog(db, cache, [r0], current_photo_id=r0.id)
    qtbot.addWidget(solo)
    assert solo.btn_compare.isEnabled() is False
    solo.close()

    assert win.close() is True
