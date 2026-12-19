"""Non-modal side-by-side PK comparison window with pinned baseline and live triage sync."""

from __future__ import annotations

import threading
from collections import OrderedDict
from pathlib import Path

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
from photo_recycle.ui.win_native import apply_dark_title_bar

_PHOTO_ID_ROLE = Qt.ItemDataRole.UserRole + 1
_MAX_FULL_RES_CACHE = 8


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
            self._item.setPixmap(QPixmap())
            self._has_pixmap = False
            return
        self._item.setPixmap(pm)
        self._scene.setSceneRect(pm.rect().toRectF())
        self._has_pixmap = True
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
    """Non-modal PK comparison window with a pinned left baseline and swappable right candidate."""

    statuses_changed = Signal(list, str)  # list[int] photo_ids, ReviewStatus value

    def __init__(
        self,
        db: PhotoDatabase,
        thumb_cache: ThumbCache,
        photos: list[PhotoRecord],
        *,
        baseline_id: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.thumb_cache = thumb_cache
        self.photos: list[PhotoRecord] = list(photos)
        self._by_id: dict[int, PhotoRecord] = {p.id: p for p in self.photos}

        self._baseline_id: int = (
            baseline_id if (baseline_id is not None and baseline_id in self._by_id) else self.photos[0].id
        )
        other_ids = [p.id for p in self.photos if p.id != self._baseline_id]
        self._candidate_id: int = other_ids[0] if other_ids else self._baseline_id

        self._full_res_cache: OrderedDict[int, QPixmap] = OrderedDict()
        self._inflight_ids: set[int] = set()
        self._shutdown_event = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._signals = _CompareDecodeSignals(self)
        self._signals.loaded.connect(self._on_full_res_loaded)
        self._dark_title_bar_applied: bool = False

        self.setWindowTitle(f"照片 PK 对比（共 {len(self.photos)} 张，支持固定基线对比）")
        self.resize(1280, 820)
        self._build_ui()
        self._bind_shortcuts()
        self._refresh_all()

    def shutdown(self) -> None:
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        self._signals.blockSignals(True)
        self._pool.clear()
        self._pool.waitForDone(1500)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.shutdown()
        super().closeEvent(event)

    @property
    def baseline_id(self) -> int:
        return self._baseline_id

    @property
    def candidate_id(self) -> int:
        return self._candidate_id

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
        self.btn_align_focus.setToolTip("左右两侧分别居中到各自识别的主体/人眼焦点并缩放到 100%")
        self.btn_align_focus.clicked.connect(self.align_focus_100)
        top.addWidget(self.btn_align_focus)

        self.chk_sync = QCheckBox("同步缩放/平移")
        self.chk_sync.setChecked(True)
        top.addWidget(self.chk_sync)

        self.btn_swap = QPushButton("⇄ 左右互换")
        self.btn_swap.clicked.connect(self.swap_sides)
        top.addWidget(self.btn_swap)

        top.addStretch(1)

        self.btn_keep_only_baseline = QPushButton("仅保留基线，其余待删")
        self.btn_keep_only_baseline.setObjectName("PrimaryBtn")
        self.btn_keep_only_baseline.setToolTip("将左侧固定基线标为“保留”，当前对比组中其余全部照片标为“待删”")
        self.btn_keep_only_baseline.clicked.connect(self.keep_baseline_reject_rest)
        top.addWidget(self.btn_keep_only_baseline)

        root.addLayout(top)

        # Dual side-by-side comparison panes
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # Left Pane: Pinned Baseline
        left_card = QFrame()
        left_card.setObjectName("PanelSurface")
        left_card.setStyleSheet(
            "QFrame#PanelSurface { background: #222225; border: 2px solid #C98A1B; border-radius: 6px; }"
        )
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)

        self.lbl_left_header = QLabel("")
        self.lbl_left_header.setWordWrap(True)
        self.lbl_left_header.setStyleSheet("font-weight: 600; color: #F5C451; font-size: 13px;")
        left_layout.addWidget(self.lbl_left_header)

        self.left_view = _CompareSyncView()
        self.left_view.view_changed.connect(self._on_left_view_changed)
        left_layout.addWidget(self.left_view, stretch=1)

        left_foot = QHBoxLayout()
        left_foot.setSpacing(6)
        self.lbl_left_status = QLabel("")
        left_foot.addWidget(self.lbl_left_status, stretch=1)

        self.btn_left_keep = QPushButton("保留 (1)")
        self.btn_left_keep.setObjectName("KeepBtn")
        self.btn_left_keep.clicked.connect(lambda: self._mark_one(self._baseline_id, ReviewStatus.KEEP))
        left_foot.addWidget(self.btn_left_keep)

        self.btn_left_reject = QPushButton("待删")
        self.btn_left_reject.setObjectName("DangerBtn")
        self.btn_left_reject.clicked.connect(lambda: self._mark_one(self._baseline_id, ReviewStatus.REJECT))
        left_foot.addWidget(self.btn_left_reject)

        self.btn_left_reset = QPushButton("重置")
        self.btn_left_reset.clicked.connect(lambda: self._mark_one(self._baseline_id, ReviewStatus.UNREVIEWED))
        left_foot.addWidget(self.btn_left_reset)
        left_layout.addLayout(left_foot)

        # Right Pane: Active Challenger
        right_card = QFrame()
        right_card.setObjectName("PanelSurface")
        right_card.setStyleSheet(
            "QFrame#PanelSurface { background: #222225; border: 2px solid #2F96E8; border-radius: 6px; }"
        )
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(6)

        self.lbl_right_header = QLabel("")
        self.lbl_right_header.setWordWrap(True)
        self.lbl_right_header.setStyleSheet("font-weight: 600; color: #7CC4FF; font-size: 13px;")
        right_layout.addWidget(self.lbl_right_header)

        self.right_view = _CompareSyncView()
        self.right_view.view_changed.connect(self._on_right_view_changed)
        right_layout.addWidget(self.right_view, stretch=1)

        right_foot = QHBoxLayout()
        right_foot.setSpacing(6)
        self.lbl_right_status = QLabel("")
        right_foot.addWidget(self.lbl_right_status, stretch=1)

        self.btn_promote_baseline = QPushButton("设为基线 (S)")
        self.btn_promote_baseline.setObjectName("PrimaryBtn")
        self.btn_promote_baseline.setToolTip("把右侧当前更满意的照片固定到左侧作为新基线，并自动切换下一张对比")
        self.btn_promote_baseline.clicked.connect(self.promote_candidate_to_baseline)
        right_foot.addWidget(self.btn_promote_baseline)

        self.btn_right_keep = QPushButton("保留 (P)")
        self.btn_right_keep.setObjectName("KeepBtn")
        self.btn_right_keep.clicked.connect(lambda: self._mark_one(self._candidate_id, ReviewStatus.KEEP))
        right_foot.addWidget(self.btn_right_keep)

        self.btn_right_reject = QPushButton("待删并下一张 (X)")
        self.btn_right_reject.setObjectName("DangerBtn")
        self.btn_right_reject.clicked.connect(self.reject_candidate_and_next)
        right_foot.addWidget(self.btn_right_reject)

        self.btn_prev = QPushButton("◀")
        self.btn_prev.setToolTip("上一张对比候选 (←)")
        self.btn_prev.clicked.connect(self.prev_candidate)
        right_foot.addWidget(self.btn_prev)

        self.btn_next = QPushButton("▶")
        self.btn_next.setToolTip("下一张对比候选 (→)")
        self.btn_next.clicked.connect(self.next_candidate)
        right_foot.addWidget(self.btn_next)
        right_layout.addLayout(right_foot)

        self.splitter.addWidget(left_card)
        self.splitter.addWidget(right_card)
        self.splitter.setSizes([620, 620])
        root.addWidget(self.splitter, stretch=1)

        # Bottom Filmstrip
        film_hint = QLabel("底部缩略图条：单击切换右侧对比图 · 双击或右键可固定为左侧对比基线（共选中并加入对比的照片）")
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
        root.addWidget(self.filmstrip)

    def _bind_shortcuts(self) -> None:
        for seq, fn in (
            ("Left", self.prev_candidate),
            ("Right", self.next_candidate),
            ("Space", self._toggle_fit_100),
            ("S", self.promote_candidate_to_baseline),
            ("X", self.reject_candidate_and_next),
            ("P", lambda: self._mark_one(self._candidate_id, ReviewStatus.KEEP)),
            ("1", lambda: self._mark_one(self._baseline_id, ReviewStatus.KEEP)),
            ("2", lambda: self._mark_one(self._candidate_id, ReviewStatus.KEEP)),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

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

    def _best_pixmap_for(self, rec: PhotoRecord) -> tuple[QPixmap | None, bool]:
        """Return (pixmap, is_full_res) and queue async full-res decode if not cached."""
        full = self._full_res_cache.get(rec.id)
        if full is not None:
            self._full_res_cache.move_to_end(rec.id)
            return full, True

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
        pm = QPixmap.fromImage(image)
        self._full_res_cache[photo_id] = pm
        self._full_res_cache.move_to_end(photo_id)
        while len(self._full_res_cache) > _MAX_FULL_RES_CACHE:
            self._full_res_cache.popitem(last=False)

        if photo_id == self._baseline_id:
            self.left_view.set_pixmap(pm, preserve_view=True)
        if photo_id == self._candidate_id:
            self.right_view.set_pixmap(pm, preserve_view=True)

    def _refresh_headers_and_views(self, *, reload_left: bool = True, reload_right: bool = True) -> None:
        base = self._by_id[self._baseline_id]
        cand = self._by_id[self._candidate_id]

        b_star = f" [{base.star_text}]" if base.rating > 0 else ""
        b_focus = f" · 焦点:{base.focus_label}" if base.focus_label else ""
        self.lbl_left_header.setText(
            f"📌 固定基线  {base.filename}{b_star}\n"
            f"质量 {base.quality_score:.1f}  |  锐度 {base.sharpness_score:.1f}{b_focus}"
        )
        self.lbl_left_status.setText(self._status_text(base.review_status))

        cand_list = [p.id for p in self.photos if p.id != self._baseline_id]
        cand_pos = (cand_list.index(cand.id) + 1) if cand.id in cand_list else 1
        cand_total = max(1, len(cand_list))
        q_diff = cand.quality_score - base.quality_score
        s_diff = cand.sharpness_score - base.sharpness_score
        c_star = f" [{cand.star_text}]" if cand.rating > 0 else ""
        c_focus = f" · 焦点:{cand.focus_label}" if cand.focus_label else ""
        self.lbl_right_header.setText(
            f"⚔️ 对比 [{cand_pos}/{cand_total}]  {cand.filename}{c_star}\n"
            f"质量 {cand.quality_score:.1f} ({q_diff:+.1f})  |  锐度 {cand.sharpness_score:.1f} ({s_diff:+.1f}){c_focus}"
        )
        self.lbl_right_status.setText(self._status_text(cand.review_status))

        if reload_left:
            pm_l, _ = self._best_pixmap_for(base)
            self.left_view.set_pixmap(pm_l, preserve_view=True)
        if reload_right:
            pm_r, _ = self._best_pixmap_for(cand)
            self.right_view.set_pixmap(pm_r, preserve_view=True)

        self.btn_promote_baseline.setEnabled(cand.id != base.id)
        self.btn_prev.setEnabled(len(self.photos) > 1)
        self.btn_next.setEnabled(len(self.photos) > 1)

    def _refresh_filmstrip(self) -> None:
        self.filmstrip.clear()
        for rec in self.photos:
            role_tag = ""
            if rec.id == self._baseline_id:
                role_tag = "📌 基线"
            elif rec.id == self._candidate_id:
                role_tag = "⚔️ 对比"
            st = self._short_status(rec.review_status)
            meta = f"{rec.quality_score:.0f}分"
            if role_tag and st:
                line2 = f"{role_tag} · {st}"
            elif role_tag or st:
                line2 = role_tag or st
            else:
                line2 = meta

            item = QListWidgetItem(f"{rec.filename}\n{line2}")
            item.setData(_PHOTO_ID_ROLE, rec.id)
            tp = self.thumb_cache.get_thumb_path(rec.thumb_key)
            if tp is not None:
                item.setIcon(QIcon(str(tp)))
            item.setToolTip(
                f"{rec.filename}  |  质量 {rec.quality_score:.1f}  |  锐度 {rec.sharpness_score:.1f}\n"
                "单击对比，双击固定为左侧基线"
            )
            if rec.id == self._baseline_id:
                item.setBackground(QColor("#3D311B"))
            elif rec.id == self._candidate_id:
                item.setBackground(QColor("#1E3852"))
            self.filmstrip.addItem(item)
            if rec.id == self._candidate_id:
                self.filmstrip.setCurrentItem(item)

    def _refresh_all(self) -> None:
        self._refresh_headers_and_views(reload_left=True, reload_right=True)
        self._refresh_filmstrip()

    def _on_left_view_changed(self, scale: float, cx: float, cy: float) -> None:
        if self.chk_sync.isChecked():
            self.right_view.apply_sync(scale, cx, cy)

    def _on_right_view_changed(self, scale: float, cx: float, cy: float) -> None:
        if self.chk_sync.isChecked():
            self.left_view.apply_sync(scale, cx, cy)

    def fit_all(self) -> None:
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
        base = self._by_id[self._baseline_id]
        cand = self._by_id[self._candidate_id]
        bx = base.focus_x if base.focus_x is not None else 0.5
        by = base.focus_y if base.focus_y is not None else 0.5
        cx = cand.focus_x if cand.focus_x is not None else 0.5
        cy = cand.focus_y if cand.focus_y is not None else 0.5
        self.left_view.set_zoom_scale(1.0, center_norm=(bx, by), emit_signal=False)
        self.right_view.set_zoom_scale(1.0, center_norm=(cx, cy), emit_signal=False)

    def set_baseline(self, photo_id: int) -> None:
        if photo_id not in self._by_id:
            return
        if photo_id == self._baseline_id:
            return
        old_base = self._baseline_id
        self._baseline_id = photo_id
        if self._candidate_id == photo_id:
            self._candidate_id = old_base
        self._refresh_all()

    def set_candidate(self, photo_id: int) -> None:
        if photo_id not in self._by_id:
            return
        if photo_id == self._baseline_id and len(self.photos) > 1:
            return
        self._candidate_id = photo_id
        self._refresh_headers_and_views(reload_left=False, reload_right=True)
        self._refresh_filmstrip()

    def swap_sides(self) -> None:
        if len(self.photos) <= 1:
            return
        self._baseline_id, self._candidate_id = self._candidate_id, self._baseline_id
        self._refresh_all()

    def promote_candidate_to_baseline(self) -> None:
        """Promote right candidate to pinned left baseline and advance right to next photo."""
        if len(self.photos) <= 1:
            return
        old_cand = self._candidate_id
        old_base = self._baseline_id
        if old_cand == old_base:
            return
        self._baseline_id = old_cand
        others = [p.id for p in self.photos if p.id != self._baseline_id]
        if len(others) == 1:
            self._candidate_id = others[0]
        else:
            all_ids = [p.id for p in self.photos]
            cur_idx = all_ids.index(old_cand)
            next_id = others[0]
            for offset in range(1, len(all_ids)):
                cand_id = all_ids[(cur_idx + offset) % len(all_ids)]
                if cand_id != self._baseline_id and cand_id != old_base:
                    next_id = cand_id
                    break
            self._candidate_id = next_id
        self._refresh_all()

    def _step_candidate(self, delta: int) -> None:
        others = [p.id for p in self.photos if p.id != self._baseline_id]
        if not others:
            return
        if self._candidate_id not in others:
            self._candidate_id = others[0]
        else:
            idx = (others.index(self._candidate_id) + delta) % len(others)
            self._candidate_id = others[idx]
        self._refresh_headers_and_views(reload_left=False, reload_right=True)
        self._refresh_filmstrip()

    def next_candidate(self) -> None:
        self._step_candidate(1)

    def prev_candidate(self) -> None:
        self._step_candidate(-1)

    def _mark_one(self, photo_id: int, status: ReviewStatus) -> None:
        rec = self._by_id.get(photo_id)
        if rec is None:
            return
        self.db.set_review_status([photo_id], status)
        rec.review_status = status
        self._refresh_headers_and_views(reload_left=False, reload_right=False)
        self._refresh_filmstrip()
        self.statuses_changed.emit([photo_id], str(status))

    def reject_candidate_and_next(self) -> None:
        self._mark_one(self._candidate_id, ReviewStatus.REJECT)
        self.next_candidate()

    def keep_baseline_reject_rest(self) -> None:
        keep_id = self._baseline_id
        reject_ids = [p.id for p in self.photos if p.id != keep_id]
        self.db.set_review_status([keep_id], ReviewStatus.KEEP)
        self._by_id[keep_id].review_status = ReviewStatus.KEEP
        if reject_ids:
            self.db.set_review_status(reject_ids, ReviewStatus.REJECT)
            for pid in reject_ids:
                self._by_id[pid].review_status = ReviewStatus.REJECT
        self._refresh_headers_and_views(reload_left=False, reload_right=False)
        self._refresh_filmstrip()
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
        act_pin = menu.addAction("📌 固定为对比基线")
        act_cand = menu.addAction("⚔️ 放到右侧对比")
        menu.addSeparator()
        act_keep = menu.addAction("标记为保留")
        act_rej = menu.addAction("标记为待删")

        act_pin.triggered.connect(lambda: self.set_baseline(pid_int))
        act_cand.triggered.connect(lambda: self.set_candidate(pid_int))
        act_keep.triggered.connect(lambda: self._mark_one(pid_int, ReviewStatus.KEEP))
        act_rej.triggered.connect(lambda: self._mark_one(pid_int, ReviewStatus.REJECT))
        menu.exec(self.filmstrip.viewport().mapToGlobal(pos))
