"""Main application window wiring scan worker, virtual photo grid, inspector, and cleanup."""

from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QItemSelectionModel, QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QKeySequence, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from photo_recycle import __version__
from photo_recycle.config import (
    AIRCRAFT_PART_MODEL_FILENAME,
    ANIMAL_EYE_MODEL_FILENAME,
    BIRD_EYE_MODEL_FILENAME,
    SALIENCY_MODEL_FILENAME,
    YUNET_MODEL_FILENAME,
    QualityThresholds,
    get_models_dir,
    get_yolo_model_filename,
)
from photo_recycle.core.aircraft_focus import download_aircraft_part_model
from photo_recycle.core.ai.animal_eye import download_animal_eye_model, download_bird_eye_model
from photo_recycle.core.ai.onnx_face import download_yunet_model
from photo_recycle.core.ai.saliency import download_saliency_model
from photo_recycle.core.formats import detect_volume_info
from photo_recycle.core.quality import evaluate_defects
from photo_recycle.core.rating_writer import write_star_rating
from photo_recycle.core.scanner import PhotoScanner, ScanProgress
from photo_recycle.core.vision_ai import is_vision_available
from photo_recycle.core.win_fs import normalize_path_key, to_fs_path
from photo_recycle.core.yolo_detector import download_yolo_model, get_yolo_detector
from photo_recycle.models.types import FilterCriteria, PhotoRecord, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.portable_index import (
    export_root_portable_index,
    import_root_portable_index,
)
from photo_recycle.storage.thumb_cache import ThumbCache
from photo_recycle.ui.compare_dialog import PhotoCompareDialog
from photo_recycle.ui.delete_dialog import DeleteConfirmDialog, QuarantineManagerDialog
from photo_recycle.ui.filter_bar import FilterBar
from photo_recycle.ui.folder_tree import FolderTreePanel
from photo_recycle.ui.image_cache import FullResImageCache
from photo_recycle.ui.inspect_dialog import LayoutMode, PhotoInspectDialog
from photo_recycle.ui.inspector_panel import InspectorPanel
from photo_recycle.ui.photo_delegate import PhotoCardDelegate
from photo_recycle.ui.photo_grid import PhotoGridView
from photo_recycle.ui.photo_model import PhotoListModel
from photo_recycle.ui.theme import format_bytes
from photo_recycle.ui.win_native import (
    apply_dark_title_bar,
    file_manager_name,
    primary_modifier_name,
    reveal_in_file_manager,
)

_LOGGER = logging.getLogger(__name__)


def deduplicate_scan_folders(folders: Sequence[Path], recursive: bool) -> list[Path]:
    """Deduplicate folder list; when recursive=True, omit subfolders covered by a selected ancestor."""
    ordered: list[Path] = []
    seen: set[str] = set()
    for p in folders:
        resolved = p.expanduser().resolve()
        key = str(resolved)
        if key not in seen:
            seen.add(key)
            ordered.append(resolved)
    if not recursive or len(ordered) <= 1:
        return ordered

    kept_by_depth: list[Path] = []
    for candidate in sorted(ordered, key=lambda item: len(item.parts)):
        if any(anc in candidate.parents for anc in kept_by_depth):
            continue
        kept_by_depth.append(candidate)
    kept_set = {str(p) for p in kept_by_depth}
    return [p for p in ordered if str(p) in kept_set]


class _ScanWorker(QObject):
    """QObject worker executing PhotoScanner on a dedicated QThread."""

    progress = Signal(object)  # ScanProgress
    batch_saved = Signal(int)  # root_id
    finished = Signal(object)  # ScanProgress

    def __init__(
        self,
        scanner: PhotoScanner,
        root_dir: Path,
        workers_override: int | None,
        *,
        target_dir: Path | None = None,
        recursive: bool = True,
        force: bool = False,
    ) -> None:
        super().__init__()
        self.scanner = scanner
        self.root_dir = root_dir
        self.workers_override = workers_override
        self.target_dir = target_dir
        self.recursive = recursive
        self.force = force

    def run(self) -> None:
        result = self.scanner.scan_directory(
            self.root_dir,
            workers_override=self.workers_override,
            on_progress=lambda p: self.progress.emit(p),
            on_batch_saved=lambda rid: self.batch_saved.emit(rid),
            target_dir=self.target_dir,
            recursive=self.recursive,
            force=self.force,
        )
        self.finished.emit(result)


class _ModelDownloadWorker(QObject):
    """QObject worker downloading the YOLO model on a dedicated QThread."""

    progress = Signal(int, int)  # downloaded bytes, total bytes (0 = unknown)
    finished = Signal(object)  # Path
    failed = Signal(str)

    def __init__(
        self,
        dest_path: Path | None,
        cancel_event: threading.Event,
        *,
        mode: str = "yolo",
        variant: str = "yolov8n",
    ) -> None:
        super().__init__()
        self.dest_path = dest_path
        self.cancel_event = cancel_event
        self.mode = mode
        self.variant = variant

    def run(self) -> None:
        try:
            if self.mode == "face":
                path = download_yunet_model(
                    self.dest_path,
                    timeout=10.0,
                    cancel_event=self.cancel_event,
                )
            elif self.mode == "bird_eye":
                path = download_bird_eye_model(
                    self.dest_path,
                    timeout=20.0,
                    cancel_event=self.cancel_event,
                    progress_cb=lambda downloaded, total: self.progress.emit(downloaded, total),
                )
            elif self.mode == "animal_eye":
                path = download_animal_eye_model(
                    self.dest_path,
                    timeout=20.0,
                    cancel_event=self.cancel_event,
                    progress_cb=lambda downloaded, total: self.progress.emit(downloaded, total),
                )
            elif self.mode == "saliency":
                path = download_saliency_model(
                    self.dest_path,
                    timeout=20.0,
                    cancel_event=self.cancel_event,
                    progress_cb=lambda downloaded, total: self.progress.emit(downloaded, total),
                )
            elif self.mode == "aircraft_part":
                path = download_aircraft_part_model(
                    self.dest_path,
                    timeout=20.0,
                    cancel_event=self.cancel_event,
                    progress_cb=lambda downloaded, total: self.progress.emit(downloaded, total),
                )
            else:
                path = download_yolo_model(
                    self.dest_path,
                    variant=self.variant,
                    timeout=10.0,
                    cancel_event=self.cancel_event,
                    progress_cb=lambda downloaded, total: self.progress.emit(downloaded, total),
                )
                yunet_path = get_models_dir() / YUNET_MODEL_FILENAME
                if not is_vision_available() and not yunet_path.is_file():
                    try:
                        download_yunet_model(
                            yunet_path,
                            timeout=10.0,
                            cancel_event=self.cancel_event,
                        )
                    except Exception:  # noqa: BLE001 - YuNet is a best-effort companion download
                        pass
        except Exception as exc:  # noqa: BLE001 - report any download failure to the UI
            self.failed.emit(str(exc))
            return
        self.finished.emit(path)


class MainWindow(QMainWindow):
    """PhotoRecycle main desktop window."""

    def __init__(
        self,
        db: PhotoDatabase | None = None,
        thumb_cache: ThumbCache | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._owns_db = db is None
        self.db = db or PhotoDatabase()
        self.thumb_cache = thumb_cache or ThumbCache()
        self.full_res_cache = FullResImageCache(self)
        self._last_selected_row: int = -1
        self._active_dir: Path | None = None
        self._active_root_path: Path | None = None
        self._selected_folder: Path | None = None
        self._selected_folders: list[Path] = []
        self._pending_scan: tuple[Path, Path, bool, bool] | None = None
        self._scan_queue: list[tuple[Path, Path, bool, bool]] = []
        self._batch_total: int = 0
        self._batch_done: int = 0
        self._user_cancelled_scan: bool = False
        self._scan_thread: QThread | None = None
        self._scan_worker: _ScanWorker | None = None
        self._scanner: PhotoScanner | None = None
        self._model_thread: QThread | None = None
        self._model_worker: _ModelDownloadWorker | None = None
        self._model_cancel_event: threading.Event | None = None
        self._model_mode: str = "yolo"
        self._compare_dialog: PhotoCompareDialog | None = None
        self._inspect_dialog: PhotoInspectDialog | None = None
        self._inspect_layout_mode: LayoutMode = "focus_dominant"
        self._inspect_layout_sizes: dict[str, dict[str, list[int]]] = {}
        self._last_counts: dict[str, int] = {}
        self._portable_dirty_roots: dict[int, Path] = {}
        self._portable_export_lock = threading.Lock()
        self._portable_sync_thread: threading.Thread | None = None
        self._portable_sync_timer = QTimer(self)
        self._portable_sync_timer.setSingleShot(True)
        self._portable_sync_timer.setInterval(1500)
        self._portable_sync_timer.timeout.connect(self._flush_portable_sync)
        self._dark_title_bar_applied: bool = False
        self._closing: bool = False

        self.setWindowTitle(f"PhotoRecycle v{__version__} — 海量垃圾照片智能挑选与安全清理")
        self.resize(1420, 880)
        self.setAcceptDrops(True)

        self._build_ui()
        self._bind_shortcuts()
        self._load_initial_state()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 4)
        root_layout.setSpacing(6)

        self.filter_bar = FilterBar()
        self.filter_bar.browse_requested.connect(self._on_browse_dir)
        self.filter_bar.root_selected.connect(self._on_root_selected)
        self.filter_bar.scan_requested.connect(self._on_start_scan)
        self.filter_bar.pause_toggled.connect(self._on_pause_toggled)
        self.filter_bar.cancel_requested.connect(self._on_cancel_scan)
        self.filter_bar.criteria_changed.connect(lambda _: self.refresh_grid())
        self.filter_bar.thresholds_changed.connect(self._on_thresholds_changed)
        self.filter_bar.mark_visible_reject.connect(self._on_mark_visible_reject)
        self.filter_bar.mark_burst_non_best_reject.connect(self._on_mark_burst_non_best)
        self.filter_bar.mark_rated_keep.connect(self._on_mark_rated_keep)
        self.filter_bar.mark_dng_keep.connect(self._on_mark_dng_keep)
        self.filter_bar.clear_reject_marks.connect(self._on_clear_reject_marks)
        self.filter_bar.sync_portable_requested.connect(self._on_manual_sync_portable)
        self.filter_bar.force_reanalyze_requested.connect(self._on_force_reanalyze_current)
        self.filter_bar.open_quarantine_requested.connect(self._on_open_quarantine)
        self.filter_bar.cleanup_requested.connect(self._on_open_cleanup_dialog)
        self.filter_bar.cleanup_non_kept_requested.connect(self._on_open_cleanup_non_kept_dialog)
        self.filter_bar.download_model_requested.connect(self._on_download_model_requested)
        self.filter_bar.yolo_variant_changed.connect(self._on_yolo_variant_changed)
        self.filter_bar.download_face_model_requested.connect(
            self._on_download_face_model_requested
        )
        self.filter_bar.download_bird_eye_model_requested.connect(
            self._on_download_bird_eye_model_requested
        )
        self.filter_bar.download_animal_eye_model_requested.connect(
            self._on_download_animal_eye_model_requested
        )
        self.filter_bar.download_saliency_model_requested.connect(
            self._on_download_saliency_model_requested
        )
        self.filter_bar.download_aircraft_part_model_requested.connect(
            self._on_download_aircraft_part_model_requested
        )
        root_layout.addWidget(self.filter_bar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left-hand lazy folder browser
        self.folder_panel = FolderTreePanel(self)
        self.folder_panel.setMinimumWidth(200)
        self.folder_panel.folder_selected.connect(self._on_folder_clicked)
        self.folder_panel.folders_selection_changed.connect(self._on_folders_selection_changed)
        self.folder_panel.batch_analyze_requested.connect(self._on_batch_analyze_requested)
        self.folder_panel.force_reanalyze_requested.connect(self._on_force_reanalyze_requested)
        self.folder_panel.include_subdirs_changed.connect(self._on_include_subdirs_toggled)

        # Virtualized thumbnail grid (Shift range + Cmd/Ctrl multi-select)
        self.model = PhotoListModel(self.thumb_cache, self)
        self.grid_view = PhotoGridView()
        self.grid_view.setModel(self.model)
        self.grid_view.setItemDelegate(PhotoCardDelegate(self.grid_view))
        self.grid_view.selectionModel().currentChanged.connect(self._on_current_changed)
        self.grid_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.grid_view.doubleClicked.connect(lambda idx: self.open_photo_inspect(idx.row()))
        self.grid_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid_view.customContextMenuRequested.connect(self._on_grid_context_menu)

        # Right-hand Inspector
        self.inspector = InspectorPanel(self.thumb_cache, self, image_cache=self.full_res_cache)
        self.inspector.mark_status_requested.connect(self._on_inspector_mark)
        self.inspector.rating_change_requested.connect(self._on_inspector_rating)
        self.inspector.compare_burst_requested.connect(self._on_open_burst_compare)
        self.inspector.compare_selected_requested.connect(self.open_photo_compare)
        self.inspector.compare_list_requested.connect(self._open_current_burst_compare)
        self.inspector.focus_detected.connect(self._on_inspector_focus_detected)

        self.splitter.addWidget(self.folder_panel)
        self.splitter.addWidget(self.grid_view)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.setStretchFactor(2, 2)
        self.splitter.setSizes([230, 720, 470])
        root_layout.addWidget(self.splitter, stretch=1)

        # Status bar
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.chk_auto_advance = QCheckBox("标记后自动跳下一张")
        self.chk_auto_advance.setChecked(True)
        sb.addPermanentWidget(self.chk_auto_advance)
        clean_key = f"{primary_modifier_name()}+Backspace"
        sb.showMessage(
            f"快捷键: ←/→ 切换  |  X 待删  |  P 保留  |  U 重置  |  0–5 星级  |  Space 100%/200%细节  |  C 对比/PK  |  {clean_key} 清理"
        )

    def _bind_shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        for key_seq, fn in (
            ("X", lambda: self._mark_selected(ReviewStatus.REJECT)),
            ("P", lambda: self._mark_selected(ReviewStatus.KEEP)),
            ("U", lambda: self._mark_selected(ReviewStatus.UNREVIEWED)),
            ("Space", self.inspector.toggle_100_percent_zoom),
            ("C", self._open_current_burst_compare),
        ):
            sc = QShortcut(QKeySequence(key_seq), self.splitter)
            sc.setContext(ctx)
            sc.activated.connect(fn)
        for star in range(6):
            sc = QShortcut(QKeySequence(str(star)), self.splitter)
            sc.setContext(ctx)
            sc.activated.connect(lambda r=star: self._on_set_rating_ui(self._selected_photo_ids(), r))

        sc_clean = QShortcut(QKeySequence("Ctrl+Backspace"), self)
        sc_clean.activated.connect(self._on_open_cleanup_dialog)

    def _schedule_portable_sync(self, root_id: int | None = None, root_dir: Path | None = None) -> None:
        rid = root_id if root_id is not None else self.filter_bar.selected_root_id()
        rdir = root_dir if root_dir is not None else self._active_root_path
        if rid is not None and rdir is not None:
            self._portable_dirty_roots[rid] = rdir
        elif rdir is not None:
            resolved = str(rdir.expanduser().resolve())
            for r in self.db.list_roots():
                if r.path == resolved:
                    self._portable_dirty_roots[r.id] = rdir
                    break
        if self._portable_dirty_roots:
            self._portable_sync_timer.start()

    def _flush_portable_sync(self, *, async_mode: bool = True) -> None:
        if not async_mode:
            if self._portable_sync_thread is not None and self._portable_sync_thread.is_alive():
                self._portable_sync_thread.join(timeout=3.0)
            if not self._portable_dirty_roots:
                return
            pending = dict(self._portable_dirty_roots)
            self._portable_dirty_roots.clear()
            with self._portable_export_lock:
                for rid, rdir in pending.items():
                    export_root_portable_index(self.db, rid, rdir)
            return

        if not self._portable_dirty_roots:
            return
        if self._portable_sync_thread is not None and self._portable_sync_thread.is_alive():
            self._portable_sync_timer.start()
            return
        pending = dict(self._portable_dirty_roots)
        self._portable_dirty_roots.clear()

        def _worker() -> None:
            with self._portable_export_lock:
                for rid, rdir in pending.items():
                    export_root_portable_index(self.db, rid, rdir)

        t = threading.Thread(target=_worker, name="portable-index-sync", daemon=True)
        self._portable_sync_thread = t
        t.start()

    def _on_manual_sync_portable(self) -> None:
        rid = self.filter_bar.selected_root_id()
        rdir = self._active_root_path
        if rdir is None and rid is not None:
            root_info = self.db.get_root_by_id(rid)
            if root_info is not None:
                rdir = Path(root_info.path)
        if rdir is None or not rdir.is_dir():
            QMessageBox.warning(self, "无法同步", "请先打开一个可用的照片根目录。")
            return
        if rid is None:
            resolved = str(rdir.expanduser().resolve())
            for r in self.db.list_roots():
                if r.path == resolved:
                    rid = r.id
                    break
        if rid is None:
            QMessageBox.warning(self, "无法同步", "当前目录尚未登记在数据库中。")
            return

        if self._portable_sync_thread is not None and self._portable_sync_thread.is_alive():
            self._portable_sync_thread.join(timeout=3.0)
        with self._portable_export_lock:
            dest = export_root_portable_index(self.db, rid, rdir)
        if dest is None or not dest.is_file():
            QMessageBox.warning(
                self,
                "同步失败",
                f"无法写入：{rdir / '_PhotoRecycle_Data' / 'index.json.gz'}\n请检查目录是否可写或 SMB 连接是否正常。",
            )
            return
        photo_cnt = len(self.db.get_photos_under_dir(str(rdir.expanduser().resolve())))
        size_str = format_bytes(dest.stat().st_size)
        QMessageBox.information(
            self,
            "同步完成",
            f"已导出 {photo_cnt} 张照片的纯分析数据（{size_str}）至：\n{dest}\n\n换电脑打开该照片根目录即可直接导入、免重扫。",
        )

    def _load_initial_state(self) -> None:
        roots = self.db.list_roots()
        select_id = roots[0].id if roots else None
        if roots:
            self._active_dir = Path(roots[0].path)
            self._active_root_path = self._active_dir
            self._selected_folder = self._active_dir
            self._selected_folders = [self._active_dir]
            if self._active_root_path.is_dir():
                import_root_portable_index(self.db, self.thumb_cache, roots[0].id, self._active_root_path)
            dir_counts = self.db.get_dir_photo_counts(roots[0].id)
            scanned_dirs = self.db.get_scanned_dirs(roots[0].id)
            self.folder_panel.set_root_path(
                self._active_root_path,
                dir_counts=dir_counts,
                scanned_dirs=scanned_dirs,
                select_root=True,
            )
        else:
            self._selected_folders = []
            self.folder_panel.set_root_path(None)
        self.filter_bar.set_roots(roots, select_root_id=select_id)
        self.refresh_grid()

    def _current_scope(self) -> tuple[int | None, str | list[str] | None, bool]:
        rid = self.filter_bar.selected_root_id()
        if self._selected_folders:
            dir_scope: str | list[str] | None = [str(p) for p in self._selected_folders]
        elif self._selected_folder is not None:
            dir_scope = str(self._selected_folder)
        else:
            dir_scope = None
        return rid, dir_scope, self.folder_panel.include_subdirs()

    def _build_scoped_criteria(self) -> FilterCriteria:
        criteria = self.filter_bar.build_criteria()
        if len(self._selected_folders) > 1:
            criteria.dir_paths = [str(p) for p in self._selected_folders]
            criteria.dir_path = None
        elif self._selected_folders:
            criteria.dir_path = str(self._selected_folders[0])
            criteria.dir_paths = []
        elif self._selected_folder is not None:
            criteria.dir_path = str(self._selected_folder)
            criteria.dir_paths = []
        criteria.include_subdirs = self.folder_panel.include_subdirs()
        return criteria

    def _current_position(self) -> tuple[int, int]:
        total = self.model.rowCount()
        idx = self.grid_view.currentIndex()
        if idx.isValid() and 0 <= idx.row() < total:
            return idx.row() + 1, total
        return 0, total

    def refresh_grid(self, preserve_photo_id: int | None = None) -> None:
        if self._active_root_path is not None and self._selected_folder is None and not self._selected_folders:
            empty_counts = {
                "all": 0, "suspect": 0, "blurry": 0, "exposure": 0,
                "portrait": 0, "low_aesthetic": 0, "burst": 0,
                "reject": 0, "keep": 0, "unreviewed": 0, "non_keep": 0, "reject_bytes": 0,
            }
            self._last_counts = empty_counts
            self.filter_bar.update_counts(empty_counts)
            self.model.set_records([])
            self.inspector.set_grid_photo_count(0)
            self._last_selected_row = -1
            self.inspector.show_photo(None)
            self.statusBar().showMessage("已加载目录结构，请在左侧点击文件夹以查看历史数据或开始分析")
            return

        criteria = self._build_scoped_criteria()
        records = self.db.query_photos(criteria)
        dir_scope = criteria.dir_paths if criteria.dir_paths else criteria.dir_path
        counts = self.db.get_category_counts(
            root_id=criteria.root_id,
            hide_paired_jpg=criteria.hide_paired_jpg,
            dir_path=dir_scope,
            include_subdirs=criteria.include_subdirs,
        )
        self._last_counts = counts
        self.filter_bar.update_counts(counts)
        self.model.set_records(records)
        self.inspector.set_grid_photo_count(self.model.rowCount())

        if records:
            target_row = 0
            if preserve_photo_id is not None:
                for idx, r in enumerate(records):
                    if r.id == preserve_photo_id:
                        target_row = idx
                        break
            self.grid_view.select_single_row(target_row)
            d = -1 if (self._last_selected_row >= 0 and target_row < self._last_selected_row) else 1
            self._last_selected_row = target_row
            neighbors = self._prefetch_neighbors_for_row(target_row, d)
            self.inspector.show_photo(
                records[target_row],
                position=target_row + 1,
                total=len(records),
                prefetch_neighbors=neighbors,
            )
            self.inspector.set_selection_count(len(self._selected_photo_ids()))
        else:
            self._last_selected_row = -1
            self.inspector.show_photo(None)
            self.inspector.set_selection_count(0)

        self.grid_view.trigger_viewport_prefetch()
        self._update_status_summary(counts, len(records))
        if self._compare_dialog is not None:
            self._compare_dialog.refresh_statuses_from_db()
        if self._inspect_dialog is not None:
            self._inspect_dialog.refresh_statuses_from_db()

    def _update_status_summary(self, counts: dict[str, int], visible_count: int) -> None:
        reject_cnt = counts.get("reject", 0)
        reject_bytes = counts.get("reject_bytes", 0)
        sel_cnt = len(self._selected_photo_ids()) if self.model.rowCount() > 0 else 0
        pos, total = self._current_position()
        if pos > 0 and total > 0:
            pct = (pos / total) * 100.0
            pos_str = f"位置: 第 {pos} / {total} 张 ({pct:.1f}%)"
            if sel_cnt > 1:
                pos_str += f" · 已选中 {sel_cnt} 张"
        elif sel_cnt > 1:
            pos_str = f"已选中 {sel_cnt} 张 / 共 {visible_count} 张"
        else:
            pos_str = f"当前显示 {visible_count} 张"
        self.statusBar().showMessage(
            f"{pos_str}  |  库内总计 {counts.get('all', 0)} 张  |  "
            f"疑似废片 {counts.get('suspect', 0)} 张  |  "
            f"已标待删 {reject_cnt} 张 ({format_bytes(reject_bytes)})"
        )

    def _on_browse_dir(self) -> None:
        start = str(self._active_root_path or self._active_dir or Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "选择照片根目录（仅加载目录结构，点击文件夹后分析）", start)
        if not chosen:
            return
        self.open_root_folder(Path(chosen))

    def open_root_folder(self, root_path: Path) -> None:
        """Register a root directory and load ONLY its lazy folder tree without scanning photos."""
        if not root_path.is_dir():
            QMessageBox.warning(self, "目录不可用", f"找不到目录：{root_path}")
            return
        if self._scanner is not None:
            self._pending_scan = None
            self._scan_queue.clear()
            self._user_cancelled_scan = True
            self._scanner.cancel()

        resolved = root_path.expanduser().resolve()
        vol_info = detect_volume_info(resolved)
        root_id = self.db.get_or_create_root(str(resolved), vol_info)
        roots = self.db.list_roots()
        self.filter_bar.set_roots(roots, select_root_id=root_id)

        self._active_dir = resolved
        self._active_root_path = resolved
        self._selected_folder = None
        self._selected_folders = []
        self._batch_total = 0
        self._batch_done = 0
        imp_photos, imp_dirs = import_root_portable_index(self.db, self.thumb_cache, root_id, resolved)
        dir_counts = self.db.get_dir_photo_counts(root_id)
        scanned_dirs = self.db.get_scanned_dirs(root_id)
        self.folder_panel.set_root_path(resolved, dir_counts=dir_counts, scanned_dirs=scanned_dirs, select_root=False)
        if imp_photos > 0 or imp_dirs > 0:
            self.filter_bar.lbl_scan_status.setText(
                f"已从照片目录载入 {imp_photos} 张历史分析数据（免重扫），点击左侧文件夹浏览"
            )
        else:
            self.filter_bar.lbl_scan_status.setText("已加载目录结构，请在左侧点击文件夹")
        self.refresh_grid()

    def _on_root_selected(self, root_id: int) -> None:
        if self._scanner is not None:
            self._pending_scan = None
            self._scan_queue.clear()
            self._user_cancelled_scan = True
            self._scanner.cancel()
        if root_id <= 0:
            self._active_root_path = None
            self._selected_folder = None
            self._selected_folders = []
            self.folder_panel.set_root_path(None)
            self.filter_bar.lbl_scan_status.setText("已切换至全部已扫描历史记录")
            self.refresh_grid()
            return
        r = self.db.get_root_by_id(root_id)
        if r is None:
            return
        p = Path(r.path)
        self._active_dir = p
        self._active_root_path = p
        self._selected_folder = None
        self._selected_folders = []
        dir_counts = self.db.get_dir_photo_counts(r.id)
        scanned_dirs = self.db.get_scanned_dirs(r.id)
        self.folder_panel.set_root_path(p, dir_counts=dir_counts, scanned_dirs=scanned_dirs, select_root=False)
        self.filter_bar.lbl_scan_status.setText("已加载目录结构，请在左侧点击文件夹")
        self.refresh_grid()

    def _on_folder_clicked(self, folder_path: Path) -> None:
        """Show historical DB results immediately, then incrementally analyze new/changed files."""
        resolved = folder_path.expanduser().resolve()
        self._selected_folder = resolved
        self._selected_folders = [resolved]
        self._scan_queue.clear()
        self._batch_total = 0
        self._batch_done = 0
        self.refresh_grid()
        root_dir = self._active_root_path or resolved
        self._request_folder_scan(root_dir, resolved, self.folder_panel.include_subdirs())

    def _on_folders_selection_changed(self, paths: list[Path]) -> None:
        """Update center grid scope immediately when multi-selecting folders in the tree."""
        resolved = [p.expanduser().resolve() for p in paths]
        self._selected_folders = resolved
        self._selected_folder = resolved[0] if resolved else None
        self.refresh_grid()
        if len(resolved) > 1 and (self._scan_thread is None or not self._scan_thread.isRunning()):
            self.filter_bar.lbl_scan_status.setText(
                f"已多选 {len(resolved)} 个文件夹，点击“批量分析选中”或右键开始扫描"
            )

    def _on_batch_analyze_requested(self, paths: list[Path], recursive_override: object) -> None:
        rec = bool(recursive_override) if recursive_override is not None else None
        self.start_batch_scan(paths, recursive=rec)

    def _on_force_reanalyze_requested(
        self, paths: list[Path], recursive_override: object
    ) -> None:
        rec = bool(recursive_override) if recursive_override is not None else None
        self.start_batch_scan(paths, recursive=rec, force=True)

    def start_batch_scan(
        self,
        folders: Sequence[Path],
        *,
        recursive: bool | None = None,
        force: bool = False,
    ) -> None:
        """Queue sequential analysis across multiple selected folders."""
        rec_flag = self.folder_panel.include_subdirs() if recursive is None else bool(recursive)
        targets = deduplicate_scan_folders(folders, recursive=rec_flag)
        if not targets:
            return
        if len(targets) == 1:
            self._scan_queue.clear()
            self._batch_total = 0
            self._batch_done = 0
            root_dir = self._active_root_path or targets[0]
            self._request_folder_scan(root_dir, targets[0], rec_flag, force=force)
            return

        root_dir = self._active_root_path or targets[0]
        self._pending_scan = None
        self._user_cancelled_scan = False
        self._batch_total = len(targets)
        self._batch_done = 0
        self._scan_queue = [(root_dir, targ, rec_flag, force) for targ in targets]

        if self._scan_thread is not None and self._scan_thread.isRunning():
            if self._scanner is not None:
                self._scanner.cancel()
            return

        r_dir, t_dir, r_flag, f_flag = self._scan_queue.pop(0)
        self.start_scan_for_path(r_dir, target_dir=t_dir, recursive=r_flag, force=f_flag)

    def _on_include_subdirs_toggled(self, checked: bool) -> None:
        self.refresh_grid()
        if not self._selected_folders and self._selected_folder is None:
            return
        if checked:
            targets = self._selected_folders or ([self._selected_folder] if self._selected_folder else [])
            if len(targets) > 1:
                self.start_batch_scan(targets, recursive=True)
            elif targets:
                root_dir = self._active_root_path or targets[0]
                self._request_folder_scan(root_dir, targets[0], True)
        elif self._scanner is not None and self._scan_thread is not None and self._scan_thread.isRunning():
            self._pending_scan = None
            self._scan_queue.clear()
            self._user_cancelled_scan = True
            self._scanner.cancel()

    def _request_folder_scan(
        self,
        root_dir: Path,
        target_dir: Path,
        recursive: bool,
        *,
        force: bool = False,
    ) -> None:
        self._user_cancelled_scan = False
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._pending_scan = (root_dir, target_dir, recursive, force)
            if self._scanner is not None:
                self._scanner.cancel()
            return
        self.start_scan_for_path(root_dir, target_dir=target_dir, recursive=recursive, force=force)

    def _on_force_reanalyze_current(self) -> None:
        if len(self._selected_folders) > 1:
            self.start_batch_scan(self._selected_folders, force=True)
            return
        target = self._selected_folder or self._active_root_path
        if target is None:
            self._on_browse_dir()
            return
        root_dir = self._active_root_path or target
        self._request_folder_scan(
            root_dir,
            target,
            self.folder_panel.include_subdirs(),
            force=True,
        )

    def _on_start_scan(self) -> None:
        if len(self._selected_folders) > 1:
            self.start_batch_scan(self._selected_folders)
            return
        if self._selected_folder is not None:
            root_dir = self._active_root_path or self._selected_folder
            self._request_folder_scan(root_dir, self._selected_folder, self.folder_panel.include_subdirs())
            return
        if self._active_root_path is not None and self._active_root_path.is_dir():
            self._request_folder_scan(
                self._active_root_path,
                self._active_root_path,
                self.folder_panel.include_subdirs(),
            )
            return
        self._on_browse_dir()

    def start_scan_for_path(
        self,
        path: Path,
        *,
        target_dir: Path | None = None,
        recursive: bool = True,
        force: bool = False,
    ) -> None:
        if self._scan_thread is not None and self._scan_thread.isRunning():
            return
        scan_target = (target_dir or path).expanduser().resolve()
        if not scan_target.is_dir():
            QMessageBox.warning(self, "目录不可用", f"找不到目录：{scan_target}")
            return

        self._active_dir = path.expanduser().resolve()
        thresholds = self.filter_bar.current_thresholds()
        workers = self.filter_bar.selected_workers_override()

        self._scanner = PhotoScanner(self.db, self.thumb_cache, thresholds=thresholds)
        self._scan_thread = QThread(self)
        self._scan_worker = _ScanWorker(
            self._scanner,
            self._active_dir,
            workers,
            target_dir=scan_target,
            recursive=recursive,
            force=force,
        )
        self._scan_worker.moveToThread(self._scan_thread)

        self._scan_thread.started.connect(self._scan_worker.run)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.batch_saved.connect(self._on_scan_batch_saved)
        self._scan_worker.finished.connect(self._on_scan_finished)
        self._scan_worker.finished.connect(self._scan_thread.quit)

        self._user_cancelled_scan = False
        self.filter_bar.set_scanning_state(active=True, paused=False)
        self.filter_bar.progress_bar.setRange(0, 0)
        scope_tag = "含子目录" if recursive else "仅当前层"
        prefix = f"[目录 {self._batch_done + 1}/{self._batch_total}] " if self._batch_total > 1 else ""
        action_label = "正在强制重新分析" if force else "正在检测"
        self.filter_bar.lbl_scan_status.setText(
            f"{prefix}{action_label} ({scope_tag}): {scan_target.name}…"
        )
        self._scan_thread.start()

    def _on_scan_progress(self, prog: ScanProgress) -> None:
        prefix = f"[目录 {self._batch_done + 1}/{self._batch_total}] " if self._batch_total > 1 else ""
        if prog.phase == "walking":
            self.filter_bar.progress_bar.setRange(0, 0)
            self.filter_bar.lbl_scan_status.setText(f"{prefix}清点文件… 已发现 {prog.discovered_total} 张")
        elif prog.phase == "analyzing":
            if prog.to_process > 0:
                self.filter_bar.progress_bar.setRange(0, prog.to_process)
                self.filter_bar.progress_bar.setValue(prog.processed)
            else:
                self.filter_bar.progress_bar.setRange(0, 1)
                self.filter_bar.progress_bar.setValue(1)
            rate = prog.processed / max(0.1, prog.elapsed_sec)
            net_tag = "SMB限流" if (prog.volume_info and prog.volume_info.is_network) else "本地"
            self.filter_bar.lbl_scan_status.setText(
                f"{prefix}[{net_tag}] 分析 {prog.processed}/{prog.to_process} ({rate:.1f} 张/s) · 跳过未变更 {prog.skipped_unchanged}"
            )
        elif prog.phase == "clustering":
            self.filter_bar.progress_bar.setRange(0, 0)
            self.filter_bar.lbl_scan_status.setText(f"{prefix}正在聚类连拍与重复照片…")

    def _on_yolo_variant_changed(self, variant: str) -> None:
        get_yolo_detector().set_model_variant(variant)
        available = (get_models_dir() / get_yolo_model_filename(variant)).is_file()
        self.filter_bar.refresh_model_status(available, variant=variant)

    def _on_download_model_requested(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        variant = self.filter_bar.selected_yolo_variant()
        dest = get_models_dir() / get_yolo_model_filename(variant)
        if dest.is_file():
            self.filter_bar.refresh_model_status(True, variant=variant)
            return
        self._start_model_download(
            "yolo",
            dest,
            f"正在下载 {variant.upper()} 物体识别模型…",
            variant=variant,
        )

    def _on_download_face_model_requested(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        dest = get_models_dir() / YUNET_MODEL_FILENAME
        if dest.is_file():
            self.filter_bar.refresh_face_model_status(True)
            self.filter_bar.refresh_ai_backend_status()
            return
        self._start_model_download("face", dest, "正在下载人像眼部模型…")

    def _on_download_bird_eye_model_requested(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        dest = get_models_dir() / BIRD_EYE_MODEL_FILENAME
        if dest.is_file():
            self.filter_bar.refresh_bird_eye_model_status(True)
            return
        self._start_model_download("bird_eye", dest, "正在下载鸟眼关键点模型…")

    def _on_download_animal_eye_model_requested(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        dest = get_models_dir() / ANIMAL_EYE_MODEL_FILENAME
        if dest.is_file():
            self.filter_bar.refresh_animal_eye_model_status(True)
            return
        self._start_model_download("animal_eye", dest, "正在下载动物眼关键点模型…")

    def _on_download_saliency_model_requested(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        dest = get_models_dir() / SALIENCY_MODEL_FILENAME
        if dest.is_file():
            self.filter_bar.refresh_saliency_model_status(True)
            return
        self._start_model_download("saliency", dest, "正在下载通用主体模型…")

    def _on_download_aircraft_part_model_requested(self) -> None:
        if self._model_thread is not None and self._model_thread.isRunning():
            return
        dest = get_models_dir() / AIRCRAFT_PART_MODEL_FILENAME
        if dest.is_file():
            self.filter_bar.refresh_aircraft_part_model_status(True)
            return
        self._start_model_download("aircraft_part", dest, "正在下载飞机部位模型…")

    def _start_model_download(
        self,
        mode: str,
        dest: Path,
        status_text: str,
        *,
        variant: str = "yolov8n",
    ) -> None:
        self._model_mode = mode
        self._model_cancel_event = threading.Event()
        self._model_thread = QThread(self)
        self._model_worker = _ModelDownloadWorker(
            dest,
            self._model_cancel_event,
            mode=mode,
            variant=variant,
        )
        self._model_worker.moveToThread(self._model_thread)

        self._model_thread.started.connect(self._model_worker.run)
        self._model_worker.progress.connect(self._on_model_download_progress)
        self._model_worker.finished.connect(self._on_model_download_finished)
        self._model_worker.failed.connect(self._on_model_download_failed)
        self._model_worker.finished.connect(self._model_thread.quit)
        self._model_worker.failed.connect(self._model_thread.quit)

        if mode == "face":
            self.filter_bar.refresh_face_model_status(False, downloading=True)
        elif mode == "bird_eye":
            self.filter_bar.refresh_bird_eye_model_status(False, downloading=True)
        elif mode == "animal_eye":
            self.filter_bar.refresh_animal_eye_model_status(False, downloading=True)
        elif mode == "saliency":
            self.filter_bar.refresh_saliency_model_status(False, downloading=True)
        elif mode == "aircraft_part":
            self.filter_bar.refresh_aircraft_part_model_status(False, downloading=True)
        else:
            self.filter_bar.refresh_model_status(False, downloading=True)
        self.statusBar().showMessage(status_text)
        self._model_thread.start()

    def _on_model_download_progress(self, downloaded: int, total: int) -> None:
        if self._closing:
            return
        pct = int(downloaded * 100 / total) if total > 0 else None
        if self._model_mode == "face":
            self.filter_bar.refresh_face_model_status(False, downloading=True)
        elif self._model_mode == "bird_eye":
            self.filter_bar.refresh_bird_eye_model_status(
                False, downloading=True, progress_pct=pct
            )
        elif self._model_mode == "animal_eye":
            self.filter_bar.refresh_animal_eye_model_status(
                False, downloading=True, progress_pct=pct
            )
        elif self._model_mode == "saliency":
            self.filter_bar.refresh_saliency_model_status(
                False, downloading=True, progress_pct=pct
            )
        elif self._model_mode == "aircraft_part":
            self.filter_bar.refresh_aircraft_part_model_status(
                False, downloading=True, progress_pct=pct
            )
        else:
            self.filter_bar.refresh_model_status(False, downloading=True, progress_pct=pct)

    def _on_model_download_finished(self, _path: object) -> None:
        self._model_cancel_event = None
        if self._closing:
            return
        if self._model_mode == "face":
            self.filter_bar.refresh_face_model_status(True)
            self.filter_bar.refresh_ai_backend_status()
            self.statusBar().showMessage("人像眼部模型下载完成，已可立即使用", 5000)
            return
        if self._model_mode == "bird_eye":
            self.filter_bar.refresh_bird_eye_model_status(True)
            self.statusBar().showMessage("鸟眼关键点模型下载完成，已可立即使用", 5000)
            return
        if self._model_mode == "animal_eye":
            self.filter_bar.refresh_animal_eye_model_status(True)
            self.statusBar().showMessage("动物眼关键点模型下载完成，已可立即使用", 5000)
            return
        if self._model_mode == "saliency":
            self.filter_bar.refresh_saliency_model_status(True)
            self.statusBar().showMessage("通用主体模型下载完成，已可立即使用", 5000)
            return
        if self._model_mode == "aircraft_part":
            self.filter_bar.refresh_aircraft_part_model_status(True)
            self.statusBar().showMessage("飞机部位模型下载完成，已可立即使用", 5000)
            return
        selected_variant = self.filter_bar.selected_yolo_variant()
        selected_avail = (get_models_dir() / get_yolo_model_filename(selected_variant)).is_file()
        self.filter_bar.refresh_model_status(selected_avail, variant=selected_variant)
        self.filter_bar.refresh_face_model_status(
            (get_models_dir() / YUNET_MODEL_FILENAME).is_file()
        )
        self.filter_bar.refresh_ai_backend_status()
        self.statusBar().showMessage("物体识别模型下载完成，已可立即使用", 5000)

    def _on_model_download_failed(self, message: str) -> None:
        self._model_cancel_event = None
        if self._closing:
            return
        if self._model_mode == "face":
            self.filter_bar.refresh_face_model_status(False)
            self.statusBar().showMessage("人像眼部模型下载失败", 5000)
        elif self._model_mode == "bird_eye":
            self.filter_bar.refresh_bird_eye_model_status(False)
            self.statusBar().showMessage("鸟眼关键点模型下载失败", 5000)
        elif self._model_mode == "animal_eye":
            self.filter_bar.refresh_animal_eye_model_status(False)
            self.statusBar().showMessage("动物眼关键点模型下载失败", 5000)
        elif self._model_mode == "saliency":
            self.filter_bar.refresh_saliency_model_status(False)
            self.statusBar().showMessage("通用主体模型下载失败", 5000)
        elif self._model_mode == "aircraft_part":
            self.filter_bar.refresh_aircraft_part_model_status(False)
            self.statusBar().showMessage("飞机部位模型下载失败", 5000)
        else:
            selected_variant = self.filter_bar.selected_yolo_variant()
            selected_avail = (get_models_dir() / get_yolo_model_filename(selected_variant)).is_file()
            self.filter_bar.refresh_model_status(selected_avail, variant=selected_variant)
            self.statusBar().showMessage("物体识别模型下载失败", 5000)
        if message and not message.endswith("download cancelled"):
            QMessageBox.warning(self, "模型下载失败", message)

    def _stop_model_download(self) -> None:
        if self._model_cancel_event is not None:
            self._model_cancel_event.set()
        if self._model_worker is not None:
            for sig in (
                self._model_worker.progress,
                self._model_worker.finished,
                self._model_worker.failed,
            ):
                try:
                    sig.disconnect()
                except RuntimeError:
                    pass
        if self._model_thread is not None and self._model_thread.isRunning():
            self._model_thread.quit()
            if not self._model_thread.wait(3000):
                _LOGGER.warning("YOLO model download thread still stopping; waiting for socket timeout")
                if not self._model_thread.wait(10000):
                    _LOGGER.warning("YOLO model download thread did not exit within 13s")
                    self._model_thread.setParent(None)

    def _on_scan_batch_saved(self, root_id: int) -> None:
        roots = self.db.list_roots()
        self.filter_bar.set_roots(roots, select_root_id=root_id)
        self.folder_panel.update_dir_counts(
            self.db.get_dir_photo_counts(root_id),
            self.db.get_scanned_dirs(root_id),
        )
        if self.model.rowCount() < 500:
            self.refresh_grid()

    def _on_scan_finished(self, prog: ScanProgress) -> None:
        self.filter_bar.set_scanning_state(active=False, paused=False)
        roots = self.db.list_roots()
        target_rid = None
        if self._active_dir is not None:
            resolved = str(self._active_dir.resolve())
            for r in roots:
                if r.path == resolved:
                    target_rid = r.id
                    break
        self.filter_bar.set_roots(roots, select_root_id=target_rid)
        if target_rid is not None:
            self.folder_panel.update_dir_counts(
                self.db.get_dir_photo_counts(target_rid),
                self.db.get_scanned_dirs(target_rid),
            )

        if prog.phase == "cancelled":
            self.filter_bar.lbl_scan_status.setText(
                f"已取消（已保存 {prog.processed} 张进度，下次可增量续扫）"
            )
        elif prog.processed == 0 and prog.skipped_unchanged > 0:
            self.filter_bar.lbl_scan_status.setText(
                f"已加载历史数据：共 {prog.discovered_total} 张（已分析过，无需重复分析）"
            )
        else:
            self.filter_bar.lbl_scan_status.setText(
                f"完成：总计 {prog.discovered_total} 张，新分析 {prog.processed} 张，跳过 {prog.skipped_unchanged} 张，耗时 {prog.elapsed_sec:.1f}s"
            )
        self.refresh_grid()

        if self._scan_thread is not None:
            self._scan_thread.wait(2000)
            self._scan_thread = None
            self._scan_worker = None
            self._scanner = None

        if self._user_cancelled_scan:
            self._scan_queue.clear()
            self._pending_scan = None
            self._batch_total = 0
            self._batch_done = 0
            return

        if self._pending_scan is not None:
            self._scan_queue.clear()
            self._batch_total = 0
            self._batch_done = 0
            root_d, targ_d, rec_flag, f_flag = self._pending_scan
            self._pending_scan = None
            self.start_scan_for_path(root_d, target_dir=targ_d, recursive=rec_flag, force=f_flag)
            return

        if self._scan_queue:
            if prog.phase != "cancelled":
                self._batch_done += 1
            root_d, targ_d, rec_flag, f_flag = self._scan_queue.pop(0)
            self.start_scan_for_path(root_d, target_dir=targ_d, recursive=rec_flag, force=f_flag)
            return

        if self._batch_total > 1:
            done_total = self._batch_done + (1 if prog.phase != "cancelled" else 0)
            self.filter_bar.lbl_scan_status.setText(f"批量分析完成：共处理 {done_total} 个文件夹")
        self._batch_total = 0
        self._batch_done = 0

    def _on_pause_toggled(self) -> None:
        if self._scanner is None:
            return
        if self._scanner.is_paused:
            self._scanner.resume()
            self.filter_bar.set_scanning_state(active=True, paused=False)
        else:
            self._scanner.pause()
            self.filter_bar.set_scanning_state(active=True, paused=True)

    def _on_cancel_scan(self) -> None:
        self._user_cancelled_scan = True
        self._scan_queue.clear()
        self._pending_scan = None
        if self._scanner is not None:
            self._scanner.cancel()
            self.filter_bar.lbl_scan_status.setText("正在停止扫描…")

    def _on_thresholds_changed(self, thresholds: QualityThresholds) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        self.db.recompute_defects_with_thresholds(
            rid,
            thresholds,
            evaluate_defects,
            dir_path=dir_str,
            include_subdirs=inc_sub,
        )
        cur = self._current_record()
        self.refresh_grid(preserve_photo_id=cur.id if cur else None)

    def _current_record(self) -> PhotoRecord | None:
        idx = self.grid_view.currentIndex()
        if not idx.isValid():
            return None
        return self.model.record_at(idx.row())

    def _prefetch_neighbors_for_row(self, row: int, direction: int) -> list[PhotoRecord]:
        total = self.model.rowCount()
        if row < 0 or total <= 1:
            return []
        d = -1 if direction < 0 else 1
        seen: set[int] = {row}
        neighbors: list[PhotoRecord] = []
        for j in (row + d, row + 2 * d, row - d):
            if 0 <= j < total and j not in seen:
                seen.add(j)
                rec = self.model.record_at(j)
                if rec is not None:
                    neighbors.append(rec)
        return neighbors

    def _on_current_changed(self, current, _previous) -> None:
        if current.isValid():
            row = current.row()
            total = self.model.rowCount()
            rec = self.model.record_at(row)
            d = -1 if (self._last_selected_row >= 0 and row < self._last_selected_row) else 1
            self._last_selected_row = row
            neighbors = self._prefetch_neighbors_for_row(row, d)
            self.inspector.show_photo(
                rec,
                position=row + 1,
                total=total,
                prefetch_neighbors=neighbors,
            )
            if self._last_counts:
                self._update_status_summary(self._last_counts, total)
        else:
            self._last_selected_row = -1
            self.inspector.show_photo(None)
            if self._last_counts:
                self._update_status_summary(self._last_counts, self.model.rowCount())

    def _on_selection_changed(self, _selected, _deselected) -> None:
        sel_cnt = len(self._selected_photo_ids()) if self.model.rowCount() > 0 else 0
        self.inspector.set_selection_count(sel_cnt)
        if self._last_counts:
            self._update_status_summary(self._last_counts, self.model.rowCount())

    def _selected_records_in_order(self) -> list[PhotoRecord]:
        rows = sorted({idx.row() for idx in self.grid_view.selectionModel().selectedIndexes()})
        records: list[PhotoRecord] = []
        for r in rows:
            rec = self.model.record_at(r)
            if rec is not None:
                records.append(rec)
        return records

    def _on_grid_context_menu(self, pos) -> None:
        clicked_idx = self.grid_view.indexAt(pos)
        if clicked_idx.isValid() and not self.grid_view.selectionModel().isSelected(clicked_idx):
            self.grid_view.select_single_row(clicked_idx.row())
        ids = self._selected_photo_ids()
        if not ids:
            return
        menu = QMenu(self.grid_view)
        if len(ids) >= 2:
            act_pk = menu.addAction(f"PK 对比选中的 {len(ids)} 张照片 (C)")
            act_pk.triggered.connect(self.open_photo_compare)
            menu.addSeparator()
        act_keep = menu.addAction(f"保留选中 ({len(ids)}张) (P)")
        act_rej = menu.addAction(f"标为待删 ({len(ids)}张) (X)")
        act_rst = menu.addAction(f"重置未审阅 ({len(ids)}张) (U)")
        act_keep.triggered.connect(lambda: self._mark_selected(ReviewStatus.KEEP))
        act_rej.triggered.connect(lambda: self._mark_selected(ReviewStatus.REJECT))
        act_rst.triggered.connect(lambda: self._mark_selected(ReviewStatus.UNREVIEWED))
        rating_menu = menu.addMenu("设置星级")
        for star in range(5, 0, -1):
            label = f"{'★' * star}{'☆' * (5 - star)} ({star}星)"
            act_star = rating_menu.addAction(label)
            act_star.triggered.connect(
                lambda _checked=False, target_ids=list(ids), r=star: self._on_set_rating_ui(target_ids, r)
            )
        rating_menu.addSeparator()
        act_clear_star = rating_menu.addAction("清除星级 (0)")
        act_clear_star.triggered.connect(
            lambda _checked=False, target_ids=list(ids): self._on_set_rating_ui(target_ids, 0)
        )
        target_rec: PhotoRecord | None = None
        if clicked_idx.isValid():
            target_rec = self.model.record_at(clicked_idx.row())
        if target_rec is None:
            target_rec = self._current_record()
        if target_rec is None and len(ids) == 1:
            selected_recs = self._selected_records_in_order()
            if selected_recs:
                target_rec = selected_recs[0]
        if target_rec is not None:
            target_path = target_rec.path
            menu.addSeparator()
            act_reveal = menu.addAction(f"在{file_manager_name()}中显示")
            act_copy = menu.addAction("复制文件路径")
            act_reveal.triggered.connect(
                lambda _checked=False, p=target_path: reveal_in_file_manager(Path(p))
            )
            act_copy.triggered.connect(
                lambda _checked=False, p=target_path: self._copy_path_to_clipboard(p)
            )
        menu.exec(self.grid_view.viewport().mapToGlobal(pos))

    @staticmethod
    def _copy_path_to_clipboard(text: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)

    def _selected_photo_ids(self) -> list[int]:
        indexes = self.grid_view.selectionModel().selectedIndexes()
        ids: list[int] = []
        seen: set[int] = set()
        for idx in indexes:
            rec = self.model.record_at(idx.row())
            if rec is not None and rec.id not in seen:
                seen.add(rec.id)
                ids.append(rec.id)
        if not ids:
            cur = self._current_record()
            if cur is not None:
                ids.append(cur.id)
        return ids

    def _mark_selected(self, status: ReviewStatus) -> None:
        ids = self._selected_photo_ids()
        if not ids:
            return
        # Toggle off reject if pressing X on a single already-rejected photo
        if len(ids) == 1 and status == ReviewStatus.REJECT:
            cur = self._current_record()
            if cur is not None and cur.review_status == ReviewStatus.REJECT:
                status = ReviewStatus.UNREVIEWED

        self.db.set_review_status(ids, status)
        self.model.update_record_status(ids, status)
        if self._compare_dialog is not None:
            self._compare_dialog.refresh_statuses_from_db()
        if self._inspect_dialog is not None:
            self._inspect_dialog.refresh_statuses_from_db()
        self._schedule_portable_sync()

        criteria = self._build_scoped_criteria()
        dir_scope = criteria.dir_paths if criteria.dir_paths else criteria.dir_path
        counts = self.db.get_category_counts(
            criteria.root_id,
            criteria.hide_paired_jpg,
            dir_path=dir_scope,
            include_subdirs=criteria.include_subdirs,
        )
        self._last_counts = counts
        self.filter_bar.update_counts(counts)
        self._update_status_summary(counts, self.model.rowCount())

        if len(ids) == 1 and self.chk_auto_advance.isChecked() and status != ReviewStatus.UNREVIEWED:
            cur_idx = self.grid_view.currentIndex()
            if cur_idx.isValid() and cur_idx.row() + 1 < self.model.rowCount():
                self.grid_view.select_single_row(cur_idx.row() + 1)
                return
        pos, total = self._current_position()
        self.inspector.refresh_current_record_meta(self._current_record(), position=pos, total=total)

    def _on_inspector_mark(self, photo_id: int, status_val: str) -> None:
        status = ReviewStatus(status_val)
        ids = self._selected_photo_ids() or [photo_id]
        if photo_id not in ids:
            ids = [photo_id]
        self.db.set_review_status(ids, status)
        self.model.update_record_status(ids, status)
        if self._compare_dialog is not None:
            self._compare_dialog.refresh_statuses_from_db()
        if self._inspect_dialog is not None:
            self._inspect_dialog.refresh_statuses_from_db()
        self._schedule_portable_sync()
        criteria = self._build_scoped_criteria()
        dir_scope = criteria.dir_paths if criteria.dir_paths else criteria.dir_path
        counts = self.db.get_category_counts(
            criteria.root_id,
            criteria.hide_paired_jpg,
            dir_path=dir_scope,
            include_subdirs=criteria.include_subdirs,
        )
        self._last_counts = counts
        self.filter_bar.update_counts(counts)
        self._update_status_summary(counts, self.model.rowCount())
        pos, total = self._current_position()
        self.inspector.refresh_current_record_meta(self._current_record(), position=pos, total=total)

    def _on_inspector_rating(self, photo_id: int, rating: int) -> None:
        selected = self._selected_photo_ids()
        target_ids = selected if (photo_id in selected and len(selected) > 1) else [photo_id]
        self._on_set_rating_ui(target_ids, rating)

    def set_photos_rating(self, photo_ids: list[int], rating: int) -> tuple[int, list[str]]:
        """
        Persist 0..5 star rating to disk (via write_star_rating) and SQLite/model/UI/portable index.
        Returns (succeeded_count, error_messages). Does not update DB for photos whose disk write failed.
        """
        clamped = max(0, min(5, int(rating)))
        unique_ids: list[int] = []
        seen: set[int] = set()
        for pid in photo_ids:
            pid_int = int(pid)
            if pid_int not in seen:
                seen.add(pid_int)
                unique_ids.append(pid_int)
        if not unique_ids:
            return 0, []

        records = self.db.get_photos_by_ids(unique_ids)
        rec_by_id = {r.id: r for r in records}
        succeeded_ids: list[int] = []
        model_update_ids: list[int] = []
        model_update_seen: set[int] = set()
        sidecars_by_id: dict[int, list[str]] = {}
        errors: list[str] = []

        for pid in unique_ids:
            rec = rec_by_id.get(pid)
            if rec is None:
                continue
            try:
                res = write_star_rating(
                    Path(rec.path),
                    clamped,
                    sidecars=rec.sidecars,
                    paired_path=rec.paired_path,
                )
            except Exception as exc:
                errors.append(f"{rec.filename}: {exc}")
                continue

            new_sidecars: list[str] | None = None
            if res.created_sidecars:
                merged = list(rec.sidecars)
                existing_set = set(merged)
                for sc_path in res.created_sidecars:
                    if sc_path not in existing_set:
                        existing_set.add(sc_path)
                        merged.append(sc_path)
                new_sidecars = merged
                sidecars_by_id[rec.id] = merged

            self.db.update_photo_rating_metadata(
                rec.id,
                clamped,
                sidecars=new_sidecars,
                file_size=res.new_file_size,
                mtime_ns=res.new_mtime_ns,
            )
            succeeded_ids.append(rec.id)
            if rec.id not in model_update_seen:
                model_update_seen.add(rec.id)
                model_update_ids.append(rec.id)

            # Sync paired JPG DB metadata & model when write_star_rating updated the paired file on disk.
            if rec.paired_path and rec.pair_key:
                paired_key = normalize_path_key(rec.paired_path)
                modified_keys = {normalize_path_key(p) for p in res.modified_files}
                if paired_key in modified_keys:
                    paired_recs = self.db.get_paired_photos([rec.pair_key], root_id=rec.root_id)
                    for peer in paired_recs:
                        if peer.id == rec.id or normalize_path_key(peer.path) != paired_key:
                            continue
                        peer_size: int | None = None
                        peer_mtime: int | None = None
                        try:
                            st = os.stat(to_fs_path(Path(peer.path)))
                            peer_size = st.st_size
                            peer_mtime = st.st_mtime_ns
                        except OSError:
                            pass
                        self.db.update_photo_rating_metadata(
                            peer.id,
                            clamped,
                            file_size=peer_size,
                            mtime_ns=peer_mtime,
                        )
                        if peer.id not in model_update_seen:
                            model_update_seen.add(peer.id)
                            model_update_ids.append(peer.id)

        if model_update_ids:
            self.model.update_record_rating(
                model_update_ids,
                clamped,
                sidecars_by_id=sidecars_by_id or None,
            )
        if succeeded_ids:
            self._schedule_portable_sync()
        if model_update_ids or errors:
            cur = self._current_record()
            if cur is not None:
                if cur.id in model_update_seen:
                    pos, total = self._current_position()
                    self.inspector.refresh_current_record_meta(cur, position=pos, total=total)
                elif errors:
                    self.inspector.star_rating.set_rating(cur.rating)
            if self._inspect_dialog is not None:
                self._inspect_dialog.refresh_statuses_from_db()
            if self._compare_dialog is not None:
                self._compare_dialog.refresh_statuses_from_db()

        return len(succeeded_ids), errors

    def _on_set_rating_ui(self, photo_ids: list[int], rating: int) -> None:
        if not photo_ids:
            return
        clamped = max(0, min(5, int(rating)))
        ok_count, errors = self.set_photos_rating(photo_ids, clamped)
        sb = self.statusBar()
        if ok_count > 0 and sb is not None:
            if clamped == 0:
                sb.showMessage(f"已清除 {ok_count} 张照片的星级", 3000)
            else:
                sb.showMessage(f"已将 {ok_count} 张照片设为 {clamped} 星", 3000)
        if errors:
            preview = "\n".join(errors[:8])
            if len(errors) > 8:
                preview += f"\n…等共 {len(errors)} 张失败"
            QMessageBox.warning(self, "星级写入失败", f"部分照片星级未能写入磁盘（已保留原星级）：\n\n{preview}")

    def _on_inspector_focus_detected(
        self,
        photo_id: int,
        focus_x: float,
        focus_y: float,
        focus_label: str,
    ) -> None:
        self.db.update_photo_focus(photo_id, focus_x, focus_y, focus_label)
        self.model.update_record_focus(photo_id, focus_x, focus_y, focus_label)
        if (
            self.inspector._current_record is not None
            and self.inspector._current_record.id == photo_id
        ):
            self.inspector._current_record.focus_x = focus_x
            self.inspector._current_record.focus_y = focus_y
            self.inspector._current_record.focus_label = focus_label
        self._schedule_portable_sync()

    def _on_mark_visible_reject(self) -> None:
        ids = self.model.all_ids()
        if not ids:
            return
        ans = QMessageBox.question(
            self,
            "批量标记待删",
            f"确定将当前筛选出的全部 {len(ids)} 张照片标记为“待删”吗？（仅标记，不会立即删除文件）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.db.set_review_status(ids, ReviewStatus.REJECT)
        self._schedule_portable_sync()
        self.refresh_grid()

    def _on_mark_burst_non_best(self) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        changed = self.db.mark_burst_non_best_reject(rid, dir_path=dir_str, include_subdirs=inc_sub)
        QMessageBox.information(self, "连拍批量标记", f"已将 {changed} 张非最佳连拍冗余照片标为待删。")
        self._schedule_portable_sync()
        self.refresh_grid()

    def _on_mark_rated_keep(self) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        changed = self.db.mark_rated_as_keep(rid, min_rating=1, dir_path=dir_str, include_subdirs=inc_sub)
        QMessageBox.information(self, "星级一键保护", f"已将 {changed} 张有星级（≥1★）的照片标记为“保留”。")
        self._schedule_portable_sync()
        self.refresh_grid()

    def _on_mark_dng_keep(self) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        changed = self.db.mark_extension_as_keep(".dng", rid, dir_path=dir_str, include_subdirs=inc_sub)
        QMessageBox.information(self, "DNG 一键保留", f"已将 {changed} 张 DNG 照片标记为“保留”。")
        self._schedule_portable_sync()
        self.refresh_grid()

    def _on_clear_reject_marks(self) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        rej_ids = self.db.get_rejected_photo_ids(rid, dir_path=dir_str, include_subdirs=inc_sub)
        if not rej_ids:
            return
        self.db.set_review_status(rej_ids, ReviewStatus.UNREVIEWED)
        self._schedule_portable_sync()
        self.refresh_grid()

    def _open_current_burst_compare(self) -> None:
        selected = self._selected_records_in_order()
        if len(selected) >= 2:
            self.open_photo_compare()
        elif len(selected) == 1:
            self.open_list_compare(start_photo_id=selected[0].id)
        else:
            self.open_list_compare(start_photo_id=None)

    def open_list_compare(self, *, start_photo_id: int | None = None) -> PhotoCompareDialog | None:
        records = self.model.all_records()
        if len(records) < 2:
            return None
        if start_photo_id is None:
            base_id = records[0].id
            cand_id = records[1].id
        else:
            idx_map = {r.id: i for i, r in enumerate(records)}
            k = idx_map.get(start_photo_id, 0)
            base_id = records[k].id
            cand_id = records[k + 1].id if k + 1 < len(records) else records[k - 1].id
        if self._compare_dialog is not None:
            self._compare_dialog.close()
            self._compare_dialog = None
        if self._inspect_dialog is not None:
            self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
            self._inspect_layout_mode = self._inspect_dialog.layout_mode
            self._inspect_dialog.close()
            self._inspect_dialog = None
        dlg = PhotoCompareDialog(
            self.db,
            self.thumb_cache,
            records,
            baseline_id=base_id,
            candidate_id=cand_id,
            window_title=f"连拍双图锁定对比（共 {len(records)} 张）",
            image_cache=self.full_res_cache,
            parent=self,
        )
        dlg.statuses_changed.connect(self._on_compare_statuses_changed)
        dlg.rating_change_requested.connect(lambda pid, r: self._on_set_rating_ui([pid], r))
        dlg.focus_detected.connect(self._on_inspector_focus_detected)
        dlg.finished.connect(self._on_compare_dialog_closed)
        self._compare_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def open_photo_compare(self) -> PhotoCompareDialog | None:
        records = self._selected_records_in_order()
        if len(records) < 2:
            return None
        if self._compare_dialog is not None:
            self._compare_dialog.close()
            self._compare_dialog = None
        if self._inspect_dialog is not None:
            self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
            self._inspect_layout_mode = self._inspect_dialog.layout_mode
            self._inspect_dialog.close()
            self._inspect_dialog = None
        dlg = PhotoCompareDialog(
            self.db,
            self.thumb_cache,
            records,
            image_cache=self.full_res_cache,
            parent=self,
        )
        dlg.statuses_changed.connect(self._on_compare_statuses_changed)
        dlg.rating_change_requested.connect(lambda pid, r: self._on_set_rating_ui([pid], r))
        dlg.focus_detected.connect(self._on_inspector_focus_detected)
        dlg.finished.connect(self._on_compare_dialog_closed)
        self._compare_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_compare_statuses_changed(self, photo_ids: list[int], status_val: str) -> None:
        status = ReviewStatus(status_val)
        self.model.update_record_status(photo_ids, status)
        if self._inspect_dialog is not None:
            self._inspect_dialog.refresh_statuses_from_db()
        self._schedule_portable_sync()
        criteria = self._build_scoped_criteria()
        dir_scope = criteria.dir_paths if criteria.dir_paths else criteria.dir_path
        counts = self.db.get_category_counts(
            criteria.root_id,
            criteria.hide_paired_jpg,
            dir_path=dir_scope,
            include_subdirs=criteria.include_subdirs,
        )
        self._last_counts = counts
        self.filter_bar.update_counts(counts)
        self._update_status_summary(counts, self.model.rowCount())
        cur = self._current_record()
        if cur is not None and cur.id in photo_ids:
            pos, total = self._current_position()
            self.inspector.refresh_current_record_meta(cur, position=pos, total=total)
            self.inspector.set_selection_count(len(self._selected_photo_ids()))

    def _on_compare_dialog_closed(self) -> None:
        self._compare_dialog = None

    def open_photo_inspect(self, row: int | None = None) -> PhotoInspectDialog | None:
        """Open or focus standalone PhotoInspectDialog on the given grid row (default current row)."""
        records = self.model.all_records()
        if not records:
            return None
        if row is not None and 0 <= row < len(records):
            target_rec = records[row]
        else:
            cur_idx = self.grid_view.currentIndex()
            if cur_idx.isValid() and 0 <= cur_idx.row() < len(records):
                target_rec = records[cur_idx.row()]
            else:
                target_rec = records[0]

        if self._inspect_dialog is not None:
            if self._inspect_dialog._shutdown_event.is_set():
                self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
                self._inspect_layout_mode = self._inspect_dialog.layout_mode
                self._inspect_dialog = None
            elif target_rec.id in self._inspect_dialog._by_id:
                self._inspect_dialog.show_photo_by_id(target_rec.id)
                self._inspect_dialog.refresh_statuses_from_db()
                self._inspect_dialog.show()
                self._inspect_dialog.raise_()
                self._inspect_dialog.activateWindow()
                return self._inspect_dialog
            else:
                self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
                self._inspect_layout_mode = self._inspect_dialog.layout_mode
                self._inspect_dialog.close()
                self._inspect_dialog = None

        dlg = PhotoInspectDialog(
            self.db,
            self.thumb_cache,
            records,
            current_photo_id=target_rec.id,
            layout_mode=self._inspect_layout_mode,
            saved_layout_sizes=self._inspect_layout_sizes,
            image_cache=self.full_res_cache,
            parent=self,
        )
        dlg.mark_status_requested.connect(self._on_inspect_dialog_mark)
        dlg.rating_change_requested.connect(lambda pid, r: self._on_set_rating_ui([pid], r))
        dlg.focus_detected.connect(self._on_inspector_focus_detected)
        dlg.photo_navigated.connect(self._on_inspect_dialog_navigated)
        dlg.layout_mode_changed.connect(self._on_inspect_layout_changed)
        dlg.compare_pk_requested.connect(self._on_inspect_dialog_compare_pk)
        dlg.finished.connect(self._on_inspect_dialog_closed)
        self._inspect_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_inspect_dialog_mark(self, photo_id: int, status_val: str) -> None:
        status = ReviewStatus(status_val)
        self.db.set_review_status([photo_id], status)
        self.model.update_record_status([photo_id], status)
        if self._compare_dialog is not None:
            self._compare_dialog.refresh_statuses_from_db()
        self._schedule_portable_sync()
        criteria = self._build_scoped_criteria()
        dir_scope = criteria.dir_paths if criteria.dir_paths else criteria.dir_path
        counts = self.db.get_category_counts(
            criteria.root_id,
            criteria.hide_paired_jpg,
            dir_path=dir_scope,
            include_subdirs=criteria.include_subdirs,
        )
        self._last_counts = counts
        self.filter_bar.update_counts(counts)
        self._update_status_summary(counts, self.model.rowCount())
        cur = self._current_record()
        if cur is not None and cur.id == photo_id:
            pos, total = self._current_position()
            self.inspector.refresh_current_record_meta(cur, position=pos, total=total)

    def _on_inspect_dialog_navigated(self, photo_id: int) -> None:
        for row, rec in enumerate(self.model.all_records()):
            if rec.id == photo_id:
                self.grid_view.select_single_row(row)
                break

    def _on_inspect_layout_changed(self, mode: str) -> None:
        self._inspect_layout_mode = mode  # type: ignore[assignment]

    def _on_inspect_dialog_compare_pk(self, photo_id: int) -> None:
        self.open_list_compare(start_photo_id=photo_id)

    def _on_inspect_dialog_closed(self) -> None:
        if self._inspect_dialog is not None:
            self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
            self._inspect_layout_mode = self._inspect_dialog.layout_mode
            self._inspect_dialog.shutdown()
            self._inspect_dialog = None

    def open_burst_compare(self, burst_group_id: int) -> PhotoCompareDialog | None:
        photos = self.db.get_burst_group_photos(burst_group_id)
        if len(photos) < 2:
            return None
        best_id = next((p.id for p in photos if p.is_burst_best), photos[0].id)
        if self._compare_dialog is not None:
            self._compare_dialog.close()
            self._compare_dialog = None
        if self._inspect_dialog is not None:
            self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
            self._inspect_layout_mode = self._inspect_dialog.layout_mode
            self._inspect_dialog.close()
            self._inspect_dialog = None
        dlg = PhotoCompareDialog(
            self.db,
            self.thumb_cache,
            photos,
            baseline_id=best_id,
            window_title=f"连拍组 #{burst_group_id} 双图锁定对比（共 {len(photos)} 张）",
            image_cache=self.full_res_cache,
            parent=self,
        )
        dlg.statuses_changed.connect(self._on_compare_statuses_changed)
        dlg.rating_change_requested.connect(lambda pid, r: self._on_set_rating_ui([pid], r))
        dlg.focus_detected.connect(self._on_inspector_focus_detected)
        dlg.finished.connect(self._on_compare_dialog_closed)
        self._compare_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_open_burst_compare(self, burst_group_id: int) -> None:
        self.open_burst_compare(burst_group_id)

    def _cancel_preview_loads(self) -> None:
        self.full_res_cache.cancel_prefetch(wait_ms=500)
        self.inspector.cancel_pending_loads()
        if self._inspect_dialog is not None:
            self._inspect_dialog.cancel_pending_loads()

    def _collect_paths_for_ids(self, photo_ids: Sequence[int]) -> list[str]:
        paths: list[str] = []
        for r in self.db.get_photos_by_ids(list(photo_ids)):
            paths.append(r.path)
            if r.paired_path:
                paths.append(r.paired_path)
        return paths

    def _on_open_cleanup_dialog(self) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        rej_ids = self.db.get_rejected_photo_ids(rid, dir_path=dir_str, include_subdirs=inc_sub)
        if not rej_ids:
            QMessageBox.information(self, "无待清理照片", "请先使用 X 键或按钮标记需要删除的照片。")
            return
        target_paths = self._collect_paths_for_ids(rej_ids)
        self._cancel_preview_loads()
        self.full_res_cache.invalidate_paths(target_paths)
        dlg = DeleteConfirmDialog(self.db, rej_ids, self)
        if dlg.exec() == DeleteConfirmDialog.DialogCode.Accepted and dlg.result is not None:
            self.full_res_cache.invalidate_paths(target_paths)
            res = dlg.result
            QMessageBox.information(
                self,
                "清理完成",
                f"已处理 {res.succeeded_files} 个文件，释放空间 {format_bytes(res.reclaimed_bytes)}。",
            )
            if rid is not None:
                self.folder_panel.update_dir_counts(
                    self.db.get_dir_photo_counts(rid),
                    self.db.get_scanned_dirs(rid),
                )
            self._schedule_portable_sync()
            self.refresh_grid()

    def _on_open_cleanup_non_kept_dialog(self) -> None:
        rid, dir_str, inc_sub = self._current_scope()
        hide_paired = self.filter_bar.chk_hide_paired_jpg.isChecked()
        counts = self.db.get_category_counts(rid, hide_paired, dir_path=dir_str, include_subdirs=inc_sub)
        non_kept_ids = self.db.get_non_kept_photo_ids(
            rid,
            hide_paired_jpg=hide_paired,
            dir_path=dir_str,
            include_subdirs=inc_sub,
        )
        if not non_kept_ids:
            QMessageBox.information(self, "无非保留照片", "当前目录没有需要清理的非保留照片。")
            return

        keep_cnt = counts.get("keep", 0)
        if keep_cnt == 0:
            ans = QMessageBox.warning(
                self,
                "尚未标记任何“保留”照片",
                f"当前目录中尚未标记任何“保留 (P)”照片！继续将把全部 {len(non_kept_ids)} 张照片列入清理确认清单，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        target_paths = self._collect_paths_for_ids(non_kept_ids)
        self._cancel_preview_loads()
        self.full_res_cache.invalidate_paths(target_paths)
        dlg = DeleteConfirmDialog(
            self.db,
            non_kept_ids,
            self,
            title=f"确认清理非保留照片（已保留 {keep_cnt} 张不受影响）",
        )
        if dlg.exec() == DeleteConfirmDialog.DialogCode.Accepted and dlg.result is not None:
            self.full_res_cache.invalidate_paths(target_paths)
            res = dlg.result
            QMessageBox.information(
                self,
                "清理完成",
                f"已处理 {res.succeeded_files} 个文件，释放空间 {format_bytes(res.reclaimed_bytes)}。",
            )
            if rid is not None:
                self.folder_panel.update_dir_counts(
                    self.db.get_dir_photo_counts(rid),
                    self.db.get_scanned_dirs(rid),
                )
            self._schedule_portable_sync()
            self.refresh_grid()

    def _on_open_quarantine(self) -> None:
        rid = self.filter_bar.selected_root_id()
        dlg = QuarantineManagerDialog(self.db, root_id=rid, parent=self)
        dlg.quarantine_changed.connect(self.refresh_grid)
        dlg.exec()

    @staticmethod
    def _extract_dropped_directory(mime_data) -> Path | None:
        if mime_data is None or not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            local_path = Path(url.toLocalFile())
            if local_path.is_dir():
                return local_path
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_dropped_directory(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        local_dir = self._extract_dropped_directory(event.mimeData())
        if local_dir is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self.open_root_folder(local_dir)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        self._stop_model_download()
        self._pending_scan = None
        self._scan_queue.clear()
        self._user_cancelled_scan = True
        if self._compare_dialog is not None:
            self._compare_dialog.close()
            self._compare_dialog = None
        if self._inspect_dialog is not None:
            self._inspect_layout_sizes = self._inspect_dialog.get_saved_layout_sizes()
            self._inspect_layout_mode = self._inspect_dialog.layout_mode
            self._inspect_dialog.close()
            self._inspect_dialog = None
        self.filter_bar.stop_timers()
        self._portable_sync_timer.stop()
        self.model.shutdown()
        self.inspector.shutdown()
        self.full_res_cache.shutdown()

        scan_finished = True
        if self._scanner is not None:
            self._scanner.cancel()
        if self._scan_worker is not None:
            for sig in (
                self._scan_worker.progress,
                self._scan_worker.batch_saved,
                self._scan_worker.finished,
            ):
                try:
                    sig.disconnect()
                except RuntimeError:
                    pass
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.quit()
            scan_finished = self._scan_thread.wait(3000)
            if not scan_finished:
                self._scan_thread.setParent(None)
        if self._owns_db and scan_finished:
            self._flush_portable_sync(async_mode=False)
            self.db.close()
        elif scan_finished:
            self._flush_portable_sync(async_mode=False)
        super().closeEvent(event)
