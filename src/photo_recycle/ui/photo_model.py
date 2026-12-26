"""Virtualized Qt list model with async thread-safe WebP thumbnail loading."""

from __future__ import annotations

import threading
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import QImage, QPixmap

from photo_recycle.core.decoder import decode_for_analysis
from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.thumb_cache import ThumbCache

PhotoRecordRole = Qt.ItemDataRole.UserRole + 1
ThumbnailRole = Qt.ItemDataRole.UserRole + 2


class _ThumbSignals(QObject):
    loaded = Signal(str, QImage)


class _ThumbLoadTask(QRunnable):
    """Background task reading local WebP thumbnail, or lazily building it from source photo."""

    def __init__(
        self,
        thumb_key: str,
        thumb_cache: ThumbCache,
        source_path: Path | None,
        signals: _ThumbSignals,
        shutdown_event: threading.Event,
    ) -> None:
        super().__init__()
        self.thumb_key = thumb_key
        self.thumb_cache = thumb_cache
        self.source_path = source_path
        self.signals = signals
        self.shutdown_event = shutdown_event

    def run(self) -> None:
        if self.shutdown_event.is_set():
            return
        thumb_path = self.thumb_cache.get_thumb_path(self.thumb_key)
        if thumb_path is None and self.source_path is not None and self.source_path.is_file():
            try:
                mtime_fb = self.source_path.stat().st_mtime
                rgb, _w, _h, _exif = decode_for_analysis(self.source_path, mtime_fallback=mtime_fb)
                if self.shutdown_event.is_set():
                    return
                thumb_path = self.thumb_cache.save_rgb(self.thumb_key, rgb)
            except Exception:
                return
        if thumb_path is None or self.shutdown_event.is_set():
            return
        img = QImage(str(thumb_path))
        if self.shutdown_event.is_set() or img.isNull():
            return
        try:
            self.signals.loaded.emit(self.thumb_key, img)
        except RuntimeError:
            pass


class PhotoListModel(QAbstractListModel):
    """Virtual model backing 100k+ photo grid with bounded LRU pixmap cache."""

    def __init__(
        self,
        thumb_cache: ThumbCache,
        parent: QObject | None = None,
        max_pixmap_cache: int = 500,
    ) -> None:
        super().__init__(parent)
        self.thumb_cache = thumb_cache
        self._records: list[PhotoRecord] = []
        self._key_to_rows: dict[str, list[int]] = {}
        self._id_to_row: dict[int, int] = {}
        self._pixmaps: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending_keys: set[str] = set()
        self._max_pixmap_cache = max_pixmap_cache

        self._shutdown_event = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._signals = _ThumbSignals(self)
        self._signals.loaded.connect(self._on_thumb_loaded)

    def shutdown(self) -> None:
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        self._signals.blockSignals(True)
        self._pool.clear()
        self._pool.waitForDone(1500)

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

    def _get_or_request_pixmap(self, rec: PhotoRecord) -> QPixmap | None:
        thumb_key = rec.thumb_key
        if not thumb_key:
            return None
        pm = self._pixmaps.get(thumb_key)
        if pm is not None:
            self._pixmaps.move_to_end(thumb_key)
            return pm

        if thumb_key not in self._pending_keys:
            path = self.thumb_cache.get_thumb_path(thumb_key)
            source = Path(rec.path) if (path is None and rec.path) else None
            if path is not None or (source is not None and source.is_file()):
                self._pending_keys.add(thumb_key)
                self._pool.start(
                    _ThumbLoadTask(
                        thumb_key,
                        self.thumb_cache,
                        source,
                        self._signals,
                        self._shutdown_event,
                    )
                )
        return None

    def _on_thumb_loaded(self, thumb_key: str, image: QImage) -> None:
        if self._shutdown_event.is_set():
            return
        self._pending_keys.discard(thumb_key)
        pm = QPixmap.fromImage(image)
        if pm.isNull():
            return
        self._pixmaps[thumb_key] = pm
        self._pixmaps.move_to_end(thumb_key)
        while len(self._pixmaps) > self._max_pixmap_cache:
            self._pixmaps.popitem(last=False)

        for row in self._key_to_rows.get(thumb_key, []):
            if 0 <= row < len(self._records):
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [ThumbnailRole])
