"""Thread-safe byte-bounded LRU cache of full-resolution QImages with direction-aware prefetch."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable, Sequence
from pathlib import Path
import threading

from PySide6.QtCore import QObject, QRunnable, QThreadPool
from PySide6.QtGui import QImage

from photo_recycle.core.decoder import decode_full_resolution
from photo_recycle.core.win_fs import normalize_path_key
from photo_recycle.models.types import PhotoRecord

CacheKey = tuple[str, int, int]  # (path, mtime_ns, file_size)


class _PrefetchTask(QRunnable):
    """Low-priority background full-resolution QImage decoder for lookahead neighbors."""

    def __init__(self, cache: FullResImageCache, gen: int, key: CacheKey) -> None:
        super().__init__()
        self.cache = cache
        self.gen = gen
        self.key = key

    def run(self) -> None:
        inv_gen = self.cache._begin_prefetch_task(self.gen, self.key)
        if inv_gen is None:
            return
        try:
            rgb = decode_full_resolution(Path(self.key[0]))
            if not self.cache._is_prefetch_active(self.gen, inv_gen, self.key):
                return
            h, w, ch = rgb.shape
            if w <= 0 or h <= 0 or ch <= 0:
                return
            qimg = QImage(rgb.data, w, h, w * ch, QImage.Format.Format_RGB888).copy()
            if not qimg.isNull():
                self.cache._store_prefetched(self.gen, inv_gen, self.key, qimg)
        except Exception:
            pass
        finally:
            self.cache._end_prefetch_task(self.key)


class FullResImageCache(QObject):
    """Thread-safe byte-bounded LRU cache of full-resolution QImages with lookahead prefetch."""

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        max_bytes: int = 384 * 1024 * 1024,
        max_items: int = 16,
        prefetch_workers: int = 2,
    ) -> None:
        super().__init__(parent)
        self._max_bytes = max(0, int(max_bytes))
        self._max_items = max(0, int(max_items))
        self._lock = threading.RLock()
        self._entries: OrderedDict[CacheKey, tuple[QImage, int]] = OrderedDict()
        self._total_bytes: int = 0
        self._queued: dict[CacheKey, int] = {}
        self._running_counts: dict[CacheKey, int] = {}
        self._desired_keys: set[CacheKey] = set()
        self._prefetch_gen: int = 0
        self._invalidation_gen: int = 0
        self._shutdown_event = threading.Event()
        self._prefetch_pool = QThreadPool(self)
        self._prefetch_pool.setMaxThreadCount(max(1, int(prefetch_workers)))

    @staticmethod
    def make_key(rec: PhotoRecord) -> CacheKey:
        return (str(rec.path), int(rec.mtime_ns), int(rec.file_size))

    def _put_by_key_locked(self, key: CacheKey, image: QImage) -> None:
        if image.isNull() or self._shutdown_event.is_set() or self._max_items <= 0:
            return
        size = max(0, int(image.sizeInBytes()))
        existing = self._entries.pop(key, None)
        if existing is not None:
            self._total_bytes -= existing[1]
        self._entries[key] = (image, size)
        self._total_bytes += size
        self._entries.move_to_end(key, last=True)
        while len(self._entries) > 1 and (
            len(self._entries) > self._max_items or self._total_bytes > self._max_bytes
        ):
            _old_key, (_old_img, old_size) = self._entries.popitem(last=False)
            self._total_bytes -= old_size
        if self._total_bytes < 0:
            self._total_bytes = 0

    def get_qimage(self, rec: PhotoRecord) -> QImage | None:
        key = self.make_key(rec)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            self._entries.move_to_end(key, last=True)
            return entry[0]

    def put_qimage(self, rec: PhotoRecord, image: QImage) -> None:
        if image.isNull():
            return
        key = self.make_key(rec)
        with self._lock:
            self._put_by_key_locked(key, image)

    def contains(self, rec: PhotoRecord) -> bool:
        key = self.make_key(rec)
        with self._lock:
            return key in self._entries

    def current_bytes(self) -> int:
        with self._lock:
            return self._total_bytes

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _begin_prefetch_task(self, gen: int, key: CacheKey) -> int | None:
        with self._lock:
            if self._queued.get(key) == gen:
                self._queued.pop(key, None)
            if (
                self._shutdown_event.is_set()
                or (gen != self._prefetch_gen and key not in self._desired_keys)
                or key in self._entries
            ):
                return None
            self._running_counts[key] = self._running_counts.get(key, 0) + 1
            return self._invalidation_gen

    def _is_prefetch_active(self, gen: int, inv_gen: int, key: CacheKey) -> bool:
        with self._lock:
            return (
                not self._shutdown_event.is_set()
                and inv_gen == self._invalidation_gen
                and (gen == self._prefetch_gen or key in self._desired_keys)
            )

    def _store_prefetched(self, gen: int, inv_gen: int, key: CacheKey, image: QImage) -> None:
        with self._lock:
            if (
                self._shutdown_event.is_set()
                or inv_gen != self._invalidation_gen
                or (gen != self._prefetch_gen and key not in self._desired_keys)
            ):
                return
            self._put_by_key_locked(key, image)

    def _end_prefetch_task(self, key: CacheKey) -> None:
        with self._lock:
            cnt = self._running_counts.get(key, 0) - 1
            if cnt <= 0:
                self._running_counts.pop(key, None)
            else:
                self._running_counts[key] = cnt

    def prefetch(self, records: Sequence[PhotoRecord]) -> int:
        """
        Schedule background decoding for records not already cached or in-flight.
        Cancels stale queued prefetch tasks from previous navigation positions.
        Returns number of newly queued tasks.
        """
        with self._lock:
            if self._shutdown_event.is_set() or self._max_items <= 0:
                return 0
            self._prefetch_gen += 1
            gen = self._prefetch_gen
            self._desired_keys = {self.make_key(rec) for rec in records}
            self._prefetch_pool.clear()
            self._queued.clear()

            seen: set[CacheKey] = set()
            queued = 0
            for rec in records:
                key = self.make_key(rec)
                if key in seen:
                    continue
                seen.add(key)
                if key in self._entries:
                    continue
                if self._running_counts.get(key, 0) > 0:
                    continue
                self._queued[key] = gen
                self._prefetch_pool.start(_PrefetchTask(self, gen, key), -1)
                queued += 1
            return queued

    def invalidate_paths(self, paths: Iterable[str | Path]) -> None:
        targets = {normalize_path_key(p) for p in paths if p is not None and str(p)}
        if not targets:
            return
        with self._lock:
            removed_any = False
            for key in list(self._entries.keys()):
                if normalize_path_key(key[0]) in targets:
                    _img, size = self._entries.pop(key)
                    self._total_bytes -= size
                    removed_any = True
            for key in list(self._queued.keys()):
                if normalize_path_key(key[0]) in targets:
                    self._queued.pop(key, None)
                    removed_any = True
            for key in list(self._desired_keys):
                if normalize_path_key(key[0]) in targets:
                    self._desired_keys.discard(key)
                    removed_any = True
            if self._total_bytes < 0:
                self._total_bytes = 0
            if removed_any or any(normalize_path_key(k[0]) in targets for k in self._running_counts):
                self._invalidation_gen += 1

    def cancel_prefetch(self, *, wait_ms: int = 0) -> None:
        with self._lock:
            self._prefetch_gen += 1
            self._desired_keys.clear()
            self._prefetch_pool.clear()
            self._queued.clear()
        if wait_ms > 0:
            self._prefetch_pool.waitForDone(int(wait_ms))

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._total_bytes = 0
            self._invalidation_gen += 1

    def shutdown(self) -> None:
        with self._lock:
            if self._shutdown_event.is_set():
                return
            self._shutdown_event.set()
            self._prefetch_gen += 1
            self._desired_keys.clear()
            self._prefetch_pool.clear()
            self._queued.clear()
            self._invalidation_gen += 1
        self._prefetch_pool.waitForDone(1500)
        with self._lock:
            self._entries.clear()
            self._total_bytes = 0
