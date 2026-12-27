"""Virtualized photo grid view with linear Shift+Click range selection and Cmd/Ctrl+Click toggle."""

from __future__ import annotations

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QPoint, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QKeySequence, QMouseEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QAbstractItemView, QListView, QWidget

from photo_recycle.ui.photo_delegate import (
    CARD_HEIGHT,
    CARD_THUMB_HEIGHT,
    CARD_THUMB_WIDTH,
    CARD_WIDTH,
)


class PhotoGridView(QListView):
    """Icon-mode QListView with linear Shift range select and Cmd/Ctrl multi-select."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PhotoGridView")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSpacing(6)
        self._anchor_row: int | None = None
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.trigger_viewport_prefetch())

    def setModel(self, model) -> None:
        old_model = self.model()
        if old_model is not None:
            try:
                old_model.modelReset.disconnect(self._on_model_reset)
            except (RuntimeError, TypeError):
                pass
        super().setModel(model)
        if model is not None:
            model.modelReset.connect(self._on_model_reset)
            QTimer.singleShot(0, self, self.trigger_viewport_prefetch)

    def _on_model_reset(self) -> None:
        self._anchor_row = None
        QTimer.singleShot(0, self, self.trigger_viewport_prefetch)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.trigger_viewport_prefetch()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.trigger_viewport_prefetch()

    def trigger_viewport_prefetch(self) -> None:
        """Sync target thumbnail size/DPR and prefetch visible items plus +/-2 screens."""
        model = self.model()
        if model is None:
            return
        if not (hasattr(model, "set_target_thumb_size") and hasattr(model, "prefetch_range")):
            return

        model.set_target_thumb_size(
            CARD_THUMB_WIDTH,
            CARD_THUMB_HEIGHT,
            self.devicePixelRatioF(),
        )

        total = model.rowCount()
        if total <= 0:
            model.prefetch_range(0, -1, buffer_items=0)
            return

        vp_rect = self.viewport().rect()
        vp_w = max(CARD_WIDTH, vp_rect.width())
        vp_h = max(CARD_HEIGHT, vp_rect.height())
        spacing = max(0, self.spacing())
        cell_w = max(1, CARD_WIDTH + spacing)
        cell_h = max(1, CARD_HEIGHT + spacing)
        cols = max(1, vp_w // cell_w)
        visible_grid_rows = max(1, (vp_h + cell_h - 1) // cell_h)
        visible_count = max(cols, visible_grid_rows * cols)

        scroll_y = max(0, self.verticalScrollBar().value())
        first_row = (scroll_y // cell_h) * cols

        top_left_idx = self.indexAt(vp_rect.topLeft())
        if not top_left_idx.isValid():
            probe = self.indexAt(vp_rect.topLeft() + QPoint(spacing + 12, spacing + 12))
            if probe.isValid():
                top_left_idx = probe
        if top_left_idx.isValid():
            first_row = top_left_idx.row()

        last_row = min(total - 1, first_row + visible_count + cols - 1)
        bottom_idx = self.indexAt(
            QPoint(max(0, vp_rect.right() - spacing - 12), max(0, vp_rect.bottom() - spacing - 12))
        )
        if bottom_idx.isValid():
            last_row = max(last_row, bottom_idx.row())

        first_row = max(0, min(total - 1, first_row))
        last_row = max(first_row, min(total - 1, last_row))
        buffer_items = max(24, visible_count * 2)
        model.prefetch_range(first_row, last_row, buffer_items=buffer_items)

    def select_single_row(self, row: int) -> None:
        model = self.model()
        sel_model = self.selectionModel()
        if model is None or sel_model is None:
            return
        if row < 0 or row >= model.rowCount():
            return
        idx = model.index(row, 0)
        self.setCurrentIndex(idx)
        sel_model.select(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self._anchor_row = row

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        idx = self.indexAt(event.position().toPoint())
        model = self.model()
        sel_model = self.selectionModel()
        self.setFocus()

        if not idx.isValid() or model is None or sel_model is None:
            # Clicking the spacing/gutter between cards used to fall through to
            # QListView, whose rubber-band selection turns a tiny mouse movement
            # into an accidental block selection. Own the empty click instead:
            # it clears the selection (or keeps it with Shift/Cmd/Ctrl) and never
            # starts a rubber band.
            if sel_model is not None:
                mods = event.modifiers()
                additive = bool(
                    mods
                    & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
                )
                if not additive:
                    sel_model.clear()
            event.accept()
            return

        row = idx.row()
        mods = event.modifiers()
        is_shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        is_cmd_ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)

        if is_shift:
            cur_row = self.currentIndex().row() if self.currentIndex().isValid() else row
            if self._anchor_row is not None and 0 <= self._anchor_row < model.rowCount():
                anchor = self._anchor_row
            else:
                anchor = cur_row
            lo = min(anchor, row)
            hi = max(anchor, row)
            selection = QItemSelection(model.index(lo, 0), model.index(hi, 0))
            flags = (
                QItemSelectionModel.SelectionFlag.Select
                if is_cmd_ctrl
                else QItemSelectionModel.SelectionFlag.ClearAndSelect
            )
            sel_model.select(selection, flags)
            sel_model.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._anchor_row = anchor
        elif is_cmd_ctrl:
            sel_model.select(idx, QItemSelectionModel.SelectionFlag.Toggle)
            sel_model.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._anchor_row = row
        else:
            sel_model.select(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            sel_model.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._anchor_row = row

        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseDoubleClickEvent(event)
            return

        idx = self.indexAt(event.position().toPoint())
        if idx.isValid():
            self.select_single_row(idx.row())
            self.doubleClicked.emit(idx)
            event.accept()
            return

        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            # Rubber-band (box) selection is intentionally disabled: even with the
            # press handled above, QListView can still start a box selection on a
            # left-button move. Swallow those moves so a click can never become one.
            event.accept()
            return
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.selectAll()
            event.accept()
            return

        nav_keys = (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_PageDown,
        )
        if event.key() in nav_keys:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                model = self.model()
                sel_model = self.selectionModel()
                cur_row = self.currentIndex().row() if self.currentIndex().isValid() else 0
                anchor = (
                    self._anchor_row
                    if (self._anchor_row is not None and model is not None and 0 <= self._anchor_row < model.rowCount())
                    else cur_row
                )
                super().keyPressEvent(event)
                cur = self.currentIndex()
                if cur.isValid() and model is not None and sel_model is not None:
                    lo = min(anchor, cur.row())
                    hi = max(anchor, cur.row())
                    selection = QItemSelection(model.index(lo, 0), model.index(hi, 0))
                    sel_model.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                    self._anchor_row = anchor
                return
            super().keyPressEvent(event)
            if self.currentIndex().isValid():
                self._anchor_row = self.currentIndex().row()
            return

        super().keyPressEvent(event)
