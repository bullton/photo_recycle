"""Tests for FullResImageCache LRU bounds, key invalidation, zero re-decode, and lookahead prefetch."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QImage

from photo_recycle.config import QualityThresholds
from photo_recycle.core.decoder import decode_full_resolution as real_decode_full_resolution
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria, PhotoRecord, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.image_cache import FullResImageCache
from photo_recycle.ui.inspect_dialog import PhotoInspectDialog
from photo_recycle.ui.inspector_panel import InspectorPanel
from photo_recycle.ui.main_window import MainWindow
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def _make_record(
    photo_id: int,
    path: str,
    *,
    mtime_ns: int = 1000,
    file_size: int = 2048,
) -> PhotoRecord:
    p = Path(path)
    return PhotoRecord(
        id=photo_id,
        root_id=1,
        path=path,
        dir_path=str(p.parent),
        filename=p.name,
        stem=p.stem,
        ext=p.suffix.lower() or ".jpg",
        is_raw=False,
        file_size=file_size,
        mtime_ns=mtime_ns,
        capture_ts=0.0,
        width=640,
        height=480,
        review_status=ReviewStatus.UNREVIEWED,
    )


def _make_qimage(w: int, h: int, color_val: int = 128) -> QImage:
    arr = np.full((h, w, 3), color_val, dtype=np.uint8)
    return QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()


def _seed_library(
    db: PhotoDatabase,
    cache: ThumbCache,
    lib_dir: Path,
    count: int = 5,
    *,
    w: int = 320,
    h: int = 240,
) -> None:
    lib_dir.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        save_rgb_as_jpg(make_sharp_rgb(w=w, h=h, seed=90 + i), lib_dir / f"CACHE_{i:02d}.jpg")
    PhotoScanner(db, cache, QualityThresholds()).scan_directory(lib_dir, workers_override=2)


def test_full_res_cache_lru_eviction_by_bytes_and_items(qtbot) -> None:
    img_a = _make_qimage(20, 10, 10)
    img_b = _make_qimage(20, 10, 20)
    img_c = _make_qimage(20, 10, 30)
    img_d = _make_qimage(20, 10, 40)
    one_bytes = img_a.sizeInBytes()
    assert one_bytes > 0

    rec_a = _make_record(1, "C:/photos/a.jpg")
    rec_b = _make_record(2, "C:/photos/b.jpg")
    rec_c = _make_record(3, "C:/photos/c.jpg")
    rec_d = _make_record(4, "C:/photos/d.jpg")

    # 1. Eviction by max_items honoring LRU access order
    item_cache = FullResImageCache(max_bytes=one_bytes * 100, max_items=2, prefetch_workers=1)
    try:
        item_cache.put_qimage(rec_a, img_a)
        item_cache.put_qimage(rec_b, img_b)
        assert len(item_cache) == 2
        assert item_cache.current_bytes() == one_bytes * 2

        # Touch A so B becomes least recently used
        assert item_cache.get_qimage(rec_a) is not None
        item_cache.put_qimage(rec_c, img_c)
        assert len(item_cache) == 2
        assert item_cache.contains(rec_a) is True
        assert item_cache.contains(rec_b) is False
        assert item_cache.contains(rec_c) is True
        assert item_cache.current_bytes() == one_bytes * 2
    finally:
        item_cache.shutdown()

    # 2. Eviction by max_bytes
    byte_cache = FullResImageCache(max_bytes=one_bytes * 2, max_items=10, prefetch_workers=1)
    try:
        byte_cache.put_qimage(rec_a, img_a)
        byte_cache.put_qimage(rec_b, img_b)
        assert byte_cache.current_bytes() == one_bytes * 2

        byte_cache.put_qimage(rec_c, img_c)
        assert len(byte_cache) == 2
        assert byte_cache.contains(rec_a) is False
        assert byte_cache.contains(rec_b) is True
        assert byte_cache.contains(rec_c) is True
        assert byte_cache.current_bytes() <= one_bytes * 2

        # Single oversized image is retained safely without crashing
        huge_img = _make_qimage(100, 100, 55)
        huge_bytes = huge_img.sizeInBytes()
        assert huge_bytes > one_bytes * 2
        byte_cache.put_qimage(rec_d, huge_img)
        assert len(byte_cache) == 1
        assert byte_cache.contains(rec_d) is True
        assert byte_cache.current_bytes() == huge_bytes

        # Next normal image evicts the oversized entry and restores bounds
        byte_cache.put_qimage(rec_a, img_a)
        assert len(byte_cache) == 1
        assert byte_cache.contains(rec_a) is True
        assert byte_cache.contains(rec_d) is False
        assert byte_cache.current_bytes() == one_bytes
    finally:
        byte_cache.shutdown()


def test_full_res_cache_key_invalidation_and_path_purge(qtbot) -> None:
    img = _make_qimage(16, 16, 77)
    img_bytes = img.sizeInBytes()
    cache = FullResImageCache(max_bytes=img_bytes * 10, max_items=10, prefetch_workers=1)
    try:
        rec = _make_record(1, "D:\\Album\\Sub\\IMG_0001.JPG", mtime_ns=100, file_size=5000)
        rec_other = _make_record(2, "D:\\Album\\Sub\\IMG_0002.JPG", mtime_ns=100, file_size=5000)
        cache.put_qimage(rec, img)
        cache.put_qimage(rec_other, img)
        assert len(cache) == 2
        assert cache.current_bytes() == img_bytes * 2

        # Any change in (path, mtime_ns, file_size) misses the cache
        assert cache.get_qimage(_make_record(1, "D:\\Album\\Sub\\IMG_0001.JPG", mtime_ns=101, file_size=5000)) is None
        assert cache.get_qimage(_make_record(1, "D:\\Album\\Sub\\IMG_0001.JPG", mtime_ns=100, file_size=5001)) is None
        assert cache.get_qimage(_make_record(1, "D:\\Album\\Sub\\IMG_9999.JPG", mtime_ns=100, file_size=5000)) is None
        assert cache.get_qimage(rec) is not None

        # invalidate_paths purges matching entries with normalized path comparison
        import sys

        if sys.platform == "win32":
            cache.invalidate_paths(["d:/album/sub/img_0001.jpg"])
        else:
            cache.invalidate_paths([rec.path])

        assert cache.contains(rec) is False
        assert cache.contains(rec_other) is True
        assert len(cache) == 1
        assert cache.current_bytes() == img_bytes

        # clear() empties everything
        cache.clear()
        assert len(cache) == 0
        assert cache.current_bytes() == 0
    finally:
        cache.shutdown()
    assert len(cache) == 0
    assert cache.current_bytes() == 0


def test_shared_cache_zero_redecode_between_inspector_and_inspect_dialog(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, thumb_cache = db_and_cache
    _seed_library(db, thumb_cache, tmp_path / "shared_cache", count=3)
    records = db.query_photos(FilterCriteria())
    assert len(records) == 3
    target_path = Path(records[0].path).resolve()

    decode_calls: list[Path] = []
    calls_lock = threading.Lock()

    def _counting_decode(path: Path, *args, **kwargs):
        resolved = Path(path).resolve()
        with calls_lock:
            decode_calls.append(resolved)
        return real_decode_full_resolution(path, *args, **kwargs)

    shared_cache = FullResImageCache(max_bytes=64 * 1024 * 1024, max_items=8, prefetch_workers=2)
    inspector = InspectorPanel(thumb_cache, image_cache=shared_cache)
    qtbot.addWidget(inspector)
    dlg: PhotoInspectDialog | None = None
    try:
        with (
            patch("photo_recycle.ui.inspector_panel.decode_full_resolution", side_effect=_counting_decode),
            patch("photo_recycle.ui.image_cache.decode_full_resolution", side_effect=_counting_decode),
        ):
            # Step 1: Load photo A in InspectorPanel (no neighbors -> strictly A decoded)
            inspector.show_photo(records[0], position=1, total=len(records))
            qtbot.waitUntil(lambda: inspector._full_res_loaded_for_id == records[0].id, timeout=5000)
            assert shared_cache.contains(records[0]) is True

            with calls_lock:
                a_calls_after_inspector = sum(1 for p in decode_calls if p == target_path)
            assert a_calls_after_inspector == 1

            # Step 2: Open standalone PhotoInspectDialog sharing the same cache on photo A
            dlg = PhotoInspectDialog(
                db,
                thumb_cache,
                records,
                current_photo_id=records[0].id,
                image_cache=shared_cache,
            )
            qtbot.addWidget(dlg)

            # Synchronous 0ms cache hit: full-res pixmap immediately ready and timer not started
            assert dlg._full_res_loaded_for_id == records[0].id
            assert dlg._full_res_pixmap is not None
            assert dlg._full_res_timer.isActive() is False

            # Closing dialog and inspector must NOT shut down the shared cache
            dlg.close()
            dlg = None
            assert shared_cache.contains(records[0]) is True

            inspector.shutdown()
            assert shared_cache.contains(records[0]) is True

            # Wait briefly to make sure no background task decodes photo A again
            qtbot.wait(80)
            with calls_lock:
                a_calls_total = sum(1 for p in decode_calls if p == target_path)
            assert a_calls_total == 1
    finally:
        if dlg is not None:
            dlg.close()
        inspector.shutdown()
        shared_cache.shutdown()


def test_direction_aware_prefetch_populates_neighbors_and_cancels_stale(
    qtbot,
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, thumb_cache = db_and_cache
    _seed_library(db, thumb_cache, tmp_path / "lookahead", count=5)
    records = db.query_photos(FilterCriteria())
    assert len(records) == 5

    # Part A: Verify direction-aware prefetch ordering in MainWindow & PhotoInspectDialog
    win = MainWindow(db=db, thumb_cache=thumb_cache)
    win.resize(1240, 820)
    win.show()
    qtbot.addWidget(win)
    qtbot.waitUntil(lambda: win.model.rowCount() == 5, timeout=3000)

    seen_batches: list[list[int]] = []

    def _record_prefetch(recs):
        seen_batches.append([r.id for r in recs])
        return 0

    try:
        with patch.object(win.full_res_cache, "prefetch", side_effect=_record_prefetch):
            # Forward navigation: 0 -> 1 -> 2 => neighbors [3, 4, 1]
            win.grid_view.select_single_row(1)
            qtbot.waitUntil(lambda: win.inspector._full_res_loaded_for_id == records[1].id, timeout=5000)
            assert seen_batches[-1] == [records[2].id, records[3].id, records[0].id]

            win.grid_view.select_single_row(2)
            qtbot.waitUntil(lambda: win.inspector._full_res_loaded_for_id == records[2].id, timeout=5000)
            assert seen_batches[-1] == [records[3].id, records[4].id, records[1].id]

            # Backward navigation: 2 -> 1 => neighbors [0, 2]
            win.grid_view.select_single_row(1)
            qtbot.waitUntil(lambda: win.inspector._full_res_loaded_for_id == records[1].id, timeout=5000)
            assert seen_batches[-1] == [records[0].id, records[2].id]

            # Verify PhotoInspectDialog direction-aware order too
            dlg = PhotoInspectDialog(
                db,
                thumb_cache,
                records,
                current_photo_id=records[2].id,
                image_cache=win.full_res_cache,
            )
            qtbot.addWidget(dlg)
            qtbot.waitUntil(lambda: dlg._full_res_loaded_for_id == records[2].id, timeout=5000)
            assert seen_batches[-1] == [records[3].id, records[4].id, records[1].id]

            dlg.prev_photo()
            qtbot.waitUntil(lambda: dlg._full_res_loaded_for_id == records[1].id, timeout=5000)
            assert seen_batches[-1] == [records[0].id, records[2].id]
            dlg.close()

        # Part B: Real prefetch populates forward neighbors so stepping into next photo is a 0ms cache hit
        win.full_res_cache.clear()
        win.grid_view.select_single_row(0)
        qtbot.waitUntil(
            lambda: win.full_res_cache.contains(records[0])
            and win.full_res_cache.contains(records[1]),
            timeout=5000,
        )
        # Moving forward 0 -> 1 prefetches [2, 3, 0]
        win.grid_view.select_single_row(1)
        qtbot.waitUntil(
            lambda: win.full_res_cache.contains(records[1])
            and win.full_res_cache.contains(records[2])
            and win.full_res_cache.contains(records[3]),
            timeout=5000,
        )
        # Stepping into already-prefetched record 2 must display synchronously without starting timer
        win.grid_view.select_single_row(2)
        assert win.inspector._full_res_loaded_for_id == records[2].id
        assert win.inspector._full_res_pixmap is not None
        assert win.inspector._full_res_timer.isActive() is False
    finally:
        win.close()

    # Part C: Stale queued prefetch tasks are cancelled when a newer prefetch() supersedes them
    gate_name = Path(records[0].path).name
    stale_name_1 = Path(records[1].path).name
    stale_name_2 = Path(records[2].path).name
    gate_started = threading.Event()
    gate_release = threading.Event()
    decoded_names: list[str] = []
    decode_lock = threading.Lock()

    def _gated_decode(path: Path, *args, **kwargs):
        name = Path(path).name
        with decode_lock:
            decoded_names.append(name)
        if name == gate_name:
            gate_started.set()
            gate_release.wait(timeout=3.0)
        return make_sharp_rgb(w=128, h=128, seed=1)

    cancel_cache = FullResImageCache(max_bytes=16 * 1024 * 1024, max_items=8, prefetch_workers=1)
    try:
        with patch("photo_recycle.ui.image_cache.decode_full_resolution", side_effect=_gated_decode):
            # Queue [0, 1, 2] on single worker: 0 blocks inside worker, 1 & 2 wait in queue
            queued_first = cancel_cache.prefetch([records[0], records[1], records[2]])
            assert queued_first == 3
            assert gate_started.wait(timeout=2.0) is True

            # New prefetch supersedes queue: stale 1 & 2 must be dropped, 3 & 4 queued
            queued_second = cancel_cache.prefetch([records[3], records[4]])
            assert queued_second == 2
            gate_release.set()

            qtbot.waitUntil(
                lambda: cancel_cache.contains(records[3]) and cancel_cache.contains(records[4]),
                timeout=5000,
            )
            # Small pause to ensure worker settles
            time.sleep(0.05)

        assert stale_name_1 not in decoded_names
        assert stale_name_2 not in decoded_names
        assert cancel_cache.contains(records[0]) is False  # stale gen=1 must not be stored
        assert cancel_cache.contains(records[3]) is True
        assert cancel_cache.contains(records[4]) is True

        # Deduplication: re-prefetching cached records queues 0 tasks
        assert cancel_cache.prefetch([records[3], records[4], records[3]]) == 0
    finally:
        gate_release.set()
        cancel_cache.shutdown()


def test_overlapping_in_flight_prefetch_is_retained_without_redecode(qtbot) -> None:
    rec_0 = _make_record(10, "D:/overlap/OV_00.jpg", mtime_ns=1, file_size=100)
    rec_1 = _make_record(11, "D:/overlap/OV_01.jpg", mtime_ns=1, file_size=100)
    rec_2 = _make_record(12, "D:/overlap/OV_02.jpg", mtime_ns=1, file_size=100)

    ov_1_started = threading.Event()
    ov_1_release = threading.Event()
    decode_counts: dict[str, int] = {}
    counts_lock = threading.Lock()

    def _gated_overlap_decode(path: Path, *args, **kwargs):
        name = Path(path).name
        with counts_lock:
            decode_counts[name] = decode_counts.get(name, 0) + 1
        if name == "OV_01.jpg":
            ov_1_started.set()
            ov_1_release.wait(timeout=3.0)
        return make_sharp_rgb(w=128, h=128, seed=7)

    cache = FullResImageCache(max_bytes=16 * 1024 * 1024, max_items=8, prefetch_workers=2)
    try:
        with patch("photo_recycle.ui.image_cache.decode_full_resolution", side_effect=_gated_overlap_decode):
            # First batch [0, 1]; wait until OV_01 is actively in-flight
            assert cache.prefetch([rec_0, rec_1]) == 2
            assert ov_1_started.wait(timeout=2.0) is True

            # Overlapping batch [1, 2] while OV_01 is still decoding:
            # OV_01 must NOT be re-queued (only OV_02 queued -> return 1)
            assert cache.prefetch([rec_1, rec_2]) == 1
            ov_1_release.set()

            qtbot.waitUntil(
                lambda: cache.contains(rec_1) and cache.contains(rec_2),
                timeout=5000,
            )
            time.sleep(0.05)

        with counts_lock:
            assert decode_counts.get("OV_01.jpg") == 1
            assert decode_counts.get("OV_02.jpg") == 1
        assert cache.contains(rec_1) is True
        assert cache.contains(rec_2) is True
    finally:
        ov_1_release.set()
        cache.shutdown()
