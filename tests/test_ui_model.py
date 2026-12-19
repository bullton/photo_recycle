"""Headless PySide6 UI tests covering MainWindow, PhotoListModel, BurstCompareDialog, and DeleteConfirmDialog."""

from __future__ import annotations

from pathlib import Path

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.burst_compare import BurstCompareDialog
from photo_recycle.ui.delete_dialog import DeleteConfirmDialog, QuarantineManagerDialog
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_blurred_rgb, make_sharp_rgb, save_rgb_as_jpg


def test_mainwindow_triage_burst_and_delete_dialog(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "pics"
    lib.mkdir()

    p1 = save_rgb_as_jpg(make_sharp_rgb(seed=5), lib / "IMG_01.jpg")
    # Use a distinct dark/different scene for IMG_02 so it doesn't burst-cluster with IMG_01/IMG_03
    _p2 = save_rgb_as_jpg(make_blurred_rgb(seed=99), lib / "IMG_02.jpg")
    # Also create a duplicate to form a burst group with IMG_01
    _p3 = save_rgb_as_jpg(make_sharp_rgb(seed=5), lib / "IMG_03.jpg")
    (lib / "IMG_01.xmp").write_text("<xmp/>")

    scanner = PhotoScanner(db, cache, QualityThresholds())
    scanner.scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    assert win.model.rowCount() == 3

    # Mark first selected item as reject via MainWindow helper
    first_rec = win.model.record_at(0)
    assert first_rec is not None
    win._mark_selected(ReviewStatus.REJECT)
    assert len(db.get_rejected_photo_ids()) == 1

    # Filter to reject category
    win.filter_bar.select_category("reject")
    assert win.model.rowCount() == 1

    # Test BurstCompareDialog on the duplicate group
    win.filter_bar.select_category("all")
    burst_rec = next((win.model.record_at(i) for i in range(win.model.rowCount()) if win.model.record_at(i).burst_group_id is not None), None)
    assert burst_rec is not None and burst_rec.burst_group_id is not None
    burst_dlg = BurstCompareDialog(db, cache, burst_rec.burst_group_id, win)
    qtbot.addWidget(burst_dlg)
    assert len(burst_dlg.photos) == 2

    # Test DeleteConfirmDialog manifest build
    rej_ids = db.get_rejected_photo_ids()
    del_dlg = DeleteConfirmDialog(db, rej_ids, win)
    qtbot.addWidget(del_dlg)
    assert del_dlg.plan is not None
    assert del_dlg.plan.primary_count == 1

    # Test QuarantineManagerDialog instantiation
    q_dlg = QuarantineManagerDialog(db, parent=win)
    qtbot.addWidget(q_dlg)
    assert p1.exists()

    # Test positive-culling ("cleanup non-kept"): mark first_rec KEEP, verify remaining 2 are non-kept
    win._on_inspector_mark(first_rec.id, str(ReviewStatus.KEEP))
    assert "清理所有非保留 (2)" in win.filter_bar.btn_cleanup_non_kept.text()
    assert win.filter_bar.btn_cleanup_non_kept.isEnabled()
    non_kept_ids = db.get_non_kept_photo_ids()
    assert len(non_kept_ids) == 2
    assert first_rec.id not in non_kept_ids
    non_kept_dlg = DeleteConfirmDialog(db, non_kept_ids, win, title="确认清理非保留照片")
    qtbot.addWidget(non_kept_dlg)
    assert non_kept_dlg.plan is not None
    assert non_kept_dlg.plan.primary_count == 2
    assert win.filter_bar.btn_mark_dng_keep.text() == "保留全部 DNG"

    # Execute quarantine async via QThread inside DeleteConfirmDialog
    del_dlg.radio_quarantine.setChecked(True)
    del_dlg._on_execute()
    qtbot.waitUntil(lambda: del_dlg.result is not None, timeout=5000)
    assert del_dlg.result.succeeded_files >= 1
    assert del_dlg.progress_bar.value() == del_dlg.progress_bar.maximum()
    assert "成功:" in del_dlg.lbl_progress_stats.text()

    # Verify numbering & position display in tooltip, inspector title, and status bar
    from PySide6.QtCore import Qt

    win.refresh_grid()
    idx0 = win.model.index(0, 0)
    idx1 = win.model.index(1, 0)
    assert "第 1 / 2 张" in str(win.model.data(idx0, Qt.ItemDataRole.ToolTipRole))
    assert "[1/2]" in win.inspector.lbl_title.text()
    assert "第 1 / 2 张" in win.statusBar().currentMessage()

    win.grid_view.setCurrentIndex(idx1)
    assert "[2/2]" in win.inspector.lbl_title.text()
    assert "第 2 / 2 张" in win.statusBar().currentMessage()

    # Clean shutdown right after switching photos must exit promptly without hanging
    assert win.close() is True


def test_dual_preview_focus_crop_and_folded_toolbar(
    qtbot,
    monkeypatch,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    from PySide6.QtWidgets import QMessageBox

    db, cache = db_and_cache
    lib = tmp_path / "focus_and_toolbar"
    lib.mkdir()

    # Large 1200x900 photo with blurred canvas and a sharp textured subject near (0.25, 0.25)
    bg = make_blurred_rgb(w=1200, h=900, seed=12).copy()
    fg = make_sharp_rgb(w=1200, h=900, seed=42)
    bg[135:315, 180:420] = fg[135:315, 180:420]
    save_rgb_as_jpg(bg, lib / "SUBJECT_TOP_LEFT.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1360, 860)
    win.show()
    qtbot.addWidget(win)
    assert win.model.rowCount() == 1

    # 1. Verify folded FilterBar initial state & toggles
    assert win.filter_bar.threshold_panel.isVisible() is False
    assert win.filter_bar.btn_pause.isVisible() is False
    assert win.filter_bar.btn_cancel.isVisible() is False

    win.filter_bar.btn_toggle_sliders.click()
    assert win.filter_bar.threshold_panel.isVisible() is True
    assert "▴" in win.filter_bar.btn_toggle_sliders.text()
    win.filter_bar.btn_toggle_sliders.click()
    assert win.filter_bar.threshold_panel.isVisible() is False

    win.filter_bar.set_scanning_state(True)
    assert win.filter_bar.btn_pause.isVisible() is True
    assert win.filter_bar.btn_cancel.isVisible() is True
    win.filter_bar.set_scanning_state(False)
    assert win.filter_bar.btn_pause.isVisible() is False
    assert win.filter_bar.btn_cancel.isVisible() is False

    win.filter_bar.select_category("blurry")
    assert win.filter_bar.btn_sub_category.isChecked() is True
    assert "失焦模糊" in win.filter_bar.btn_sub_category.text()
    win.filter_bar.select_category("all")
    assert win.filter_bar.btn_sub_category.isChecked() is False
    assert win.filter_bar.btn_sub_category.text() == "细分类 ▾"

    # Trigger folded DNG keep action signal cleanly without blocking on modal QMessageBox
    info_calls: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda _parent, title, _text, *_a, **_kw: info_calls.append(title) or QMessageBox.StandardButton.Ok,
    )
    dng_signals: list[bool] = []
    win.filter_bar.mark_dng_keep.connect(lambda: dng_signals.append(True))
    win.filter_bar.btn_mark_dng_keep.trigger()
    assert dng_signals == [True]
    assert info_calls == ["DNG 一键保留"]

    # 2. Verify dedicated 100% focus crop box loads at 1.0x centered near detected focus point
    qtbot.waitUntil(lambda: win.inspector._full_res_loaded_for_id is not None, timeout=5000)
    assert abs(win.inspector.loupe_100.current_scale - 1.0) < 1e-3
    fx, fy = win.inspector._auto_focus_norm
    assert abs(fx - 0.25) <= 0.16
    assert abs(fy - 0.25) <= 0.16
    assert win.inspector.loupe._reticle.isVisible() is True

    # Clicking/selecting a focus point on upper preview updates lower 100% focus box
    win.inspector.loupe.focus_point_selected.emit(0.75, 0.70)
    assert win.inspector._user_moved_focus is True
    cx, cy = win.inspector.loupe_100.focus_norm
    assert abs(cx - 0.75) < 0.08
    assert abs(cy - 0.70) < 0.08

    # Reset focus returns to auto focus point
    win.inspector.btn_reset_focus.click()
    assert win.inspector._user_moved_focus is False
    rx, ry = win.inspector.loupe_100.focus_norm
    assert abs(rx - fx) < 0.08
    assert abs(ry - fy) < 0.08

    # Default is 100%, verify 50% / 100% / 200% presets and Space toggle
    assert win.inspector.btn_zoom_100.isChecked() is True
    assert win.inspector.btn_zoom_50.isChecked() is False
    assert win.inspector.btn_zoom_200.isChecked() is False

    win.inspector.btn_zoom_50.click()
    assert abs(win.inspector.loupe_100.current_scale - 0.5) < 1e-3
    assert win.inspector.btn_zoom_50.isChecked() is True
    assert win.inspector.btn_zoom_100.isChecked() is False

    win.inspector.btn_zoom_200.click()
    assert abs(win.inspector.loupe_100.current_scale - 2.0) < 1e-3
    assert win.inspector.btn_zoom_200.isChecked() is True

    win.inspector.btn_zoom_100.click()
    assert abs(win.inspector.loupe_100.current_scale - 1.0) < 1e-3
    assert win.inspector.btn_zoom_100.isChecked() is True

    win.inspector.toggle_100_percent_zoom()
    assert abs(win.inspector.loupe_100.current_scale - 2.0) < 1e-3
    assert win.inspector.btn_zoom_200.isChecked() is True
    win.inspector.toggle_100_percent_zoom()
    assert abs(win.inspector.loupe_100.current_scale - 1.0) < 1e-3
    assert win.inspector.btn_zoom_100.isChecked() is True

    # Collapse/expand bottom info dock
    expanded_h = win.inspector.info_tabs.height()
    win.inspector.btn_toggle_info.setChecked(True)
    win.inspector._on_toggle_info(True)
    collapsed_h = win.inspector.info_tabs.maximumHeight()
    assert collapsed_h < expanded_h
    assert "展开" in win.inspector.btn_toggle_info.text()
    win.inspector.btn_toggle_info.setChecked(False)
    win.inspector._on_toggle_info(False)
    assert win.inspector.info_tabs.maximumHeight() > collapsed_h

    assert win.close() is True
