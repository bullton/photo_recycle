"""Async non-blocking two-stage delete confirmation dialog & Quarantine Manager."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.core.deleter import (
    build_delete_plan,
    empty_quarantine,
    execute_delete_plan,
    restore_quarantine_entries,
)
from photo_recycle.models.types import DeleteMode, DeletePlan, DeleteResult
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.ui.theme import format_bytes
from photo_recycle.ui.win_native import apply_dark_title_bar, system_trash_name


class _PlanWorker(QObject):
    """Background worker constructing DeletePlan without blocking UI."""

    progress = Signal(int, int)
    finished = Signal(int, object)  # generation_id, DeletePlan

    def __init__(
        self,
        gen_id: int,
        db: PhotoDatabase,
        photo_ids: list[int],
        include_paired: bool,
        include_xmp: bool,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self.gen_id = gen_id
        self.db = db
        self.photo_ids = photo_ids
        self.include_paired = include_paired
        self.include_xmp = include_xmp
        self.cancel_event = cancel_event

    def run(self) -> None:
        plan = build_delete_plan(
            self.db,
            self.photo_ids,
            include_paired_raw_jpg=self.include_paired,
            include_xmp=self.include_xmp,
            cancel_event=self.cancel_event,
            progress_cb=lambda done, total: self.progress.emit(done, total),
        )
        self.finished.emit(self.gen_id, plan)


class _DeleteWorker(QObject):
    """Background worker executing DeletePlan concurrently."""

    detail_progress = Signal(int, int, int, int, object, str)  # done, total, ok, fail, reclaimed_bytes, filename
    finished = Signal(object)  # DeleteResult

    def __init__(
        self,
        db: PhotoDatabase,
        plan: DeletePlan,
        mode: DeleteMode,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self.db = db
        self.plan = plan
        self.mode = mode
        self.cancel_event = cancel_event

    def run(self) -> None:
        res = execute_delete_plan(
            self.db,
            self.plan,
            self.mode,
            cancel_event=self.cancel_event,
            max_workers=4,
            detail_cb=lambda d, t, ok, fail, rec, name: self.detail_progress.emit(
                d, t, ok, fail, rec, name
            ),
        )
        self.finished.emit(res)


class _QuarantineWorker(QObject):
    """Background worker for Quarantine restore / empty operations."""

    progress = Signal(int, int, str)
    finished = Signal(str, int, int, object)  # op ("restore"|"empty"), count, freed_bytes, errors

    def __init__(
        self,
        op: str,
        db: PhotoDatabase,
        cancel_event: threading.Event,
        *,
        log_ids: list[int] | None = None,
        roots: list[tuple[int, Path]] | None = None,
    ) -> None:
        super().__init__()
        self.op = op
        self.db = db
        self.cancel_event = cancel_event
        self.log_ids = log_ids or []
        self.roots = roots or []

    def run(self) -> None:
        if self.op == "restore":
            restored, errs = restore_quarantine_entries(
                self.db,
                self.log_ids,
                progress_cb=lambda d, t, name: self.progress.emit(d, t, name),
                cancel_event=self.cancel_event,
                max_workers=4,
            )
            self.finished.emit("restore", restored, 0, errs)
            return

        total_del = 0
        total_bytes = 0
        all_errs: list[str] = []
        for rid, rpath in self.roots:
            if self.cancel_event.is_set():
                break
            d, b, errs = empty_quarantine(
                self.db,
                rpath,
                root_id=rid,
                progress_cb=lambda dn, tt, name: self.progress.emit(dn, tt, name),
                cancel_event=self.cancel_event,
                max_workers=4,
            )
            total_del += d
            total_bytes += b
            all_errs.extend(errs)
        self.finished.emit("empty", total_del, total_bytes, all_errs)


def _stop_thread(thread: QThread | None, cancel_event: threading.Event | None) -> None:
    if cancel_event is not None:
        cancel_event.set()
    if thread is not None and thread.isRunning():
        thread.quit()
        thread.wait(5000)


def _format_eta(seconds: float) -> str:
    if seconds < 0 or seconds > 86400 * 7:
        return "--"
    secs = int(round(seconds))
    if secs < 60:
        return f"{secs}s"
    mins, s = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {s:02d}s"
    hrs, m = divmod(mins, 60)
    return f"{hrs}h {m:02d}m"


class DeleteConfirmDialog(QDialog):
    """Non-blocking confirmation modal displaying RAW+JPG+XMP linkages, SMB warnings, and live progress."""

    SYNC_PLAN_THRESHOLD = 200

    def __init__(
        self,
        db: PhotoDatabase,
        photo_ids: list[int],
        parent: QWidget | None = None,
        title: str = "确认清理已标记照片",
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.photo_ids = photo_ids
        self.plan: DeletePlan | None = None
        self.result: DeleteResult | None = None

        self._plan_gen = 0
        self._plan_thread: QThread | None = None
        self._plan_worker: _PlanWorker | None = None
        self._plan_cancel: threading.Event | None = None

        self._exec_thread: QThread | None = None
        self._exec_worker: _DeleteWorker | None = None
        self._exec_cancel: threading.Event | None = None
        self._exec_start_ts = 0.0
        self._base_title = title
        self._dark_title_bar_applied: bool = False

        self.setWindowTitle(title)
        self.resize(860, 670)
        self._build_ui()
        self._rebuild_plan()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.lbl_summary = QLabel("")
        self.lbl_summary.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(self.lbl_summary)

        # Linkage toggles
        link_row = QHBoxLayout()
        self.chk_link_paired = QCheckBox("联动清理同名配对 RAW + JPG（推荐）")
        self.chk_link_paired.setChecked(True)
        self.chk_link_paired.toggled.connect(self._rebuild_plan)

        self.chk_link_xmp = QCheckBox("联动清理同名 .xmp 附属文件（推荐）")
        self.chk_link_xmp.setChecked(True)
        self.chk_link_xmp.toggled.connect(self._rebuild_plan)

        link_row.addWidget(self.chk_link_paired)
        link_row.addWidget(self.chk_link_xmp)
        link_row.addStretch(1)
        layout.addLayout(link_row)

        # Network / SMB Warning Banner
        self.banner_warn = QLabel("")
        self.banner_warn.setWordWrap(True)
        self.banner_warn.setStyleSheet(
            "background: #4A3516; border: 1px solid #B57D24; color: #FFD98E; "
            "padding: 8px; border-radius: 5px;"
        )
        self.banner_warn.setVisible(False)
        layout.addWidget(self.banner_warn)

        # Preview table
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["类型", "文件名", "大小", "完整路径"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.table, stretch=1)

        self.lbl_preview_note = QLabel("")
        self.lbl_preview_note.setStyleSheet("color: #A0A0AA; font-size: 12px;")
        self.lbl_preview_note.setVisible(False)
        layout.addWidget(self.lbl_preview_note)

        # Delete Mode Frame
        mode_frame = QFrame()
        mode_frame.setStyleSheet("QFrame { background: #252526; border: 1px solid #3A3A40; border-radius: 6px; }")
        m_layout = QVBoxLayout(mode_frame)

        self.radio_quarantine = QRadioButton(
            "移入同卷隔离区（_PhotoRecycle_Trash）— SMB/NAS 瞬间原子移动，支持一键撤销恢复与彻底清空"
        )
        trash_name = system_trash_name()
        self.radio_trash = QRadioButton(f"移入系统{trash_name}（仅支持本地挂载卷）")
        self.radio_permanent = QRadioButton("直接永久删除（立即释放空间，不可恢复）")

        self.chk_confirm_perm = QCheckBox(f"我确认永久删除这些文件及关联 .xmp，且无法从{trash_name}找回")
        self.chk_confirm_perm.setStyleSheet("color: #FF8A8A; margin-left: 22px;")
        self.chk_confirm_perm.setVisible(False)

        self.radio_quarantine.toggled.connect(self._update_mode_ui)
        self.radio_trash.toggled.connect(self._update_mode_ui)
        self.radio_permanent.toggled.connect(self._update_mode_ui)
        self.chk_confirm_perm.toggled.connect(self._update_execute_btn)

        m_layout.addWidget(self.radio_quarantine)
        m_layout.addWidget(self.radio_trash)
        m_layout.addWidget(self.radio_permanent)
        m_layout.addWidget(self.chk_confirm_perm)
        layout.addWidget(mode_frame)

        # Highlighted Live Progress Panel
        self.progress_frame = QFrame()
        self.progress_frame.setStyleSheet(
            "QFrame { background: #1B2635; border: 1px solid #2D5F91; border-radius: 6px; }"
        )
        pf_layout = QVBoxLayout(self.progress_frame)
        pf_layout.setContentsMargins(10, 8, 10, 8)
        pf_layout.setSpacing(6)

        top_p_row = QHBoxLayout()
        top_p_row.setSpacing(8)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setFormat("%v / %m (%p%)")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        self.btn_stop.setVisible(False)
        top_p_row.addWidget(self.progress_bar, stretch=1)
        top_p_row.addWidget(self.btn_stop)
        pf_layout.addLayout(top_p_row)

        self.lbl_progress_stats = QLabel("")
        self.lbl_progress_stats.setStyleSheet("color: #E2ECF8; font-weight: 600; border: none;")
        pf_layout.addWidget(self.lbl_progress_stats)

        self.lbl_progress_file = QLabel("")
        self.lbl_progress_file.setStyleSheet("color: #A6B8CC; font-size: 12px; border: none;")
        pf_layout.addWidget(self.lbl_progress_file)

        self.progress_frame.setVisible(False)
        layout.addWidget(self.progress_frame)

        # Footer buttons
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_execute = QPushButton("确认执行清理")
        self.btn_execute.setObjectName("DangerBtn")
        self.btn_execute.clicked.connect(self._on_execute)
        foot.addWidget(self.btn_cancel)
        foot.addWidget(self.btn_execute)
        layout.addLayout(foot)

    def _rebuild_plan(self) -> None:
        _stop_thread(self._plan_thread, self._plan_cancel)
        self._plan_thread = None
        self._plan_worker = None
        self._plan_gen += 1
        gen_id = self._plan_gen

        include_paired = self.chk_link_paired.isChecked()
        include_xmp = self.chk_link_xmp.isChecked()

        if len(self.photo_ids) <= self.SYNC_PLAN_THRESHOLD:
            plan = build_delete_plan(
                self.db,
                self.photo_ids,
                include_paired_raw_jpg=include_paired,
                include_xmp=include_xmp,
            )
            self._apply_plan(gen_id, plan)
            return

        # Large batch: build DeletePlan in background QThread
        self.plan = None
        self.btn_execute.setEnabled(False)
        self.chk_link_paired.setEnabled(False)
        self.chk_link_xmp.setEnabled(False)
        self.lbl_summary.setText(f"正在整理 {len(self.photo_ids)} 张照片及关联文件清单…")
        self.progress_frame.setVisible(True)
        self.progress_bar.setRange(0, len(self.photo_ids))
        self.progress_bar.setValue(0)
        self.lbl_progress_stats.setText(f"清单整理: 0 / {len(self.photo_ids)}")
        self.lbl_progress_file.setText("正在扫描目录与关联 XMP…")
        self.btn_stop.setVisible(False)

        self._plan_cancel = threading.Event()
        self._plan_thread = QThread(self)
        self._plan_worker = _PlanWorker(
            gen_id,
            self.db,
            self.photo_ids,
            include_paired,
            include_xmp,
            self._plan_cancel,
        )
        self._plan_worker.moveToThread(self._plan_thread)
        self._plan_thread.started.connect(self._plan_worker.run)
        self._plan_worker.progress.connect(self._on_plan_progress)
        self._plan_worker.finished.connect(self._on_plan_finished)
        self._plan_worker.finished.connect(self._plan_thread.quit)
        self._plan_thread.start()

    def _on_plan_progress(self, done: int, total: int) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(done)
        pct = (done / max(1, total)) * 100.0
        self.lbl_progress_stats.setText(f"清单整理进度: {done} / {total} ({pct:.1f}%)")
        self.lbl_progress_file.setText("正在读取目录结构与关联 .xmp 文件…")

    def _on_plan_finished(self, gen_id: int, plan: DeletePlan) -> None:
        if self._plan_thread is not None:
            self._plan_thread.wait(2000)
            self._plan_thread = None
            self._plan_worker = None
        self.chk_link_paired.setEnabled(True)
        self.chk_link_xmp.setEnabled(True)
        self.progress_frame.setVisible(False)
        if gen_id == self._plan_gen:
            self._apply_plan(gen_id, plan)

    def _apply_plan(self, gen_id: int, plan: DeletePlan) -> None:
        if gen_id != self._plan_gen:
            return
        self.plan = plan
        p = plan
        self.lbl_summary.setText(
            f"待清理主照片: {p.primary_count} 张  |  联动配对 RAW/JPG: {p.paired_count} 张  |  "
            f"联动 XMP: {p.sidecar_count} 个  |  总文件: {len(p.items)} 个 ({format_bytes(p.total_bytes)})"
        )

        if p.warnings:
            self.banner_warn.setText("\n".join(p.warnings))
            self.banner_warn.setVisible(True)
        else:
            self.banner_warn.setVisible(False)

        trash_name = system_trash_name()
        if p.has_network_volumes or not p.trash_supported:
            self.radio_trash.setEnabled(False)
            self.radio_trash.setText(f"移入系统{trash_name}（当前包含 SMB/网络卷，系统{trash_name}不可用）")
            if not self.radio_permanent.isChecked():
                self.radio_quarantine.setChecked(True)
        else:
            self.radio_trash.setEnabled(True)
            self.radio_trash.setText(f"移入系统{trash_name}（本地磁盘）")
            if not self.radio_quarantine.isChecked() and not self.radio_permanent.isChecked():
                self.radio_quarantine.setChecked(True)

        role_names = {"primary": "主照片", "paired": "配对RAW/JPG", "sidecar": "XMP附属"}
        preview_items = p.items[:500]
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(preview_items))
            for row, item in enumerate(preview_items):
                self.table.setItem(row, 0, QTableWidgetItem(role_names.get(item.role, item.role)))
                self.table.setItem(row, 1, QTableWidgetItem(Path(item.path).name))
                self.table.setItem(row, 2, QTableWidgetItem(format_bytes(item.file_size)))
                self.table.setItem(row, 3, QTableWidgetItem(item.path))
        finally:
            self.table.setUpdatesEnabled(True)

        if len(p.items) > 500:
            self.lbl_preview_note.setText(f"仅预览前 500 条记录，确认后将并发处理全部 {len(p.items)} 个文件。")
            self.lbl_preview_note.setVisible(True)
        else:
            self.lbl_preview_note.setVisible(False)

        self._update_mode_ui()

    def _update_mode_ui(self) -> None:
        is_perm = self.radio_permanent.isChecked()
        self.chk_confirm_perm.setVisible(is_perm)
        if not is_perm:
            self.chk_confirm_perm.setChecked(False)
        self._update_execute_btn()

    def _update_execute_btn(self) -> None:
        if not self.plan or not self.plan.items or self._is_busy():
            self.btn_execute.setEnabled(False)
            return
        if self.radio_permanent.isChecked():
            self.btn_execute.setEnabled(self.chk_confirm_perm.isChecked())
        else:
            self.btn_execute.setEnabled(True)

    def _is_busy(self) -> bool:
        return (self._exec_thread is not None and self._exec_thread.isRunning()) or (
            self._plan_thread is not None and self._plan_thread.isRunning()
        )

    def _selected_mode(self) -> DeleteMode:
        if self.radio_trash.isChecked():
            return DeleteMode.TRASH
        if self.radio_permanent.isChecked():
            return DeleteMode.PERMANENT
        return DeleteMode.QUARANTINE

    def _set_controls_for_execution(self, running: bool) -> None:
        self.chk_link_paired.setEnabled(not running)
        self.chk_link_xmp.setEnabled(not running)
        self.radio_quarantine.setEnabled(not running)
        self.radio_permanent.setEnabled(not running)
        if self.plan is not None:
            self.radio_trash.setEnabled((not running) and self.plan.trash_supported and not self.plan.has_network_volumes)
        self.chk_confirm_perm.setEnabled(not running)
        self.btn_execute.setEnabled(not running)
        self.btn_cancel.setEnabled(not running)
        self.progress_frame.setVisible(running)
        self.btn_stop.setVisible(running)
        self.btn_stop.setEnabled(running)

    def _on_execute(self) -> None:
        if self.plan is None or not self.plan.items or self._is_busy():
            return
        mode = self._selected_mode()
        total = len(self.plan.items)
        self._set_controls_for_execution(True)
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(0)
        self.lbl_progress_stats.setText(
            f"进度: 0 / {total} (0.0%)  |  已释放: 0 B / {format_bytes(self.plan.total_bytes)}"
        )
        self.lbl_progress_file.setText("正在启动后台清理任务…")
        self.setWindowTitle(f"正在清理 (0/{total} · 0%) — {self._base_title}")
        self._exec_start_ts = time.monotonic()

        self._exec_cancel = threading.Event()
        self._exec_thread = QThread(self)
        self._exec_worker = _DeleteWorker(self.db, self.plan, mode, self._exec_cancel)
        self._exec_worker.moveToThread(self._exec_thread)
        self._exec_thread.started.connect(self._exec_worker.run)
        self._exec_worker.detail_progress.connect(self._on_exec_progress)
        self._exec_worker.finished.connect(self._on_exec_finished)
        self._exec_worker.finished.connect(self._exec_thread.quit)
        self._exec_thread.start()

    def _on_exec_progress(
        self,
        done: int,
        total: int,
        succeeded: int,
        failed: int,
        reclaimed_bytes: object,
        filename: str,
    ) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(done)
        pct = (done / max(1, total)) * 100.0
        elapsed = max(0.05, time.monotonic() - self._exec_start_ts)
        rate = done / elapsed
        eta = _format_eta((total - done) / rate) if done > 0 and rate > 0 else "--"
        total_bytes = self.plan.total_bytes if self.plan else 0
        rec_int = int(reclaimed_bytes or 0)
        self.lbl_progress_stats.setText(
            f"进度: {done}/{total} ({pct:.1f}%)  |  成功: {succeeded}  失败: {failed}  |  "
            f"已释放: {format_bytes(rec_int)} / {format_bytes(total_bytes)}  |  "
            f"速度: {rate:.0f} 个/s  |  剩余: {eta}"
        )
        self.lbl_progress_file.setText(f"当前文件: {filename}")
        self.setWindowTitle(f"正在清理 ({done}/{total} · {pct:.0f}%) — {self._base_title}")

    def _on_stop_clicked(self) -> None:
        if self._exec_cancel is not None:
            self._exec_cancel.set()
            self.btn_stop.setEnabled(False)
            self.lbl_progress_file.setText("正在安全停止并保存已完成进度…")

    def _on_exec_finished(self, res: DeleteResult) -> None:
        cancelled = self._exec_cancel is not None and self._exec_cancel.is_set()
        if self._exec_thread is not None:
            self._exec_thread.wait(3000)
            self._exec_thread = None
            self._exec_worker = None
        self.result = res
        self.setWindowTitle(self._base_title)
        self._set_controls_for_execution(False)

        if res.errors:
            QMessageBox.warning(
                self,
                "部分文件处理失败",
                f"成功 {res.succeeded_files} 个，失败 {res.failed_files} 个：\n"
                + "\n".join(res.errors[:10]),
            )
        elif cancelled:
            QMessageBox.information(
                self,
                "已停止清理",
                f"已安全停止，本次已完成处理 {res.succeeded_files} 个文件（释放 {format_bytes(res.reclaimed_bytes)}），其余文件保留未动。",
            )
        self.accept()

    def _cleanup_threads(self) -> None:
        _stop_thread(self._plan_thread, self._plan_cancel)
        _stop_thread(self._exec_thread, self._exec_cancel)
        self._plan_thread = None
        self._exec_thread = None

    def reject(self) -> None:
        self._cleanup_threads()
        super().reject()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._cleanup_threads()
        super().closeEvent(event)


class QuarantineManagerDialog(QDialog):
    """Async Quarantine Manager: restore mistaken rejects or empty quarantine without freezing UI."""

    quarantine_changed = Signal()

    def __init__(
        self,
        db: PhotoDatabase,
        root_id: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.root_id = root_id
        self.setWindowTitle("同卷隔离区管理 (_PhotoRecycle_Trash)")
        self.resize(840, 560)
        self._entries = []
        self._worker_thread: QThread | None = None
        self._worker: _QuarantineWorker | None = None
        self._cancel_event: threading.Event | None = None
        self._start_ts = 0.0
        self._dark_title_bar_applied: bool = False
        self._build_ui()
        self._reload()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        self.lbl_info = QLabel("")
        layout.addWidget(self.lbl_info)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["类型", "大小", "原路径", "隔离区路径"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.table, stretch=1)

        # Highlighted Progress Panel
        self.progress_frame = QFrame()
        self.progress_frame.setStyleSheet(
            "QFrame { background: #1B2635; border: 1px solid #2D5F91; border-radius: 6px; }"
        )
        pf_layout = QVBoxLayout(self.progress_frame)
        pf_layout.setContentsMargins(10, 8, 10, 8)
        pf_layout.setSpacing(6)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setFormat("%v / %m (%p%)")
        self.btn_stop = QPushButton("停止")
        self.btn_stop.clicked.connect(self._on_stop)
        p_row.addWidget(self.progress_bar, stretch=1)
        p_row.addWidget(self.btn_stop)
        pf_layout.addLayout(p_row)

        self.lbl_progress_stats = QLabel("")
        self.lbl_progress_stats.setStyleSheet("color: #E2ECF8; font-weight: 600; border: none;")
        pf_layout.addWidget(self.lbl_progress_stats)

        self.lbl_progress_file = QLabel("")
        self.lbl_progress_file.setStyleSheet("color: #A6B8CC; font-size: 12px; border: none;")
        pf_layout.addWidget(self.lbl_progress_file)

        self.progress_frame.setVisible(False)
        layout.addWidget(self.progress_frame)

        row = QHBoxLayout()
        self.btn_restore_sel = QPushButton("恢复选中文件")
        self.btn_restore_sel.setObjectName("PrimaryBtn")
        self.btn_restore_sel.clicked.connect(self._restore_selected)

        self.btn_restore_all = QPushButton("全部恢复")
        self.btn_restore_all.clicked.connect(self._restore_all)

        self.btn_empty = QPushButton("彻底清空隔离区（永久释放空间）")
        self.btn_empty.setObjectName("DangerBtn")
        self.btn_empty.clicked.connect(self._empty_all)

        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.accept)

        row.addWidget(self.btn_restore_sel)
        row.addWidget(self.btn_restore_all)
        row.addStretch(1)
        row.addWidget(self.btn_empty)
        row.addWidget(self.btn_close)
        layout.addLayout(row)

    def _reload(self) -> None:
        self._entries = self.db.list_quarantined_entries(self.root_id)
        total_sz = sum(e.file_size for e in self._entries)
        preview = self._entries[:1000]
        extra = f"（列表仅预览前 1000 条）" if len(self._entries) > 1000 else ""
        self.lbl_info.setText(
            f"当前隔离区共 {len(self._entries)} 个文件，占用空间 {format_bytes(total_sz)}。{extra}"
        )
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(preview))
            for row, entry in enumerate(preview):
                item0 = QTableWidgetItem(entry.role)
                item0.setData(Qt.ItemDataRole.UserRole, entry.id)
                self.table.setItem(row, 0, item0)
                self.table.setItem(row, 1, QTableWidgetItem(format_bytes(entry.file_size)))
                self.table.setItem(row, 2, QTableWidgetItem(entry.original_path))
                self.table.setItem(row, 3, QTableWidgetItem(entry.quarantine_path))
        finally:
            self.table.setUpdatesEnabled(True)

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.btn_restore_sel.setEnabled(not busy)
        self.btn_restore_all.setEnabled(not busy)
        self.btn_empty.setEnabled(not busy)
        self.btn_close.setEnabled(not busy)
        self.progress_frame.setVisible(busy)
        self.btn_stop.setEnabled(busy)
        if text:
            self.lbl_progress_stats.setText(text)
            self.lbl_progress_file.setText("")

    def _start_worker(
        self,
        op: str,
        *,
        log_ids: list[int] | None = None,
        roots: list[tuple[int, Path]] | None = None,
        total_hint: int = 0,
    ) -> None:
        if self._worker_thread is not None and self._worker_thread.isRunning():
            return
        self._set_busy(True, "正在准备后台处理…")
        self.progress_bar.setRange(0, max(1, total_hint))
        self.progress_bar.setValue(0)
        self._start_ts = time.monotonic()

        self._cancel_event = threading.Event()
        self._worker_thread = QThread(self)
        self._worker = _QuarantineWorker(
            op,
            self.db,
            self._cancel_event,
            log_ids=log_ids,
            roots=roots,
        )
        self._worker.moveToThread(self._worker_thread)
        self._worker_thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.finished.connect(self._worker_thread.quit)
        self._worker_thread.start()

    def _on_progress(self, done: int, total: int, filename: str) -> None:
        if total <= 0:
            self.progress_bar.setRange(0, 0)
            self.lbl_progress_stats.setText("正在统计隔离区文件…")
            self.lbl_progress_file.setText(filename)
            return
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(done)
        pct = (done / total) * 100.0
        rate = done / max(0.05, time.monotonic() - self._start_ts)
        eta = _format_eta((total - done) / rate) if done > 0 and rate > 0 else "--"
        self.lbl_progress_stats.setText(
            f"进度: {done}/{total} ({pct:.1f}%)  |  速度: {rate:.0f} 个/s  |  剩余: {eta}"
        )
        self.lbl_progress_file.setText(f"当前文件: {filename}")

    def _on_stop(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.btn_stop.setEnabled(False)
            self.lbl_progress_file.setText("正在停止…")

    def _on_finished(self, op: str, count: int, freed_bytes: int, errs: list[str]) -> None:
        if self._worker_thread is not None:
            self._worker_thread.wait(3000)
            self._worker_thread = None
            self._worker = None
        self._set_busy(False)

        if op == "restore":
            if errs:
                QMessageBox.warning(self, "恢复警告", "\n".join(errs[:10]))
            if count:
                self.quarantine_changed.emit()
        else:
            if errs:
                QMessageBox.warning(self, "清空提示", "\n".join(errs[:10]))
            else:
                QMessageBox.information(
                    self,
                    "已清空隔离区",
                    f"已永久清理 {count} 个文件，释放空间 {format_bytes(freed_bytes)}。",
                )
            self.quarantine_changed.emit()
        self._reload()

    def _restore_selected(self) -> None:
        rows = {idx.row() for idx in self.table.selectionModel().selectedRows()}
        if not rows:
            return
        log_ids = [int(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)) for r in rows]
        self._start_worker("restore", log_ids=log_ids, total_hint=len(log_ids))

    def _restore_all(self) -> None:
        if not self._entries:
            return
        log_ids = [e.id for e in self._entries]
        self._start_worker("restore", log_ids=log_ids, total_hint=len(log_ids))

    def _empty_all(self) -> None:
        roots = [self.db.get_root_by_id(self.root_id)] if self.root_id else self.db.list_roots()
        valid_roots = [(r.id, Path(r.path)) for r in roots if r is not None]
        if not valid_roots or not self._entries:
            return
        ans = QMessageBox.question(
            self,
            "彻底清空隔离区",
            f"确定要永久删除隔离区内的 {len(self._entries)} 个文件并释放空间吗？此操作不可撤销！",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._start_worker("empty", roots=valid_roots, total_hint=len(self._entries))

    def reject(self) -> None:
        _stop_thread(self._worker_thread, self._cancel_event)
        super().reject()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._dark_title_bar_applied:
            self._dark_title_bar_applied = True
            apply_dark_title_bar(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        _stop_thread(self._worker_thread, self._cancel_event)
        super().closeEvent(event)
