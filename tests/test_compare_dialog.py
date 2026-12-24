"""Tests for multi-photo popup PK comparison window with pinned baseline."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelection, QItemSelectionModel

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.compare_dialog import PhotoCompareDialog
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def test_multi_select_pk_compare_dialog_baseline_pin_and_triage_sync(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "pk_shoot"
    lib.mkdir()
    for i in range(4):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=20 + i), lib / f"PK_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 4, timeout=3000)

    # Single selection -> not in PK mode
    assert win.inspector.btn_burst_compare.text() == "连拍对比 (C)"

    # Multi-select first 3 photos
    sel = QItemSelection(win.model.index(0, 0), win.model.index(2, 0))
    win.grid_view.selectionModel().select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    assert "PK 对比 (3张)" in win.inspector.btn_burst_compare.text()
    assert win.inspector.btn_burst_compare.isEnabled() is True

    # Open non-modal PK window
    dlg = win.open_photo_compare()
    assert dlg is not None
    qtbot.addWidget(dlg)
    assert len(dlg.photos) == 3

    p0, p1, p2 = dlg.photos[0].id, dlg.photos[1].id, dlg.photos[2].id
    assert dlg.baseline_id == p0
    assert dlg.candidate_id == p1
    assert dlg.filmstrip.count() == 3

    # Wait for full-res async decode on initial pair
    qtbot.waitUntil(lambda: p0 in dlg._full_res_cache and p1 in dlg._full_res_cache, timeout=5000)

    # Swap sides -> p1 left, p0 right, then swap back
    dlg.swap_sides()
    assert dlg.baseline_id == p1 and dlg.candidate_id == p0
    dlg.swap_sides()
    assert dlg.baseline_id == p0 and dlg.candidate_id == p1

    # Promote right candidate p1 to pinned baseline -> p1 becomes baseline and right advances to p2
    dlg.promote_candidate_to_baseline()
    assert dlg.baseline_id == p1
    assert dlg.candidate_id == p2

    # Pin p2 directly as baseline -> candidate switches away cleanly
    dlg.set_baseline(p2)
    assert dlg.baseline_id == p2
    assert dlg.candidate_id == p1

    # Sync zoom controls + align focus 100%
    dlg.set_zoom_all(1.0)
    assert abs(dlg.left_view.current_scale - 1.0) < 1e-3
    assert abs(dlg.right_view.current_scale - 1.0) < 1e-3
    dlg.set_zoom_all(2.0)
    assert abs(dlg.left_view.current_scale - 2.0) < 1e-3
    assert abs(dlg.right_view.current_scale - 2.0) < 1e-3
    dlg.align_focus_100()
    assert abs(dlg.left_view.current_scale - 1.0) < 1e-3
    assert abs(dlg.right_view.current_scale - 1.0) < 1e-3

    # Reject current candidate (p1) & advance -> DB + MainWindow model update live, right moves to p0
    dlg.reject_candidate_and_next()
    assert db.get_photos_by_ids([p1])[0].review_status == ReviewStatus.REJECT
    assert win.model.record_at(1).review_status == ReviewStatus.REJECT
    assert dlg.candidate_id == p0

    # Keep pinned baseline (p2), reject all remaining candidates in PK set
    dlg.keep_baseline_reject_rest()
    by_id = {r.id: r.review_status for r in db.query_photos(FilterCriteria())}
    assert by_id[p2] == ReviewStatus.KEEP
    assert by_id[p0] == ReviewStatus.REJECT
    assert by_id[p1] == ReviewStatus.REJECT
    assert len(win.db.get_rejected_photo_ids()) == 2

    dlg.close()
    assert win.close() is True


def test_compare_dialog_lock_either_side_and_switch_other_in_place(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "dual_lock"
    lib.mkdir()
    for i in range(4):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=40 + i), lib / f"DL_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    assert len(photos) == 4
    p0, p1, p2, p3 = (p.id for p in photos)

    dlg = PhotoCompareDialog(db, cache, photos)
    dlg.show()
    qtbot.addWidget(dlg)

    # Default state: left pane locked
    assert dlg.locked_side == "left"
    assert dlg.left_id == p0
    assert dlg.right_id == p1
    assert dlg.baseline_id == p0
    assert dlg.candidate_id == p1
    assert dlg.btn_left_prev.isEnabled() is False
    assert dlg.btn_left_next.isEnabled() is False
    assert dlg.btn_right_prev.isEnabled() is True
    assert dlg.btn_right_next.isEnabled() is True

    # Lock right side in-place -> NO swap of left_id / right_id!
    dlg.lock_side("right")
    assert dlg.locked_side == "right"
    assert dlg.left_id == p0
    assert dlg.right_id == p1
    assert dlg.baseline_id == p1
    assert dlg.candidate_id == p0
    assert dlg.btn_right_prev.isEnabled() is False
    assert dlg.btn_right_next.isEnabled() is False
    assert dlg.btn_left_prev.isEnabled() is True
    assert dlg.btn_left_next.isEnabled() is True
    assert "★ 已锁定" in dlg.lbl_right_header.text()
    assert "▸ 对比" in dlg.lbl_left_header.text()

    # Stepping unlocked side updates ONLY left_id; right_id remains locked
    dlg.next_candidate()
    assert dlg.right_id == p1
    assert dlg.left_id == p2
    dlg.prev_candidate()
    assert dlg.right_id == p1
    assert dlg.left_id == p0

    # Clicking filmstrip item switches ONLY left_id while right is locked
    dlg._on_film_clicked(dlg.filmstrip.item(3))
    assert dlg.right_id == p1
    assert dlg.left_id == p3

    # Toggle lock back to left in-place -> positions unchanged
    dlg.toggle_lock_side()
    assert dlg.locked_side == "left"
    assert dlg.left_id == p3
    assert dlg.right_id == p1
    dlg.next_candidate()
    assert dlg.left_id == p3
    assert dlg.right_id == p2

    # Switch back to right locked, test reject_candidate_and_next() and keep_baseline_reject_rest()
    dlg.lock_side("right")
    assert dlg.right_id == p2
    assert dlg.left_id == p3
    dlg.reject_candidate_and_next()
    assert db.get_photos_by_ids([p3])[0].review_status == ReviewStatus.REJECT
    assert dlg.right_id == p2
    assert dlg.left_id == p0

    dlg.keep_baseline_reject_rest()
    by_id = {r.id: r.review_status for r in db.query_photos(FilterCriteria())}
    assert by_id[p2] == ReviewStatus.KEEP
    assert by_id[p0] == ReviewStatus.REJECT
    assert by_id[p1] == ReviewStatus.REJECT
    assert by_id[p3] == ReviewStatus.REJECT

    dlg.close()


def test_burst_compare_entry_opens_dual_lock_dialog_with_all_burst_photos(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "burst_5"
    lib.mkdir()
    for i in range(5):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=60 + i), lib / f"BR_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    assert len(photos) == 5

    # Assign all 5 photos to a single burst group with index 2 marked as is_burst_best
    burst_id = 777
    best_photo = photos[2]
    with db._lock:
        db._conn.execute(
            "UPDATE photos SET burst_group_id = ?, is_burst_best = 0",
            (burst_id,),
        )
        db._conn.execute(
            "UPDATE photos SET is_burst_best = 1 WHERE id = ?",
            (best_photo.id,),
        )
        db._conn.commit()

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 5, timeout=3000)

    # Non-existent / single-photo burst returns None safely
    assert win.open_burst_compare(999999) is None

    # Opening burst compare loads all 5 photos (> 4) and locks is_burst_best by default
    dlg = win.open_burst_compare(burst_id)
    assert isinstance(dlg, PhotoCompareDialog)
    qtbot.addWidget(dlg)
    assert len(dlg.photos) == 5
    assert dlg.filmstrip.count() == 5
    assert dlg.locked_side == "left"
    assert dlg.baseline_id == best_photo.id
    assert f"#{burst_id}" in dlg.windowTitle()
    assert "5 张" in dlg.windowTitle()

    # Status changes sync back to MainWindow.model and DB
    dlg.keep_baseline_reject_rest()
    by_id = {r.id: r.review_status for r in db.query_photos(FilterCriteria())}
    assert by_id[best_photo.id] == ReviewStatus.KEEP
    for p in photos:
        if p.id != best_photo.id:
            assert by_id[p.id] == ReviewStatus.REJECT

    for row in range(win.model.rowCount()):
        rec = win.model.record_at(row)
        expected = ReviewStatus.KEEP if rec.id == best_photo.id else ReviewStatus.REJECT
        assert rec.review_status == expected

    dlg.close()
    assert win.close() is True
