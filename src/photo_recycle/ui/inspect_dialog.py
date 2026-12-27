"""Non-modal standalone photo inspection dialog with multi-pane resizable layouts."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Literal

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QImage, QKeySequence, QPixmap, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.image_cache import FullResImageCache
from photo_recycle.ui.inspector_panel import (
    FocusCropView,
    HistogramWidget,
    LoupeView,
    StarRatingWidget,
    _FocusRefineSignals,
    _FocusRefineTask,
    _FullResSignals,
    _FullResTask,
)
from photo_recycle.ui.theme import format_bytes
from photo_recycle.ui.win_native import apply_dark_title_bar

LayoutMode = Literal["focus_dominant", "equal_split", "top_bottom", "focus_only"]

LAYOUT_MODE_LABELS: tuple[tuple[LayoutMode, str], ...] = (
    ("focus_dominant", "焦点优先（100% 最大化）"),
    ("equal_split", "导览与 100% 等大并排"),
    ("top_bottom", "上下全景（上导览 / 下 100%）"),
    ("focus_only", "纯净核焦（隐藏信息栏）"),
)

_VALID_LAYOUT_MODES: set[str] = {mode for mode, _ in LAYOUT_MODE_LABELS}

_SPLITTER_STYLE = """
QSplitter::handle {
    background-color: #2E2E34;
    border-radius: 2px;
}
QSplitter::handle:horizontal {
    width: 6px;
}
QSplitter::handle:vertical {
    height: 6px;
}
QSplitter::handle:hover {
    background-color: #2F96E8;
}
"""

_PANE_CARD_STYLE = (
    "QFrame#InspectPaneCard { "
    "background-color: #222225; "
    "border: 1px solid #333338; "
    "border-radius: 6px; "
    "}"
)


class PhotoInspectDialog(QDialog):
    """Non-modal standalone photo inspection window with configurable multi-pane layouts."""

    mark_status_requested = Signal(int, str)          # photo_id, ReviewStatus value
    rating_change_requested = Signal(int, int)        # photo_id, new_rating (0..5)
    focus_detected = Signal(int, float, float, str)   # photo_id, fx, fy, focus_label
    photo_navigated = Signal(int)                     # photo_id when stepping prev/next inside dialog
    layout_mode_changed = Signal(str)                 # LayoutMode
    compare_pk_requested = Signal(int)                # photo_id to lock as baseline in PK compare mode

    def __init__(
        self,
        db: PhotoDatabase,
        thumb_cache: ThumbCache,
        photos: list[PhotoRecord],
        *,
        current_photo_id: int | None = None,
        layout_mode: LayoutMode = "focus_dominant",
        saved_layout_sizes: dict[str, dict[str, list[int]]] | None = None,
        image_cache: FullResImageCache | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.thumb_cache = thumb_cache
        self.image_cache: FullResImageCache | None = image_cache
        self._last_nav_dir: int = 1
        self.photos: list[PhotoRecord] = list(photos)
        self._by_id: dict[int, PhotoRecord] = {p.id: p for p in self.photos}
        self._id_to_index: dict[int, int] = {p.id: i for i, p in enumerate(self.photos)}

        if current_photo_id is not None and current_photo_id in self._id_to_index:
            self._current_index = self._id_to_index[current_photo_id]
        elif self.photos:
            self._current_index = 0
        else:
            self._current_index = -1

        self._layout_mode: LayoutMode = (
            layout_mode if layout_mode in _VALID_LAYOUT_MODES else "focus_dominant"
        )
        self._saved_layout_sizes: dict[str, dict[str, list[int]]] = {}
        if saved_layout_sizes:
            for m, smap in saved_layout_sizes.items():
                if m in _VALID_LAYOUT_MODES and isinstance(smap, dict):
                    self._saved_layout_sizes[m] = {
                        k: [int(v) for v in vals]
                        for k, vals in smap.items()
                        if isinstance(vals, list) and all(isinstance(v, (int, float)) for v in vals)
                    }
        self._active_splitters: dict[str, QSplitter] = {}
        self._applied_default_sizes: dict[str, list[int]] = {}
        self._root_splitter: QSplitter | None = None
        self._rebuilding_layout = False
        self._dark_title_bar_applied = False
        self._initial_sizes_applied = False

        # Async full-res decode state (mirrors InspectorPanel)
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
        self._full_res_timer.setInterval(20)
        self._full_res_timer.timeout.connect(self._dispatch_full_res_task)

        self.setWindowTitle("独立检视窗口")
        self.resize(1320, 860)
        self._build_ui()
        self._bind_shortcuts()
        self.refresh_statuses_from_db()
        if self.current_record is not None:
            self._load_photo(self.current_record)
        else:
            self._set_empty_state()

    @property
    def current_record(self) -> PhotoRecord | None:
        if 0 <= self._current_index < len(self.photos):
            return self.photos[self._current_index]
        return None

    @property
    def current_index(self) -> int:
        return self._current_index

    @property
    def layout_mode(self) -> LayoutMode:
        return self._layout_mode

    @property
    def active_splitters(self) -> dict[str, QSplitter]:
        """Mapping of named QSplitter instances active in the current layout."""
        return dict(self._active_splitters)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)

        # Top toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self.btn_prev = QPushButton("◀")
        self.btn_prev.setToolTip("上一张照片 (←)")
        self.btn_prev.setFixedWidth(36)
        self.btn_prev.clicked.connect(self.prev_photo)
        toolbar.addWidget(self.btn_prev)

        self.btn_next = QPushButton("▶")
        self.btn_next.setToolTip("下一张照片 (→)")
        self.btn_next.setFixedWidth(36)
        self.btn_next.clicked.connect(self.next_photo)
        toolbar.addWidget(self.btn_next)

        self.lbl_title = QLabel("未选择照片")
        self.lbl_title.setMinimumWidth(0)
        self.lbl_title.setStyleSheet("font-weight: 600; font-size: 13px; padding: 0 4px;")
        toolbar.addWidget(self.lbl_title, stretch=1)

        self.lbl_status = QLabel("未审阅")
        toolbar.addWidget(self.lbl_status)

        self.star_rating = StarRatingWidget(self)
        self.star_rating.setToolTip("点击打星（0–5 键同样支持，再点当前星清零）")
        self.star_rating.rating_changed.connect(self._emit_rating)
        toolbar.addWidget(self.star_rating)

        self.btn_keep = QPushButton("保留 (P)")
        self.btn_keep.setObjectName("KeepBtn")
        self.btn_keep.clicked.connect(lambda: self._emit_mark(ReviewStatus.KEEP))
        toolbar.addWidget(self.btn_keep)

        self.btn_reject = QPushButton("待删 (X)")
        self.btn_reject.setObjectName("DangerBtn")
        self.btn_reject.clicked.connect(lambda: self._emit_mark(ReviewStatus.REJECT))
        toolbar.addWidget(self.btn_reject)

        self.btn_unreview = QPushButton("重置 (U)")
        self.btn_unreview.clicked.connect(lambda: self._emit_mark(ReviewStatus.UNREVIEWED))
        toolbar.addWidget(self.btn_unreview)

        self.btn_compare = QPushButton("对比 PK (C)")
        self.btn_compare.setObjectName("PrimaryBtn")
        self.btn_compare.setToolTip("切换到双图对比 PK 模式：锁定当前照片并默认加载下一张对比 (C)")
        self.btn_compare.clicked.connect(self._emit_compare_pk)
        toolbar.addWidget(self.btn_compare)

        lbl_layout = QLabel("布局:")
        lbl_layout.setStyleSheet("color: #A8A8B2; padding-left: 6px;")
        toolbar.addWidget(lbl_layout)

        self.combo_layout = QComboBox()
        for mode, label in LAYOUT_MODE_LABELS:
            self.combo_layout.addItem(label, userData=mode)
        self._sync_combo_layout(self._layout_mode)
        self.combo_layout.currentIndexChanged.connect(self._on_combo_layout_changed)
        toolbar.addWidget(self.combo_layout)

        self.btn_reset_layout = QPushButton("重置比例")
        self.btn_reset_layout.setToolTip("清除当前布局的自定义比例并恢复默认分割")
        self.btn_reset_layout.clicked.connect(self.reset_layout_sizes)
        toolbar.addWidget(self.btn_reset_layout)

        root.addLayout(toolbar)

        # Layout host holding persistent pane widgets inside swappable nested QSplitters
        self._layout_host = QWidget(self)
        self._layout_host_layout = QVBoxLayout(self._layout_host)
        self._layout_host_layout.setContentsMargins(0, 0, 0, 0)
        self._layout_host_layout.setSpacing(0)
        root.addWidget(self._layout_host, stretch=1)

        self._build_persistent_panes()
        self._apply_layout(self._layout_mode, snapshot_current=False, emit_signal=False)

    def _build_persistent_panes(self) -> None:
        # 1. Focus Crop Pane (100% / 200% detail)
        self.focus_box = QFrame(self._layout_host)
        self.focus_box.setObjectName("InspectPaneCard")
        self.focus_box.setStyleSheet(_PANE_CARD_STYLE)
        self.focus_box.setMinimumSize(80, 60)
        self.focus_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        f_layout = QVBoxLayout(self.focus_box)
        f_layout.setContentsMargins(6, 6, 6, 6)
        f_layout.setSpacing(4)

        f_hdr = QHBoxLayout()
        f_hdr.setSpacing(4)
        self.lbl_focus_status = QLabel("100% 焦点特写")
        self.lbl_focus_status.setMinimumWidth(0)
        self.lbl_focus_status.setStyleSheet("color: #9ED0F6; font-size: 12px; font-weight: 600;")
        f_hdr.addWidget(self.lbl_focus_status, stretch=1)

        preset_style = "padding: 2px 7px; font-size: 11px;"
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
            f_hdr.addWidget(btn)
        self.btn_zoom_100.setChecked(True)

        self.btn_reset_focus = QPushButton("回焦点")
        self.btn_reset_focus.setToolTip("重新居中到自动检测的焦点区域")
        self.btn_reset_focus.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_reset_focus.clicked.connect(self._on_reset_focus)
        f_hdr.addWidget(self.btn_reset_focus)

        self.btn_refine_focus = QPushButton("精修焦点")
        self.btn_refine_focus.setToolTip("按需运行 2048px 智能焦点精修（严格升档不降档）")
        self.btn_refine_focus.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_refine_focus.clicked.connect(self.refine_current_focus)
        f_hdr.addWidget(self.btn_refine_focus)
        f_layout.addLayout(f_hdr)

        self.loupe_100 = FocusCropView(self.focus_box)
        self.loupe_100.setMinimumSize(60, 40)
        self.loupe_100.viewport_changed.connect(self._on_focus_viewport_changed)
        self.loupe_100.zoom_scale_changed.connect(self._on_focus_scale_changed)
        f_layout.addWidget(self.loupe_100, stretch=1)

        # 2. Navigation Loupe Pane (full fit preview)
        self.nav_box = QFrame(self._layout_host)
        self.nav_box.setObjectName("InspectPaneCard")
        self.nav_box.setStyleSheet(_PANE_CARD_STYLE)
        self.nav_box.setMinimumSize(80, 60)
        self.nav_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        n_layout = QVBoxLayout(self.nav_box)
        n_layout.setContentsMargins(6, 6, 6, 6)
        n_layout.setSpacing(4)

        lbl_nav = QLabel("焦点导览（点击/拖拽定位）")
        lbl_nav.setStyleSheet("color: #A8B4C2; font-size: 11px; font-weight: 600;")
        n_layout.addWidget(lbl_nav)

        self.loupe = LoupeView(self.nav_box)
        self.loupe.setMinimumSize(60, 40)
        self.loupe.focus_point_selected.connect(self._on_loupe_point_selected)
        n_layout.addWidget(self.loupe, stretch=1)

        # 3. Quality & Histogram Pane
        self.quality_box = QFrame(self._layout_host)
        self.quality_box.setObjectName("InspectPaneCard")
        self.quality_box.setStyleSheet(_PANE_CARD_STYLE)
        self.quality_box.setMinimumSize(80, 60)
        self.quality_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        q_outer = QVBoxLayout(self.quality_box)
        q_outer.setContentsMargins(6, 6, 6, 6)
        q_outer.setSpacing(4)

        lbl_q_title = QLabel("质量与直方图")
        lbl_q_title.setStyleSheet("color: #A8B4C2; font-size: 11px; font-weight: 600;")
        q_outer.addWidget(lbl_q_title)

        q_scroll = QScrollArea(self.quality_box)
        q_scroll.setWidgetResizable(True)
        q_scroll.setFrameShape(QFrame.Shape.NoFrame)
        q_scroll.setStyleSheet("background: transparent;")
        q_inner = QWidget()
        q_inner.setStyleSheet("background: transparent;")
        q_layout = QVBoxLayout(q_inner)
        q_layout.setContentsMargins(0, 0, 0, 0)
        q_layout.setSpacing(6)

        self.histogram = HistogramWidget(q_inner)
        self.histogram.setMinimumHeight(44)
        self.histogram.setMaximumHeight(96)
        self.histogram.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        q_layout.addWidget(self.histogram)

        self.lbl_quality = QLabel("")
        self.lbl_quality.setWordWrap(True)
        self.lbl_quality.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_quality.setStyleSheet(
            "background: #1B1B1D; padding: 6px 8px; border-radius: 5px; font-size: 12px;"
        )
        q_layout.addWidget(self.lbl_quality)
        q_layout.addStretch(1)
        q_scroll.setWidget(q_inner)
        q_outer.addWidget(q_scroll, stretch=1)

        # 4. EXIF & File Links Pane
        self.exif_box = QFrame(self._layout_host)
        self.exif_box.setObjectName("InspectPaneCard")
        self.exif_box.setStyleSheet(_PANE_CARD_STYLE)
        self.exif_box.setMinimumSize(80, 60)
        self.exif_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        e_outer = QVBoxLayout(self.exif_box)
        e_outer.setContentsMargins(6, 6, 6, 6)
        e_outer.setSpacing(4)

        lbl_e_title = QLabel("EXIF 与文件信息")
        lbl_e_title.setStyleSheet("color: #A8B4C2; font-size: 11px; font-weight: 600;")
        e_outer.addWidget(lbl_e_title)

        e_scroll = QScrollArea(self.exif_box)
        e_scroll.setWidgetResizable(True)
        e_scroll.setFrameShape(QFrame.Shape.NoFrame)
        e_scroll.setStyleSheet("background: transparent;")
        e_inner = QWidget()
        e_inner.setStyleSheet("background: transparent;")
        e_layout = QVBoxLayout(e_inner)
        e_layout.setContentsMargins(0, 0, 0, 0)
        e_layout.setSpacing(6)

        self.lbl_exif = QLabel("")
        self.lbl_exif.setWordWrap(True)
        self.lbl_exif.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_exif.setStyleSheet(
            "background: #1B1B1D; padding: 6px 8px; border-radius: 5px; color: #C2C2CA; font-size: 12px;"
        )
        e_layout.addWidget(self.lbl_exif)

        self.lbl_links = QLabel("")
        self.lbl_links.setWordWrap(True)
        self.lbl_links.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_links.setStyleSheet(
            "background: #1B1B1D; padding: 6px 8px; border-radius: 5px; color: #A6B8CC; font-size: 11px;"
        )
        e_layout.addWidget(self.lbl_links)
        e_layout.addStretch(1)
        e_scroll.setWidget(e_inner)
        e_outer.addWidget(e_scroll, stretch=1)

    def _bind_shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        for seq, fn in (
            ("Left", self.prev_photo),
            ("Right", self.next_photo),
            ("P", lambda: self._emit_mark(ReviewStatus.KEEP)),
            ("X", lambda: self._emit_mark(ReviewStatus.REJECT)),
            ("U", lambda: self._emit_mark(ReviewStatus.UNREVIEWED)),
            ("C", self._emit_compare_pk),
            ("Space", self.loupe_100.toggle_100_200),
            ("Escape", self.close),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(ctx)
            sc.activated.connect(fn)
        for star in range(6):
            sc = QShortcut(QKeySequence(str(star)), self)
            sc.setContext(ctx)
            sc.activated.connect(lambda r=star: self._emit_rating(r))

    def _sync_combo_layout(self, mode: LayoutMode) -> None:
        self.combo_layout.blockSignals(True)
        try:
            idx = self.combo_layout.findData(mode)
            if idx >= 0:
                self.combo_layout.setCurrentIndex(idx)
        finally:
            self.combo_layout.blockSignals(False)

    def _on_combo_layout_changed(self, index: int) -> None:
        mode = self.combo_layout.itemData(index)
        if mode in _VALID_LAYOUT_MODES:
            self.set_layout_mode(mode)

    def _make_splitter(self, name: str, orientation: Qt.Orientation) -> QSplitter:
        sp = QSplitter(orientation, self._layout_host)
        sp.setHandleWidth(6)
        sp.setChildrenCollapsible(False)
        sp.setStyleSheet(_SPLITTER_STYLE)
        sp.splitterMoved.connect(lambda _pos, _idx, n=name: self._on_splitter_moved(n))
        self._active_splitters[name] = sp
        return sp

    def _on_splitter_moved(self, name: str) -> None:
        if self._rebuilding_layout:
            return
        sp = self._active_splitters.get(name)
        if sp is None:
            return
        sizes = sp.sizes()
        if sizes and sum(sizes) > 0:
            self._saved_layout_sizes.setdefault(self._layout_mode, {})[name] = list(sizes)

    def _snapshot_active_splitters(self) -> None:
        if self._rebuilding_layout or not self._active_splitters:
            return
        for name, sp in self._active_splitters.items():
            sizes = sp.sizes()
            if not sizes or sum(sizes) <= 0:
                continue
            default_sizes = self._applied_default_sizes.get(name)
            if default_sizes is not None and sizes == default_sizes:
                continue
            self._saved_layout_sizes.setdefault(self._layout_mode, {})[name] = list(sizes)

    def get_saved_layout_sizes(self) -> dict[str, dict[str, list[int]]]:
        """Return per-layout custom splitter sizes captured from user drags or programmatic setSizes."""
        self._snapshot_active_splitters()
        return {
            mode: {name: list(vals) for name, vals in smap.items()}
            for mode, smap in self._saved_layout_sizes.items()
        }

    def _default_ratios_for_mode(self, mode: LayoutMode) -> dict[str, list[int]]:
        if mode == "focus_dominant":
            return {"main": [76, 24], "side": [34, 33, 33]}
        if mode == "equal_split":
            return {"main": [76, 24], "top": [50, 50], "bottom": [50, 50]}
        if mode == "top_bottom":
            return {"main": [76, 24], "left": [32, 68], "right": [50, 50]}
        return {"main": [82, 18]}

    @staticmethod
    def _scale_ratios(total: int, ratios: list[int]) -> list[int]:
        if not ratios:
            return []
        s = sum(ratios)
        if s <= 0 or total <= 0:
            return [max(100, r * 10) for r in ratios]
        raw = [int(round(total * r / s)) for r in ratios[:-1]]
        last = max(1, total - sum(raw))
        return [*[max(1, v) for v in raw], last]

    def _apply_splitter_sizes(self, mode: LayoutMode, *, use_saved: bool = True) -> None:
        host_w = max(800, self._layout_host.width() if self._layout_host.width() >= 200 else self.width() - 20)
        host_h = max(500, self._layout_host.height() if self._layout_host.height() >= 200 else self.height() - 60)
        defaults = self._default_ratios_for_mode(mode)
        saved_map = self._saved_layout_sizes.get(mode, {}) if use_saved else {}

        # First compute approximate container sizes for nested splitters
        self._applied_default_sizes.clear()
        container_extents: dict[str, int] = {}
        main_sp = self._active_splitters.get("main")
        if main_sp is not None:
            main_ratios = defaults.get("main", [50, 50])
            main_total = (host_w if main_sp.orientation() == Qt.Orientation.Horizontal else host_h) - 6
            saved_main = saved_map.get("main")
            if saved_main and len(saved_main) == main_sp.count() and sum(saved_main) > 0:
                main_sizes = list(saved_main)
                main_sp.setSizes(main_sizes)
            else:
                main_sizes = self._scale_ratios(max(200, main_total), main_ratios)
                main_sp.setSizes(main_sizes)
                self._applied_default_sizes["main"] = list(main_sp.sizes())

            if len(main_sizes) >= 2:
                if mode == "focus_dominant":
                    container_extents["side"] = host_h - 12
                elif mode == "equal_split":
                    container_extents["top"] = host_w - 6
                    container_extents["bottom"] = host_w - 6
                elif mode == "top_bottom":
                    container_extents["left"] = host_h - 6
                    container_extents["right"] = host_h - 6

        for name, sp in self._active_splitters.items():
            if name == "main":
                continue
            ratios = defaults.get(name, [50] * sp.count())
            saved = saved_map.get(name)
            if saved and len(saved) == sp.count() and sum(saved) > 0:
                sp.setSizes(list(saved))
            else:
                fallback = host_w if sp.orientation() == Qt.Orientation.Horizontal else host_h
                extent = container_extents.get(name, fallback)
                sp.setSizes(self._scale_ratios(max(160, extent), ratios))
                self._applied_default_sizes[name] = list(sp.sizes())

    def set_layout_mode(self, mode: LayoutMode) -> None:
        """Rebuild splitter arrangement in-place without re-decoding full-res pixmap or losing zoom/focus."""
        if mode not in _VALID_LAYOUT_MODES:
            return
        if mode == self._layout_mode and self._active_splitters:
            self._sync_combo_layout(mode)
            return
        self._apply_layout(mode, snapshot_current=True, emit_signal=True)

    def _apply_layout(
        self,
        mode: LayoutMode,
        *,
        snapshot_current: bool,
        emit_signal: bool,
    ) -> None:
        if snapshot_current:
            self._snapshot_active_splitters()

        self._rebuilding_layout = True
        saved_focus = self.loupe_100.focus_norm
        try:
            self._layout_mode = mode

            # Detach all 4 persistent panes before deleting old splitters
            panes = (self.focus_box, self.nav_box, self.quality_box, self.exif_box)
            for pane in panes:
                pane.setParent(self._layout_host)
                pane.hide()

            # Remove and schedule deletion of old splitter hierarchy
            if self._root_splitter is not None:
                self._layout_host_layout.removeWidget(self._root_splitter)
                self._root_splitter.setParent(None)
                self._root_splitter.deleteLater()
                self._root_splitter = None
            self._active_splitters.clear()

            # Build new nested QSplitter tree
            if mode == "focus_dominant":
                main_sp = self._make_splitter("main", Qt.Orientation.Horizontal)
                side_sp = self._make_splitter("side", Qt.Orientation.Vertical)
                side_sp.addWidget(self.nav_box)
                side_sp.addWidget(self.quality_box)
                side_sp.addWidget(self.exif_box)
                side_sp.setStretchFactor(0, 34)
                side_sp.setStretchFactor(1, 33)
                side_sp.setStretchFactor(2, 33)

                main_sp.addWidget(self.focus_box)
                main_sp.addWidget(side_sp)
                main_sp.setStretchFactor(0, 76)
                main_sp.setStretchFactor(1, 24)
                self.focus_box.show()
                self.nav_box.show()
                self.quality_box.show()
                self.exif_box.show()

            elif mode == "equal_split":
                main_sp = self._make_splitter("main", Qt.Orientation.Vertical)
                top_sp = self._make_splitter("top", Qt.Orientation.Horizontal)
                bottom_sp = self._make_splitter("bottom", Qt.Orientation.Horizontal)

                top_sp.addWidget(self.nav_box)
                top_sp.addWidget(self.focus_box)
                top_sp.setStretchFactor(0, 50)
                top_sp.setStretchFactor(1, 50)

                bottom_sp.addWidget(self.quality_box)
                bottom_sp.addWidget(self.exif_box)
                bottom_sp.setStretchFactor(0, 50)
                bottom_sp.setStretchFactor(1, 50)

                main_sp.addWidget(top_sp)
                main_sp.addWidget(bottom_sp)
                main_sp.setStretchFactor(0, 76)
                main_sp.setStretchFactor(1, 24)
                self.focus_box.show()
                self.nav_box.show()
                self.quality_box.show()
                self.exif_box.show()

            elif mode == "top_bottom":
                main_sp = self._make_splitter("main", Qt.Orientation.Horizontal)
                left_sp = self._make_splitter("left", Qt.Orientation.Vertical)
                right_sp = self._make_splitter("right", Qt.Orientation.Vertical)

                left_sp.addWidget(self.nav_box)
                left_sp.addWidget(self.focus_box)
                left_sp.setStretchFactor(0, 32)
                left_sp.setStretchFactor(1, 68)

                right_sp.addWidget(self.quality_box)
                right_sp.addWidget(self.exif_box)
                right_sp.setStretchFactor(0, 50)
                right_sp.setStretchFactor(1, 50)

                main_sp.addWidget(left_sp)
                main_sp.addWidget(right_sp)
                main_sp.setStretchFactor(0, 76)
                main_sp.setStretchFactor(1, 24)
                self.focus_box.show()
                self.nav_box.show()
                self.quality_box.show()
                self.exif_box.show()

            else:  # focus_only
                main_sp = self._make_splitter("main", Qt.Orientation.Horizontal)
                main_sp.addWidget(self.focus_box)
                main_sp.addWidget(self.nav_box)
                main_sp.setStretchFactor(0, 82)
                main_sp.setStretchFactor(1, 18)
                self.focus_box.show()
                self.nav_box.show()
                self.quality_box.hide()
                self.exif_box.hide()

            self._root_splitter = main_sp
            self._layout_host_layout.addWidget(main_sp, stretch=1)
            self._layout_host_layout.activate()
            self._apply_splitter_sizes(mode, use_saved=True)
            self._sync_combo_layout(mode)
            self._focus_norm = saved_focus
            self.loupe_100.center_on_normalized(*saved_focus)
        finally:
            self._rebuilding_layout = False

        if emit_signal:
            self.layout_mode_changed.emit(mode)

    def reset_layout_sizes(self) -> None:
        """Reset splitter sizes of the current layout mode back to defaults and clear its saved custom sizes."""
        self._saved_layout_sizes.pop(self._layout_mode, None)
        self._rebuilding_layout = True
        try:
            self._apply_splitter_sizes(self._layout_mode, use_saved=False)
        finally:
            self._rebuilding_layout = False

    @staticmethod
    def _apply_status_badge(label: QLabel, status: ReviewStatus) -> None:
        text = {
            ReviewStatus.UNREVIEWED: "未审阅",
            ReviewStatus.KEEP: "已保留",
            ReviewStatus.REJECT: "待删",
            ReviewStatus.DELETED: "已删除",
        }.get(status, str(status))
        if status == ReviewStatus.KEEP:
            style = (
                "background: #1E6B3A; color: #FFFFFF; border: 1px solid #278A4B; "
                "border-radius: 4px; padding: 3px 10px; font-weight: 600;"
            )
        elif status == ReviewStatus.REJECT:
            style = (
                "background: #8F2424; color: #FFFFFF; border: 1px solid #B83232; "
                "border-radius: 4px; padding: 3px 10px; font-weight: 600;"
            )
        elif status == ReviewStatus.DELETED:
            style = (
                "background: #3D2828; color: #D89090; border: 1px solid #5A3838; "
                "border-radius: 4px; padding: 3px 10px;"
            )
        else:
            style = (
                "background: #2E2E34; color: #B4B4BC; border: 1px solid #45454A; "
                "border-radius: 4px; padding: 3px 10px;"
            )
        label.setText(text)
        label.setStyleSheet(style)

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
        self.lbl_title.setText("未选择照片")
        self._apply_status_badge(self.lbl_status, ReviewStatus.UNREVIEWED)
        self.star_rating.set_rating(0)
        self.star_rating.set_interactive(False)
        self.lbl_focus_status.setText("100% 焦点特写")
        self.lbl_quality.setText("无可检视的照片。")
        self.lbl_exif.setText("")
        self.lbl_links.setText("")
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        self.btn_keep.setEnabled(False)
        self.btn_reject.setEnabled(False)
        self.btn_unreview.setEnabled(False)
        self.btn_compare.setEnabled(False)
        self.btn_reset_focus.setEnabled(False)
        self._reset_refine_button(enabled=False)
        for btn in (self.btn_zoom_50, self.btn_zoom_100, self.btn_zoom_200):
            btn.setEnabled(False)
        self._sync_zoom_buttons(1.0)

    def _neighbor_records(self) -> list[PhotoRecord]:
        n = len(self.photos)
        idx = self._current_index
        if idx < 0 or n <= 1:
            return []
        d = self._last_nav_dir
        seen: set[int] = {idx}
        neighbors: list[PhotoRecord] = []
        for j in (idx + d, idx + 2 * d, idx - d):
            if 0 <= j < n and j not in seen:
                seen.add(j)
                neighbors.append(self.photos[j])
        return neighbors

    def _schedule_neighbor_prefetch(self) -> None:
        if self._shutdown_event.is_set() or self.image_cache is None:
            return
        neighbors = self._neighbor_records()
        if neighbors:
            self.image_cache.prefetch(neighbors)

    def _load_photo(self, rec: PhotoRecord) -> None:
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

        total = len(self.photos)
        pos = self._current_index + 1
        self.lbl_title.setText(f"[{pos}/{total}]  {rec.filename}  [{rec.format_badge}]")
        self.setWindowTitle(f"独立检视 — {rec.filename} [{pos}/{total}]")
        self._apply_status_badge(self.lbl_status, rec.review_status)
        self.star_rating.set_rating(rec.rating)
        self.star_rating.set_interactive(True)

        self.btn_prev.setEnabled(self._current_index > 0)
        self.btn_next.setEnabled(self._current_index + 1 < total)
        self.btn_keep.setEnabled(True)
        self.btn_reject.setEnabled(True)
        self.btn_unreview.setEnabled(True)
        self.btn_compare.setEnabled(total >= 2)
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
            self._update_info_texts(rec)
            self._schedule_neighbor_prefetch()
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

        self._update_info_texts(rec)

        self._pending_req = (self._req_id, Path(rec.path), cached_focus)
        self._full_res_timer.start()

    def _update_info_texts(self, rec: PhotoRecord) -> None:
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
        self.lbl_exif.setText(f"{exif_line}\n{dim_line}  ·  {format_bytes(rec.file_size)}")

        link_lines = [f"主文件: {rec.path}"]
        if rec.paired_path:
            link_lines.append(f"配对文件: {rec.paired_path}")
        if rec.sidecars:
            link_lines.append(f"联动 XMP ({len(rec.sidecars)}): " + ", ".join(Path(s).name for s in rec.sidecars))
        else:
            link_lines.append("联动 XMP: 无")
        self.lbl_links.setText("\n".join(link_lines))

    def show_photo_by_id(self, photo_id: int) -> bool:
        """Switch the inspection window to the given photo ID if present."""
        idx = self._id_to_index.get(photo_id)
        if idx is None:
            return False
        if self._current_index >= 0 and idx != self._current_index:
            self._last_nav_dir = 1 if idx > self._current_index else -1
        self._current_index = idx
        rec = self.photos[idx]
        fresh = self.db.get_photos_by_ids([photo_id])
        if fresh:
            rec.review_status = fresh[0].review_status
            rec.rating = fresh[0].rating
            rec.sidecars = list(fresh[0].sidecars)
        self._load_photo(rec)
        return True

    def next_photo(self) -> bool:
        """Navigate to the next photo, stopping safely at the end."""
        if self._current_index + 1 >= len(self.photos):
            return False
        self._last_nav_dir = 1
        self._current_index += 1
        rec = self.photos[self._current_index]
        fresh = self.db.get_photos_by_ids([rec.id])
        if fresh:
            rec.review_status = fresh[0].review_status
            rec.rating = fresh[0].rating
            rec.sidecars = list(fresh[0].sidecars)
        self._load_photo(rec)
        self.photo_navigated.emit(rec.id)
        return True

    def prev_photo(self) -> bool:
        """Navigate to the previous photo, stopping safely at index 0."""
        if self._current_index <= 0:
            return False
        self._last_nav_dir = -1
        self._current_index -= 1
        rec = self.photos[self._current_index]
        fresh = self.db.get_photos_by_ids([rec.id])
        if fresh:
            rec.review_status = fresh[0].review_status
            rec.rating = fresh[0].rating
            rec.sidecars = list(fresh[0].sidecars)
        self._load_photo(rec)
        self.photo_navigated.emit(rec.id)
        return True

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
        cur = self.current_record
        if cur is not None and hasattr(self, "lbl_status"):
            self._apply_status_badge(self.lbl_status, cur.review_status)
            if hasattr(self, "star_rating"):
                self.star_rating.set_rating(cur.rating)
            self._update_info_texts(cur)

    def _emit_mark(self, status: ReviewStatus) -> None:
        cur = self.current_record
        if cur is None:
            return
        self.db.set_review_status([cur.id], status)
        cur.review_status = status
        self._apply_status_badge(self.lbl_status, status)
        self._update_info_texts(cur)
        self.mark_status_requested.emit(cur.id, str(status))

    def _emit_rating(self, rating: int) -> None:
        cur = self.current_record
        if cur is None:
            return
        self.rating_change_requested.emit(cur.id, max(0, min(5, int(rating))))

    def _emit_compare_pk(self) -> None:
        cur = self.current_record
        if cur is None or len(self.photos) < 2:
            return
        self.compare_pk_requested.emit(cur.id)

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

    def refine_current_focus(self) -> bool:
        """Trigger on-demand 2048px smart focus refinement for the currently displayed photo."""
        cur = self.current_record
        if self._shutdown_event.is_set() or cur is None:
            return False
        if self._refining_photo_id == cur.id:
            return False

        cached_focus: tuple[float, float, str] | None
        if cur.focus_x is not None and cur.focus_y is not None:
            cached_focus = (cur.focus_x, cur.focus_y, cur.focus_label or "自动焦点")
        else:
            cached_focus = None

        source_img: QImage | None = None
        if self._full_res_loaded_for_id == cur.id:
            if self._full_res_image is not None and not self._full_res_image.isNull():
                source_img = self._full_res_image.copy()
            elif self._full_res_pixmap is not None and not self._full_res_pixmap.isNull():
                source_img = self._full_res_pixmap.toImage()

        self._refine_req_id += 1
        refine_req_id = self._refine_req_id
        self._refining_photo_id = cur.id
        self._focus_refined_note = False
        self.btn_refine_focus.setText("精修中…")
        self.btn_refine_focus.setEnabled(False)

        self._pool.start(
            _FocusRefineTask(
                refine_req_id,
                cur.id,
                Path(cur.path),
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
        cur = self.current_record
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
        cur = self.current_record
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

        self._schedule_neighbor_prefetch()

    def _on_loupe_point_selected(self, nx: float, ny: float) -> None:
        self._user_moved_focus = True
        self._focus_norm = (nx, ny)
        self.loupe_100.center_on_normalized(nx, ny)
        self._update_focus_status_label()

    def _on_focus_viewport_changed(self, x0: float, y0: float, w: float, h: float) -> None:
        self.loupe.set_focus_rect(x0, y0, w, h)
        if not self._rebuilding_layout and w > 0.0 and h > 0.0 and self._full_res_pixmap is not None:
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

    def cancel_pending_loads(self) -> None:
        """Cancel scheduled/in-flight full-resolution decode tasks without shutting down the dialog."""
        self._full_res_timer.stop()
        self._pending_req = None
        self._req_id += 1
        self._refine_req_id += 1
        self._refining_photo_id = None
        self._reset_refine_button(enabled=self.current_record is not None)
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

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)
        if not self._initial_sizes_applied:
            self._initial_sizes_applied = True
            self._rebuilding_layout = True
            try:
                self._apply_splitter_sizes(self._layout_mode, use_saved=True)
            finally:
                self._rebuilding_layout = False

    def done(self, result: int) -> None:
        self._snapshot_active_splitters()
        self.shutdown()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._snapshot_active_splitters()
        self.shutdown()
        super().closeEvent(event)
