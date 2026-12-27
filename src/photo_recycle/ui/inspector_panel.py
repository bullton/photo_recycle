"""Right-side dual preview inspector: fit-to-view loupe + 100% focus crop box + compact info dock."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from PySide6.QtCore import QEvent, QObject, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.core.aircraft_focus import AIRCRAFT_PART_LABELS
from photo_recycle.core.decoder import decode_full_resolution
from photo_recycle.core.focus_detector import detect_smart_focus
from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.image_cache import FullResImageCache
from photo_recycle.ui.theme import format_bytes


_FOCUS_REFINE_MAX_DIM: int = 2048
_COARSE_FOCUS_LABELS: frozenset[str] = frozenset({"", "自动焦点", "中心", "锐度焦点"})


def _focus_label_tier(label: str) -> int:
    """Rate semantic precision tier of a focus label to prevent downgrades/jitter.

    - Tier 3 (highest, skip re-refinement): non-empty and ends with "眼"
      (e.g. "人眼", "鸟眼", "猫眼", "狗眼") or in AIRCRAFT_PART_LABELS
    - Tier 2 (specific object class): non-empty and not in coarse/subject labels
    - Tier 1 (generic foreground subject): "主体"
    - Tier 0 (coarse fallback): "", "自动焦点", "中心", "锐度焦点"
    """
    text = (label or "").strip()
    if not text or text in _COARSE_FOCUS_LABELS:
        return 0
    if text == "主体":
        return 1
    if text.endswith("眼") or text in AIRCRAFT_PART_LABELS:
        return 3
    return 2


def _should_refine_cached_focus(cached_focus: tuple[float, float, str] | None) -> bool:
    """Return True when cached focus is missing or below eye-level precision (Tier < 3)."""
    if cached_focus is None:
        return True
    return _focus_label_tier(cached_focus[2]) < 3


def _resize_for_focus_refine(rgb: np.ndarray, max_dim: int = _FOCUS_REFINE_MAX_DIM) -> np.ndarray:
    """Downscale RGB image so its longest edge is at most ``max_dim`` pixels."""
    h, w = rgb.shape[:2]
    longest = max(h, w)
    if longest <= max_dim or longest <= 0:
        return rgb
    scale = float(max_dim) / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_AREA)


def _qimage_to_rgb_array(image: QImage) -> np.ndarray | None:
    """Convert a QImage to a contiguous (H, W, 3) uint8 RGB ndarray, respecting bytesPerLine padding."""
    if image.isNull():
        return None
    rgb_img = (
        image
        if image.format() == QImage.Format.Format_RGB888
        else image.convertToFormat(QImage.Format.Format_RGB888)
    )
    if rgb_img.isNull():
        return None
    w = rgb_img.width()
    h = rgb_img.height()
    if w <= 0 or h <= 0:
        return None
    bpl = rgb_img.bytesPerLine()
    row_bytes = w * 3
    if bpl < row_bytes:
        return None
    ptr = rgb_img.constBits()
    needed = bpl * h
    if len(ptr) < needed:
        return None
    buf = np.frombuffer(ptr, dtype=np.uint8, count=needed)
    return buf.reshape((h, bpl))[:, :row_bytes].reshape((h, w, 3)).copy()


class _FullResSignals(QObject):
    loaded = Signal(int, QImage, float, float, str, bool)  # req_id, image, fx, fy, label, newly_detected


class _FullResTask(QRunnable):
    """Background full-resolution decoder with optional smart focus refinement."""

    def __init__(
        self,
        req_id: int,
        path: Path,
        cached_focus: tuple[float, float, str] | None,
        signals: _FullResSignals,
        shutdown_event: threading.Event,
        is_stale: Callable[[int], bool],
        *,
        enable_full_res_refine: bool = False,
    ) -> None:
        super().__init__()
        self.req_id = req_id
        self.path = path
        self.cached_focus = cached_focus
        self.signals = signals
        self.shutdown_event = shutdown_event
        self.is_stale = is_stale
        self.enable_full_res_refine = enable_full_res_refine

    def run(self) -> None:
        if self.shutdown_event.is_set() or self.is_stale(self.req_id):
            return
        try:
            rgb = decode_full_resolution(self.path)
            if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                return
            if self.cached_focus is None:
                if self.enable_full_res_refine:
                    work_rgb = _resize_for_focus_refine(rgb, _FOCUS_REFINE_MAX_DIM)
                    if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                        return
                    focus_res = detect_smart_focus(work_rgb)
                    if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                        return
                    fx, fy, label = focus_res.x, focus_res.y, focus_res.label
                    newly_detected = True
                else:
                    fx, fy, label = 0.5, 0.5, "自动焦点"
                    newly_detected = False
            else:
                fx, fy, label = self.cached_focus
                newly_detected = False
                if self.enable_full_res_refine and _should_refine_cached_focus(self.cached_focus):
                    work_rgb = _resize_for_focus_refine(rgb, _FOCUS_REFINE_MAX_DIM)
                    if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                        return
                    focus_res = detect_smart_focus(work_rgb)
                    if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                        return
                    new_label = focus_res.label or "自动焦点"
                    if _focus_label_tier(new_label) > _focus_label_tier(label):
                        fx, fy, label = focus_res.x, focus_res.y, new_label
                        newly_detected = True
            if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                return
            h, w, ch = rgb.shape
            bytes_per_line = w * ch
            qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()
            if not self.shutdown_event.is_set() and not self.is_stale(self.req_id):
                self.signals.loaded.emit(self.req_id, qimg, fx, fy, label or "自动焦点", newly_detected)
        except Exception:
            pass


class _FocusRefineSignals(QObject):
    refined = Signal(int, int, float, float, str, bool)  # req_id, photo_id, fx, fy, label, upgraded


class _FocusRefineTask(QRunnable):
    """On-demand background 2048px smart focus refiner with strict tier-upgrade semantics."""

    def __init__(
        self,
        req_id: int,
        photo_id: int,
        path: Path,
        cached_focus: tuple[float, float, str] | None,
        signals: _FocusRefineSignals,
        shutdown_event: threading.Event,
        is_stale: Callable[[int], bool],
        *,
        source_image: QImage | None = None,
    ) -> None:
        super().__init__()
        self.req_id = req_id
        self.photo_id = photo_id
        self.path = path
        self.cached_focus = cached_focus
        self.signals = signals
        self.shutdown_event = shutdown_event
        self.is_stale = is_stale
        self.source_image = source_image

    def run(self) -> None:
        if self.shutdown_event.is_set() or self.is_stale(self.req_id):
            return
        try:
            rgb: np.ndarray | None = None
            if self.source_image is not None and not self.source_image.isNull():
                rgb = _qimage_to_rgb_array(self.source_image)
            if rgb is None:
                if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                    return
                rgb = decode_full_resolution(self.path)
            if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                return
            work_rgb = _resize_for_focus_refine(rgb, _FOCUS_REFINE_MAX_DIM)
            if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                return
            focus_res = detect_smart_focus(work_rgb)
            if self.shutdown_event.is_set() or self.is_stale(self.req_id):
                return
            new_fx = float(focus_res.x)
            new_fy = float(focus_res.y)
            new_label = (focus_res.label or "").strip() or "自动焦点"
            if self.cached_focus is None:
                out_fx, out_fy, out_label, upgraded = new_fx, new_fy, new_label, True
            else:
                old_fx, old_fy, old_label = self.cached_focus
                old_label_clean = (old_label or "").strip() or "自动焦点"
                if _focus_label_tier(new_label) > _focus_label_tier(old_label_clean):
                    out_fx, out_fy, out_label, upgraded = new_fx, new_fy, new_label, True
                else:
                    out_fx, out_fy, out_label, upgraded = float(old_fx), float(old_fy), old_label_clean, False
            if not self.shutdown_event.is_set() and not self.is_stale(self.req_id):
                self.signals.refined.emit(
                    self.req_id,
                    self.photo_id,
                    out_fx,
                    out_fy,
                    out_label,
                    upgraded,
                )
        except Exception:
            if not self.shutdown_event.is_set() and not self.is_stale(self.req_id):
                if self.cached_focus is not None:
                    old_fx, old_fy, old_label = self.cached_focus
                    self.signals.refined.emit(
                        self.req_id,
                        self.photo_id,
                        float(old_fx),
                        float(old_fy),
                        (old_label or "").strip() or "自动焦点",
                        False,
                    )
                else:
                    self.signals.refined.emit(
                        self.req_id,
                        self.photo_id,
                        0.5,
                        0.5,
                        "自动焦点",
                        False,
                    )


class LoupeView(QGraphicsView):
    """Fit-to-view upper preview with focus reticle overlay and click-to-inspect support."""

    focus_point_selected = Signal(float, float)  # normalized (nx, ny) in [0, 1]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._scene.addItem(self._item)

        self._reticle = QGraphicsRectItem()
        pen = QPen(QColor("#4CC2FF"), 2.0)
        pen.setCosmetic(True)
        self._reticle.setPen(pen)
        self._reticle.setBrush(QBrush(QColor(76, 194, 255, 28)))
        self._reticle.setZValue(10)
        self._reticle.setVisible(False)
        self._scene.addItem(self._reticle)

        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor("#141416"))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self._has_pixmap = False

    def set_pixmap(self, pm: QPixmap | None) -> None:
        if pm is None or pm.isNull():
            self._item.setPixmap(QPixmap())
            self._reticle.setVisible(False)
            self._has_pixmap = False
            return
        self._item.setPixmap(pm)
        self._scene.setSceneRect(pm.rect().toRectF())
        self._has_pixmap = True
        self.fit_in_view()

    def fit_in_view(self) -> None:
        if self._has_pixmap and not self._item.pixmap().isNull():
            self.resetTransform()
            self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)

    def set_focus_rect(self, x0: float, y0: float, w: float, h: float) -> None:
        if not self._has_pixmap or self._item.pixmap().isNull() or w <= 0.0 or h <= 0.0:
            self._reticle.setVisible(False)
            return
        pm = self._item.pixmap()
        pw = float(pm.width())
        ph = float(pm.height())
        self._reticle.setRect(QRectF(x0 * pw, y0 * ph, w * pw, h * ph))
        self._reticle.setVisible(True)

    def _emit_point(self, view_pos) -> None:
        if not self._has_pixmap or self._item.pixmap().isNull():
            return
        pm = self._item.pixmap()
        pw = float(pm.width())
        ph = float(pm.height())
        if pw <= 0.0 or ph <= 0.0:
            return
        scene_pt = self.mapToScene(view_pos)
        nx = max(0.0, min(1.0, scene_pt.x() / pw))
        ny = max(0.0, min(1.0, scene_pt.y() / ph))
        self.focus_point_selected.emit(nx, ny)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._emit_point(event.position().toPoint())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_point(event.position().toPoint())
        super().mouseMoveEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._has_pixmap:
            self.fit_in_view()


class FocusCropView(QGraphicsView):
    """Dedicated 100% (1:1 pixel) / 200% focus detail viewer with drag-to-pan sync."""

    viewport_changed = Signal(float, float, float, float)  # norm x0, y0, w, h
    zoom_scale_changed = Signal(float)  # current scale factor (1.0 = 100%)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._scene.addItem(self._item)

        self.setRenderHints(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#141416"))
        self.setFrameShape(QFrame.Shape.NoFrame)

        self._scale = 1.0
        self._focus_norm: tuple[float, float] = (0.5, 0.5)
        self._has_pixmap = False
        self._syncing = False

        self.horizontalScrollBar().valueChanged.connect(self._on_scrollbar_moved)
        self.verticalScrollBar().valueChanged.connect(self._on_scrollbar_moved)

    @property
    def current_scale(self) -> float:
        return self._scale

    @property
    def focus_norm(self) -> tuple[float, float]:
        return self._focus_norm

    def set_pixmap(
        self,
        pm: QPixmap | None,
        focus_norm: tuple[float, float] = (0.5, 0.5),
        scale: float | None = None,
    ) -> None:
        if scale is not None:
            self._scale = max(0.5, min(4.0, scale))
        self._focus_norm = (
            max(0.0, min(1.0, float(focus_norm[0]))),
            max(0.0, min(1.0, float(focus_norm[1]))),
        )
        if pm is None or pm.isNull():
            self._item.setPixmap(QPixmap())
            self._has_pixmap = False
            self.viewport_changed.emit(0.0, 0.0, 0.0, 0.0)
            return

        self._item.setPixmap(pm)
        self._scene.setSceneRect(pm.rect().toRectF())
        self._has_pixmap = True
        self._apply_scale_and_center()

    def _apply_scale_and_center(self) -> None:
        if not self._has_pixmap or self._item.pixmap().isNull():
            return
        self._syncing = True
        try:
            self.resetTransform()
            self.scale(self._scale, self._scale)
            pm = self._item.pixmap()
            self.centerOn(self._focus_norm[0] * pm.width(), self._focus_norm[1] * pm.height())
        finally:
            self._syncing = False
        self._emit_viewport()

    def center_on_normalized(self, nx: float, ny: float) -> None:
        self._focus_norm = (max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))
        if not self._has_pixmap or self._item.pixmap().isNull():
            return
        self._syncing = True
        try:
            pm = self._item.pixmap()
            self.centerOn(self._focus_norm[0] * pm.width(), self._focus_norm[1] * pm.height())
        finally:
            self._syncing = False
        self._emit_viewport()

    def set_zoom_scale(self, scale: float) -> None:
        self._scale = max(0.5, min(4.0, scale))
        self._apply_scale_and_center()
        self.zoom_scale_changed.emit(self._scale)

    def toggle_100_200(self) -> None:
        target = 2.0 if abs(self._scale - 1.0) < 0.05 else 1.0
        self.set_zoom_scale(target)

    def visible_norm_rect(self) -> tuple[float, float, float, float]:
        if not self._has_pixmap or self._item.pixmap().isNull():
            return 0.0, 0.0, 0.0, 0.0
        pm = self._item.pixmap()
        pw = float(pm.width())
        ph = float(pm.height())
        if pw <= 0.0 or ph <= 0.0:
            return 0.0, 0.0, 0.0, 0.0
        vis_scene = self.mapToScene(self.viewport().rect()).boundingRect()
        clipped = vis_scene.intersected(QRectF(0.0, 0.0, pw, ph))
        if clipped.isEmpty():
            return 0.0, 0.0, 0.0, 0.0
        return (
            clipped.left() / pw,
            clipped.top() / ph,
            clipped.width() / pw,
            clipped.height() / ph,
        )

    def _emit_viewport(self) -> None:
        x0, y0, w, h = self.visible_norm_rect()
        self.viewport_changed.emit(x0, y0, w, h)

    def _on_scrollbar_moved(self) -> None:
        if self._syncing or not self._has_pixmap:
            return
        x0, y0, w, h = self.visible_norm_rect()
        if w > 0.0 and h > 0.0:
            self._focus_norm = (x0 + w * 0.5, y0 + h * 0.5)
        self.viewport_changed.emit(x0, y0, w, h)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self._has_pixmap:
            return
        factor = 1.2 if event.angleDelta().y() > 0 else 1.0 / 1.2
        new_scale = max(0.5, min(4.0, self._scale * factor))
        if abs(new_scale - self._scale) < 1e-4:
            return
        self._scale = new_scale
        self._syncing = True
        try:
            self.resetTransform()
            self.scale(self._scale, self._scale)
            pm = self._item.pixmap()
            self.centerOn(self._focus_norm[0] * pm.width(), self._focus_norm[1] * pm.height())
        finally:
            self._syncing = False
        self.zoom_scale_changed.emit(self._scale)
        self._emit_viewport()

    def mouseDoubleClickEvent(self, event) -> None:
        self.toggle_100_200()
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._has_pixmap:
            self._syncing = True
            try:
                pm = self._item.pixmap()
                self.centerOn(self._focus_norm[0] * pm.width(), self._focus_norm[1] * pm.height())
            finally:
                self._syncing = False
            self._emit_viewport()


class HistogramWidget(QWidget):
    """Compact 64-bin luminance histogram with shadow/highlight clipping markers."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bins: list[int] = []
        self.setFixedHeight(44)

    def set_histogram(self, bins: list[int]) -> None:
        self._bins = bins
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.fillRect(rect, QColor("#161618"))
        painter.setPen(QColor("#333338"))
        painter.drawRect(rect)

        if not self._bins:
            painter.end()
            return

        n = len(self._bins)
        w = float(rect.width())
        h = float(rect.height() - 4)
        bottom = float(rect.bottom() - 1)

        path = QPainterPath()
        path.moveTo(rect.left(), bottom)
        for i, val in enumerate(self._bins):
            x = rect.left() + (i / max(1, n - 1)) * w
            y = bottom - (min(1000, max(0, val)) / 1000.0) * h
            path.lineTo(x, y)
        path.lineTo(rect.right(), bottom)
        path.closeSubpath()

        painter.setBrush(QColor(170, 195, 225, 110))
        painter.setPen(QColor("#8FB4DB"))
        painter.drawPath(path)

        if self._bins[0] > 350:
            painter.fillRect(rect.left(), rect.top(), 4, rect.height(), QColor("#3E78D8"))
        if self._bins[-1] > 350:
            painter.fillRect(rect.right() - 4, rect.top(), 4, rect.height(), QColor("#E04343"))

        painter.end()


class StarRatingWidget(QWidget):
    """Compact clickable 0..5 star rating editor (re-clicking current star clears to 0)."""

    rating_changed = Signal(int)  # 0..5

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rating = 0
        self._hover_rating = 0
        self._interactive = True

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)

        self._star_buttons: list[QPushButton] = []
        for idx in range(1, 6):
            btn = QPushButton("☆", self)
            btn.setFlat(True)
            btn.setFixedSize(20, 20)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"设为 {idx} 星（再点当前星清零）")
            btn.clicked.connect(lambda _checked=False, v=idx: self._on_star_clicked(v))
            btn.installEventFilter(self)
            layout.addWidget(btn)
            self._star_buttons.append(btn)

        self._clear_btn = QPushButton("×", self)
        self._clear_btn.setFlat(True)
        self._clear_btn.setFixedSize(18, 20)
        self._clear_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setToolTip("清除星级 (0)")
        self._clear_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #8A8A94; "
            "font-size: 13px; padding: 0; } "
            "QPushButton:hover { color: #FFFFFF; } "
            "QPushButton:disabled { color: #4A4A52; }"
        )
        self._clear_btn.clicked.connect(self._on_clear_clicked)
        layout.addWidget(self._clear_btn)

        self._refresh_stars()

    def rating(self) -> int:
        return self._rating

    def set_rating(self, rating: int) -> None:
        self._rating = max(0, min(5, int(rating)))
        self._hover_rating = 0
        self._refresh_stars()

    def set_interactive(self, enabled: bool) -> None:
        self._interactive = bool(enabled)
        if not self._interactive:
            self._hover_rating = 0
        for btn in self._star_buttons:
            btn.setEnabled(self._interactive)
        self._clear_btn.setEnabled(self._interactive)
        self._refresh_stars()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self._interactive and watched in self._star_buttons:
            etype = event.type()
            if etype == QEvent.Type.Enter:
                self._hover_rating = self._star_buttons.index(watched) + 1  # type: ignore[arg-type]
                self._refresh_stars()
            elif etype == QEvent.Type.Leave:
                self._hover_rating = 0
                self._refresh_stars()
        return super().eventFilter(watched, event)

    def _refresh_stars(self) -> None:
        active_val = self._hover_rating if self._hover_rating > 0 else self._rating
        for idx, btn in enumerate(self._star_buttons, start=1):
            is_lit = idx <= active_val
            btn.setText("★" if is_lit else "☆")
            if not self._interactive:
                color = "#5A5A62" if is_lit else "#44444A"
            elif self._hover_rating > 0 and is_lit:
                color = "#FFD56B"
            elif is_lit:
                color = "#F5C451"
            else:
                color = "#666670"
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {color}; "
                "font-size: 15px; padding: 0; }"
            )

    def _on_star_clicked(self, star_value: int) -> None:
        if not self._interactive:
            return
        new_rating = 0 if self._rating == star_value else star_value
        self._rating = new_rating
        self._hover_rating = 0
        self._refresh_stars()
        self.rating_changed.emit(new_rating)

    def _on_clear_clicked(self) -> None:
        if not self._interactive:
            return
        self._rating = 0
        self._hover_rating = 0
        self._refresh_stars()
        self.rating_changed.emit(0)


class InspectorPanel(QWidget):
    """Right-hand detail inspector with fit preview, dedicated 100% focus box, and compact info tabs."""

    mark_status_requested = Signal(int, str)  # photo_id, ReviewStatus value
    rating_change_requested = Signal(int, int)  # photo_id, new_rating (0..5)
    compare_burst_requested = Signal(int)  # burst_group_id
    compare_selected_requested = Signal()
    compare_list_requested = Signal()
    focus_detected = Signal(int, float, float, str)  # photo_id, fx, fy, focus_label

    def __init__(
        self,
        thumb_cache: ThumbCache,
        parent: QWidget | None = None,
        *,
        image_cache: FullResImageCache | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("InspectorPanel")
        self.thumb_cache = thumb_cache
        self.image_cache: FullResImageCache | None = image_cache
        self._pending_prefetch: tuple[PhotoRecord, ...] = ()
        self._current_record: PhotoRecord | None = None
        self._selected_count: int = 0
        self._grid_photo_count: int = 0
        self._req_id = 0
        self._pending_req: tuple[int, Path, tuple[float, float, str] | None] | None = None
        self._full_res_loaded_for_id: int | None = None
        self._full_res_pixmap: QPixmap | None = None
        self._full_res_image: QImage | None = None
        self._refine_req_id = 0
        self._refining_photo_id: int | None = None
        self._focus_refined_note = False
        self._focus_upgraded_for_id: int | None = None
        self._auto_focus_norm: tuple[float, float] = (0.5, 0.5)
        self._auto_focus_label: str = "自动焦点"
        self._focus_norm: tuple[float, float] = (0.5, 0.5)
        self._user_moved_focus = False

        self._shutdown_event = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._signals = _FullResSignals(self)
        self._signals.loaded.connect(self._on_full_res_loaded)
        self._refine_signals = _FocusRefineSignals(self)
        self._refine_signals.refined.connect(self._on_focus_refined)

        self._full_res_timer = QTimer(self)
        self._full_res_timer.setSingleShot(True)
        self._full_res_timer.setInterval(30)
        self._full_res_timer.timeout.connect(self._dispatch_full_res_task)

        self._build_ui()

    def cancel_pending_loads(self) -> None:
        """
        Cancel scheduled/in-flight full-resolution decode tasks without shutting down the panel.
        """
        self._full_res_timer.stop()
        self._pending_req = None
        self._req_id += 1
        self._refine_req_id += 1
        self._refining_photo_id = None
        self._reset_refine_button(enabled=self._current_record is not None)
        self._pool.clear()
        self._pool.waitForDone(500)

    def shutdown(self) -> None:
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        self._full_res_timer.stop()
        self._pending_req = None
        self._req_id += 1
        self._refine_req_id += 1
        self._refining_photo_id = None
        self._signals.blockSignals(True)
        self._refine_signals.blockSignals(True)
        self._pool.clear()
        self._pool.waitForDone(1500)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.lbl_title = QLabel("未选择照片")
        self.lbl_title.setMinimumWidth(0)
        self.lbl_title.setStyleSheet("font-weight: 600; font-size: 13px;")
        hdr.addWidget(self.lbl_title, stretch=1)
        layout.addLayout(hdr)

        # Resizable Dual Preview Splitter (Top: Fit Preview, Bottom: 100% Focus Crop)
        self.preview_splitter = QSplitter(Qt.Orientation.Vertical)
        self.preview_splitter.setChildrenCollapsible(False)

        self.loupe = LoupeView()
        self.loupe.setMinimumHeight(140)
        self.loupe.focus_point_selected.connect(self._on_loupe_point_selected)
        self.preview_splitter.addWidget(self.loupe)

        focus_box = QWidget()
        focus_box.setMinimumHeight(150)
        focus_layout = QVBoxLayout(focus_box)
        focus_layout.setContentsMargins(0, 2, 0, 0)
        focus_layout.setSpacing(4)

        focus_hdr = QHBoxLayout()
        focus_hdr.setContentsMargins(2, 0, 2, 0)
        focus_hdr.setSpacing(4)
        self.lbl_focus_status = QLabel("100% 焦点特写")
        self.lbl_focus_status.setStyleSheet("color: #9ED0F6; font-size: 11px; font-weight: 600;")
        focus_hdr.addWidget(self.lbl_focus_status, stretch=1)

        preset_style = "padding: 2px 6px; font-size: 11px;"
        self.btn_zoom_50 = QPushButton("50%")
        self.btn_zoom_100 = QPushButton("100%")
        self.btn_zoom_200 = QPushButton("200%")
        for btn, scale in (
            (self.btn_zoom_50, 0.5),
            (self.btn_zoom_100, 1.0),
            (self.btn_zoom_200, 2.0),
        ):
            btn.setCheckable(True)
            btn.setStyleSheet(preset_style)
            btn.clicked.connect(lambda _checked=False, s=scale: self._on_zoom_preset(s))
            focus_hdr.addWidget(btn)
        self.btn_zoom_100.setChecked(True)

        self.btn_reset_focus = QPushButton("回焦点")
        self.btn_reset_focus.setToolTip("重新居中到自动检测的焦点区域")
        self.btn_reset_focus.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_reset_focus.clicked.connect(self._on_reset_focus)
        focus_hdr.addWidget(self.btn_reset_focus)

        self.btn_refine_focus = QPushButton("精修焦点")
        self.btn_refine_focus.setToolTip("按需运行 2048px 智能焦点精修（严格升档不降档）")
        self.btn_refine_focus.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_refine_focus.clicked.connect(self.refine_current_focus)
        focus_hdr.addWidget(self.btn_refine_focus)
        focus_layout.addLayout(focus_hdr)

        self.loupe_100 = FocusCropView()
        self.loupe_100.viewport_changed.connect(self._on_focus_viewport_changed)
        self.loupe_100.zoom_scale_changed.connect(self._on_focus_scale_changed)
        focus_layout.addWidget(self.loupe_100, stretch=1)

        self.preview_splitter.addWidget(focus_box)
        self.preview_splitter.setStretchFactor(0, 1)
        self.preview_splitter.setStretchFactor(1, 1)
        self.preview_splitter.setSizes([260, 240])
        layout.addWidget(self.preview_splitter, stretch=1)

        # Quick Triage Action Row
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.btn_keep = QPushButton("保留 (P)")
        self.btn_keep.setObjectName("KeepBtn")
        self.btn_keep.clicked.connect(lambda: self._emit_mark(ReviewStatus.KEEP))

        self.btn_reject = QPushButton("待删 (X)")
        self.btn_reject.setObjectName("DangerBtn")
        self.btn_reject.clicked.connect(lambda: self._emit_mark(ReviewStatus.REJECT))

        self.btn_unreview = QPushButton("重置 (U)")
        self.btn_unreview.clicked.connect(lambda: self._emit_mark(ReviewStatus.UNREVIEWED))

        self.btn_burst_compare = QPushButton("连拍对比 (C)")
        self.btn_burst_compare.setEnabled(False)
        self._update_compare_button()
        self.btn_burst_compare.clicked.connect(self._on_compare_clicked)

        actions.addWidget(self.btn_keep)
        actions.addWidget(self.btn_reject)
        actions.addWidget(self.btn_unreview)
        actions.addWidget(self.btn_burst_compare)
        layout.addLayout(actions)

        # Compact Star Rating Row
        rating_row = QHBoxLayout()
        rating_row.setContentsMargins(2, 0, 2, 0)
        rating_row.setSpacing(6)
        lbl_rating = QLabel("星级:")
        lbl_rating.setStyleSheet("color: #A8A8B2; font-size: 12px;")
        lbl_rating.setToolTip("点击打星（0–5 键同样支持，再点当前星清零）")
        rating_row.addWidget(lbl_rating)
        self.star_rating = StarRatingWidget(self)
        self.star_rating.setToolTip("点击打星（0–5 键同样支持，再点当前星清零）")
        self.star_rating.rating_changed.connect(self._emit_rating)
        rating_row.addWidget(self.star_rating)
        rating_row.addStretch(1)
        layout.addLayout(rating_row)

        # Compact Collapsible Info Dock (Histogram + Quality | EXIF + File Links)
        self.info_tabs = QTabWidget()
        self.info_tabs.setObjectName("InspectorTabs")
        self.info_tabs.setDocumentMode(True)
        self.info_tabs.tabBarClicked.connect(self._on_info_tab_clicked)

        self.btn_toggle_info = QPushButton("收起 ▾")
        self.btn_toggle_info.setCheckable(True)
        self.btn_toggle_info.setChecked(False)
        self.btn_toggle_info.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_toggle_info.clicked.connect(self._on_toggle_info)
        self.info_tabs.setCornerWidget(self.btn_toggle_info, Qt.Corner.TopRightCorner)

        # Tab 1: Histogram + Quality Metrics
        tab_quality = QWidget()
        q_layout = QVBoxLayout(tab_quality)
        q_layout.setContentsMargins(2, 4, 2, 2)
        q_layout.setSpacing(4)

        self.histogram = HistogramWidget()
        q_layout.addWidget(self.histogram)

        self.lbl_quality = QLabel("")
        self.lbl_quality.setWordWrap(True)
        self.lbl_quality.setStyleSheet(
            "background: #1B1B1D; padding: 5px 7px; border-radius: 5px; font-size: 12px;"
        )
        q_layout.addWidget(self.lbl_quality)
        self.info_tabs.addTab(tab_quality, "质量与直方图")

        # Tab 2: EXIF + Linked Paths (scrollable)
        tab_exif = QScrollArea()
        tab_exif.setWidgetResizable(True)
        tab_exif.setFrameShape(QFrame.Shape.NoFrame)
        tab_exif_inner = QWidget()
        e_layout = QVBoxLayout(tab_exif_inner)
        e_layout.setContentsMargins(2, 4, 2, 2)
        e_layout.setSpacing(4)

        self.lbl_exif = QLabel("")
        self.lbl_exif.setWordWrap(True)
        self.lbl_exif.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_exif.setStyleSheet(
            "background: #1B1B1D; padding: 5px 7px; border-radius: 5px; color: #C2C2CA; font-size: 12px;"
        )
        e_layout.addWidget(self.lbl_exif)

        self.lbl_links = QLabel("")
        self.lbl_links.setWordWrap(True)
        self.lbl_links.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_links.setStyleSheet(
            "background: #1B1B1D; padding: 5px 7px; border-radius: 5px; color: #A6B8CC; font-size: 11px;"
        )
        e_layout.addWidget(self.lbl_links)
        e_layout.addStretch(1)
        tab_exif.setWidget(tab_exif_inner)
        self.info_tabs.addTab(tab_exif, "EXIF 与文件")

        self.info_tabs.setFixedHeight(152)
        layout.addWidget(self.info_tabs)

        self._set_empty_state()

    def _on_toggle_info(self, collapsed: bool) -> None:
        self.btn_toggle_info.setText("展开 ▴" if collapsed else "收起 ▾")
        for i in range(self.info_tabs.count()):
            self.info_tabs.widget(i).setVisible(not collapsed)
        if collapsed:
            tab_h = max(28, self.info_tabs.tabBar().sizeHint().height() + 2)
            self.info_tabs.setFixedHeight(tab_h)
        else:
            self.info_tabs.setFixedHeight(152)

    def _on_info_tab_clicked(self, _index: int) -> None:
        if self.btn_toggle_info.isChecked():
            self.btn_toggle_info.setChecked(False)
            self._on_toggle_info(False)

    def _reset_refine_button(self, *, enabled: bool) -> None:
        self.btn_refine_focus.setText("精修焦点")
        self.btn_refine_focus.setEnabled(enabled)

    def _set_empty_state(self) -> None:
        self._full_res_pixmap = None
        self._full_res_image = None
        self._refining_photo_id = None
        self._focus_refined_note = False
        self._focus_upgraded_for_id = None
        self.loupe.set_pixmap(None)
        self.loupe_100.set_pixmap(None, scale=1.0)
        self.histogram.set_histogram([])
        self.lbl_focus_status.setText("100% 焦点特写")
        self.lbl_quality.setText("选择照片后，下方框自动定位焦点 100% 细节；点击上方预览可切换查看位置。")
        self.lbl_exif.setText("")
        self.lbl_links.setText("")
        self.btn_keep.setEnabled(False)
        self.btn_reject.setEnabled(False)
        self.btn_unreview.setEnabled(False)
        self.star_rating.set_rating(0)
        self.star_rating.set_interactive(False)
        self._update_compare_button()
        self.btn_reset_focus.setEnabled(False)
        self._reset_refine_button(enabled=False)
        for btn in (self.btn_zoom_50, self.btn_zoom_100, self.btn_zoom_200):
            btn.setEnabled(False)
        self._sync_zoom_buttons(1.0)

    def _update_info_texts(self, rec: PhotoRecord, position: int = 0, total: int = 0) -> None:
        pos_prefix = f"[{position}/{total}]  " if position > 0 and total > 0 else ""
        self.lbl_title.setText(f"{pos_prefix}{rec.filename}  [{rec.format_badge}]")
        self.histogram.set_histogram(rec.histogram)

        defects = "、".join(rec.defect_labels) if rec.defect_labels else "无明显缺陷"
        status_text = {
            ReviewStatus.UNREVIEWED: "未审阅",
            ReviewStatus.KEEP: "已保留",
            ReviewStatus.REJECT: "已标待删",
            ReviewStatus.DELETED: "已删除",
        }.get(rec.review_status, str(rec.review_status))

        rating_str = f"{'★' * rec.rating}{'☆' * (5 - rec.rating)} ({rec.rating}星)" if rec.rating > 0 else "无星级"
        vision_parts: list[str] = []
        if rec.aesthetic_score is not None or rec.is_utility:
            aes_tag = "废片/工具" if rec.is_utility else "摄影"
            aes_val = f"{rec.aesthetic_score:+.2f}" if rec.aesthetic_score is not None else "--"
            vision_parts.append(f"美学 {aes_val}({aes_tag})")
        if rec.face_count > 0:
            fq_s = f"{rec.face_quality:.2f}" if rec.face_quality is not None else "--"
            fs_s = f"{rec.face_sharpness:.1f}" if rec.face_sharpness is not None else "--"
            eye_s = f"{rec.min_eye_openness:.2f}" if rec.min_eye_openness is not None else "--"
            vision_parts.append(f"人脸{rec.face_count} · 质{fq_s} · 锐{fs_s} · 眼{eye_s}")
        if rec.safe_shutter_risk:
            vision_parts.append("慢门风险")
        vision_line = ("\n" + "  |  ".join(vision_parts)) if vision_parts else ""

        self.lbl_quality.setText(
            f"{status_text}  |  质量 {rec.quality_score:.1f}  |  {rating_str}  |  {defects}\n"
            f"锐度 {rec.sharpness_score:.1f} · 过曝 {rec.overexposed_ratio*100:.1f}% · "
            f"欠曝 {rec.underexposed_ratio*100:.1f}% · 亮度 {rec.mean_luma:.0f} · 熵 {rec.entropy:.2f}"
            f"{vision_line}"
        )

        exif_parts = [
            rec.exif.get("camera", rec.camera_model),
            rec.exif.get("lens", ""),
            rec.exif.get("focal_length", ""),
            rec.exif.get("f_number", ""),
            rec.exif.get("exposure", ""),
            rec.exif.get("iso", ""),
        ]
        exif_line = "  ·  ".join(p for p in exif_parts if p) or "无 EXIF 拍摄参数"
        dim_line = f"{rec.width} × {rec.height} px" if rec.width and rec.height else "未知分辨率"
        self.lbl_exif.setText(
            f"{exif_line}\n{dim_line}  ·  {format_bytes(rec.file_size)}"
        )

        link_lines = [f"主文件: {rec.path}"]
        if rec.paired_path:
            link_lines.append(f"配对文件: {rec.paired_path}")
        if rec.sidecars:
            link_lines.append(f"联动 XMP ({len(rec.sidecars)}): " + ", ".join(Path(s).name for s in rec.sidecars))
        else:
            link_lines.append("联动 XMP: 无")
        self.lbl_links.setText("\n".join(link_lines))

    def refresh_current_record_meta(
        self,
        rec: PhotoRecord | None,
        position: int = 0,
        total: int = 0,
    ) -> None:
        """Update metadata/status/rating text in place without resetting or re-decoding the full-res image."""
        if rec is None or self._current_record is None or rec.id != self._current_record.id:
            self.show_photo(rec, position=position, total=total)
            return
        self._current_record = rec
        self.star_rating.set_rating(rec.rating)
        self._update_compare_button()
        self._update_info_texts(rec, position=position, total=total)

    def show_photo(
        self,
        rec: PhotoRecord | None,
        position: int = 0,
        total: int = 0,
        *,
        prefetch_neighbors: Sequence[PhotoRecord] = (),
    ) -> None:
        self._current_record = rec
        self._full_res_loaded_for_id = None
        self._full_res_pixmap = None
        self._full_res_image = None
        self._refine_req_id += 1
        self._refining_photo_id = None
        self._focus_refined_note = False
        self._focus_upgraded_for_id = None
        self._user_moved_focus = False
        self._full_res_timer.stop()
        self._pending_req = None
        self._req_id += 1

        if rec is None:
            self._pending_prefetch = ()
            self._auto_focus_norm = (0.5, 0.5)
            self._auto_focus_label = "自动焦点"
            self._focus_norm = (0.5, 0.5)
            self.lbl_title.setText("未选择照片")
            self._set_empty_state()
            return

        cur_key = FullResImageCache.make_key(rec)
        self._pending_prefetch = tuple(
            r
            for r in prefetch_neighbors
            if r is not None and FullResImageCache.make_key(r) != cur_key
        )

        if rec.focus_x is not None and rec.focus_y is not None:
            self._auto_focus_norm = (rec.focus_x, rec.focus_y)
            self._auto_focus_label = rec.focus_label or "自动焦点"
            cached_focus: tuple[float, float, str] | None = (
                rec.focus_x,
                rec.focus_y,
                self._auto_focus_label,
            )
        else:
            self._auto_focus_norm = (0.5, 0.5)
            self._auto_focus_label = "自动焦点"
            cached_focus = None
        self._focus_norm = self._auto_focus_norm

        self.btn_keep.setEnabled(True)
        self.btn_reject.setEnabled(True)
        self.btn_unreview.setEnabled(True)
        self.star_rating.set_rating(rec.rating)
        self.star_rating.set_interactive(True)
        self._update_compare_button()
        self.btn_reset_focus.setEnabled(True)
        self._reset_refine_button(enabled=True)
        for btn in (self.btn_zoom_50, self.btn_zoom_100, self.btn_zoom_200):
            btn.setEnabled(True)

        self._sync_zoom_buttons(1.0)

        cached_img = (
            self.image_cache.get_qimage(rec) if self.image_cache is not None else None
        )
        if cached_img is not None and not cached_img.isNull():
            self._full_res_loaded_for_id = rec.id
            self._full_res_image = cached_img
            pm = QPixmap.fromImage(cached_img)
            self._full_res_pixmap = pm
            self.loupe.set_pixmap(pm)
            target_scale = self.loupe_100.current_scale
            self.loupe_100.set_pixmap(pm, focus_norm=self._focus_norm, scale=target_scale)
            self._sync_zoom_buttons(target_scale)
            self._update_focus_status_label()
            self._update_info_texts(rec, position=position, total=total)
            if self.image_cache is not None and self._pending_prefetch:
                self.image_cache.prefetch(self._pending_prefetch)
            return

        self.lbl_focus_status.setText("100% 焦点特写 · 正在加载原图…")

        thumb_path = self.thumb_cache.get_thumb_path(rec.thumb_key)
        if thumb_path is not None:
            pm = QPixmap(str(thumb_path))
            self.loupe.set_pixmap(pm)
            self.loupe_100.set_pixmap(pm, focus_norm=self._focus_norm, scale=1.0)
        else:
            self.loupe.set_pixmap(None)
            self.loupe_100.set_pixmap(None, scale=1.0)

        self._pending_req = (self._req_id, Path(rec.path), cached_focus)
        self._full_res_timer.start()

        self._update_info_texts(rec, position=position, total=total)

    def refine_current_focus(self) -> bool:
        """Trigger on-demand 2048px smart focus refinement for the current photo."""
        rec = self._current_record
        if self._shutdown_event.is_set() or rec is None:
            return False
        if self._refining_photo_id == rec.id:
            return False

        cached_focus: tuple[float, float, str] | None
        if rec.focus_x is not None and rec.focus_y is not None:
            cached_focus = (rec.focus_x, rec.focus_y, rec.focus_label or "自动焦点")
        else:
            cached_focus = None

        source_img: QImage | None = None
        if self._full_res_loaded_for_id == rec.id:
            if self._full_res_image is not None and not self._full_res_image.isNull():
                source_img = self._full_res_image.copy()
            elif self._full_res_pixmap is not None and not self._full_res_pixmap.isNull():
                source_img = self._full_res_pixmap.toImage()

        self._refine_req_id += 1
        refine_req_id = self._refine_req_id
        self._refining_photo_id = rec.id
        self._focus_refined_note = False
        self.btn_refine_focus.setText("精修中…")
        self.btn_refine_focus.setEnabled(False)

        self._pool.start(
            _FocusRefineTask(
                refine_req_id,
                rec.id,
                Path(rec.path),
                cached_focus,
                self._refine_signals,
                self._shutdown_event,
                lambda rid: rid != self._refine_req_id,
                source_image=source_img,
            )
        )
        return True

    def _on_focus_refined(
        self,
        req_id: int,
        photo_id: int,
        focus_x: float,
        focus_y: float,
        focus_label: str,
        upgraded: bool,
    ) -> None:
        if self._shutdown_event.is_set() or req_id != self._refine_req_id:
            return
        cur = self._current_record
        if cur is None or cur.id != photo_id:
            return
        self._refining_photo_id = None
        self._reset_refine_button(enabled=True)
        if upgraded:
            new_label = focus_label or "自动焦点"
            self._focus_refined_note = False
            self._focus_upgraded_for_id = cur.id
            self._auto_focus_norm = (focus_x, focus_y)
            self._auto_focus_label = new_label
            self._user_moved_focus = False
            self._focus_norm = self._auto_focus_norm
            self.loupe_100.center_on_normalized(focus_x, focus_y)
            cur.focus_x = focus_x
            cur.focus_y = focus_y
            cur.focus_label = new_label
            self._update_focus_status_label()
            self.focus_detected.emit(cur.id, focus_x, focus_y, new_label)
        else:
            self._focus_refined_note = True
            self._update_focus_status_label()

    def _dispatch_full_res_task(self) -> None:
        if self._shutdown_event.is_set() or self._pending_req is None:
            return
        req_id, path, cached_focus = self._pending_req
        if req_id != self._req_id:
            return
        self._pool.start(
            _FullResTask(
                req_id,
                path,
                cached_focus,
                self._signals,
                self._shutdown_event,
                lambda rid: rid != self._req_id,
            )
        )

    def _update_focus_status_label(self) -> None:
        pct = int(round(self.loupe_100.current_scale * 100))
        if self._full_res_pixmap is None:
            self.lbl_focus_status.setText(f"{pct}% 焦点特写 · 正在加载原图…")
            return
        fx, fy = self._focus_norm
        label = "手动定位" if self._user_moved_focus else (self._auto_focus_label or "自动焦点")
        suffix = " · 已精修" if self._focus_refined_note else ""
        self.lbl_focus_status.setText(
            f"{pct}% 焦点 · {label} ({int(round(fx * 100))}%, {int(round(fy * 100))}%){suffix}"
        )

    def _on_full_res_loaded(
        self,
        req_id: int,
        image: QImage,
        focus_x: float,
        focus_y: float,
        focus_label: str,
        newly_detected: bool,
    ) -> None:
        cur = self._current_record
        if self._shutdown_event.is_set() or req_id != self._req_id or cur is None or image.isNull():
            return
        if self.image_cache is not None:
            self.image_cache.put_qimage(cur, image)
        self._full_res_loaded_for_id = cur.id
        self._full_res_image = image
        if newly_detected or self._focus_upgraded_for_id != cur.id:
            self._auto_focus_norm = (focus_x, focus_y)
            self._auto_focus_label = focus_label or "自动焦点"
            if not self._user_moved_focus:
                self._focus_norm = self._auto_focus_norm

        pm = QPixmap.fromImage(image)
        self._full_res_pixmap = pm
        self.loupe.set_pixmap(pm)

        target_scale = self.loupe_100.current_scale
        self.loupe_100.set_pixmap(pm, focus_norm=self._focus_norm, scale=target_scale)
        self._sync_zoom_buttons(target_scale)
        self._update_focus_status_label()

        if newly_detected:
            cur.focus_x = focus_x
            cur.focus_y = focus_y
            cur.focus_label = self._auto_focus_label
            self.focus_detected.emit(cur.id, focus_x, focus_y, self._auto_focus_label)

        if self.image_cache is not None and self._pending_prefetch:
            self.image_cache.prefetch(self._pending_prefetch)

    def _on_loupe_point_selected(self, nx: float, ny: float) -> None:
        self._user_moved_focus = True
        self._focus_norm = (nx, ny)
        self.loupe_100.center_on_normalized(nx, ny)
        self._update_focus_status_label()

    def _on_focus_viewport_changed(self, x0: float, y0: float, w: float, h: float) -> None:
        self.loupe.set_focus_rect(x0, y0, w, h)
        if w > 0.0 and h > 0.0 and self._full_res_pixmap is not None:
            self._focus_norm = (x0 + w * 0.5, y0 + h * 0.5)
            self._update_focus_status_label()

    def _sync_zoom_buttons(self, scale: float) -> None:
        self.btn_zoom_50.setChecked(abs(scale - 0.5) < 0.05)
        self.btn_zoom_100.setChecked(abs(scale - 1.0) < 0.05)
        self.btn_zoom_200.setChecked(abs(scale - 2.0) < 0.05)

    def _on_focus_scale_changed(self, scale: float) -> None:
        self._sync_zoom_buttons(scale)
        self._update_focus_status_label()

    def _on_reset_focus(self) -> None:
        self._user_moved_focus = False
        self._focus_norm = self._auto_focus_norm
        self.loupe_100.center_on_normalized(*self._auto_focus_norm)
        self._update_focus_status_label()

    def _on_zoom_preset(self, scale: float) -> None:
        self._sync_zoom_buttons(scale)
        self.loupe_100.set_zoom_scale(scale)
        self._update_focus_status_label()

    def toggle_100_percent_zoom(self) -> None:
        self.loupe_100.toggle_100_200()

    def _emit_mark(self, status: ReviewStatus) -> None:
        if self._current_record is not None:
            self.mark_status_requested.emit(self._current_record.id, str(status))

    def _emit_rating(self, rating: int) -> None:
        if self._current_record is not None:
            self.rating_change_requested.emit(self._current_record.id, max(0, min(5, int(rating))))

    def set_selection_count(self, count: int) -> None:
        self._selected_count = max(0, int(count))
        self._update_compare_button()

    def set_grid_photo_count(self, count: int) -> None:
        """Update total photo count in current grid so '连拍对比 (C)' is enabled when count >= 2."""
        self._grid_photo_count = max(0, int(count))
        self._update_compare_button()

    def _update_compare_button(self) -> None:
        if self._selected_count >= 2:
            self.btn_burst_compare.setText(f"PK 对比 ({self._selected_count}张) (C)")
            self.btn_burst_compare.setEnabled(True)
            if self.btn_burst_compare.objectName() != "PrimaryBtn":
                self.btn_burst_compare.setObjectName("PrimaryBtn")
                self.btn_burst_compare.style().unpolish(self.btn_burst_compare)
                self.btn_burst_compare.style().polish(self.btn_burst_compare)
        else:
            self.btn_burst_compare.setText("连拍对比 (C)")
            can_list = self._grid_photo_count >= 2
            can_burst = self._current_record is not None and self._current_record.burst_group_id is not None
            self.btn_burst_compare.setEnabled(can_list or can_burst)
            if self.btn_burst_compare.objectName():
                self.btn_burst_compare.setObjectName("")
                self.btn_burst_compare.style().unpolish(self.btn_burst_compare)
                self.btn_burst_compare.style().polish(self.btn_burst_compare)

    def _on_compare_clicked(self) -> None:
        if self._selected_count >= 2:
            self.compare_selected_requested.emit()
        else:
            self.compare_list_requested.emit()
