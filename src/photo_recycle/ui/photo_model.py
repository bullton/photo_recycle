"""Virtualized Qt list model with async dual-pool WebP thumbnail loading."""

from __future__ import annotations

import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QImage, QPixmap

from photo_recycle.core.decoder import decode_for_analysis
from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.thumb_cache import ThumbCache

PhotoRecordRole = Qt.ItemDataRole.UserRole + 1
ThumbnailRole = Qt.ItemDataRole.UserRole + 2

# Kept in sync with photo_delegate.CARD_THUMB_WIDTH / CARD_THUMB_HEIGHT (avoid circular import).
DEFAULT_THUMB_WIDTH = 202
DEFAULT_THUMB_HEIGHT = 168


def _prescale_qimage(img: QImage, target_w: int, target_h: int, dpr: float) -> QImage:
    """Downscale QImage to physical card viewport size on a background thread."""
    phys_w = max(1, int(round(target_w * dpr)))
    phys_h = max(1, int(round(target_h * dpr)))
    if img.width() <= phys_w and img.height() <= phys_h:
        return img
    return img.scaled(
        phys_w,
        phys_h,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class _ThumbSignals(QObject):
    loaded = Signal(str, QImage, float, tuple)
    failed = Signal(str, bool, tuple)
    needs_slow = Signal(str, str, int, int, float, tuple)


class _FastThumbTask(QRunnable):
    """Fast-pool task: reads existing local WebP thumbnail and prescales off the GUI thread."""

    def __init__(
        self,
        thumb_key: str,
        thumb_cache: ThumbCache,
        source_path: str,
        target_w: int,
        target_h: int,
        dpr: float,
        target_key: tuple[int, int, float],
        signals: _ThumbSignals,
        shutdown_event: threading.Event,
        should_run: Callable[[str], bool],
    ) -> None:
        super().__init__()
        self.thumb_key = thumb_key
        self.thumb_cache = thumb_cache
        self.source_path = source_path
        self.target_w = target_w
        self.target_h = target_h
        self.dpr = dpr
        self.target_key = target_key
        self.signals = signals
        self.shutdown_event = shutdown_event
        self.should_run = should_run

    def run(self) -> None:
        if self.shutdown_event.is_set():
            return
        dispatched = False
        mark_missing = False
        try:
            if not self.should_run(self.thumb_key):
                return

            thumb_path = self.thumb_cache.get_thumb_path(self.thumb_key)
            if thumb_path is None:
                if self.shutdown_event.is_set():
                    return
                if self.source_path:
                    self.signals.needs_slow.emit(
                        self.thumb_key,
                        self.source_path,
                        self.target_w,
                        self.target_h,
                        self.dpr,
                        self.target_key,
                    )
                    dispatched = True
                else:
                    mark_missing = True
                return

            if self.shutdown_event.is_set():
                return
            img = QImage(str(thumb_path))
            if self.shutdown_event.is_set():
                return
            if img.isNull():
                return

            scaled = _prescale_qimage(img, self.target_w, self.target_h, self.dpr)
            if self.shutdown_event.is_set():
                return
            self.signals.loaded.emit(self.thumb_key, scaled, self.dpr, self.target_key)
            dispatched = True
        except Exception:
            mark_missing = False
        finally:
            if not dispatched and not self.shutdown_event.is_set():
                try:
                    self.signals.failed.emit(self.thumb_key, mark_missing, self.target_key)
                except RuntimeError:
                    pass


class _SlowThumbTask(QRunnable):
    """Slow-pool task: lazily decodes source photo, saves WebP cache, and prescales."""

    def __init__(
        self,
        thumb_key: str,
        thumb_cache: ThumbCache,
        source_path: str,
        target_w: int,
        target_h: int,
        dpr: float,
        target_key: tuple[int, int, float],
        signals: _ThumbSignals,
        shutdown_event: threading.Event,
        should_run: Callable[[str], bool],
    ) -> None:
        super().__init__()
        self.thumb_key = thumb_key
        self.thumb_cache = thumb_cache
        self.source_path = source_path
        self.target_w = target_w
        self.target_h = target_h
        self.dpr = dpr
        self.target_key = target_key
        self.signals = signals
        self.shutdown_event = shutdown_event
        self.should_run = should_run

    def run(self) -> None:
        if self.shutdown_event.is_set():
            return
        dispatched = False
        mark_missing = False
        try:
            if not self.should_run(self.thumb_key):
                return

            thumb_path = self.thumb_cache.get_thumb_path(self.thumb_key)
            if thumb_path is None:
                src = Path(self.source_path)
                if not src.is_file():
                    mark_missing = True
                    return
                try:
                    mtime_fb = src.stat().st_mtime
                    rgb, _w, _h, _exif = decode_for_analysis(src, mtime_fallback=mtime_fb)
                    if self.shutdown_event.is_set():
                        return
                    thumb_path = self.thumb_cache.save_rgb(self.thumb_key, rgb)
                except FileNotFoundError:
                    mark_missing = True
                    return
                except (PermissionError, OSError):
                    mark_missing = False
                    return
                except Exception:
                    mark_missing = True
                    return

            if self.shutdown_event.is_set():
                return
            img = QImage(str(thumb_path))
            if self.shutdown_event.is_set():
                return
            if img.isNull():
                mark_missing = True
                return

            scaled = _prescale_qimage(img, self.target_w, self.target_h, self.dpr)
            if self.shutdown_event.is_set():
                return
            self.signals.loaded.emit(self.thumb_key, scaled, self.dpr, self.target_key)
            dispatched = True
        except Exception:
            mark_missing = False
        finally:
            if not dispatched and not self.shutdown_event.is_set():
                try:
                    self.signals.failed.emit(self.thumb_key, mark_missing, self.target_key)
                except RuntimeError:
                    pass


class PhotoListModel(QAbstractListModel):
    """Virtual model backing 100k+ photo grid with bounded LRU pixmap cache."""

    def __init__(
        self,
        thumb_cache: ThumbCache,
        parent: QObject | None = None,
        max_pixmap_cache: int = 1500,
    ) -> None:
        super().__init__(parent)
        self.thumb_cache = thumb_cache
        self._records: list[PhotoRecord] = []
        self._key_to_rows: dict[str, list[int]] = {}
        self._id_to_row: dict[int, int] = {}
        self._pixmaps: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending_keys: set[str] = set()
        self._missing_keys: set[str] = set()
        self._max_pixmap_cache = max_pixmap_cache

        self._target_w = DEFAULT_THUMB_WIDTH
        self._target_h = DEFAULT_THUMB_HEIGHT
        self._target_dpr = 1.0
        self._target_key: tuple[int, int, float] = (
            DEFAULT_THUMB_WIDTH,
            DEFAULT_THUMB_HEIGHT,
            1.0,
        )

        self._window_lock = threading.Lock()
        self._active_window: tuple[int, int] | None = None
        self._active_keys: set[str] = set()
        self._direct_request_keys: set[str] = set()
        self._priority_seq: int = 0

        self._dirty_rows: set[int] = set()
        self._batch_timer = QTimer(self)
        self._batch_timer.setSingleShot(True)
        self._batch_timer.setInterval(16)
        self._batch_timer.timeout.connect(self._flush_dirty_rows)

        self._shutdown_event = threading.Event()
        fast_threads = min(8, max(4, os.cpu_count() or 4))
        self._fast_pool = QThreadPool(self)
        self._fast_pool.setMaxThreadCount(fast_threads)
        self._slow_pool = QThreadPool(self)
        self._slow_pool.setMaxThreadCount(2)

        self._signals = _ThumbSignals(self)
        self._signals.loaded.connect(self._on_thumb_loaded)
        self._signals.failed.connect(self._on_thumb_failed)
        self._signals.needs_slow.connect(self._on_needs_slow)

    def shutdown(self) -> None:
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        self._batch_timer.stop()
        self._dirty_rows.clear()
        self._signals.blockSignals(True)
        self._fast_pool.clear()
        self._slow_pool.clear()
        self._fast_pool.waitForDone(1500)
        self._slow_pool.waitForDone(1500)

    def set_target_thumb_size(self, width: int, height: int, dpr: float = 1.0) -> None:
        """Configure target logical card thumbnail viewport size and devicePixelRatio."""
        w = max(1, int(width))
        h = max(1, int(height))
        norm_dpr = max(0.5, float(dpr) if dpr else 1.0)
        new_key = (w, h, round(norm_dpr, 2))
        if new_key == self._target_key:
            return
        self._target_w = w
        self._target_h = h
        self._target_dpr = norm_dpr
        self._target_key = new_key
        self._pixmaps.clear()
        self._missing_keys.clear()
        self._dirty_rows.clear()
        self._pending_keys.clear()

    def prefetch_range(
        self,
        visible_start: int,
        visible_end: int,
        *,
        buffer_items: int = 40,
    ) -> None:
        """Update active viewport/prefetch window and eagerly queue thumbnails around it."""
        if self._shutdown_event.is_set():
            return
        total = len(self._records)
        if total == 0:
            with self._window_lock:
                self._active_window = None
                self._active_keys.clear()
                self._direct_request_keys.clear()
            return

        v_start = max(0, min(total - 1, int(visible_start)))
        v_end = max(v_start, min(total - 1, int(visible_end)))
        buf = max(0, int(buffer_items))
        pre_start = max(0, v_start - buf)
        pre_end = min(total - 1, v_end + buf)

        active_keys: set[str] = set()
        for row in range(pre_start, pre_end + 1):
            key = self._records[row].thumb_key
            if key:
                active_keys.add(key)

        with self._window_lock:
            self._active_window = (pre_start, pre_end)
            self._active_keys = active_keys
            self._direct_request_keys.clear()

        self._priority_seq += 1
        epoch = self._priority_seq * 2
        buf_prio = epoch
        vis_prio = epoch + 1

        ahead = range(v_end + 1, pre_end + 1)
        behind = range(v_start - 1, pre_start - 1, -1)
        buffer_rows: list[int] = []
        max_len = max(len(ahead), len(behind))
        for offset in range(max_len):
            if offset < len(ahead):
                buffer_rows.append(ahead[offset])
            if offset < len(behind):
                buffer_rows.append(behind[offset])

        for row in range(v_start, v_end + 1):
            self._maybe_queue_record(self._records[row], vis_prio)
        for row in buffer_rows:
            self._maybe_queue_record(self._records[row], buf_prio)

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._records)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._records):
            return None
        rec = self._records[row]
        if role == PhotoRecordRole:
            return rec
        if role == ThumbnailRole:
            return self._get_or_request_pixmap(rec)
        if role == Qt.ItemDataRole.DisplayRole:
            return rec.filename
        if role == Qt.ItemDataRole.ToolTipRole:
            labels = " / ".join(rec.defect_labels) if rec.defect_labels else "画质正常"
            return (
                f"第 {row + 1} / {len(self._records)} 张  ·  {rec.filename}\n"
                f"质量分: {rec.quality_score:.0f} | 锐度: {rec.sharpness_score:.1f}\n{labels}"
            )
        return None

    def set_records(self, records: list[PhotoRecord]) -> None:
        self.beginResetModel()
        self._records = records
        self._key_to_rows.clear()
        self._id_to_row.clear()
        self._missing_keys.clear()
        self._dirty_rows.clear()
        self._batch_timer.stop()
        with self._window_lock:
            self._active_window = None
            self._active_keys.clear()
            self._direct_request_keys.clear()
        for idx, rec in enumerate(records):
            self._id_to_row[rec.id] = idx
            if rec.thumb_key:
                self._key_to_rows.setdefault(rec.thumb_key, []).append(idx)
        self.endResetModel()

    def record_at(self, row: int) -> PhotoRecord | None:
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def all_ids(self) -> list[int]:
        return [r.id for r in self._records]

    def all_records(self) -> list[PhotoRecord]:
        """Return a shallow copy of all currently displayed records in active sort order."""
        return list(self._records)

    def update_record_status(self, photo_ids: list[int], status: ReviewStatus) -> None:
        for pid in photo_ids:
            row = self._id_to_row.get(pid)
            if row is not None and 0 <= row < len(self._records):
                self._records[row].review_status = status
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [PhotoRecordRole])

    def update_record_rating(
        self,
        photo_ids: list[int],
        rating: int,
        *,
        sidecars_by_id: dict[int, list[str]] | None = None,
    ) -> None:
        clamped = max(0, min(5, int(rating)))
        for pid in photo_ids:
            row = self._id_to_row.get(pid)
            if row is not None and 0 <= row < len(self._records):
                rec = self._records[row]
                rec.rating = clamped
                if sidecars_by_id is not None and pid in sidecars_by_id:
                    rec.sidecars = list(sidecars_by_id[pid])
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [PhotoRecordRole])

    def update_record_focus(self, photo_id: int, focus_x: float, focus_y: float, focus_label: str) -> None:
        row = self._id_to_row.get(photo_id)
        if row is not None and 0 <= row < len(self._records):
            self._records[row].focus_x = focus_x
            self._records[row].focus_y = focus_y
            self._records[row].focus_label = focus_label

    def _should_run_key(self, thumb_key: str) -> bool:
        with self._window_lock:
            if self._active_window is None:
                return True
            return thumb_key in self._active_keys or thumb_key in self._direct_request_keys

    def _maybe_queue_record(self, rec: PhotoRecord, priority: int) -> None:
        key = rec.thumb_key
        if not key or key in self._pixmaps or key in self._pending_keys or key in self._missing_keys:
            return
        self._pending_keys.add(key)
        self._fast_pool.start(
            _FastThumbTask(
                key,
                self.thumb_cache,
                rec.path or "",
                self._target_w,
                self._target_h,
                self._target_dpr,
                self._target_key,
                self._signals,
                self._shutdown_event,
                self._should_run_key,
            ),
            priority,
        )

    def _get_or_request_pixmap(self, rec: PhotoRecord) -> QPixmap | None:
        thumb_key = rec.thumb_key
        if not thumb_key:
            return None
        pm = self._pixmaps.get(thumb_key)
        if pm is not None:
            self._pixmaps.move_to_end(thumb_key)
            return pm

        if (
            not self._shutdown_event.is_set()
            and thumb_key not in self._missing_keys
            and thumb_key not in self._pending_keys
        ):
            with self._window_lock:
                self._direct_request_keys.add(thumb_key)
            vis_prio = self._priority_seq * 2 + 1
            self._maybe_queue_record(rec, vis_prio)
        return None

    def _on_needs_slow(
        self,
        thumb_key: str,
        source_path: str,
        target_w: int,
        target_h: int,
        dpr: float,
        target_key: tuple[int, int, float],
    ) -> None:
        if self._shutdown_event.is_set():
            return
        if target_key != self._target_key:
            return
        if thumb_key in self._pixmaps or thumb_key in self._missing_keys or not source_path:
            self._pending_keys.discard(thumb_key)
            with self._window_lock:
                self._direct_request_keys.discard(thumb_key)
            if not source_path:
                self._missing_keys.add(thumb_key)
            return
        if not self._should_run_key(thumb_key):
            self._pending_keys.discard(thumb_key)
            return
        self._slow_pool.start(
            _SlowThumbTask(
                thumb_key,
                self.thumb_cache,
                source_path,
                target_w,
                target_h,
                dpr,
                target_key,
                self._signals,
                self._shutdown_event,
                self._should_run_key,
            ),
            self._priority_seq * 2,
        )

    def _on_thumb_failed(
        self,
        thumb_key: str,
        mark_missing: bool,
        target_key: tuple[int, int, float],
    ) -> None:
        if self._shutdown_event.is_set():
            return
        if target_key != self._target_key:
            return
        self._pending_keys.discard(thumb_key)
        with self._window_lock:
            self._direct_request_keys.discard(thumb_key)
        if mark_missing:
            self._missing_keys.add(thumb_key)

    def _on_thumb_loaded(
        self,
        thumb_key: str,
        image: QImage,
        dpr: float,
        target_key: tuple[int, int, float],
    ) -> None:
        if self._shutdown_event.is_set():
            return
        if target_key != self._target_key:
            return
        self._pending_keys.discard(thumb_key)
        with self._window_lock:
            self._direct_request_keys.discard(thumb_key)
        pm = QPixmap.fromImage(image)
        if pm.isNull():
            return
        pm.setDevicePixelRatio(dpr)
        self._pixmaps[thumb_key] = pm
        self._pixmaps.move_to_end(thumb_key)
        while len(self._pixmaps) > self._max_pixmap_cache:
            self._pixmaps.popitem(last=False)

        rows = self._key_to_rows.get(thumb_key)
        if not rows:
            return
        n = len(self._records)
        added = False
        for row in rows:
            if 0 <= row < n:
                self._dirty_rows.add(row)
                added = True
        if added and not self._batch_timer.isActive():
            self._batch_timer.start()

    def _flush_dirty_rows(self) -> None:
        if self._shutdown_event.is_set() or not self._dirty_rows:
            self._dirty_rows.clear()
            return
        n = len(self._records)
        rows = sorted(r for r in self._dirty_rows if 0 <= r < n)
        self._dirty_rows.clear()
        if not rows:
            return
        lo = hi = rows[0]
        for r in rows[1:]:
            if r == hi + 1:
                hi = r
            else:
                self.dataChanged.emit(self.index(lo, 0), self.index(hi, 0), [ThumbnailRole])
                lo = hi = r
        self.dataChanged.emit(self.index(lo, 0), self.index(hi, 0), [ThumbnailRole])
