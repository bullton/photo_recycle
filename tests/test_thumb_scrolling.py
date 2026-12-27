"""Tests for US-35: 60FPS photo grid scrolling, zero main-thread IO, and dual-pool thumbnails."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QModelIndex, QRect, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QStyleOptionViewItem

from photo_recycle.models.types import PhotoRecord
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.photo_delegate import (
    CARD_HEIGHT,
    CARD_THUMB_HEIGHT,
    CARD_THUMB_WIDTH,
    CARD_WIDTH,
    PhotoCardDelegate,
)
from photo_recycle.ui.photo_grid import PhotoGridView
from photo_recycle.ui.photo_model import (
    PhotoListModel,
    PhotoRecordRole,
    ThumbnailRole,
)
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def _make_record(photo_id: int, path: Path, thumb_key: str) -> PhotoRecord:
    return PhotoRecord(
        id=photo_id,
        root_id=1,
        path=str(path),
        dir_path=str(path.parent),
        filename=path.name,
        stem=path.stem,
        ext=path.suffix.lower(),
        is_raw=False,
        file_size=1024,
        mtime_ns=1,
        capture_ts=float(photo_id),
        width=800,
        height=600,
        thumb_key=thumb_key,
    )


def _create_cached_records(
    cache: ThumbCache,
    lib: Path,
    count: int,
    *,
    width: int = 800,
    height: int = 600,
    create_thumb: bool = True,
) -> list[PhotoRecord]:
    lib.mkdir(parents=True, exist_ok=True)
    records: list[PhotoRecord] = []
    for i in range(count):
        p = lib / f"IMG_{i:04d}.jpg"
        rgb = make_sharp_rgb(w=width, h=height, seed=100 + i)
        if not create_thumb:
            save_rgb_as_jpg(rgb, p)
        key = cache.make_key(str(p), i + 1, 1024)
        if create_thumb:
            cache.save_rgb(key, rgb)
        records.append(_make_record(i + 1, p, key))
    return records


def test_photo_model_main_thread_performs_zero_disk_io(
    qtbot,
    monkeypatch,
    tmp_path: Path,
) -> None:
    cache = ThumbCache(tmp_path / "cache")
    records = _create_cached_records(cache, tmp_path / "lib", count=3, create_thumb=True)
    model = PhotoListModel(cache)
    assert model._max_pixmap_cache == 1500
    model.set_records(records)

    main_thread_id = threading.get_ident()
    main_thread_io_calls: list[str] = []

    orig_get_thumb_path = cache.get_thumb_path
    orig_exists = cache.exists
    orig_is_file = Path.is_file

    def tracked_get_thumb_path(key: str) -> Path | None:
        if threading.get_ident() == main_thread_id:
            main_thread_io_calls.append(f"get_thumb_path:{key}")
        return orig_get_thumb_path(key)

    def tracked_exists(key: str) -> bool:
        if threading.get_ident() == main_thread_id:
            main_thread_io_calls.append(f"exists:{key}")
        return orig_exists(key)

    def tracked_is_file(self: Path) -> bool:
        if threading.get_ident() == main_thread_id:
            main_thread_io_calls.append(f"is_file:{self}")
        return orig_is_file(self)

    monkeypatch.setattr(cache, "get_thumb_path", tracked_get_thumb_path)
    monkeypatch.setattr(cache, "exists", tracked_exists)
    monkeypatch.setattr(Path, "is_file", tracked_is_file)

    try:
        # Cold cache requests on main thread must perform zero disk IO
        for row in range(len(records)):
            assert model.data(model.index(row, 0), ThumbnailRole) is None
        assert main_thread_io_calls == []

        # Wait until background fast pool finishes loading all 3 thumbnails
        qtbot.waitUntil(
            lambda: all(r.thumb_key in model._pixmaps for r in records),
            timeout=5000,
        )
        assert main_thread_io_calls == []

        # Warm cache hit must also perform zero disk IO
        for row in range(len(records)):
            pm = model.data(model.index(row, 0), ThumbnailRole)
            assert isinstance(pm, QPixmap) and not pm.isNull()
        assert main_thread_io_calls == []
    finally:
        model.shutdown()


def test_thumbnail_prescaled_in_background_and_delegate_skips_scaling(
    qtbot,
    tmp_path: Path,
) -> None:
    cache = ThumbCache(tmp_path / "cache")
    records = _create_cached_records(cache, tmp_path / "lib", count=4, width=1000, height=750)
    model = PhotoListModel(cache)
    model.set_records(records)

    try:
        # First load at 1.0x DPR
        model.set_target_thumb_size(CARD_THUMB_WIDTH, CARD_THUMB_HEIGHT, dpr=1.0)
        for row in range(2):
            model.data(model.index(row, 0), ThumbnailRole)

        qtbot.waitUntil(
            lambda: records[0].thumb_key in model._pixmaps and records[1].thumb_key in model._pixmaps,
            timeout=5000,
        )

        # Calling set_target_thumb_size with unchanged (w, h, round(dpr, 2)) must NOT clear cache
        model.set_target_thumb_size(CARD_THUMB_WIDTH, CARD_THUMB_HEIGHT, dpr=1.001)
        assert records[0].thumb_key in model._pixmaps

        pm = model.data(model.index(0, 0), ThumbnailRole)
        assert isinstance(pm, QPixmap) and not pm.isNull()
        dpr = pm.devicePixelRatio() or 1.0
        logical_w = int(round(pm.width() / dpr))
        logical_h = int(round(pm.height() / dpr))
        assert logical_w <= CARD_THUMB_WIDTH + 1
        assert logical_h <= CARD_THUMB_HEIGHT + 1

        # Verify PhotoCardDelegate.paint() does NOT call QPixmap.scaled() on prescaled pixmap
        scaled_calls = 0

        class _SpyPixmap(QPixmap):
            def scaled(self, *args, **kwargs):  # type: ignore[override]
                nonlocal scaled_calls
                scaled_calls += 1
                return super().scaled(*args, **kwargs)

        spy_pm = _SpyPixmap(pm)
        spy_pm.setDevicePixelRatio(dpr)

        class _SpyIndex:
            def row(self) -> int:
                return 0

            def data(self, role: int):
                if role == PhotoRecordRole:
                    return records[0]
                if role == ThumbnailRole:
                    return spy_pm
                return None

        canvas = QImage(CARD_WIDTH, CARD_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(canvas)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, CARD_WIDTH, CARD_HEIGHT)
        delegate = PhotoCardDelegate()
        delegate.paint(painter, opt, _SpyIndex())
        painter.end()
        assert scaled_calls == 0

        # Changing DPR must clear old-resolution cache and reload at higher physical size
        model.set_target_thumb_size(CARD_THUMB_WIDTH, CARD_THUMB_HEIGHT, dpr=2.0)
        assert len(model._pixmaps) == 0
        model.data(model.index(0, 0), ThumbnailRole)
        qtbot.waitUntil(lambda: records[0].thumb_key in model._pixmaps, timeout=5000)
        pm_hidpi = model.data(model.index(0, 0), ThumbnailRole)
        assert isinstance(pm_hidpi, QPixmap)
        assert abs(pm_hidpi.devicePixelRatio() - 2.0) < 1e-3
        assert int(round(pm_hidpi.width() / 2.0)) <= CARD_THUMB_WIDTH + 1
        assert int(round(pm_hidpi.height() / 2.0)) <= CARD_THUMB_HEIGHT + 1
    finally:
        model.shutdown()


def test_fast_pool_not_blocked_by_slow_thumb_generation(
    qtbot,
    monkeypatch,
    tmp_path: Path,
) -> None:
    cache = ThumbCache(tmp_path / "cache")
    slow_records = _create_cached_records(
        cache, tmp_path / "slow_lib", count=2, width=400, height=300, create_thumb=False
    )
    fast_records = _create_cached_records(
        cache, tmp_path / "fast_lib", count=2, width=400, height=300, create_thumb=True
    )
    all_records = slow_records + fast_records

    model = PhotoListModel(cache)
    model.set_records(all_records)

    slow_entered = 0
    slow_lock = threading.Lock()
    release_slow = threading.Event()
    both_slow_entered = threading.Event()

    import photo_recycle.ui.photo_model as photo_model_mod

    orig_decode = photo_model_mod.decode_for_analysis

    def blocking_decode(path: Path, *args, **kwargs):
        nonlocal slow_entered
        with slow_lock:
            slow_entered += 1
            if slow_entered >= 2:
                both_slow_entered.set()
        release_slow.wait(timeout=5.0)
        return orig_decode(path, *args, **kwargs)

    monkeypatch.setattr(photo_model_mod, "decode_for_analysis", blocking_decode)

    batched_events: list[tuple[int, int, list[int]]] = []
    model.dataChanged.connect(
        lambda top, bottom, roles: batched_events.append((top.row(), bottom.row(), list(roles)))
    )

    try:
        # Trigger 2 slow-pool tasks that saturate all 2 threads in _slow_pool
        model.data(model.index(0, 0), ThumbnailRole)
        model.data(model.index(1, 0), ThumbnailRole)
        qtbot.waitUntil(lambda: both_slow_entered.is_set(), timeout=3000)

        # Now request 2 fast-pool cached thumbnails; they must finish well under 1s
        t0 = time.monotonic()
        model.data(model.index(2, 0), ThumbnailRole)
        model.data(model.index(3, 0), ThumbnailRole)
        qtbot.waitUntil(
            lambda: (
                fast_records[0].thumb_key in model._pixmaps
                and fast_records[1].thumb_key in model._pixmaps
                and any(ThumbnailRole in roles for _lo, _hi, roles in batched_events)
            ),
            timeout=1000,
        )
        elapsed = time.monotonic() - t0
        assert elapsed < 1.0
        # Slow tasks should still be blocked in _slow_pool
        assert slow_records[0].thumb_key not in model._pixmaps
        assert slow_records[1].thumb_key not in model._pixmaps
    finally:
        release_slow.set()
        model.shutdown()


def test_grid_viewport_prefetch_warms_adjacent_thumbnails(
    qtbot,
    tmp_path: Path,
) -> None:
    cache = ThumbCache(tmp_path / "cache")
    records = _create_cached_records(cache, tmp_path / "grid_lib", count=60, width=400, height=300)

    model = PhotoListModel(cache)
    grid = PhotoGridView()
    grid.setItemDelegate(PhotoCardDelegate(grid))
    grid.setModel(model)
    grid.resize(960, 560)
    qtbot.addWidget(grid)

    try:
        model.set_records(records)
        grid.show()
        grid.trigger_viewport_prefetch()

        # Visible cards + adjacent prefetch buffer must be warmed into memory LRU
        qtbot.waitUntil(lambda: len(model._pixmaps) >= 24, timeout=5000)

        # Verify cards beyond the very first visible row are already cached
        assert records[0].thumb_key in model._pixmaps
        assert records[15].thumb_key in model._pixmaps
        assert records[20].thumb_key in model._pixmaps

        # Scroll down and verify lower region is prefetched as well
        sb = grid.verticalScrollBar()
        qtbot.waitUntil(lambda: sb.maximum() > 0, timeout=3000)
        sb.setValue(sb.maximum())
        qtbot.waitUntil(lambda: records[-1].thumb_key in model._pixmaps, timeout=5000)
        assert records[-5].thumb_key in model._pixmaps

        # Verify missing-source key cleanup does not leave stale _pending_keys
        missing_rec = _make_record(999, tmp_path / "nonexistent.jpg", "missing_key_999")
        model.set_records(records + [missing_rec])
        assert model.data(model.index(len(records), 0), ThumbnailRole) is None
        qtbot.waitUntil(
            lambda: "missing_key_999" in model._missing_keys
            and "missing_key_999" not in model._pending_keys,
            timeout=3000,
        )
    finally:
        model.shutdown()


def test_photo_model_shutdown_cleans_up_both_pools(
    qtbot,
    monkeypatch,
    tmp_path: Path,
) -> None:
    cache = ThumbCache(tmp_path / "cache")
    slow_records = _create_cached_records(
        cache, tmp_path / "sd_slow", count=2, width=320, height=240, create_thumb=False
    )
    fast_records = _create_cached_records(
        cache, tmp_path / "sd_fast", count=2, width=320, height=240, create_thumb=True
    )
    model = PhotoListModel(cache)
    model.set_records(slow_records + fast_records)

    # Confirm dual pools exist and have expected thread bounds
    assert 4 <= model._fast_pool.maxThreadCount() <= 8
    assert model._slow_pool.maxThreadCount() == 2

    release_slow = threading.Event()
    import photo_recycle.ui.photo_model as photo_model_mod

    def slow_decode(path: Path, *args, **kwargs):
        release_slow.wait(timeout=1.0)
        raise RuntimeError("cancelled during shutdown")

    monkeypatch.setattr(photo_model_mod, "decode_for_analysis", slow_decode)

    model.data(model.index(0, 0), ThumbnailRole)
    model.data(model.index(2, 0), ThumbnailRole)
    # Schedule a pending batch timer tick as well
    model._dirty_rows.add(2)
    model._batch_timer.start()

    # Release shortly after shutdown starts so worker exits promptly
    timer = threading.Timer(0.05, release_slow.set)
    timer.start()
    try:
        model.shutdown()
        # Calling shutdown twice must be idempotent
        model.shutdown()
        assert model._shutdown_event.is_set()
        assert model._signals.signalsBlocked() is True
        assert model._batch_timer.isActive() is False
        assert model._dirty_rows == set()
        assert model._fast_pool.activeThreadCount() == 0
        assert model._slow_pool.activeThreadCount() == 0
        # Requests after shutdown must be ignored gracefully
        assert model.data(model.index(3, 0), ThumbnailRole) is None
        assert not model._pending_keys or fast_records[1].thumb_key not in model._pending_keys
        # Sanity check invalid index returns None
        assert model.data(QModelIndex(), ThumbnailRole) is None
    finally:
        release_slow.set()
        timer.cancel()


def test_pending_keys_released_on_fast_and_slow_io_errors(
    qtbot,
    monkeypatch,
    tmp_path: Path,
) -> None:
    """Transient IO/permission errors in either pool must release _pending_keys without permanent poisoning."""
    cache = ThumbCache(tmp_path / "cache")
    fast_err_path = tmp_path / "lib" / "fast_err.jpg"
    slow_err_path = tmp_path / "lib" / "slow_err.jpg"
    fast_err_path.parent.mkdir(parents=True, exist_ok=True)
    save_rgb_as_jpg(make_sharp_rgb(w=200, h=150, seed=7), fast_err_path)
    save_rgb_as_jpg(make_sharp_rgb(w=200, h=150, seed=8), slow_err_path)

    fast_rec = _make_record(1, fast_err_path, "fast_err_key")
    slow_rec = _make_record(2, slow_err_path, "slow_err_key")

    model = PhotoListModel(cache)
    model.set_records([fast_rec, slow_rec])

    orig_get_thumb_path = cache.get_thumb_path
    orig_is_file = Path.is_file

    # 1. Fast-pool path: get_thumb_path() raises PermissionError / OSError
    def raising_get_thumb_path(key: str) -> Path | None:
        if key == "fast_err_key":
            raise PermissionError("simulated SMB/ACL error")
        return orig_get_thumb_path(key)

    # 2. Slow-pool path: Path.is_file() raises PermissionError
    def raising_is_file(self: Path) -> bool:
        if self == slow_err_path:
            raise PermissionError("simulated WinError 5 on is_file")
        return orig_is_file(self)

    monkeypatch.setattr(cache, "get_thumb_path", raising_get_thumb_path)
    monkeypatch.setattr(Path, "is_file", raising_is_file)

    try:
        assert model.data(model.index(0, 0), ThumbnailRole) is None
        assert model.data(model.index(1, 0), ThumbnailRole) is None
        qtbot.waitUntil(lambda: not model._pending_keys, timeout=3000)
        assert "fast_err_key" not in model._pending_keys
        assert "slow_err_key" not in model._pending_keys
        # Transient IO errors must NOT permanently mark keys as missing so retries still work
        assert "fast_err_key" not in model._missing_keys
        assert "slow_err_key" not in model._missing_keys

        # Once transient error clears, retrying must succeed cleanly
        monkeypatch.setattr(cache, "get_thumb_path", orig_get_thumb_path)
        monkeypatch.setattr(Path, "is_file", orig_is_file)
        assert model.data(model.index(1, 0), ThumbnailRole) is None
        qtbot.waitUntil(lambda: "slow_err_key" in model._pixmaps, timeout=5000)
        assert not model._pending_keys
    finally:
        model.shutdown()

