"""Side-by-side burst comparison dialog with synchronized zoom & pan."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.core.decoder import decode_full_resolution
from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.win_native import apply_dark_title_bar


class _SyncView(QGraphicsView):
    """Graphics view that notifies siblings of zoom/scroll changes."""

    view_changed = Signal(object, float, float)  # transform, h_ratio, v_ratio

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._scene.addItem(self._item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setBackgroundBrush(QColor("#141416"))
        self._syncing = False

    def set_pixmap(self, pm: QPixmap) -> None:
        self._item.setPixmap(pm)
        self._scene.setSceneRect(pm.rect().toRectF())
        self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)

    def _emit_sync(self) -> None:
        if self._syncing:
            return
        hbar = self.horizontalScrollBar()
        vbar = self.verticalScrollBar()
        h_ratio = (
            (hbar.value() - hbar.minimum()) / max(1, hbar.maximum() - hbar.minimum())
            if hbar.maximum() > hbar.minimum()
            else 0.5
        )
        v_ratio = (
            (vbar.value() - vbar.minimum()) / max(1, vbar.maximum() - vbar.minimum())
            if vbar.maximum() > vbar.minimum()
            else 0.5
        )
        self.view_changed.emit(self.transform(), h_ratio, v_ratio)

    def apply_sync(self, transform, h_ratio: float, v_ratio: float) -> None:
        self._syncing = True
        try:
            self.setTransform(transform)
            hbar = self.horizontalScrollBar()
            vbar = self.verticalScrollBar()
            hbar.setValue(int(hbar.minimum() + h_ratio * (hbar.maximum() - hbar.minimum())))
            vbar.setValue(int(vbar.minimum() + v_ratio * (vbar.maximum() - vbar.minimum())))
        finally:
            self._syncing = False

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)
        self._emit_sync()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        if not self._syncing:
            self._emit_sync()


class BurstCompareDialog(QDialog):
    """Side-by-side burst/duplicate review window with one-click best preservation."""

    statuses_updated = Signal()

    def __init__(
        self,
        db: PhotoDatabase,
        thumb_cache: ThumbCache,
        burst_group_id: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.thumb_cache = thumb_cache
        self.burst_group_id = burst_group_id
        self.photos = db.get_burst_group_photos(burst_group_id)
        self._views: list[_SyncView] = []
        self._status_labels: dict[int, QLabel] = {}
        self._dark_title_bar_applied: bool = False

        self.setWindowTitle(f"连拍组 #{burst_group_id} 并排对比（共 {len(self.photos)} 张）")
        self.resize(1160, 740)
        self._build_ui()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("滚轮可同步缩放所有连拍画面，拖拽可同步平移对比合焦锐度："))
        top_bar.addStretch(1)

        btn_fit = QPushButton("全部适应窗口")
        btn_fit.clicked.connect(self._fit_all)
        top_bar.addWidget(btn_fit)

        btn_100 = QPushButton("同步 100% 对焦")
        btn_100.clicked.connect(self._zoom_100_all)
        top_bar.addWidget(btn_100)

        btn_keep_best = QPushButton("仅保留★最佳，其余标为待删")
        btn_keep_best.setObjectName("PrimaryBtn")
        btn_keep_best.clicked.connect(self._keep_best_reject_rest)
        top_bar.addWidget(btn_keep_best)

        root.addLayout(top_bar)

        grid = QGridLayout()
        grid.setSpacing(8)
        display_photos = self.photos[:4]
        cols = 2 if len(display_photos) > 1 else 1

        for idx, rec in enumerate(display_photos):
            card = QFrame()
            card.setFrameShape(QFrame.Shape.StyledPanel)
            card.setStyleSheet("QFrame { background: #242427; border: 1px solid #3C3C42; border-radius: 6px; }")
            clayout = QVBoxLayout(card)
            clayout.setContentsMargins(8, 8, 8, 8)

            best_tag = "  ★ 组内最佳" if rec.is_burst_best else ""
            star_tag = f"  [{rec.star_text}]" if rec.rating > 0 else ""
            title = QLabel(
                f"{rec.filename}{star_tag}{best_tag}  |  锐度 {rec.sharpness_score:.1f}  |  质量 {rec.quality_score:.0f}"
            )
            title.setStyleSheet(
                "font-weight: 600; color: #F5C451;" if rec.is_burst_best else "font-weight: 600;"
            )
            clayout.addWidget(title)

            view = _SyncView()
            view.view_changed.connect(lambda tr, hr, vr, src=view: self._sync_views(src, tr, hr, vr))
            pm = self._load_best_pixmap(rec)
            if pm is not None:
                view.set_pixmap(pm)
            self._views.append(view)
            clayout.addWidget(view, stretch=1)

            foot = QHBoxLayout()
            st_lbl = QLabel(self._status_text(rec.review_status))
            self._status_labels[rec.id] = st_lbl
            foot.addWidget(st_lbl)
            foot.addStretch(1)

            b_keep = QPushButton("保留")
            b_keep.setObjectName("KeepBtn")
            b_keep.clicked.connect(lambda _=False, r=rec: self._set_one(r, ReviewStatus.KEEP))
            b_rej = QPushButton("标为待删")
            b_rej.setObjectName("DangerBtn")
            b_rej.clicked.connect(lambda _=False, r=rec: self._set_one(r, ReviewStatus.REJECT))
            foot.addWidget(b_keep)
            foot.addWidget(b_rej)
            clayout.addLayout(foot)

            grid.addWidget(card, idx // cols, idx % cols)

        root.addLayout(grid, stretch=1)

        if len(self.photos) > 4:
            root.addWidget(QLabel(f"提示：该连拍组共有 {len(self.photos)} 张，对比窗口展示前 4 张。"))

    def _load_best_pixmap(self, rec: PhotoRecord) -> QPixmap | None:
        try:
            rgb = decode_full_resolution(Path(rec.path))
            from PySide6.QtGui import QImage

            h, w, ch = rgb.shape
            qimg = QImage(rgb.data, w, h, w * ch, QImage.Format.Format_RGB888).copy()
            return QPixmap.fromImage(qimg)
        except Exception:
            tp = self.thumb_cache.get_thumb_path(rec.thumb_key)
            return QPixmap(str(tp)) if tp else None

    @staticmethod
    def _status_text(st: ReviewStatus) -> str:
        return {
            ReviewStatus.UNREVIEWED: "状态: 未审阅",
            ReviewStatus.KEEP: "状态: 已保留",
            ReviewStatus.REJECT: "状态: 待删",
            ReviewStatus.DELETED: "状态: 已删除",
        }.get(st, str(st))

    def _sync_views(self, src: _SyncView, tr, hr: float, vr: float) -> None:
        for v in self._views:
            if v is not src:
                v.apply_sync(tr, hr, vr)

    def _fit_all(self) -> None:
        for v in self._views:
            v.fitInView(v._item, Qt.AspectRatioMode.KeepAspectRatio)

    def _zoom_100_all(self) -> None:
        for v in self._views:
            v.resetTransform()

    def _set_one(self, rec: PhotoRecord, status: ReviewStatus) -> None:
        self.db.set_review_status([rec.id], status)
        rec.review_status = status
        lbl = self._status_labels.get(rec.id)
        if lbl:
            lbl.setText(self._status_text(status))
        self.statuses_updated.emit()

    def _keep_best_reject_rest(self) -> None:
        keep_ids = [p.id for p in self.photos if p.is_burst_best]
        reject_ids = [p.id for p in self.photos if not p.is_burst_best]
        if keep_ids:
            self.db.set_review_status(keep_ids, ReviewStatus.KEEP)
        if reject_ids:
            self.db.set_review_status(reject_ids, ReviewStatus.REJECT)
        for p in self.photos:
            p.review_status = ReviewStatus.KEEP if p.is_burst_best else ReviewStatus.REJECT
            lbl = self._status_labels.get(p.id)
            if lbl:
                lbl.setText(self._status_text(p.review_status))
        self.statuses_updated.emit()
