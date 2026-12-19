"""Lazy-loading folder tree browser with default non-recursive selection and star status icons."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QItemSelectionModel, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.core.formats import is_ignored_entry
from photo_recycle.ui.win_native import (
    file_manager_name,
    primary_modifier_name,
    reveal_in_file_manager,
)

_PATH_ROLE = Qt.ItemDataRole.UserRole + 1
_RAW_NAME_ROLE = Qt.ItemDataRole.UserRole + 2
_DUMMY_ROLE = Qt.ItemDataRole.UserRole + 3
_STATUS_ROLE = Qt.ItemDataRole.UserRole + 4

_STATUS_LABELS = {
    "full": "已全部分析（含所有子目录）",
    "partial": "部分分析（自身或部分子目录尚未分析）",
    "none": "尚未分析",
}


def _make_star_icon(mode: str, size: int = 16) -> QIcon:
    """Render crisp HiDPI 5-point star icon: solid green ('full') or half-green/half-red ('partial')."""
    if mode not in ("full", "partial"):
        return QIcon()

    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    cx = size * 0.5
    cy = size * 0.52
    r_outer = size * 0.42
    r_inner = size * 0.185
    path = QPainterPath()
    for i in range(10):
        angle = -math.pi / 2.0 + i * (math.pi / 5.0)
        radius = r_outer if i % 2 == 0 else r_inner
        pt = QPointF(cx + math.cos(angle) * radius, cy + math.sin(angle) * radius)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    green = QColor("#2ECC71")
    red = QColor("#E74C3C")

    if mode == "full":
        painter.fillPath(path, green)
        painter.setPen(QPen(QColor("#1E9E54"), 1.0))
        painter.drawPath(path)
    else:
        painter.save()
        painter.setClipRect(QRectF(0.0, 0.0, size * 0.5, float(size)))
        painter.fillPath(path, green)
        painter.restore()

        painter.save()
        painter.setClipRect(QRectF(size * 0.5, 0.0, size * 0.5, float(size)))
        painter.fillPath(path, red)
        painter.restore()

        painter.setPen(QPen(QColor("#202024"), 0.9))
        painter.drawPath(path)

    painter.end()
    return QIcon(pm)


def _list_immediate_subdirs(folder: Path) -> list[Path]:
    """Return sorted immediate non-ignored subdirectories using one os.scandir call."""
    subdirs: list[Path] = []
    try:
        with os.scandir(str(folder)) as it:
            for entry in it:
                if is_ignored_entry(entry.name):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        subdirs.append(Path(entry.path))
                except OSError:
                    continue
    except OSError:
        return []
    subdirs.sort(key=lambda p: p.name.lower())
    return subdirs


class FolderTreePanel(QWidget):
    """Left-hand lazy folder browser; clicking a folder selects it (non-recursive by default)."""

    folder_selected = Signal(object)  # Path (plain single click)
    folders_selection_changed = Signal(list)  # list[Path]
    batch_analyze_requested = Signal(list, object)  # list[Path], bool | None (recursive override)
    force_reanalyze_requested = Signal(list, object)  # list[Path], bool | None (recursive override)
    include_subdirs_changed = Signal(bool)
    refresh_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FolderTreePanel")
        self._root_path: Path | None = None
        self._dir_counts: dict[str, int] = {}
        self._scanned_dirs: dict[str, list[str]] = {}
        self._path_to_item: dict[str, QTreeWidgetItem] = {}
        self._icon_full = _make_star_icon("full")
        self._icon_partial = _make_star_icon("partial")
        self._icon_none = QIcon()
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        hdr = QHBoxLayout()
        lbl = QLabel("文件夹浏览")
        lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        hdr.addWidget(lbl)
        hdr.addStretch(1)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setToolTip("重新读取当前目录结构")
        self.btn_refresh.clicked.connect(self._on_refresh_clicked)
        hdr.addWidget(self.btn_refresh)
        layout.addLayout(hdr)

        self.chk_include_subdirs = QCheckBox("包含子目录")
        self.chk_include_subdirs.setChecked(False)
        self.chk_include_subdirs.setToolTip("勾选后点击文件夹会同时加载并分析其全部子目录；未勾选时只处理当前文件夹直属照片")
        self.chk_include_subdirs.toggled.connect(self.include_subdirs_changed)
        layout.addWidget(self.chk_include_subdirs)

        mod = primary_modifier_name()
        self.btn_batch_analyze = QPushButton("批量分析选中")
        self.btn_batch_analyze.setObjectName("PrimaryBtn")
        self.btn_batch_analyze.setEnabled(False)
        self.btn_batch_analyze.setToolTip(f"使用 Shift 连续多选或 {mod} 点选多个文件夹后，点击即可排队批量分析")
        self.btn_batch_analyze.clicked.connect(self._on_batch_analyze_clicked)
        layout.addWidget(self.btn_batch_analyze)

        self.tree = QTreeWidget()
        self.tree.setObjectName("FolderTreeWidget")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setAnimated(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.itemExpanded.connect(self._on_item_expanded)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.tree, stretch=1)

        self.lbl_hint = QLabel(f"Shift / {mod} 可多选批量分析 · 绿星:全完 · 半红半绿:部分 · 无星:未分析")
        self.lbl_hint.setWordWrap(True)
        self.lbl_hint.setStyleSheet("color: #9A9AA4; font-size: 11px;")
        layout.addWidget(self.lbl_hint)

    def include_subdirs(self) -> bool:
        return self.chk_include_subdirs.isChecked()

    def selected_path(self) -> Path | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        p_str = item.data(0, _PATH_ROLE)
        return Path(p_str) if p_str else None

    def selected_paths(self) -> list[Path]:
        """Return all currently selected folder paths in display order."""
        paths: list[Path] = []
        seen: set[str] = set()
        for item in self.tree.selectedItems():
            p_str = item.data(0, _PATH_ROLE)
            if p_str and p_str not in seen:
                seen.add(p_str)
                paths.append(Path(str(p_str)))
        return paths

    def _update_batch_button(self, count: int | None = None) -> None:
        cnt = len(self.selected_paths()) if count is None else count
        self.btn_batch_analyze.setEnabled(cnt > 0)
        if cnt > 1:
            self.btn_batch_analyze.setText(f"批量分析选中 ({cnt}个)")
        elif cnt == 1:
            self.btn_batch_analyze.setText("分析选中文件夹")
        else:
            self.btn_batch_analyze.setText("批量分析选中")

    def folder_status(self, folder_path: Path) -> str:
        """Return 'none', 'partial', or 'full' analysis status for folder_path."""
        target = str(folder_path.expanduser().resolve())
        item = self._path_to_item.get(target)
        if item is None:
            return "none"
        return str(item.data(0, _STATUS_ROLE) or "none")

    def _format_item_text(self, raw_name: str, path_str: str) -> str:
        cnt = self._dir_counts.get(path_str, 0)
        return f"{raw_name} ({cnt})" if cnt > 0 else raw_name

    def _make_item(self, folder: Path, add_dummy: bool = True) -> QTreeWidgetItem:
        resolved_str = str(folder.expanduser().resolve())
        raw_name = folder.name or resolved_str
        item = QTreeWidgetItem([self._format_item_text(raw_name, resolved_str)])
        item.setData(0, _PATH_ROLE, resolved_str)
        item.setData(0, _RAW_NAME_ROLE, raw_name)
        item.setData(0, _STATUS_ROLE, "none")
        item.setToolTip(0, resolved_str)
        self._path_to_item[resolved_str] = item
        if add_dummy:
            dummy = QTreeWidgetItem([""])
            dummy.setData(0, _DUMMY_ROLE, True)
            item.addChild(dummy)
        return item

    def _populate_children(self, parent_item: QTreeWidgetItem) -> None:
        p_str = parent_item.data(0, _PATH_ROLE)
        if not p_str:
            return
        if parent_item.childCount() == 1 and parent_item.child(0).data(0, _DUMMY_ROLE):
            parent_item.takeChild(0)
        elif parent_item.childCount() > 0:
            return

        subdirs = _list_immediate_subdirs(Path(p_str))
        for sub in subdirs:
            parent_item.addChild(self._make_item(sub, add_dummy=True))

    def _known_children(self, path_str: str) -> list[str]:
        item = self._path_to_item.get(path_str)
        if item is not None:
            is_dummy_only = item.childCount() == 1 and bool(item.child(0).data(0, _DUMMY_ROLE))
            if not is_dummy_only:
                out: list[str] = []
                for idx in range(item.childCount()):
                    cp = item.child(idx).data(0, _PATH_ROLE)
                    if cp:
                        out.append(str(cp))
                return out
        return list(self._scanned_dirs.get(path_str, []))

    def _compute_status_map(self) -> dict[str, str]:
        analyzed_self = set(self._scanned_dirs.keys()) | set(self._dir_counts.keys())
        ancestors_with_analyzed_desc: set[str] = set()
        root_str = str(self._root_path) if self._root_path is not None else None

        for p_str in analyzed_self:
            cur = Path(p_str)
            for parent in cur.parents:
                par_str = str(parent)
                ancestors_with_analyzed_desc.add(par_str)
                if root_str is not None and par_str == root_str:
                    break

        memo: dict[str, str] = {}

        def resolve(path_str: str, visiting: set[str]) -> str:
            cached = memo.get(path_str)
            if cached is not None:
                return cached
            if path_str in visiting:
                return "partial"

            self_ok = path_str in analyzed_self
            desc_ok = path_str in ancestors_with_analyzed_desc
            if not self_ok and not desc_ok:
                result = "none"
            elif not self_ok and desc_ok:
                result = "partial"
            else:
                children = self._known_children(path_str)
                if not children:
                    result = "full"
                else:
                    visiting.add(path_str)
                    child_states = [resolve(c, visiting) for c in children]
                    visiting.remove(path_str)
                    result = "full" if all(st == "full" for st in child_states) else "partial"

            memo[path_str] = result
            return result

        visiting: set[str] = set()
        return {p_str: resolve(p_str, visiting) for p_str in self._path_to_item}

    def _refresh_item_badges(self) -> None:
        statuses = self._compute_status_map()
        for p_str, item in self._path_to_item.items():
            raw_name = item.data(0, _RAW_NAME_ROLE) or p_str
            item.setText(0, self._format_item_text(str(raw_name), p_str))
            status = statuses.get(p_str, "none")
            item.setData(0, _STATUS_ROLE, status)
            if status == "full":
                item.setIcon(0, self._icon_full)
            elif status == "partial":
                item.setIcon(0, self._icon_partial)
            else:
                item.setIcon(0, self._icon_none)
            item.setToolTip(0, f"{p_str}\n状态：{_STATUS_LABELS.get(status, '未分析')}")

    def set_root_path(
        self,
        root_path: Path | None,
        dir_counts: dict[str, int] | None = None,
        scanned_dirs: dict[str, list[str]] | None = None,
        select_root: bool = False,
    ) -> None:
        """Load top-level directory structure lazily without scanning image files."""
        self.tree.clear()
        self._path_to_item.clear()
        self._dir_counts = dict(dir_counts or {})
        self._scanned_dirs = dict(scanned_dirs or {})

        if root_path is None:
            self._root_path = None
            return

        resolved = root_path.expanduser().resolve()
        self._root_path = resolved
        root_item = self._make_item(resolved, add_dummy=True)
        self.tree.addTopLevelItem(root_item)
        self._populate_children(root_item)
        root_item.setExpanded(True)
        self._refresh_item_badges()
        if select_root:
            self.tree.setCurrentItem(root_item)
        self._update_batch_button()

    def update_dir_counts(
        self,
        dir_counts: dict[str, int],
        scanned_dirs: dict[str, list[str]] | None = None,
    ) -> None:
        """Refresh analyzed-photo badges & star indicators on loaded tree items without disk I/O."""
        self._dir_counts = dict(dir_counts)
        if scanned_dirs is not None:
            self._scanned_dirs = dict(scanned_dirs)
        self._refresh_item_badges()

    def _find_or_expand_item(self, folder_path: Path) -> QTreeWidgetItem | None:
        target = str(folder_path.expanduser().resolve())
        item = self._path_to_item.get(target)
        if item is None and self._root_path is not None:
            try:
                rel = Path(target).relative_to(self._root_path)
                cur_path = self._root_path
                cur_item = self._path_to_item.get(str(cur_path))
                for part in rel.parts:
                    if cur_item is None:
                        break
                    self._populate_children(cur_item)
                    cur_item.setExpanded(True)
                    cur_path = cur_path / part
                    cur_item = self._path_to_item.get(str(cur_path))
                item = cur_item
                self._refresh_item_badges()
            except ValueError:
                item = None
        return item

    def select_folder_by_path(self, folder_path: Path, emit_signal: bool = True) -> bool:
        """Expand ancestors lazily if needed and select folder_path in the tree."""
        target = str(folder_path.expanduser().resolve())
        item = self._find_or_expand_item(folder_path)
        if item is None:
            return False
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)
        if emit_signal:
            self.folder_selected.emit(Path(target))
        return True

    def select_folders_by_paths(self, folder_paths: Sequence[Path]) -> list[Path]:
        """Select multiple folders at once (expanding lazy ancestors if needed)."""
        items: list[QTreeWidgetItem] = []
        for fp in folder_paths:
            it = self._find_or_expand_item(fp)
            if it is not None and it not in items:
                items.append(it)
        self.tree.blockSignals(True)
        try:
            self.tree.clearSelection()
            for idx, it in enumerate(items):
                it.setSelected(True)
                if idx == 0:
                    self.tree.setCurrentItem(it, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        finally:
            self.tree.blockSignals(False)
        selected = self.selected_paths()
        self._update_batch_button(len(selected))
        self.folders_selection_changed.emit(selected)
        return selected

    def _on_item_expanded(self, item: QTreeWidgetItem) -> None:
        self._populate_children(item)
        self._refresh_item_badges()

    def _on_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        mods = QApplication.keyboardModifiers()
        is_multi_mod = bool(mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        if is_multi_mod or len(self.selected_paths()) > 1:
            return
        p_str = item.data(0, _PATH_ROLE)
        if p_str:
            self.folder_selected.emit(Path(p_str))

    def _on_tree_selection_changed(self) -> None:
        selected = self.selected_paths()
        self._update_batch_button(len(selected))
        self.folders_selection_changed.emit(selected)

    def _on_batch_analyze_clicked(self) -> None:
        paths = self.selected_paths()
        if paths:
            self.batch_analyze_requested.emit(paths, None)

    def _on_context_menu(self, pos) -> None:
        clicked_item = self.tree.itemAt(pos)
        if clicked_item is not None and not clicked_item.isSelected():
            self.tree.setCurrentItem(clicked_item)
        paths = self.selected_paths()
        if not paths:
            return
        menu = QMenu(self.tree)
        if len(paths) > 1:
            act_cur = menu.addAction(f"批量分析选中的 {len(paths)} 个文件夹")
            act_rec = menu.addAction(f"批量分析选中的 {len(paths)} 个文件夹（含全部子目录）")
        else:
            act_cur = menu.addAction("分析当前文件夹")
            act_rec = menu.addAction("分析当前文件夹（含全部子目录）")
        act_cur.triggered.connect(lambda: self.batch_analyze_requested.emit(paths, None))
        act_rec.triggered.connect(lambda: self.batch_analyze_requested.emit(paths, True))

        menu.addSeparator()
        if len(paths) > 1:
            act_force_cur = menu.addAction(f"强制重新分析选中的 {len(paths)} 个文件夹")
            act_force_rec = menu.addAction(f"强制重新分析选中的 {len(paths)} 个文件夹（含全部子目录）")
        else:
            act_force_cur = menu.addAction("强制重新分析当前文件夹")
            act_force_rec = menu.addAction("强制重新分析当前文件夹（含全部子目录）")
        act_force_cur.triggered.connect(
            lambda _checked=False, ps=paths: self.force_reanalyze_requested.emit(ps, None)
        )
        act_force_rec.triggered.connect(
            lambda _checked=False, ps=paths: self.force_reanalyze_requested.emit(ps, True)
        )

        if len(paths) == 1:
            target_dir = paths[0]
            menu.addSeparator()
            act_reveal = menu.addAction(f"在{file_manager_name()}中打开")
            act_copy = menu.addAction("复制文件夹路径")
            act_reveal.triggered.connect(
                lambda _checked=False, p=target_dir: reveal_in_file_manager(p)
            )
            act_copy.triggered.connect(
                lambda _checked=False, p=str(target_dir): self._copy_path_to_clipboard(p)
            )
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    @staticmethod
    def _copy_path_to_clipboard(text: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)

    def _on_refresh_clicked(self) -> None:
        if self._root_path is not None:
            cur = self.selected_path()
            self.set_root_path(
                self._root_path,
                self._dir_counts,
                self._scanned_dirs,
                select_root=False,
            )
            if cur is not None:
                self.select_folder_by_path(cur, emit_signal=False)
        self.refresh_requested.emit()
