"""Tests for multi-photo popup PK comparison window with pinned baseline."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelection, QItemSelectionModel

from photo_recycle.config import QualityThresholds
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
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
