"""Non-modal side-by-side PK comparison window with pinned baseline and live triage sync."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QCloseEvent, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.core.decoder import decode_full_resolution
from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.image_cache import CacheKey, FullResImageCache
from photo_recycle.ui.inspector_panel import (
    StarRatingWidget,
    _FocusRefineSignals,
    _FocusRefineTask,
)
from photo_recycle.ui.win_native import apply_dark_title_bar

_PHOTO_ID_ROLE = Qt.ItemDataRole.UserRole + 1
_MAX_FULL_RES_CACHE = 8


class _FilmThumbSignals(QObject):
    loaded = Signal(int, QImage)  # photo_id, qimage


class _FilmThumbTask(QRunnable):
    """Background filmstrip thumbnail loader (reads QImage off UI thread)."""

    def __init__(
        self,
        photo_id: int,
        thumb_path: Path,
        signals: _FilmThumbSignals,
        shutdown_event: threading.Event,
    ) -> None:
        super().__init__()
        self.photo_id = photo_id
        self.thumb_path = thumb_path
        self.signals = signals
        self.shutdown_event = shutdown_event

    def run(self) -> None:
        if self.shutdown_event.is_set():
            return
        try:
            qimg = QImage(str(self.thumb_path))
            if not self.shutdown_event.is_set() and not qimg.isNull():
                self.signals.loaded.emit(self.photo_id, qimg)
        except Exception:
            pass


class _CompareDecodeSignals(QObject):
    loaded = Signal(int, QImage)  # photo_id, qimage


class _CompareDecodeTask(QRunnable):
    """Background full-resolution decoder for PK comparison panes."""

    def __init__(
        self,
        photo_id: int,
        path: Path,
        signals: _CompareDecodeSignals,
        shutdown_event: threading.Event,
    ) -> None:
        super().__init__()
        self.photo_id = photo_id
        self.path = path
        self.signals = signals
        self.shutdown_event = shutdown_event

    def run(self) -> None:
        if self.shutdown_event.is_set():
            return
        try:
            rgb = decode_full_resolution(self.path)
            if self.shutdown_event.is_set():
                return
            h, w, ch = rgb.shape
            qimg = QImage(rgb.data, w, h, w * ch, QImage.Format.Format_RGB888).copy()
            if not self.shutdown_event.is_set() and not qimg.isNull():
                self.signals.loaded.emit(self.photo_id, qimg)
        except Exception:
            pass


class _CompareSyncView(QGraphicsView):
    """Graphics view emitting & applying normalized zoom/pan coordinates across dual PK panes."""

    view_changed = Signal(float, float, float)  # scale (0.0 = fit), norm_cx, norm_cy

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._scene.addItem(self._item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setBackgroundBrush(QColor("#141416"))
        self.setFrameShape(QFrame.Shape.NoFrame)

        self._has_pixmap = False
        self._is_fit = True
        self._scale = 1.0
        self._center_norm: tuple[float, float] = (0.5, 0.5)
        self._syncing = False

        self.horizontalScrollBar().valueChanged.connect(self._on_scrolled)
        self.verticalScrollBar().valueChanged.connect(self._on_scrolled)

    @property
    def current_scale(self) -> float:
        return 0.0 if self._is_fit else self._scale

    @property
    def center_norm(self) -> tuple[float, float]:
        return self._center_norm

    def _capture_center_norm(self) -> tuple[float, float]:
        if not self._has_pixmap or self._item.pixmap().isNull():
            return 0.5, 0.5
        pm = self._item.pixmap()
        pw, ph = float(pm.width()), float(pm.height())
        if pw <= 0.0 or ph <= 0.0:
            return 0.5, 0.5
        pt = self.mapToScene(self.viewport().rect().center())
        return (
            max(0.0, min(1.0, pt.x() / pw)),
            max(0.0, min(1.0, pt.y() / ph)),
        )

    def set_pixmap(self, pm: QPixmap | None, *, preserve_view: bool = False) -> None:
        if pm is None or pm.isNull():
            self._syncing = True
            try:
                self._item.setPixmap(QPixmap())
                self._has_pixmap = False
            finally:
                self._syncing = False
            return
        self._syncing = True
        try:
            self._item.setPixmap(pm)
            self._scene.setSceneRect(pm.rect().toRectF())
            self._has_pixmap = True
        finally:
            self._syncing = False
        if not preserve_view or self._is_fit:
            self.fit_in_view(emit_signal=False)
        else:
            self.set_zoom_scale(self._scale, center_norm=self._center_norm, emit_signal=False)

    def fit_in_view(self, *, emit_signal: bool = True) -> None:
        self._is_fit = True
        self._center_norm = (0.5, 0.5)
        if self._has_pixmap and not self._item.pixmap().isNull():
            self._syncing = True
            try:
                self.resetTransform()
                self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
            finally:
                self._syncing = False
        if emit_signal:
            self.view_changed.emit(0.0, 0.5, 0.5)

    def set_zoom_scale(
        self,
        scale: float,
        *,
        center_norm: tuple[float, float] | None = None,
        emit_signal: bool = True,
    ) -> None:
        self._is_fit = False
        self._scale = max(0.25, min(4.0, float(scale)))
        if center_norm is not None:
            self._center_norm = (
                max(0.0, min(1.0, float(center_norm[0]))),
                max(0.0, min(1.0, float(center_norm[1]))),
            )
        if self._has_pixmap and not self._item.pixmap().isNull():
            self._syncing = True
            try:
                self.resetTransform()
                self.scale(self._scale, self._scale)
                pm = self._item.pixmap()
                self.centerOn(self._center_norm[0] * pm.width(), self._center_norm[1] * pm.height())
            finally:
                self._syncing = False
        if emit_signal:
            self.view_changed.emit(self._scale, self._center_norm[0], self._center_norm[1])

    def apply_sync(self, scale: float, norm_cx: float, norm_cy: float) -> None:
        if scale <= 0.0:
            self.fit_in_view(emit_signal=False)
        else:
            self.set_zoom_scale(scale, center_norm=(norm_cx, norm_cy), emit_signal=False)

    def _on_scrolled(self) -> None:
        if self._syncing or self._is_fit or not self._has_pixmap:
            return
        cx, cy = self._capture_center_norm()
        self._center_norm = (cx, cy)
        self.view_changed.emit(self._scale, cx, cy)

    def wheelEvent(self, event) -> None:
        if not self._has_pixmap:
            return
        factor = 1.18 if event.angleDelta().y() > 0 else 1.0 / 1.18
        base = self.transform().m11() if self._is_fit else self._scale
        new_scale = max(0.25, min(4.0, base * factor))
        self._syncing = True
        try:
            self._is_fit = False
            self._scale = new_scale
            self.resetTransform()
            self.scale(self._scale, self._scale)
            pm = self._item.pixmap()
            self.centerOn(self._center_norm[0] * pm.width(), self._center_norm[1] * pm.height())
        finally:
            self._syncing = False
        self.view_changed.emit(self._scale, self._center_norm[0], self._center_norm[1])

    def mouseDoubleClickEvent(self, event) -> None:
        if self._is_fit:
            self.set_zoom_scale(1.0, center_norm=self._capture_center_norm())
        else:
            self.fit_in_view()
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._has_pixmap:
            return
        if self._is_fit:
            self.fit_in_view(emit_signal=False)
        else:
            self.set_zoom_scale(self._scale, center_norm=self._center_norm, emit_signal=False)


class PhotoCompareDialog(QDialog):
    """Non-modal dual-pane comparison window supporting locking either side in-place."""

    statuses_changed = Signal(list, str)  # list[int] photo_ids, ReviewStatus value
    rating_change_requested = Signal(int, int)  # photo_id, new_rating (0..5)
    focus_detected = Signal(int, float, float, str)  # photo_id, fx, fy, focus_label

    def __init__(
        self,
        db: PhotoDatabase,
        thumb_cache: ThumbCache,
        photos: list[PhotoRecord],
        *,
        baseline_id: int | None = None,
        candidate_id: int | None = None,
        window_title: str | None = None,
        image_cache: FullResImageCache | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.thumb_cache = thumb_cache
        self._owns_image_cache = image_cache is None
        self._image_cache: FullResImageCache = (
            image_cache if image_cache is not None else FullResImageCache(self)
        )
        self.photos: list[PhotoRecord] = list(photos)
        self._by_id: dict[int, PhotoRecord] = {p.id: p for p in self.photos}
        self._id_to_index: dict[int, int] = {p.id: i for i, p in enumerate(self.photos)}

        self._left_id: int = (
            baseline_id if (baseline_id is not None and baseline_id in self._by_id) else self.photos[0].id
        )
        left_idx = self._id_to_index[self._left_id]
        if candidate_id is not None and candidate_id in self._by_id and candidate_id != self._left_id:
            self._right_id = candidate_id
        elif left_idx + 1 < len(self.photos):
            self._right_id = self.photos[left_idx + 1].id
        elif len(self.photos) >= 2:
            self._right_id = self.photos[left_idx - 1].id
        else:
            self._right_id = self._left_id
        self._locked_side: Literal["left", "right"] = "left"
        self._progress_idx: int = max(
            self._id_to_index[self._left_id],
            self._id_to_index[self._right_id],
        )
        self._seen_ids: set[int] = {self._left_id, self._right_id}

        self._full_res_cache: OrderedDict[int, QPixmap] = OrderedDict()
        self._full_res_cache_keys: dict[int, CacheKey] = {}
        self._inflight_ids: set[int] = set()
        self._film_items: dict[int, QListWidgetItem] = {}
        self._film_icon_loaded: set[int] = set()
        self._film_icon_inflight: set[int] = set()
        self._prev_film_locked_id: int | None = None
        self._prev_film_active_id: int | None = None
        self._film_initialized: bool = False
        self._side_refine_gen: dict[str, int] = {"left": 0, "right": 0}
        self._side_refining_photo_id: dict[str, int | None] = {"left": None, "right": None}
        self._refine_req_side: dict[int, tuple[Literal["left", "right"], int]] = {}
        self._next_refine_req_id: int = 0
        self._shutdown_event = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._signals = _CompareDecodeSignals(self)
        self._signals.loaded.connect(self._on_full_res_loaded)
        self._thumb_signals = _FilmThumbSignals(self)
        self._thumb_signals.loaded.connect(self._on_film_thumb_loaded)
        self._refine_signals = _FocusRefineSignals(self)
        self._refine_signals.refined.connect(self._on_side_focus_refined)
        self._dark_title_bar_applied: bool = False
        self._focus_aligned: bool = False
        self._sync_offset: tuple[float, float] = (0.0, 0.0)  # (right_cx - left_cx, right_cy - left_cy)

        self.setWindowTitle(
            window_title or f"照片 PK 对比（共 {len(self.photos)} 张，支持固定基线对比）"
        )
        self.resize(1280, 820)
        self._build_ui()
        self._init_filmstrip()
        self._bind_shortcuts()
        self.refresh_statuses_from_db()
        self._refresh_all()

    def refresh_statuses_from_db(self) -> None:
        """Sync in-memory review_status, rating, and sidecars from authoritative DB rows without mutating DB."""
        if not self.photos:
            return
        fresh_records = self.db.get_photos_by_ids([p.id for p in self.photos])
        fresh_by_id = {r.id: r for r in fresh_records}
        for p in self.photos:
            fresh = fresh_by_id.get(p.id)
            if fresh is not None:
                p.review_status = fresh.review_status
                p.rating = fresh.rating
                p.sidecars = list(fresh.sidecars)
        if hasattr(self, "lbl_left_status"):
            self._refresh_headers_and_views(reload_left=False, reload_right=False)
            self._refresh_filmstrip()

    def shutdown(self) -> None:
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        self._side_refine_gen["left"] += 1
        self._side_refine_gen["right"] += 1
        self._side_refining_photo_id["left"] = None
        self._side_refining_photo_id["right"] = None
        self._refine_req_side.clear()
        self._signals.blockSignals(True)
        self._thumb_signals.blockSignals(True)
        self._refine_signals.blockSignals(True)
        self._pool.clear()
        self._thumb_pool.clear()
        self._pool.waitForDone(1500)
        self._thumb_pool.waitForDone(1500)
        if self._owns_image_cache:
            self._image_cache.shutdown()

    def done(self, result: int) -> None:
        self.shutdown()
        super().done(result)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.shutdown()
        super().closeEvent(event)

    @property
    def left_id(self) -> int:
        """Photo ID currently shown in the left pane."""
        return self._left_id

    @property
    def right_id(self) -> int:
        """Photo ID currently shown in the right pane."""
        return self._right_id

    @property
    def locked_side(self) -> Literal["left", "right"]:
        """Which pane ('left' or 'right') is currently locked as the anchor photo."""
        return self._locked_side

    @property
    def locked_photo_id(self) -> int:
        """Photo ID currently locked (alias of baseline_id)."""
        return self._left_id if self._locked_side == "left" else self._right_id

    @property
    def active_photo_id(self) -> int:
        """Photo ID on the unlocked / switchable pane (alias of candidate_id)."""
        return self._right_id if self._locked_side == "left" else self._left_id

    @property
    def baseline_id(self) -> int:
        """Backward-compatible alias of locked_photo_id."""
        return self.locked_photo_id

    @property
    def candidate_id(self) -> int:
        """Backward-compatible alias of active_photo_id."""
        return self.active_photo_id

    @property
    def progress_index(self) -> int:
        """Monotonic frontier index in self.photos."""
        return self._progress_idx

    def _next_unseen_photo_id(self) -> int | None:
        locked_id = self.locked_photo_id
        for i in range(self._progress_idx + 1, len(self.photos)):
            pid = self.photos[i].id
            if pid != locked_id and pid not in self._seen_ids:
                return pid
        return None

    def _prev_photo_id(self) -> int | None:
        locked_id = self.locked_photo_id
        cur_idx = self._id_to_index.get(self.active_photo_id, 0)
        for i in range(cur_idx - 1, -1, -1):
            pid = self.photos[i].id
            if pid != locked_id:
                return pid
        return None

    def has_next_candidate(self) -> bool:
        """Return True if an unseen photo exists strictly beyond the monotonic frontier."""
        return self._next_unseen_photo_id() is not None

    def has_prev_candidate(self) -> bool:
        """Return True if an earlier photo exists before the active photo."""
        return self._prev_photo_id() is not None

    def lock_side(self, side: Literal["left", "right"]) -> None:
        """Lock 'left' or 'right' pane in-place without swapping pane positions.

        Switching lock auto-marks the previously locked photo as REJECT if it is not KEEP.
        """
        if side not in ("left", "right"):
            return
        if self._locked_side == side:
            left_locked = side == "left"
            self.btn_left_lock.setChecked(left_locked)
            self.btn_right_lock.setChecked(not left_locked)
            return
        prev_locked_id = self.locked_photo_id
        prev_rec = self._by_id.get(prev_locked_id)
        if prev_rec is not None and prev_rec.review_status != ReviewStatus.KEEP:
            if prev_rec.review_status != ReviewStatus.REJECT:
                self.db.set_review_status([prev_locked_id], ReviewStatus.REJECT)
                prev_rec.review_status = ReviewStatus.REJECT
                self.statuses_changed.emit([prev_locked_id], str(ReviewStatus.REJECT))
        self._locked_side = side
        self._refresh_headers_and_views(reload_left=False, reload_right=False)
        self._refresh_filmstrip([prev_locked_id])

    def toggle_lock_side(self) -> None:
        """Switch lock in-place between 'left' and 'right' panes (shortcut: L)."""
        self.lock_side("right" if self._locked_side == "left" else "left")

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Top toolbar
        top = QHBoxLayout()
        top.setSpacing(6)

        self.btn_fit = QPushButton("适应窗口 (Space)")
        self.btn_fit.clicked.connect(self.fit_all)
        top.addWidget(self.btn_fit)

        self.btn_50 = QPushButton("50%")
        self.btn_50.clicked.connect(lambda: self.set_zoom_all(0.5))
        top.addWidget(self.btn_50)

        self.btn_100 = QPushButton("100%")
        self.btn_100.clicked.connect(lambda: self.set_zoom_all(1.0))
        top.addWidget(self.btn_100)

        self.btn_200 = QPushButton("200%")
        self.btn_200.clicked.connect(lambda: self.set_zoom_all(2.0))
        top.addWidget(self.btn_200)

        self.btn_align_focus = QPushButton("对齐焦点 100%")
        self.btn_align_focus.setToolTip(
            "左右两侧分别居中到各自识别的主体/人眼焦点并缩放到 100%，拖动或切换候选时保持焦点相对对齐"
        )
        self.btn_align_focus.clicked.connect(self.align_focus_100)
        top.addWidget(self.btn_align_focus)

        self.chk_sync = QCheckBox("同步缩放/平移")
        self.chk_sync.setChecked(True)
        self.chk_sync.toggled.connect(self._on_sync_toggled)
        top.addWidget(self.chk_sync)

        self.btn_swap = QPushButton("⇄ 左右互换")
        self.btn_swap.clicked.connect(self.swap_sides)
        top.addWidget(self.btn_swap)

        top.addStretch(1)

        self.btn_keep_only_baseline = QPushButton(
            f"仅保留锁定图，其余 {max(0, len(self.photos) - 1)} 张待删"
        )
        self.btn_keep_only_baseline.setObjectName("PrimaryBtn")
        self.btn_keep_only_baseline.setToolTip("将当前锁定图标为“保留”，当前对比组中其余全部照片标为“待删”")
        self.btn_keep_only_baseline.clicked.connect(self.keep_baseline_reject_rest)
        top.addWidget(self.btn_keep_only_baseline)

        root.addLayout(top)

        # Dual side-by-side comparison panes
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # Left Pane
        self.left_card = QFrame()
        self.left_card.setObjectName("PanelSurface")
        left_layout = QVBoxLayout(self.left_card)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)

        left_hdr_row = QHBoxLayout()
        left_hdr_row.setSpacing(8)
        self.lbl_left_header = QLabel("")
        self.lbl_left_header.setWordWrap(True)
        left_hdr_row.addWidget(self.lbl_left_header, stretch=1)
        left_meta_col = QVBoxLayout()
        left_meta_col.setContentsMargins(0, 0, 0, 0)
        left_meta_col.setSpacing(2)
        self.lbl_left_status = QLabel("")
        left_meta_col.addWidget(self.lbl_left_status, alignment=Qt.AlignmentFlag.AlignRight)
        self.left_star_rating = StarRatingWidget(self)
        self.left_star_rating.setToolTip("点击为左侧照片打星（再点当前星清零）")
        self.left_star_rating.rating_changed.connect(
            lambda r: self.rating_change_requested.emit(self._left_id, r)
        )
        left_meta_col.addWidget(self.left_star_rating, alignment=Qt.AlignmentFlag.AlignRight)
        left_hdr_row.addLayout(left_meta_col)
        left_layout.addLayout(left_hdr_row)

        self.left_view = _CompareSyncView()
        self.left_view.view_changed.connect(self._on_left_view_changed)
        left_layout.addWidget(self.left_view, stretch=1)

        left_foot = QHBoxLayout()
        left_foot.setSpacing(6)
        self.btn_left_refine_focus = QPushButton("精修焦点")
        self.btn_left_refine_focus.setToolTip("按需运行 2048px 智能焦点精修（严格升档不降档）")
        self.btn_left_refine_focus.clicked.connect(lambda: self.refine_side_focus("left"))
        left_foot.addWidget(self.btn_left_refine_focus)
        left_foot.addStretch(1)

        self.btn_left_lock = QPushButton("★ 已锁定")
        self.btn_left_lock.setCheckable(True)
        self.btn_left_lock.setToolTip("锁定左侧照片作为锚点，切换时只变动右侧 (L)")
        self.btn_left_lock.clicked.connect(lambda: self.lock_side("left"))
        left_foot.addWidget(self.btn_left_lock)

        self.btn_left_keep = QPushButton("保留 [键1]")
        self.btn_left_keep.setObjectName("KeepBtn")
        self.btn_left_keep.setToolTip("将左侧照片标记为保留（快捷键 1）")
        self.btn_left_keep.clicked.connect(lambda: self._mark_one(self._left_id, ReviewStatus.KEEP))
        left_foot.addWidget(self.btn_left_keep)

        self.btn_left_reject = QPushButton("待删")
        self.btn_left_reject.setObjectName("DangerBtn")
        self.btn_left_reject.clicked.connect(lambda: self._reject_side("left"))
        left_foot.addWidget(self.btn_left_reject)

        self.btn_left_reset = QPushButton("重置")
        self.btn_left_reset.clicked.connect(lambda: self._mark_one(self._left_id, ReviewStatus.UNREVIEWED))
        left_foot.addWidget(self.btn_left_reset)

        self.btn_left_prev = QPushButton("◀")
        self.btn_left_prev.setToolTip("上一张对比候选 (←)")
        self.btn_left_prev.clicked.connect(self.prev_candidate)
        left_foot.addWidget(self.btn_left_prev)

        self.btn_left_next = QPushButton("▶")
        self.btn_left_next.setToolTip("下一张对比候选 (→)")
        self.btn_left_next.clicked.connect(self.next_candidate)
        left_foot.addWidget(self.btn_left_next)
        left_layout.addLayout(left_foot)

        # Right Pane
        self.right_card = QFrame()
        self.right_card.setObjectName("PanelSurface")
        right_layout = QVBoxLayout(self.right_card)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(6)

        right_hdr_row = QHBoxLayout()
        right_hdr_row.setSpacing(8)
        self.lbl_right_header = QLabel("")
        self.lbl_right_header.setWordWrap(True)
        right_hdr_row.addWidget(self.lbl_right_header, stretch=1)
        right_meta_col = QVBoxLayout()
        right_meta_col.setContentsMargins(0, 0, 0, 0)
        right_meta_col.setSpacing(2)
        self.lbl_right_status = QLabel("")
        right_meta_col.addWidget(self.lbl_right_status, alignment=Qt.AlignmentFlag.AlignRight)
        self.right_star_rating = StarRatingWidget(self)
        self.right_star_rating.setToolTip("点击为右侧照片打星（再点当前星清零）")
        self.right_star_rating.rating_changed.connect(
            lambda r: self.rating_change_requested.emit(self._right_id, r)
        )
        right_meta_col.addWidget(self.right_star_rating, alignment=Qt.AlignmentFlag.AlignRight)
        right_hdr_row.addLayout(right_meta_col)
        right_layout.addLayout(right_hdr_row)

        self.right_view = _CompareSyncView()
        self.right_view.view_changed.connect(self._on_right_view_changed)
        right_layout.addWidget(self.right_view, stretch=1)

        right_foot = QHBoxLayout()
        right_foot.setSpacing(6)
        self.btn_right_refine_focus = QPushButton("精修焦点")
        self.btn_right_refine_focus.setToolTip("按需运行 2048px 智能焦点精修（严格升档不降档）")
        self.btn_right_refine_focus.clicked.connect(lambda: self.refine_side_focus("right"))
        right_foot.addWidget(self.btn_right_refine_focus)
        right_foot.addStretch(1)

        self.btn_right_lock = QPushButton("锁定此图 (L)")
        self.btn_right_lock.setCheckable(True)
        self.btn_right_lock.setToolTip("原地锁定右侧照片作为锚点，切换时只变动左侧 (L)")
        self.btn_right_lock.clicked.connect(lambda: self.lock_side("right"))
        right_foot.addWidget(self.btn_right_lock)

        self.btn_right_keep = QPushButton("保留 [键2]")
        self.btn_right_keep.setObjectName("KeepBtn")
        self.btn_right_keep.setToolTip("将右侧照片标记为保留（快捷键 2）")
        self.btn_right_keep.clicked.connect(lambda: self._mark_one(self._right_id, ReviewStatus.KEEP))
        right_foot.addWidget(self.btn_right_keep)

        self.btn_right_reject = QPushButton("待删并下一张 (X)")
        self.btn_right_reject.setObjectName("DangerBtn")
        self.btn_right_reject.clicked.connect(lambda: self._reject_side("right"))
        right_foot.addWidget(self.btn_right_reject)

        self.btn_right_reset = QPushButton("重置")
        self.btn_right_reset.clicked.connect(lambda: self._mark_one(self._right_id, ReviewStatus.UNREVIEWED))
        right_foot.addWidget(self.btn_right_reset)

        self.btn_right_prev = QPushButton("◀")
        self.btn_right_prev.setToolTip("上一张对比候选 (←)")
        self.btn_right_prev.clicked.connect(self.prev_candidate)
        right_foot.addWidget(self.btn_right_prev)

        self.btn_right_next = QPushButton("▶")
        self.btn_right_next.setToolTip("下一张对比候选 (→)")
        self.btn_right_next.clicked.connect(self.next_candidate)
        right_foot.addWidget(self.btn_right_next)
        right_layout.addLayout(right_foot)

        self.btn_prev = self.btn_right_prev
        self.btn_next = self.btn_right_next

        self.splitter.addWidget(self.left_card)
        self.splitter.addWidget(self.right_card)
        self.splitter.setSizes([620, 620])
        root.addWidget(self.splitter, stretch=1)

        # Bottom Filmstrip
        film_hint = QLabel(
            "底部缩略图条：单击切换未锁定侧对比图 · 双击或右键可设为当前锁定图 · 按 L 原地切换锁定侧"
        )
        film_hint.setStyleSheet("color: #9A9AA4; font-size: 11px;")
        root.addWidget(film_hint)

        self.filmstrip = QListWidget()
        self.filmstrip.setViewMode(QListWidget.ViewMode.IconMode)
        self.filmstrip.setFlow(QListWidget.Flow.LeftToRight)
        self.filmstrip.setWrapping(False)
        self.filmstrip.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.filmstrip.setMovement(QListWidget.Movement.Static)
        self.filmstrip.setIconSize(QSize(78, 56))
        self.filmstrip.setGridSize(QSize(134, 92))
        self.filmstrip.setFixedHeight(104)
        self.filmstrip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.filmstrip.itemClicked.connect(self._on_film_clicked)
        self.filmstrip.itemDoubleClicked.connect(self._on_film_double_clicked)
        self.filmstrip.customContextMenuRequested.connect(self._on_film_context_menu)
        self.filmstrip.horizontalScrollBar().valueChanged.connect(
            lambda _v: self._queue_visible_film_icons()
        )
        root.addWidget(self.filmstrip)

    def _bind_shortcuts(self) -> None:
        for seq, fn in (
            ("Left", self.prev_candidate),
            ("Right", self.next_candidate),
            ("L", self.toggle_lock_side),
            ("Space", self._toggle_fit_100),
            ("X", self.reject_candidate_and_next),
            ("P", lambda: self._mark_one(self.active_photo_id, ReviewStatus.KEEP)),
            ("1", lambda: self._mark_one(self._left_id, ReviewStatus.KEEP)),
            ("2", lambda: self._mark_one(self._right_id, ReviewStatus.KEEP)),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    @staticmethod
    def _apply_status_badge(label: QLabel, status: ReviewStatus) -> None:
        text = PhotoCompareDialog._status_text(status)
        if status == ReviewStatus.KEEP:
            style = (
                "background: #1E6B3A; color: #FFFFFF; border: 1px solid #278A4B; "
                "border-radius: 4px; padding: 3px 8px; font-weight: 600;"
            )
        elif status == ReviewStatus.REJECT:
            style = (
                "background: #8F2424; color: #FFFFFF; border: 1px solid #B83232; "
                "border-radius: 4px; padding: 3px 8px; font-weight: 600;"
            )
        elif status == ReviewStatus.DELETED:
            style = (
                "background: #3D2828; color: #D89090; border: 1px solid #5A3838; "
                "border-radius: 4px; padding: 3px 8px;"
            )
        else:
            style = (
                "background: #2E2E34; color: #B4B4BC; border: 1px solid #45454A; "
                "border-radius: 4px; padding: 3px 8px;"
            )
        label.setText(text)
        label.setStyleSheet(style)

    @staticmethod
    def _status_text(st: ReviewStatus) -> str:
        return {
            ReviewStatus.UNREVIEWED: "状态: 未审阅",
            ReviewStatus.KEEP: "状态: 已保留",
            ReviewStatus.REJECT: "状态: 待删",
            ReviewStatus.DELETED: "状态: 已删除",
        }.get(st, str(st))

    @staticmethod
    def _short_status(st: ReviewStatus) -> str:
        return {
            ReviewStatus.KEEP: "保留",
            ReviewStatus.REJECT: "待删",
        }.get(st, "")

    def _store_pixmap_lru(self, rec: PhotoRecord, pm: QPixmap) -> None:
        self._full_res_cache[rec.id] = pm
        self._full_res_cache_keys[rec.id] = FullResImageCache.make_key(rec)
        self._full_res_cache.move_to_end(rec.id)
        while len(self._full_res_cache) > _MAX_FULL_RES_CACHE:
            old_id, _old_pm = self._full_res_cache.popitem(last=False)
            self._full_res_cache_keys.pop(old_id, None)

    def _schedule_neighbor_prefetch(self) -> None:
        if self._shutdown_event.is_set():
            return
        current_ids = {self._left_id, self._right_id}
        records: list[PhotoRecord] = []
        seen: set[int] = set()
        for pid in (self._next_unseen_photo_id(), self._prev_photo_id()):
            if pid is None or pid in current_ids or pid in seen:
                continue
            rec = self._by_id.get(pid)
            if rec is not None:
                seen.add(pid)
                records.append(rec)
        if records:
            self._image_cache.prefetch(records)

    def _best_pixmap_for(self, rec: PhotoRecord) -> tuple[QPixmap | None, bool]:
        """Return (pixmap, is_full_res), checking shared FullResImageCache first."""
        shared_img = self._image_cache.get_qimage(rec)
        if shared_img is not None and not shared_img.isNull():
            key = FullResImageCache.make_key(rec)
            cached_pm = self._full_res_cache.get(rec.id)
            if cached_pm is not None and self._full_res_cache_keys.get(rec.id) == key:
                self._full_res_cache.move_to_end(rec.id)
                return cached_pm, True
            pm = QPixmap.fromImage(shared_img)
            self._store_pixmap_lru(rec, pm)
            return pm, True

        if rec.id not in self._inflight_ids and not self._shutdown_event.is_set():
            self._inflight_ids.add(rec.id)
            self._pool.start(
                _CompareDecodeTask(rec.id, Path(rec.path), self._signals, self._shutdown_event)
            )

        tp = self.thumb_cache.get_thumb_path(rec.thumb_key)
        return (QPixmap(str(tp)) if tp is not None else None), False

    def _on_full_res_loaded(self, photo_id: int, image: QImage) -> None:
        self._inflight_ids.discard(photo_id)
        if self._shutdown_event.is_set() or image.isNull():
            return
        rec = self._by_id.get(photo_id)
        if rec is not None:
            self._image_cache.put_qimage(rec, image)
        pm = QPixmap.fromImage(image)
        if rec is not None:
            self._store_pixmap_lru(rec, pm)
        else:
            self._full_res_cache[photo_id] = pm
            self._full_res_cache.move_to_end(photo_id)
            while len(self._full_res_cache) > _MAX_FULL_RES_CACHE:
                old_id, _old_pm = self._full_res_cache.popitem(last=False)
                self._full_res_cache_keys.pop(old_id, None)

        touched_visible = False
        if photo_id == self._left_id:
            self.left_view.set_pixmap(pm, preserve_view=True)
            touched_visible = True
        if photo_id == self._right_id:
            self.right_view.set_pixmap(pm, preserve_view=True)
            touched_visible = True
        if touched_visible:
            self._schedule_neighbor_prefetch()

    def _is_refine_stale(self, side: str, gen: int) -> bool:
        return self._shutdown_event.is_set() or self._side_refine_gen.get(side) != gen

    def _cancel_side_refine(self, side: Literal["left", "right"]) -> None:
        self._side_refine_gen[side] += 1
        self._side_refining_photo_id[side] = None
        for rid, (s, _g) in list(self._refine_req_side.items()):
            if s == side:
                self._refine_req_side.pop(rid, None)
        btn = self.btn_left_refine_focus if side == "left" else self.btn_right_refine_focus
        btn.setText("精修焦点")
        btn.setEnabled(True)

    def refine_side_focus(self, side: Literal["left", "right"]) -> bool:
        """Trigger on-demand 2048px smart focus refinement for the left or right pane."""
        if side not in ("left", "right") or self._shutdown_event.is_set():
            return False
        photo_id = self._left_id if side == "left" else self._right_id
        rec = self._by_id.get(photo_id)
        if rec is None or self._side_refining_photo_id.get(side) == photo_id:
            return False

        cached_focus: tuple[float, float, str] | None
        if rec.focus_x is not None and rec.focus_y is not None:
            cached_focus = (rec.focus_x, rec.focus_y, rec.focus_label or "自动焦点")
        else:
            cached_focus = None

        cached_img = self._image_cache.get_qimage(rec)
        source_img = (
            cached_img.copy() if (cached_img is not None and not cached_img.isNull()) else None
        )

        self._side_refine_gen[side] += 1
        gen = self._side_refine_gen[side]
        self._next_refine_req_id += 1
        req_id = self._next_refine_req_id
        self._refine_req_side[req_id] = (side, gen)
        self._side_refining_photo_id[side] = photo_id

        btn = self.btn_left_refine_focus if side == "left" else self.btn_right_refine_focus
        btn.setText("精修中…")
        btn.setEnabled(False)

        self._pool.start(
            _FocusRefineTask(
                req_id,
                photo_id,
                Path(rec.path),
                cached_focus,
                self._refine_signals,
                self._shutdown_event,
                lambda _rid, s=side, g=gen: self._is_refine_stale(s, g),
                source_image=source_img,
            )
        )
        return True

    def _on_side_focus_refined(
        self,
        req_id: int,
        photo_id: int,
        focus_x: float,
        focus_y: float,
        focus_label: str,
        upgraded: bool,
    ) -> None:
        entry = self._refine_req_side.pop(req_id, None)
        if self._shutdown_event.is_set() or entry is None:
            return
        side, gen = entry
        if self._side_refine_gen.get(side) != gen:
            return
        self._side_refining_photo_id[side] = None
        btn = self.btn_left_refine_focus if side == "left" else self.btn_right_refine_focus
        btn.setText("精修焦点")
        btn.setEnabled(True)

        cur_id = self._left_id if side == "left" else self._right_id
        if cur_id != photo_id or not upgraded:
            return
        rec = self._by_id.get(photo_id)
        if rec is None:
            return
        new_label = (focus_label or "").strip() or "自动焦点"
        self.db.update_photo_focus(photo_id, focus_x, focus_y, new_label)
        rec.focus_x = focus_x
        rec.focus_y = focus_y
        rec.focus_label = new_label
        self.focus_detected.emit(photo_id, focus_x, focus_y, new_label)
        self._refresh_headers_and_views(reload_left=False, reload_right=False)

        view = self.left_view if side == "left" else self.right_view
        if self._focus_aligned:
            lx_f, ly_f = self._focus_norm_for(self._left_id)
            rx_f, ry_f = self._focus_norm_for(self._right_id)
            self._sync_offset = (rx_f - lx_f, ry_f - ly_f)
            scale_l = self.left_view.current_scale
            scale_r = self.right_view.current_scale
            target_scale = scale_l if scale_l > 0.0 else (scale_r if scale_r > 0.0 else 1.0)
            if side == "left":
                self.left_view.set_zoom_scale(target_scale, center_norm=(lx_f, ly_f), emit_signal=False)
                if self.chk_sync.isChecked():
                    self.right_view.set_zoom_scale(target_scale, center_norm=(rx_f, ry_f), emit_signal=False)
            else:
                self.right_view.set_zoom_scale(target_scale, center_norm=(rx_f, ry_f), emit_signal=False)
                if self.chk_sync.isChecked():
                    self.left_view.set_zoom_scale(target_scale, center_norm=(lx_f, ly_f), emit_signal=False)
        elif view.current_scale > 0.0:
            view.set_zoom_scale(view.current_scale, center_norm=(focus_x, focus_y), emit_signal=False)

    def _refresh_headers_and_views(self, *, reload_left: bool = True, reload_right: bool = True) -> None:
        locked_id = self.locked_photo_id
        locked_rec = self._by_id[locked_id]
        left_rec = self._by_id[self._left_id]
        right_rec = self._by_id[self._right_id]

        locked_card_style = (
            "QFrame#PanelSurface { background: #222225; border: 2px solid #C98A1B; border-radius: 6px; }"
        )
        active_card_style = (
            "QFrame#PanelSurface { background: #222225; border: 2px solid #2F96E8; border-radius: 6px; }"
        )
        locked_hdr_style = "font-weight: 600; color: #F5C451; font-size: 13px;"
        active_hdr_style = "font-weight: 600; color: #7CC4FF; font-size: 13px;"

        def _fmt_locked(rec: PhotoRecord) -> str:
            star = f" [{rec.star_text}]" if rec.rating > 0 else ""
            focus = f" · 焦点:{rec.focus_label}" if rec.focus_label else ""
            return (
                f"★ 已锁定  {rec.filename}{star}\n"
                f"质量 {rec.quality_score:.1f}  |  锐度 {rec.sharpness_score:.1f}{focus}"
            )

        def _fmt_active(rec: PhotoRecord) -> str:
            pos = self._id_to_index.get(rec.id, 0) + 1
            total = len(self.photos)
            end_hint = " · 已到最后一张" if not has_next else ""
            q_diff = rec.quality_score - locked_rec.quality_score
            s_diff = rec.sharpness_score - locked_rec.sharpness_score
            star = f" [{rec.star_text}]" if rec.rating > 0 else ""
            focus = f" · 焦点:{rec.focus_label}" if rec.focus_label else ""
            return (
                f"▸ 对比 [{pos}/{total}]{end_hint}  {rec.filename}{star}\n"
                f"质量 {rec.quality_score:.1f} ({q_diff:+.1f})  |  锐度 {rec.sharpness_score:.1f} ({s_diff:+.1f}){focus}"
            )

        left_locked = self._locked_side == "left"
        right_locked = not left_locked
        has_prev = self.has_prev_candidate()
        has_next = self.has_next_candidate()

        self.left_card.setStyleSheet(locked_card_style if left_locked else active_card_style)
        self.lbl_left_header.setStyleSheet(locked_hdr_style if left_locked else active_hdr_style)
        self.lbl_left_header.setText(_fmt_locked(left_rec) if left_locked else _fmt_active(left_rec))
        self._apply_status_badge(self.lbl_left_status, left_rec.review_status)
        if hasattr(self, "left_star_rating"):
            self.left_star_rating.set_rating(left_rec.rating)

        self.right_card.setStyleSheet(locked_card_style if right_locked else active_card_style)
        self.lbl_right_header.setStyleSheet(locked_hdr_style if right_locked else active_hdr_style)
        self.lbl_right_header.setText(_fmt_locked(right_rec) if right_locked else _fmt_active(right_rec))
        self._apply_status_badge(self.lbl_right_status, right_rec.review_status)
        if hasattr(self, "right_star_rating"):
            self.right_star_rating.set_rating(right_rec.rating)

        self.btn_left_lock.setChecked(left_locked)
        self.btn_left_lock.setText("★ 已锁定" if left_locked else "锁定此图 (L)")
        self.btn_left_lock.setStyleSheet(
            "color: #F5C451; font-weight: 600;" if left_locked else ""
        )
        self.btn_left_keep.setText("保留 [键1]")
        self.btn_left_reject.setText("待删" if left_locked else "待删并下一张 (X)")
        self.btn_left_prev.setEnabled((not left_locked) and has_prev)
        self.btn_left_next.setEnabled((not left_locked) and has_next)

        self.btn_right_lock.setChecked(right_locked)
        self.btn_right_lock.setText("★ 已锁定" if right_locked else "锁定此图 (L)")
        self.btn_right_lock.setStyleSheet(
            "color: #F5C451; font-weight: 600;" if right_locked else ""
        )
        self.btn_right_keep.setText("保留 [键2]")
        self.btn_right_reject.setText("待删" if right_locked else "待删并下一张 (X)")
        self.btn_right_prev.setEnabled((not right_locked) and has_prev)
        self.btn_right_next.setEnabled((not right_locked) and has_next)

        if reload_left and self._side_refining_photo_id.get("left") not in (None, self._left_id):
            self._cancel_side_refine("left")
        if reload_right and self._side_refining_photo_id.get("right") not in (None, self._right_id):
            self._cancel_side_refine("right")
        if reload_left or reload_right:
            self._prepare_focus_aligned_centers(reload_left=reload_left, reload_right=reload_right)
        hit_any = False
        if reload_left:
            pm_l, is_full_l = self._best_pixmap_for(left_rec)
            self.left_view.set_pixmap(pm_l, preserve_view=True)
            hit_any = hit_any or is_full_l
        if reload_right:
            pm_r, is_full_r = self._best_pixmap_for(right_rec)
            self.right_view.set_pixmap(pm_r, preserve_view=True)
            hit_any = hit_any or is_full_r
        if (reload_left or reload_right) and hit_any:
            self._schedule_neighbor_prefetch()

    def _init_filmstrip(self) -> None:
        if self._film_initialized:
            return
        self._film_initialized = True
        self._film_items.clear()
        for rec in self.photos:
            item = QListWidgetItem()
            item.setData(_PHOTO_ID_ROLE, rec.id)
            item.setToolTip(
                f"{rec.filename}  |  质量 {rec.quality_score:.1f}  |  锐度 {rec.sharpness_score:.1f}\n"
                "单击切换未锁定侧对比图，双击设为当前锁定图"
            )
            self.filmstrip.addItem(item)
            self._film_items[rec.id] = item
        self._queue_visible_film_icons()

    def _queue_visible_film_icons(self) -> None:
        if self._shutdown_event.is_set() or not self.photos:
            return
        target_ids: list[int] = []
        seen: set[int] = set()

        def _add_idx(idx: int) -> None:
            if 0 <= idx < len(self.photos):
                pid = self.photos[idx].id
                if pid not in seen:
                    seen.add(pid)
                    target_ids.append(pid)

        for i in range(min(30, len(self.photos))):
            _add_idx(i)

        for center_pid in (self.locked_photo_id, self.active_photo_id):
            cidx = self._id_to_index.get(center_pid)
            if cidx is not None:
                for i in range(cidx - 8, cidx + 12):
                    _add_idx(i)

        vp = self.filmstrip.viewport().rect()
        if not vp.isEmpty():
            top_left = self.filmstrip.itemAt(vp.left() + 4, vp.center().y())
            bottom_right = self.filmstrip.itemAt(vp.right() - 4, vp.center().y())
            if top_left is not None:
                r0 = self.filmstrip.row(top_left)
                r1 = self.filmstrip.row(bottom_right) if bottom_right is not None else r0 + 15
                for i in range(min(r0, r1) - 4, max(r0, r1) + 8):
                    _add_idx(i)

        for pid in target_ids:
            if pid in self._film_icon_loaded or pid in self._film_icon_inflight:
                continue
            rec = self._by_id.get(pid)
            if rec is None:
                continue
            tp = self.thumb_cache.get_thumb_path(rec.thumb_key)
            if tp is None:
                self._film_icon_loaded.add(pid)
                continue
            self._film_icon_inflight.add(pid)
            self._thumb_pool.start(
                _FilmThumbTask(pid, tp, self._thumb_signals, self._shutdown_event)
            )

    def _on_film_thumb_loaded(self, photo_id: int, image: QImage) -> None:
        self._film_icon_inflight.discard(photo_id)
        if self._shutdown_event.is_set() or image.isNull():
            return
        item = self._film_items.get(photo_id)
        if item is None:
            return
        self._film_icon_loaded.add(photo_id)
        item.setIcon(QIcon(QPixmap.fromImage(image)))

    def _update_filmstrip_item(self, pid: int, locked_id: int, active_id: int) -> None:
        item = self._film_items.get(pid)
        rec = self._by_id.get(pid)
        if item is None or rec is None:
            return
        role_tag = ""
        if rec.id == locked_id:
            role_tag = "★ 已锁定"
        elif rec.id == active_id:
            role_tag = "▸ 对比"
        st = self._short_status(rec.review_status)
        meta = f"{rec.quality_score:.0f}分"
        if role_tag and st:
            line2 = f"{role_tag} · {st}"
        elif role_tag or st:
            line2 = role_tag or st
        else:
            line2 = meta

        item.setText(f"{rec.filename}\n{line2}")
        if rec.review_status == ReviewStatus.KEEP:
            item.setForeground(QColor("#7BD89A"))
        elif rec.review_status == ReviewStatus.REJECT:
            item.setForeground(QColor("#FF8A8A"))
        else:
            item.setData(Qt.ItemDataRole.ForegroundRole, None)

        if rec.id == locked_id:
            item.setBackground(QColor("#3D311B"))
        elif rec.id == active_id:
            item.setBackground(QColor("#1E3852"))
        elif rec.review_status == ReviewStatus.KEEP:
            item.setBackground(QColor("#1E3326"))
        elif rec.review_status == ReviewStatus.REJECT:
            item.setBackground(QColor("#361E20"))
        else:
            item.setData(Qt.ItemDataRole.BackgroundRole, None)

    def _refresh_filmstrip(self, changed_ids: Iterable[int] | None = None) -> None:
        if not self._film_initialized:
            self._init_filmstrip()
        locked_id = self.locked_photo_id
        active_id = self.active_photo_id
        if changed_ids is None:
            target_ids: Iterable[int] = self._film_items.keys()
        else:
            merged: set[int] = set(changed_ids)
            for pid in (
                self._prev_film_locked_id,
                self._prev_film_active_id,
                locked_id,
                active_id,
            ):
                if pid is not None:
                    merged.add(pid)
            target_ids = merged
        for pid in target_ids:
            self._update_filmstrip_item(pid, locked_id, active_id)
        self._prev_film_locked_id = locked_id
        self._prev_film_active_id = active_id
        active_item = self._film_items.get(active_id)
        if active_item is not None:
            self.filmstrip.setCurrentItem(active_item)
            self.filmstrip.scrollToItem(active_item)
        self._queue_visible_film_icons()

    def _refresh_all(self) -> None:
        self._refresh_headers_and_views(reload_left=True, reload_right=True)
        self._refresh_filmstrip()

    @property
    def sync_offset(self) -> tuple[float, float]:
        """Current relative normalized pan offset (right_cx - left_cx, right_cy - left_cy)."""
        return self._sync_offset

    def _focus_norm_for(self, photo_id: int) -> tuple[float, float]:
        rec = self._by_id[photo_id]
        fx = rec.focus_x if rec.focus_x is not None else 0.5
        fy = rec.focus_y if rec.focus_y is not None else 0.5
        return (max(0.0, min(1.0, float(fx))), max(0.0, min(1.0, float(fy))))

    def _prepare_focus_aligned_centers(self, *, reload_left: bool, reload_right: bool) -> None:
        """Keep newly loaded candidate/swapped photos aligned to their own focus + current pan delta."""
        if not self._focus_aligned:
            return
        lx_f, ly_f = self._focus_norm_for(self._left_id)
        rx_f, ry_f = self._focus_norm_for(self._right_id)
        self._sync_offset = (rx_f - lx_f, ry_f - ly_f)

        scale_l = self.left_view.current_scale
        scale_r = self.right_view.current_scale
        if scale_l <= 0.0 and scale_r <= 0.0:
            return
        target_scale = scale_l if scale_l > 0.0 else scale_r

        if reload_right and not reload_left:
            cur_lx, cur_ly = self.left_view.center_norm
            dx, dy = cur_lx - lx_f, cur_ly - ly_f
            self.right_view.set_zoom_scale(
                target_scale,
                center_norm=(rx_f + dx, ry_f + dy),
                emit_signal=False,
            )
        elif reload_left and not reload_right:
            cur_rx, cur_ry = self.right_view.center_norm
            dx, dy = cur_rx - rx_f, cur_ry - ry_f
            self.left_view.set_zoom_scale(
                target_scale,
                center_norm=(lx_f + dx, ly_f + dy),
                emit_signal=False,
            )
        else:
            self.left_view.set_zoom_scale(target_scale, center_norm=(lx_f, ly_f), emit_signal=False)
            self.right_view.set_zoom_scale(target_scale, center_norm=(rx_f, ry_f), emit_signal=False)

    def _on_sync_toggled(self, checked: bool) -> None:
        if checked and self.left_view.current_scale > 0.0 and self.right_view.current_scale > 0.0:
            lx, ly = self.left_view.center_norm
            rx, ry = self.right_view.center_norm
            self._sync_offset = (rx - lx, ry - ly)

    def _on_left_view_changed(self, scale: float, cx: float, cy: float) -> None:
        if not self.chk_sync.isChecked():
            return
        if scale <= 0.0:
            self._focus_aligned = False
            self._sync_offset = (0.0, 0.0)
            self.right_view.apply_sync(0.0, 0.5, 0.5)
            return
        ox, oy = self._sync_offset
        self.right_view.apply_sync(scale, cx + ox, cy + oy)

    def _on_right_view_changed(self, scale: float, cx: float, cy: float) -> None:
        if not self.chk_sync.isChecked():
            return
        if scale <= 0.0:
            self._focus_aligned = False
            self._sync_offset = (0.0, 0.0)
            self.left_view.apply_sync(0.0, 0.5, 0.5)
            return
        ox, oy = self._sync_offset
        self.left_view.apply_sync(scale, cx - ox, cy - oy)

    def fit_all(self) -> None:
        self._focus_aligned = False
        self._sync_offset = (0.0, 0.0)
        self.left_view.fit_in_view(emit_signal=False)
        self.right_view.fit_in_view(emit_signal=False)

    def set_zoom_all(self, scale: float) -> None:
        self.left_view.set_zoom_scale(scale, emit_signal=False)
        self.right_view.set_zoom_scale(scale, emit_signal=False)

    def _toggle_fit_100(self) -> None:
        if self.left_view.current_scale <= 0.0:
            self.set_zoom_all(1.0)
        else:
            self.fit_all()

    def align_focus_100(self) -> None:
        lx, ly = self._focus_norm_for(self._left_id)
        rx, ry = self._focus_norm_for(self._right_id)
        self._focus_aligned = True
        self._sync_offset = (rx - lx, ry - ly)
        self.left_view.set_zoom_scale(1.0, center_norm=(lx, ly), emit_signal=False)
        self.right_view.set_zoom_scale(1.0, center_norm=(rx, ry), emit_signal=False)

    def set_baseline(self, photo_id: int) -> None:
        if photo_id not in self._by_id:
            return
        if photo_id == self.locked_photo_id:
            return
        old_locked = self.locked_photo_id
        self._seen_ids.add(photo_id)
        if self._locked_side == "left":
            self._left_id = photo_id
            if self._right_id == photo_id:
                self._right_id = old_locked
        else:
            self._right_id = photo_id
            if self._left_id == photo_id:
                self._left_id = old_locked
        self._refresh_all()

    def set_candidate(self, photo_id: int) -> None:
        if photo_id not in self._by_id:
            return
        if photo_id == self.locked_photo_id and len(self.photos) > 1:
            return
        self._seen_ids.add(photo_id)
        if self._locked_side == "left":
            self._right_id = photo_id
            self._refresh_headers_and_views(reload_left=False, reload_right=True)
        else:
            self._left_id = photo_id
            self._refresh_headers_and_views(reload_left=True, reload_right=False)
        self._refresh_filmstrip([photo_id])

    def swap_sides(self) -> None:
        if len(self.photos) <= 1:
            return
        self._cancel_side_refine("left")
        self._cancel_side_refine("right")
        self._left_id, self._right_id = self._right_id, self._left_id
        self._refresh_all()

    def promote_candidate_to_baseline(self) -> None:
        """Switch lock to the current unlocked photo and advance the other pane."""
        if len(self.photos) <= 1:
            return
        self.toggle_lock_side()
        self.next_candidate()

    def next_candidate(self) -> bool:
        next_id = self._next_unseen_photo_id()
        if next_id is None:
            return False
        self._progress_idx = max(self._progress_idx, self._id_to_index[next_id])
        self._seen_ids.add(next_id)
        if self._locked_side == "left":
            self._right_id = next_id
            self._refresh_headers_and_views(reload_left=False, reload_right=True)
        else:
            self._left_id = next_id
            self._refresh_headers_and_views(reload_left=True, reload_right=False)
        self._refresh_filmstrip([next_id])
        return True

    def prev_candidate(self) -> bool:
        prev_id = self._prev_photo_id()
        if prev_id is None:
            return False
        self._seen_ids.add(prev_id)
        if self._locked_side == "left":
            self._right_id = prev_id
            self._refresh_headers_and_views(reload_left=False, reload_right=True)
        else:
            self._left_id = prev_id
            self._refresh_headers_and_views(reload_left=True, reload_right=False)
        self._refresh_filmstrip([prev_id])
        return True

    def _reject_side(self, side: Literal["left", "right"]) -> None:
        if side == self._locked_side:
            self._mark_one(self.locked_photo_id, ReviewStatus.REJECT)
        else:
            self.reject_candidate_and_next()

    def _mark_one(self, photo_id: int, status: ReviewStatus) -> None:
        rec = self._by_id.get(photo_id)
        if rec is None:
            return
        self.db.set_review_status([photo_id], status)
        rec.review_status = status
        self._refresh_headers_and_views(reload_left=False, reload_right=False)
        self._refresh_filmstrip([photo_id])
        self.statuses_changed.emit([photo_id], str(status))

    def reject_candidate_and_next(self) -> None:
        self._mark_one(self.active_photo_id, ReviewStatus.REJECT)
        self.next_candidate()

    def keep_baseline_reject_rest(self) -> None:
        keep_id = self.locked_photo_id
        reject_ids = [p.id for p in self.photos if p.id != keep_id]
        self.db.set_review_status([keep_id], ReviewStatus.KEEP)
        self._by_id[keep_id].review_status = ReviewStatus.KEEP
        if reject_ids:
            self.db.set_review_status(reject_ids, ReviewStatus.REJECT)
            for pid in reject_ids:
                self._by_id[pid].review_status = ReviewStatus.REJECT
        self._refresh_headers_and_views(reload_left=False, reload_right=False)
        self._refresh_filmstrip([keep_id, *reject_ids])
        self.statuses_changed.emit([keep_id], str(ReviewStatus.KEEP))
        if reject_ids:
            self.statuses_changed.emit(reject_ids, str(ReviewStatus.REJECT))

    def _on_film_clicked(self, item: QListWidgetItem) -> None:
        pid = item.data(_PHOTO_ID_ROLE)
        if pid is not None:
            self.set_candidate(int(pid))

    def _on_film_double_clicked(self, item: QListWidgetItem) -> None:
        pid = item.data(_PHOTO_ID_ROLE)
        if pid is not None:
            self.set_baseline(int(pid))

    def _on_film_context_menu(self, pos) -> None:
        item = self.filmstrip.itemAt(pos)
        if item is None:
            return
        pid = item.data(_PHOTO_ID_ROLE)
        if pid is None:
            return
        pid_int = int(pid)
        menu = QMenu(self.filmstrip)
        act_pin = menu.addAction("设为当前锁定图")
        act_cand = menu.addAction("放到未锁定侧对比")
        menu.addSeparator()
        act_keep = menu.addAction("标记为保留")
        act_rej = menu.addAction("标记为待删")

        act_pin.triggered.connect(lambda: self.set_baseline(pid_int))
        act_cand.triggered.connect(lambda: self.set_candidate(pid_int))
        act_keep.triggered.connect(lambda: self._mark_one(pid_int, ReviewStatus.KEEP))
        act_rej.triggered.connect(lambda: self._mark_one(pid_int, ReviewStatus.REJECT))
        menu.exec(self.filmstrip.viewport().mapToGlobal(pos))
