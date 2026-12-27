"""Tests for multi-photo popup PK comparison window with dual-side lock & monotonic progress."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt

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

    # Single selection -> not in PK mode, still enabled for list compare
    assert win.inspector.btn_burst_compare.text() == "连拍对比 (C)"
    assert win.inspector.btn_burst_compare.isEnabled() is True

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

    # Promote right candidate p1 via backward-compatible method -> p1 locked, p0 auto-rejected, left advances to p2
    dlg.promote_candidate_to_baseline()
    assert dlg.baseline_id == p1
    assert dlg.candidate_id == p2
    assert db.get_photos_by_ids([p0])[0].review_status == ReviewStatus.REJECT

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

    # Reject current candidate (p1) at end of monotonic frontier -> DB + MainWindow model update live, no wrap-around
    dlg.reject_candidate_and_next()
    assert db.get_photos_by_ids([p1])[0].review_status == ReviewStatus.REJECT
    assert win.model.record_at(1).review_status == ReviewStatus.REJECT
    assert dlg.candidate_id == p1
    assert dlg.has_next_candidate() is False

    # Keep pinned baseline (p2), reject all remaining candidates in PK set
    dlg.keep_baseline_reject_rest()
    by_id = {r.id: r.review_status for r in db.query_photos(FilterCriteria())}
    assert by_id[p2] == ReviewStatus.KEEP
    assert by_id[p0] == ReviewStatus.REJECT
    assert by_id[p1] == ReviewStatus.REJECT
    assert len(win.db.get_rejected_photo_ids()) == 2

    dlg.close()
    assert win.close() is True


def test_compare_dialog_monotonic_progress_no_loop_and_auto_reject_on_lock_switch(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "mono_6"
    lib.mkdir()
    for i in range(6):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=100 + i), lib / f"MN_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    assert len(photos) == 6
    p0, p1, p2, p3, p4, p5 = (p.id for p in photos)

    dlg = PhotoCompareDialog(db, cache, photos)
    dlg.show()
    qtbot.addWidget(dlg)

    # Redundant "设为基线 (S)" button is removed from UI
    assert not hasattr(dlg, "btn_promote_baseline")
    assert "设为基线" not in dlg.right_card.toolTip()
    assert "其余 5 张待删" in dlg.btn_keep_only_baseline.text()

    # Initial state: left=p0 (locked), right=p1, progress_idx=1
    assert dlg.locked_side == "left"
    assert dlg.btn_left_keep.text() == "保留 [键1]"
    assert dlg.btn_right_keep.text() == "保留 [键2]"
    assert dlg.left_id == p0
    assert dlg.right_id == p1
    assert dlg.progress_index == 1
    assert dlg.has_prev_candidate() is False
    assert dlg.has_next_candidate() is True
    assert dlg.btn_left_prev.isEnabled() is False
    assert dlg.btn_left_next.isEnabled() is False
    assert dlg.btn_right_prev.isEnabled() is False
    assert dlg.btn_right_next.isEnabled() is True

    # Clicking already-locked button keeps checked state (REV-19 D-1)
    qtbot.mouseClick(dlg.btn_left_lock, Qt.MouseButton.LeftButton)
    assert dlg.locked_side == "left"
    assert dlg.btn_left_lock.isChecked() is True
    assert dlg.btn_right_lock.isChecked() is False

    # Step forward monotonically: p1 -> p2 -> p3
    assert dlg.next_candidate() is True
    assert dlg.right_id == p2
    assert dlg.progress_index == 2
    assert dlg.next_candidate() is True
    assert dlg.right_id == p3
    assert dlg.progress_index == 3

    # Switch lock to right (p3): unkept previous locked photo (p0) auto-marks REJECT
    qtbot.mouseClick(dlg.btn_right_lock, Qt.MouseButton.LeftButton)
    assert dlg.locked_side == "right"
    assert dlg.btn_left_keep.text() == "保留 [键1]"
    assert dlg.btn_right_keep.text() == "保留 [键2]"
    assert dlg.right_id == p3
    assert dlg.left_id == p0
    assert dlg.btn_right_lock.isChecked() is True
    assert dlg.btn_left_lock.isChecked() is False
    assert db.get_photos_by_ids([p0])[0].review_status == ReviewStatus.REJECT

    # Next after lock switch jumps to p4 (NOT backwards to p1!)
    assert dlg.next_candidate() is True
    assert dlg.left_id == p4
    assert dlg.right_id == p3
    assert dlg.progress_index == 4

    # Clicking real "待删并下一张 (X)" button on unlocked left side rejects p4 and advances to p5
    assert dlg.btn_left_reject.text() == "待删并下一张 (X)"
    qtbot.mouseClick(dlg.btn_left_reject, Qt.MouseButton.LeftButton)
    assert db.get_photos_by_ids([p4])[0].review_status == ReviewStatus.REJECT
    assert dlg.left_id == p5
    assert dlg.right_id == p3
    assert dlg.progress_index == 5

    # Reached end: NO loop, next button disabled, hint shown
    assert dlg.has_next_candidate() is False
    assert dlg.btn_left_next.isEnabled() is False
    assert "已到最后一张" in dlg.lbl_left_header.text()
    assert dlg.next_candidate() is False
    assert dlg.left_id == p5

    # Backtrack monotonically (skips locked p3), stops at p0 without looping
    assert dlg.prev_candidate() is True
    assert dlg.left_id == p4
    assert dlg.progress_index == 5
    assert dlg.prev_candidate() is True
    assert dlg.left_id == p2
    assert dlg.prev_candidate() is True
    assert dlg.left_id == p1
    assert dlg.prev_candidate() is True
    assert dlg.left_id == p0
    assert dlg.has_prev_candidate() is False
    assert dlg.btn_left_prev.isEnabled() is False
    assert dlg.prev_candidate() is False
    assert dlg.left_id == p0

    # Filmstrip click does not rewind progress_index
    dlg._on_film_clicked(dlg.filmstrip.item(2))
    assert dlg.left_id == p2
    assert dlg.progress_index == 5
    assert dlg.has_next_candidate() is False

    # Switching lock away from a KEEP-marked photo preserves KEEP (never overwrites to REJECT)
    dlg._mark_one(p3, ReviewStatus.KEEP)
    dlg.lock_side("left")
    assert dlg.locked_side == "left"
    assert db.get_photos_by_ids([p3])[0].review_status == ReviewStatus.KEEP

    dlg.close()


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
    assert dlg.btn_left_prev.isEnabled() is False
    assert dlg.btn_left_next.isEnabled() is False
    assert dlg.btn_right_prev.isEnabled() is False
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
    assert dlg.btn_left_prev.isEnabled() is False
    assert dlg.btn_left_next.isEnabled() is True
    assert "★ 已锁定" in dlg.lbl_right_header.text()
    assert "▸ 对比" in dlg.lbl_left_header.text()

    # Stepping unlocked side updates ONLY left_id; right_id remains locked
    assert dlg.next_candidate() is True
    assert dlg.right_id == p1
    assert dlg.left_id == p2
    assert dlg.prev_candidate() is True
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

    # Switch back to right locked and mark keep/reject rest
    dlg.lock_side("right")
    assert dlg.right_id == p1
    assert dlg.left_id == p3
    dlg.keep_baseline_reject_rest()
    by_id = {r.id: r.review_status for r in db.query_photos(FilterCriteria())}
    assert by_id[p1] == ReviewStatus.KEEP
    assert by_id[p0] == ReviewStatus.REJECT
    assert by_id[p2] == ReviewStatus.REJECT
    assert by_id[p3] == ReviewStatus.REJECT

    dlg.close()


def test_list_compare_zero_and_single_selection_respects_active_sort_order(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "sort_list"
    lib.mkdir()
    for i in range(4):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=80 + i), lib / f"SR_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)

    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 4, timeout=3000)

    # Set an explicit sort order in FilterBar (filename_asc if available, else second option)
    idx_sort = win.filter_bar.combo_sort.findData("filename_asc")
    if idx_sort >= 0:
        win.filter_bar.combo_sort.setCurrentIndex(idx_sort)
    elif win.filter_bar.combo_sort.count() > 1:
        win.filter_bar.combo_sort.setCurrentIndex(1)
    qtbot.waitUntil(lambda: win.model.rowCount() == 4, timeout=3000)

    expected_order = [r.id for r in win.model.all_records()]
    assert len(expected_order) == 4

    # 1. Zero selection -> button stays enabled and opens full sorted list locking 1st vs 2nd
    win.grid_view.selectionModel().clearSelection()
    win.inspector.set_selection_count(0)
    assert win.inspector.btn_burst_compare.text() == "连拍对比 (C)"
    assert win.inspector.btn_burst_compare.isEnabled() is True

    qtbot.mouseClick(win.inspector.btn_burst_compare, Qt.MouseButton.LeftButton)
    dlg0 = win._compare_dialog
    assert isinstance(dlg0, PhotoCompareDialog)
    qtbot.addWidget(dlg0)
    assert [p.id for p in dlg0.photos] == expected_order
    assert dlg0.left_id == expected_order[0]
    assert dlg0.right_id == expected_order[1]
    dlg0.close()

    # 2. Single selection on middle photo (index 1) -> locks index 1 vs index 2
    win.grid_view.select_single_row(1)
    assert win.inspector.btn_burst_compare.isEnabled() is True
    qtbot.mouseClick(win.inspector.btn_burst_compare, Qt.MouseButton.LeftButton)
    dlg1 = win._compare_dialog
    assert isinstance(dlg1, PhotoCompareDialog)
    qtbot.addWidget(dlg1)
    assert [p.id for p in dlg1.photos] == expected_order
    assert dlg1.left_id == expected_order[1]
    assert dlg1.right_id == expected_order[2]
    dlg1.close()

    # 3. Single selection on last photo (index 3) -> locks index 3 vs index 2 safely
    win.grid_view.select_single_row(3)
    qtbot.mouseClick(win.inspector.btn_burst_compare, Qt.MouseButton.LeftButton)
    dlg_last = win._compare_dialog
    assert isinstance(dlg_last, PhotoCompareDialog)
    qtbot.addWidget(dlg_last)
    assert [p.id for p in dlg_last.photos] == expected_order
    assert dlg_last.left_id == expected_order[3]
    assert dlg_last.right_id == expected_order[2]
    assert dlg_last.has_next_candidate() is False
    assert dlg_last.btn_right_next.isEnabled() is False
    dlg_last.close()

    assert win.close() is True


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


def test_compare_dialog_preserves_and_displays_existing_review_statuses_on_load(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    import copy

    db, cache = db_and_cache
    lib = tmp_path / "preserve_status"
    lib.mkdir()
    for i in range(4):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=140 + i), lib / f"PS_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    assert len(photos) == 4
    p0, p1, p2, p3 = (p.id for p in photos)

    # Pre-mark statuses in DB: p0=KEEP, p1=REJECT, p2=UNREVIEWED, p3=KEEP
    db.set_review_status([p0, p3], ReviewStatus.KEEP)
    db.set_review_status([p1], ReviewStatus.REJECT)

    # 1. Direct PhotoCompareDialog with stale UNREVIEWED in-memory copies
    stale_photos = [copy.copy(p) for p in photos]
    for sp in stale_photos:
        sp.review_status = ReviewStatus.UNREVIEWED

    dlg_direct = PhotoCompareDialog(db, cache, stale_photos)
    dlg_direct.show()
    qtbot.addWidget(dlg_direct)

    # Authoritative DB statuses loaded into dlg and never overwritten in DB
    assert [p.review_status for p in dlg_direct.photos] == [
        ReviewStatus.KEEP,
        ReviewStatus.REJECT,
        ReviewStatus.UNREVIEWED,
        ReviewStatus.KEEP,
    ]
    by_id_after = {r.id: r.review_status for r in db.get_photos_by_ids([p0, p1, p2, p3])}
    assert by_id_after == {
        p0: ReviewStatus.KEEP,
        p1: ReviewStatus.REJECT,
        p2: ReviewStatus.UNREVIEWED,
        p3: ReviewStatus.KEEP,
    }

    # Top header status badges show crisp green/red pill styles and exact labels
    assert "已保留" in dlg_direct.lbl_left_status.text()
    assert "#1E6B3A" in dlg_direct.lbl_left_status.styleSheet()
    assert "待删" in dlg_direct.lbl_right_status.text()
    assert "#8F2424" in dlg_direct.lbl_right_status.styleSheet()

    # Filmstrip items show status labels & color coding
    assert "保留" in dlg_direct.filmstrip.item(0).text()
    assert "待删" in dlg_direct.filmstrip.item(1).text()
    assert "保留" in dlg_direct.filmstrip.item(3).text()
    assert dlg_direct.filmstrip.item(3).background().color().name().lower() == "#1e3326"
    dlg_direct.close()

    # 2. Open via MainWindow.open_list_compare and verify live sync from MainWindow marks
    win = MainWindow(db=db, thumb_cache=cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 4, timeout=3000)

    ordered = [r.id for r in win.model.all_records()]
    expected_db = {r.id: r.review_status for r in db.get_photos_by_ids(ordered)}

    dlg = win.open_list_compare(start_photo_id=None)
    assert isinstance(dlg, PhotoCompareDialog)
    qtbot.addWidget(dlg)

    # DB statuses untouched and mirrored into dialog
    for p in dlg.photos:
        assert p.review_status == expected_db[p.id]
    assert {r.id: r.review_status for r in db.get_photos_by_ids(ordered)} == expected_db

    # Live sync: mark the right-pane photo as KEEP via MainWindow
    right_pid = dlg.right_id
    right_row = next(i for i, r in enumerate(win.model.all_records()) if r.id == right_pid)
    win.grid_view.select_single_row(right_row)
    win._mark_selected(ReviewStatus.KEEP)

    assert dlg._by_id[right_pid].review_status == ReviewStatus.KEEP
    assert "已保留" in dlg.lbl_right_status.text()
    assert "#1E6B3A" in dlg.lbl_right_status.styleSheet()

    # Live sync: mark the left-pane photo as REJECT via MainWindow
    left_pid = dlg.left_id
    left_row = next(i for i, r in enumerate(win.model.all_records()) if r.id == left_pid)
    win.grid_view.select_single_row(left_row)
    win._mark_selected(ReviewStatus.REJECT)

    assert dlg._by_id[left_pid].review_status == ReviewStatus.REJECT
    assert "待删" in dlg.lbl_left_status.text()
    assert "#8F2424" in dlg.lbl_left_status.styleSheet()

    dlg.close()
    assert win.close() is True


def test_compare_dialog_align_focus_100_preserves_offset_on_pan_and_switch(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "focus_pan"
    lib.mkdir()
    for i in range(3):
        save_rgb_as_jpg(make_sharp_rgb(w=2400, h=1600, seed=300 + i), lib / f"FP_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    assert len(photos) == 3
    p0, p1, p2 = (p.id for p in photos)

    # Distinct focus coordinates simulating a moving subject across burst frames
    db.update_photo_focus(p0, 0.28, 0.36, "鸟眼")
    db.update_photo_focus(p1, 0.64, 0.52, "鸟眼")
    db.update_photo_focus(p2, 0.74, 0.40, "鸟眼")
    photos = db.query_photos(FilterCriteria())

    dlg = PhotoCompareDialog(db, cache, photos)
    dlg.resize(1280, 820)
    dlg.show()
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: p0 in dlg._full_res_cache and p1 in dlg._full_res_cache, timeout=5000)

    # 1. Align focus 100% -> each pane centers on its own focus and records offset (rx - lx, ry - ly)
    dlg.align_focus_100()
    assert abs(dlg.left_view.current_scale - 1.0) < 1e-3
    assert abs(dlg.right_view.current_scale - 1.0) < 1e-3
    assert abs(dlg.left_view.center_norm[0] - 0.28) < 1e-3
    assert abs(dlg.left_view.center_norm[1] - 0.36) < 1e-3
    assert abs(dlg.right_view.center_norm[0] - 0.64) < 1e-3
    assert abs(dlg.right_view.center_norm[1] - 0.52) < 1e-3
    assert abs(dlg.sync_offset[0] - 0.36) < 1e-3
    assert abs(dlg.sync_offset[1] - 0.16) < 1e-3

    # 2. Panning left pane via real scrollbars moves right pane by the exact same delta (keeps focus aligned)
    h_bar = dlg.left_view.horizontalScrollBar()
    v_bar = dlg.left_view.verticalScrollBar()
    assert h_bar.maximum() > h_bar.minimum()
    assert v_bar.maximum() > v_bar.minimum()
    h_bar.setValue(h_bar.value() + 120)  # +0.05 of 2400px
    v_bar.setValue(v_bar.value() + 80)   # +0.05 of 1600px

    lx_after, ly_after = dlg.left_view.center_norm
    rx_after, ry_after = dlg.right_view.center_norm
    assert abs((rx_after - lx_after) - 0.36) < 0.01
    assert abs((ry_after - ly_after) - 0.16) < 0.01

    # 3. Panning right pane back keeps left pane aligned with the same relative offset
    rh_bar = dlg.right_view.horizontalScrollBar()
    rv_bar = dlg.right_view.verticalScrollBar()
    rh_bar.setValue(rh_bar.value() - 96)  # -0.04 of 2400px
    rv_bar.setValue(rv_bar.value() - 48)  # -0.03 of 1600px

    lx_back, ly_back = dlg.left_view.center_norm
    rx_back, ry_back = dlg.right_view.center_norm
    assert abs((rx_back - lx_back) - 0.36) < 0.01
    assert abs((ry_back - ly_back) - 0.16) < 0.01

    # 4. Switching to next candidate p2 preserves focus-relative delta on p2's own focus (0.74, 0.40)
    dx_from_focus = lx_back - 0.28
    dy_from_focus = ly_back - 0.36
    assert dlg.next_candidate() is True
    assert dlg.right_id == p2
    qtbot.waitUntil(lambda: p2 in dlg._full_res_cache, timeout=5000)
    assert abs(dlg.sync_offset[0] - (0.74 - 0.28)) < 1e-3
    assert abs(dlg.sync_offset[1] - (0.40 - 0.36)) < 1e-3
    assert abs(dlg.right_view.center_norm[0] - (0.74 + dx_from_focus)) < 0.01
    assert abs(dlg.right_view.center_norm[1] - (0.40 + dy_from_focus)) < 0.01

    # 5. Unchecking sync, manually nudging right, and re-checking sync preserves custom alignment offset
    dlg.chk_sync.setChecked(False)
    dlg.right_view.set_zoom_scale(1.0, center_norm=(0.60, 0.55), emit_signal=True)
    # Left must not move while sync is off
    assert abs(dlg.left_view.center_norm[0] - lx_back) < 0.01
    dlg.chk_sync.setChecked(True)
    custom_ox, custom_oy = dlg.sync_offset
    assert abs(custom_ox - (0.60 - lx_back)) < 0.01
    assert abs(custom_oy - (0.55 - ly_back)) < 0.01

    # 6. Fit all resets focus alignment and sync offset back to (0, 0)
    dlg.fit_all()
    assert dlg.sync_offset == (0.0, 0.0)
    dlg.close()


def test_compare_dialog_incremental_filmstrip_never_clears_or_rebuilds_items(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "inc_film"
    lib.mkdir()
    for i in range(5):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=400 + i), lib / f"IF_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    p0, p1, p2, p3, p4 = (p.id for p in photos)

    dlg = PhotoCompareDialog(db, cache, photos)
    dlg.show()
    qtbot.addWidget(dlg)

    initial_items = [dlg.filmstrip.item(i) for i in range(dlg.filmstrip.count())]
    assert len(initial_items) == 5

    clear_calls: list[bool] = []
    orig_clear = dlg.filmstrip.clear

    def _spy_clear() -> None:
        clear_calls.append(True)
        orig_clear()

    monkeypatch.setattr(dlg.filmstrip, "clear", _spy_clear)

    # Sequence: next_candidate -> reject_candidate_and_next -> lock_side -> prev_candidate -> mark KEEP -> reset
    assert dlg.next_candidate() is True
    assert dlg.right_id == p2
    assert dlg.filmstrip.currentItem() is initial_items[2]
    assert "▸ 对比" in initial_items[2].text()
    assert "▸ 对比" not in initial_items[1].text()

    dlg.reject_candidate_and_next()
    assert dlg.right_id == p3
    assert "待删" in initial_items[2].text()
    assert initial_items[2].background().color().name().lower() == "#361e20"
    assert dlg.filmstrip.currentItem() is initial_items[3]

    dlg.lock_side("right")
    assert "★ 已锁定" in initial_items[3].text()
    assert "待删" in initial_items[0].text()
    assert "▸ 对比" in initial_items[0].text()
    assert dlg.filmstrip.currentItem() is initial_items[0]

    dlg._mark_one(p0, ReviewStatus.KEEP)
    assert "保留" in initial_items[0].text()
    assert dlg._by_id[p0].review_status == ReviewStatus.KEEP

    dlg._mark_one(p0, ReviewStatus.UNREVIEWED)
    assert "保留" not in initial_items[0].text()
    assert "待删" not in initial_items[0].text()

    # Wait for async filmstrip thumbnails to finish loading cleanly
    qtbot.waitUntil(lambda: len(dlg._film_icon_loaded) == 5, timeout=5000)

    # Verify object identity preserved and clear() was never called
    assert clear_calls == []
    for idx, orig_item in enumerate(initial_items):
        assert dlg.filmstrip.item(idx) is orig_item

    dlg.close()


def test_compare_dialog_shared_image_cache_hit_prefetch_and_lifecycle(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    import numpy as np
    from PySide6.QtGui import QImage

    import photo_recycle.ui.compare_dialog as compare_mod
    from photo_recycle.ui.image_cache import FullResImageCache

    db, cache = db_and_cache
    lib = tmp_path / "shared_cache"
    lib.mkdir()
    for i in range(4):
        save_rgb_as_jpg(make_sharp_rgb(w=640, h=480, seed=500 + i), lib / f"SC_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    p0, p1, p2, p3 = photos

    shared = FullResImageCache()
    for rec in (p0, p1, p2):
        arr = np.full((240, 320, 3), 128, dtype=np.uint8)
        qimg = QImage(arr.data, 320, 240, 320 * 3, QImage.Format.Format_RGB888).copy()
        shared.put_qimage(rec, qimg)

    decode_calls: list[Path] = []
    orig_decode = compare_mod.decode_full_resolution

    def _spy_decode(path: Path):
        decode_calls.append(Path(path))
        return orig_decode(path)

    monkeypatch.setattr(compare_mod, "decode_full_resolution", _spy_decode)

    prefetch_batches: list[list[int]] = []
    orig_prefetch = shared.prefetch

    def _spy_prefetch(records):
        prefetch_batches.append([r.id for r in records])
        return orig_prefetch(records)

    monkeypatch.setattr(shared, "prefetch", _spy_prefetch)

    shutdown_called = False
    orig_shutdown = shared.shutdown

    def _spy_shutdown() -> None:
        nonlocal shutdown_called
        shutdown_called = True
        orig_shutdown()

    monkeypatch.setattr(shared, "shutdown", _spy_shutdown)

    dlg = PhotoCompareDialog(db, cache, photos, image_cache=shared)
    dlg.show()
    qtbot.addWidget(dlg)

    # Initial pair hits shared cache -> zero decode_full_resolution calls
    assert decode_calls == []
    assert p0.id in dlg._full_res_cache
    assert p1.id in dlg._full_res_cache
    # Initial load prefetches next unseen candidate p2
    assert prefetch_batches
    assert p2.id in prefetch_batches[-1]
    assert p0.id not in prefetch_batches[-1]
    assert p1.id not in prefetch_batches[-1]

    # Switch to cached p2 -> still zero decode calls, prefetches [p3, p1]
    assert dlg.next_candidate() is True
    assert dlg.right_id == p2.id
    assert decode_calls == []
    assert prefetch_batches[-1] == [p3.id, p1.id]

    # Closing dialog must NOT shut down the externally owned shared cache
    dlg.close()
    assert shutdown_called is False
    assert shared._shutdown_event.is_set() is False
    assert shared.contains(p0) is True

    # Two-photo list edge case: no invalid prefetch for displayed photos
    prefetch_batches.clear()
    dlg2 = PhotoCompareDialog(db, cache, [p0, p1], image_cache=shared)
    dlg2.show()
    qtbot.addWidget(dlg2)
    assert prefetch_batches == []
    dlg2.close()
    assert shutdown_called is False

    orig_shutdown()


def test_compare_dialog_refine_focus_buttons_upgrade_db_signal_and_realign(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
    monkeypatch,
) -> None:
    import numpy as np
    from PySide6.QtGui import QImage

    import photo_recycle.ui.inspector_panel as inspector_mod
    from photo_recycle.core.focus_detector import FocusResult
    from photo_recycle.ui.image_cache import FullResImageCache

    db, cache = db_and_cache
    lib = tmp_path / "refine_cmp"
    lib.mkdir()
    for i in range(3):
        save_rgb_as_jpg(make_sharp_rgb(w=2400, h=1600, seed=600 + i), lib / f"RC_{i:02d}.jpg")

    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib, workers_override=2)
    photos = db.query_photos(FilterCriteria())
    p0, p1, p2 = (p.id for p in photos)
    db.update_photo_focus(p0, 0.5, 0.5, "主体")
    db.update_photo_focus(p1, 0.5, 0.5, "鸟")
    photos = db.query_photos(FilterCriteria())

    # Pre-warm shared cache so refine reuses cached QImage without calling decode_full_resolution
    shared = FullResImageCache()
    for rec in photos[:2]:
        arr = np.full((1600, 2400, 3), 120, dtype=np.uint8)
        qimg = QImage(arr.data, 2400, 1600, 2400 * 3, QImage.Format.Format_RGB888).copy()
        shared.put_qimage(rec, qimg)

    decode_calls: list[Path] = []
    monkeypatch.setattr(
        inspector_mod,
        "decode_full_resolution",
        lambda p: decode_calls.append(Path(p)) or np.full((1600, 2400, 3), 120, dtype=np.uint8),
    )

    # First call upgrades left ("主体" Tier 1 -> "人眼" Tier 3); second upgrades right ("鸟" Tier 2 -> "鸟眼" Tier 3)
    fake_results = [
        FocusResult(x=0.31, y=0.41, label="人眼", source="mock"),
        FocusResult(x=0.71, y=0.29, label="鸟眼", source="mock"),
    ]
    call_idx = 0

    def _fake_detect(rgb):
        nonlocal call_idx
        res = fake_results[min(call_idx, len(fake_results) - 1)]
        call_idx += 1
        return res

    monkeypatch.setattr(inspector_mod, "detect_smart_focus", _fake_detect)

    emitted: list[tuple[int, float, float, str]] = []
    dlg = PhotoCompareDialog(db, cache, photos, image_cache=shared)
    dlg.resize(1280, 820)
    dlg.focus_detected.connect(lambda pid, fx, fy, lbl: emitted.append((pid, fx, fy, lbl)))
    dlg.show()
    qtbot.addWidget(dlg)

    # Verify both buttons exist in footer layouts
    assert dlg.btn_left_refine_focus.text() == "精修焦点"
    assert dlg.btn_right_refine_focus.text() == "精修焦点"

    # Enable align focus 100% before refining
    dlg.align_focus_100()
    assert dlg._focus_aligned is True
    assert abs(dlg.left_view.center_norm[0] - 0.5) < 1e-3

    # Trigger left refine via real button click
    qtbot.mouseClick(dlg.btn_left_refine_focus, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: len(emitted) == 1, timeout=5000)
    assert dlg.btn_left_refine_focus.isEnabled() is True
    assert dlg.btn_left_refine_focus.text() == "精修焦点"
    assert emitted[0][0] == p0
    assert emitted[0][3] == "人眼"
    assert abs(emitted[0][1] - 0.31) < 1e-3
    assert abs(emitted[0][2] - 0.41) < 1e-3
    assert "人眼" in dlg.lbl_left_header.text()
    db_p0 = db.get_photos_by_ids([p0])[0]
    assert db_p0.focus_label == "人眼"
    assert abs((db_p0.focus_x or 0.0) - 0.31) < 1e-3
    # Aligned focus center & offset automatically updated
    assert abs(dlg.left_view.center_norm[0] - 0.31) < 0.01
    assert abs(dlg.left_view.center_norm[1] - 0.41) < 0.01
    assert abs(dlg.sync_offset[0] - (0.5 - 0.31)) < 1e-3
    assert abs(dlg.sync_offset[1] - (0.5 - 0.41)) < 1e-3

    # Trigger right refine via real button click
    qtbot.mouseClick(dlg.btn_right_refine_focus, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: len(emitted) == 2, timeout=5000)
    assert dlg.btn_right_refine_focus.isEnabled() is True
    assert emitted[1][0] == p1
    assert emitted[1][3] == "鸟眼"
    assert "鸟眼" in dlg.lbl_right_header.text()
    assert abs(dlg.right_view.center_norm[0] - 0.71) < 0.01
    assert abs(dlg.right_view.center_norm[1] - 0.29) < 0.01
    assert abs(dlg.sync_offset[0] - (0.71 - 0.31)) < 1e-3
    assert abs(dlg.sync_offset[1] - (0.29 - 0.41)) < 1e-3
    # Zero redundant full-res disk decodes because cached QImage was reused
    assert decode_calls == []

    dlg.close()
    shared.shutdown()
