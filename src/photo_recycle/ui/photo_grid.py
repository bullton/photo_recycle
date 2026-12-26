"""Virtualized photo grid view with linear Shift+Click range selection and Cmd/Ctrl+Click toggle."""

from __future__ import annotations

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence, QMouseEvent
from PySide6.QtWidgets import QAbstractItemView, QListView, QWidget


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

    def _on_model_reset(self) -> None:
        self._anchor_row = None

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
