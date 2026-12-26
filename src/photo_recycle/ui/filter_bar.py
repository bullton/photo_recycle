"""Top toolbar, directory/SMB controls, folded category/batch menus, and collapsible settings drawer."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from photo_recycle.config import (
    AIRCRAFT_PART_MODEL_FILENAME,
    ANIMAL_EYE_MODEL_FILENAME,
    BIRD_EYE_MODEL_FILENAME,
    SALIENCY_MODEL_FILENAME,
    YOLO_MODEL_FILENAME,
    YOLO_MODEL_VARIANTS,
    YUNET_MODEL_FILENAME,
    QualityThresholds,
    get_models_dir,
    get_yolo_model_filename,
)
from photo_recycle.core.ai import get_ai_backend_label, is_ai_backend_available
from photo_recycle.core.vision_ai import is_vision_available
from photo_recycle.models.types import FilterCriteria, ScanRoot
from photo_recycle.ui.theme import format_bytes


class FilterBar(QWidget):
    """Top control bar with compact 2-row layout, folded action menus, and collapsible settings."""

    browse_requested = Signal()
    root_selected = Signal(int)  # root_id (-1 = all)
    scan_requested = Signal()
    pause_toggled = Signal()
    cancel_requested = Signal()
    criteria_changed = Signal(object)  # FilterCriteria
    thresholds_changed = Signal(object)  # QualityThresholds
    mark_visible_reject = Signal()
    mark_burst_non_best_reject = Signal()
    mark_rated_keep = Signal()
    mark_dng_keep = Signal()
    clear_reject_marks = Signal()
    sync_portable_requested = Signal()
    open_quarantine_requested = Signal()
    cleanup_requested = Signal()
    cleanup_non_kept_requested = Signal()
    download_model_requested = Signal()
    yolo_variant_changed = Signal(str)
    download_face_model_requested = Signal()
    download_bird_eye_model_requested = Signal()
    download_animal_eye_model_requested = Signal()
    download_saliency_model_requested = Signal()
    download_aircraft_part_model_requested = Signal()
    force_reanalyze_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FilterBar")
        self._thresholds = QualityThresholds()
        self._current_category = "all"
        self._last_counts: dict[str, int] = {}
        self._pill_buttons: dict[str, QPushButton] = {}
        self._sub_category_actions: dict[str, QAction] = {}
        self._primary_titles: dict[str, str] = {
            "all": "全部",
            "suspect": "疑似废片",
            "reject": "已标待删",
            "keep": "已保留",
        }
        self._sub_titles: dict[str, str] = {
            "blurry": "失焦模糊",
            "exposure": "曝光/黑屏",
            "portrait": "人像瑕疵",
            "low_aesthetic": "低美学/废片",
            "burst": "连拍冗余",
            "unreviewed": "未审阅",
        }

        self._threshold_timer = QTimer(self)
        self._threshold_timer.setSingleShot(True)
        self._threshold_timer.setInterval(180)
        self._threshold_timer.timeout.connect(self._emit_thresholds)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._emit_criteria)

        self._build_ui()
        self.refresh_model_status((get_models_dir() / YOLO_MODEL_FILENAME).is_file())
        self.refresh_face_model_status((get_models_dir() / YUNET_MODEL_FILENAME).is_file())
        self.refresh_bird_eye_model_status((get_models_dir() / BIRD_EYE_MODEL_FILENAME).is_file())
        self.refresh_animal_eye_model_status(
            (get_models_dir() / ANIMAL_EYE_MODEL_FILENAME).is_file()
        )
        self.refresh_saliency_model_status(
            (get_models_dir() / SALIENCY_MODEL_FILENAME).is_file()
        )
        self.refresh_aircraft_part_model_status(
            (get_models_dir() / AIRCRAFT_PART_MODEL_FILENAME).is_file()
        )

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 7, 10, 7)
        root_layout.setSpacing(6)

        # Row 1: Directory, Scan Controls, and Cleanup Actions
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        self.btn_choose_dir = QPushButton("选择目录…")
        self.btn_choose_dir.setObjectName("PrimaryBtn")
        self.btn_choose_dir.clicked.connect(self.browse_requested)
        row1.addWidget(self.btn_choose_dir)

        self.combo_roots = QComboBox()
        self.combo_roots.setMinimumWidth(190)
        self.combo_roots.currentIndexChanged.connect(self._on_root_combo_changed)
        row1.addWidget(self.combo_roots, stretch=1)

        self.btn_scan = QPushButton("扫描")
        self.btn_scan.setToolTip("开始或增量分析当前选中的目录")
        self.btn_scan.clicked.connect(self.scan_requested)
        row1.addWidget(self.btn_scan)

        self.btn_pause = QPushButton("暂停")
        self.btn_pause.setEnabled(False)
        self.btn_pause.setVisible(False)
        self.btn_pause.clicked.connect(self.pause_toggled)
        row1.addWidget(self.btn_pause)

        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self.cancel_requested)
        row1.addWidget(self.btn_cancel)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(140)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        row1.addWidget(self.progress_bar)

        self.lbl_scan_status = QLabel("请选择本地或 SMB 照片目录")
        self.lbl_scan_status.setStyleSheet("color: #B4B4BC;")
        row1.addWidget(self.lbl_scan_status)

        self.btn_cleanup = QPushButton("清理待删 (0)")
        self.btn_cleanup.setObjectName("DangerBtn")
        self.btn_cleanup.setEnabled(False)
        self.btn_cleanup.clicked.connect(self.cleanup_requested)
        row1.addWidget(self.btn_cleanup)

        self.btn_cleanup_menu = QToolButton()
        self.btn_cleanup_menu.setText("更多清理 ▾")
        self.btn_cleanup_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        cleanup_menu = QMenu(self.btn_cleanup_menu)

        self.btn_cleanup_non_kept = QAction("清理所有非保留 (0)", self)
        self.btn_cleanup_non_kept.setEnabled(False)
        self.btn_cleanup_non_kept.setToolTip(
            "清理当前目录中除“已保留(P)”以外的全部照片（未审阅 + 已标待删），弹窗二次确认后执行"
        )
        self.btn_cleanup_non_kept.triggered.connect(self.cleanup_non_kept_requested)
        cleanup_menu.addAction(self.btn_cleanup_non_kept)

        cleanup_menu.addSeparator()

        self.btn_quarantine = QAction("隔离区恢复 / 清空…", self)
        self.btn_quarantine.triggered.connect(self.open_quarantine_requested)
        cleanup_menu.addAction(self.btn_quarantine)

        self.btn_cleanup_menu.setMenu(cleanup_menu)
        row1.addWidget(self.btn_cleanup_menu)

        root_layout.addLayout(row1)

        # Row 2: Compact Category Pills, Sub-Category Menu, Search/Rating/Sort, Batch & Settings
        row2 = QHBoxLayout()
        row2.setSpacing(6)

        for key, title in self._primary_titles.items():
            btn = QPushButton(f"{title} (0)")
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.clicked.connect(lambda _checked=False, k=key: self.select_category(k))
            self._pill_buttons[key] = btn
            row2.addWidget(btn)

        self.btn_sub_category = QToolButton()
        self.btn_sub_category.setText("细分类 ▾")
        self.btn_sub_category.setCheckable(True)
        self.btn_sub_category.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        sub_menu = QMenu(self.btn_sub_category)
        for key, title in self._sub_titles.items():
            act = QAction(f"{title} (0)", self)
            act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, k=key: self.select_category(k))
            self._sub_category_actions[key] = act
            sub_menu.addAction(act)
        self.btn_sub_category.setMenu(sub_menu)
        row2.addWidget(self.btn_sub_category)

        row2.addSpacing(4)

        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText("搜索文件名/相机…")
        self.edit_search.setMaximumWidth(170)
        self.edit_search.textChanged.connect(lambda _: self._search_timer.start())
        row2.addWidget(self.edit_search)

        self.combo_rating = QComboBox()
        self.combo_rating.addItem("全部星级", "all")
        self.combo_rating.addItem("有星级 (≥1★)", "rated")
        self.combo_rating.addItem("≥2★", "2+")
        self.combo_rating.addItem("≥3★", "3+")
        self.combo_rating.addItem("≥4★", "4+")
        self.combo_rating.addItem("仅 5★", "5")
        self.combo_rating.addItem("无星级 (0★)", "unrated")
        self.combo_rating.currentIndexChanged.connect(self._emit_criteria)
        row2.addWidget(self.combo_rating)

        self.combo_sort = QComboBox()
        self.combo_sort.addItem("质量分低→高（废片优先）", "quality_asc")
        self.combo_sort.addItem("锐度低→高（模糊优先）", "sharpness_asc")
        self.combo_sort.addItem("美学分低→高", "aesthetic_asc")
        self.combo_sort.addItem("美学分高→低", "aesthetic_desc")
        self.combo_sort.addItem("星级高→低", "rating_desc")
        self.combo_sort.addItem("星级低→高", "rating_asc")
        self.combo_sort.addItem("拍摄时间新→旧", "capture_desc")
        self.combo_sort.addItem("拍摄时间旧→新", "capture_asc")
        self.combo_sort.addItem("文件体积大→小", "size_desc")
        self.combo_sort.addItem("文件名 A→Z", "name_asc")
        self.combo_sort.currentIndexChanged.connect(self._emit_criteria)
        row2.addWidget(self.combo_sort)

        row2.addStretch(1)

        self.btn_batch_menu = QToolButton()
        self.btn_batch_menu.setText("批量操作 ▾")
        self.btn_batch_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        batch_menu = QMenu(self.btn_batch_menu)

        self.btn_mark_visible = QAction("将当前列表标为待删", self)
        self.btn_mark_visible.triggered.connect(self.mark_visible_reject)
        batch_menu.addAction(self.btn_mark_visible)

        self.btn_mark_burst = QAction("一键标删连拍非最佳", self)
        self.btn_mark_burst.triggered.connect(self.mark_burst_non_best_reject)
        batch_menu.addAction(self.btn_mark_burst)

        batch_menu.addSeparator()

        self.btn_mark_rated_keep = QAction("★ 有星级一键标保留", self)
        self.btn_mark_rated_keep.setToolTip("将以前已打过星级（≥1★）的照片全部标记为“保留”，避免被清理")
        self.btn_mark_rated_keep.triggered.connect(self.mark_rated_keep)
        batch_menu.addAction(self.btn_mark_rated_keep)

        self.btn_mark_dng_keep = QAction("保留全部 DNG", self)
        self.btn_mark_dng_keep.setToolTip("将当前目录中所有 .dng 照片标记为“保留”，避免被清理")
        self.btn_mark_dng_keep.triggered.connect(self.mark_dng_keep)
        batch_menu.addAction(self.btn_mark_dng_keep)

        batch_menu.addSeparator()

        self.btn_clear_reject = QAction("清空待删标记", self)
        self.btn_clear_reject.triggered.connect(self.clear_reject_marks)
        batch_menu.addAction(self.btn_clear_reject)

        batch_menu.addSeparator()

        self.btn_force_reanalyze = QAction("强制重新分析当前目录", self)
        self.btn_force_reanalyze.setToolTip(
            "重新解码并重算画质/AI/焦点与聚类；保留已标记的“保留/待删”状态"
        )
        self.btn_force_reanalyze.triggered.connect(self.force_reanalyze_requested)
        batch_menu.addAction(self.btn_force_reanalyze)

        batch_menu.addSeparator()

        self.btn_sync_portable = QAction("同步分析数据到照片目录", self)
        self.btn_sync_portable.setToolTip(
            "将纯分析数据（无缩略图、无绝对路径）写入当前照片根目录的 _PhotoRecycle_Data/index.json.gz，方便换电脑免重扫"
        )
        self.btn_sync_portable.triggered.connect(self.sync_portable_requested)
        batch_menu.addAction(self.btn_sync_portable)

        self.btn_batch_menu.setMenu(batch_menu)
        row2.addWidget(self.btn_batch_menu)

        self.btn_toggle_sliders = QPushButton("设置与阈值 ▾")
        self.btn_toggle_sliders.setCheckable(True)
        self.btn_toggle_sliders.toggled.connect(self._toggle_threshold_panel)
        row2.addWidget(self.btn_toggle_sliders)

        root_layout.addLayout(row2)

        # Row 3 (Collapsible): Scan Settings + Live Threshold Sliders
        self.threshold_panel = QFrame()
        self.threshold_panel.setVisible(False)
        drawer_layout = QVBoxLayout(self.threshold_panel)
        drawer_layout.setContentsMargins(6, 6, 6, 4)
        drawer_layout.setSpacing(6)

        cfg_row = QHBoxLayout()
        cfg_row.setSpacing(12)

        cfg_row.addWidget(QLabel("并发:"))
        self.combo_workers = QComboBox()
        self.combo_workers.addItem("自动 (SMB=3 / SSD=8)", 0)
        self.combo_workers.addItem("SMB/机械盘 (2线程)", 2)
        self.combo_workers.addItem("SMB均衡 (4线程)", 4)
        self.combo_workers.addItem("本地SSD高速 (8线程)", 8)
        cfg_row.addWidget(self.combo_workers)

        self.chk_apple_vision = QCheckBox("本地 AI 增强")
        self.chk_apple_vision.toggled.connect(self._on_vision_toggled)
        cfg_row.addWidget(self.chk_apple_vision)
        self.refresh_ai_backend_status()

        self.chk_hide_paired_jpg = QCheckBox("合并RAW+JPG")
        self.chk_hide_paired_jpg.setChecked(True)
        self.chk_hide_paired_jpg.setToolTip("同一目录下存在同名 RAW 与 JPG 时只显示一张，删除时可联动清理")
        self.chk_hide_paired_jpg.toggled.connect(self._emit_criteria)
        cfg_row.addWidget(self.chk_hide_paired_jpg)

        cfg_row.addStretch(1)

        btn_reset_th = QPushButton("重置默认阈值")
        btn_reset_th.clicked.connect(self._reset_thresholds)
        cfg_row.addWidget(btn_reset_th)
        drawer_layout.addLayout(cfg_row)

        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        model_row.addWidget(QLabel("AI 模型:"))

        self.combo_yolo_variant = QComboBox()
        self.combo_yolo_variant.setToolTip(
            "选择物体检测模型精度档位；若所选高精模型未下载，推理时自动回退至已下载模型"
        )
        for key, spec in YOLO_MODEL_VARIANTS.items():
            self.combo_yolo_variant.addItem(str(spec["label"]), key)
        self.combo_yolo_variant.currentIndexChanged.connect(self._on_yolo_variant_combo_changed)
        model_row.addWidget(self.combo_yolo_variant)

        self.btn_yolo_model = QPushButton()
        self.btn_yolo_model.setToolTip("下载所选 YOLO ONNX 物体识别模型，用于主体焦点检测")
        self.btn_yolo_model.clicked.connect(self.download_model_requested)
        model_row.addWidget(self.btn_yolo_model)

        self.btn_face_model = QPushButton()
        self.btn_face_model.setToolTip("下载 YuNet 人像眼部模型（约 0.2MB），用于人眼 100% 合焦")
        self.btn_face_model.clicked.connect(self.download_face_model_requested)
        model_row.addWidget(self.btn_face_model)

        self.btn_saliency_model = QPushButton()
        self.btn_saliency_model.setToolTip(
            "下载 U²-Net-P 通用前景分割模型（约 4.4MB，Apache-2.0），用于任意主体像素级合焦"
        )
        self.btn_saliency_model.clicked.connect(self.download_saliency_model_requested)
        model_row.addWidget(self.btn_saliency_model)

        model_row.addStretch(1)
        drawer_layout.addLayout(model_row)

        model_row_specialized = QHBoxLayout()
        model_row_specialized.setSpacing(6)
        model_row_specialized.addWidget(QLabel("专项模型:"))

        self.btn_bird_eye_model = QPushButton()
        self.btn_bird_eye_model.setToolTip(
            "下载 CUB-200 鸟眼关键点模型（约 47MB，GPL-3.0），用于鸟类双眼 100% 合焦"
        )
        self.btn_bird_eye_model.clicked.connect(self.download_bird_eye_model_requested)
        model_row_specialized.addWidget(self.btn_bird_eye_model)

        self.btn_animal_eye_model = QPushButton()
        self.btn_animal_eye_model.setToolTip(
            "下载 RTMPose AP-10K 动物眼关键点模型（约 51MB，Apache-2.0），自动解压 end2end.onnx"
        )
        self.btn_animal_eye_model.clicked.connect(self.download_animal_eye_model_requested)
        model_row_specialized.addWidget(self.btn_animal_eye_model)

        self.btn_aircraft_part_model = QPushButton()
        self.btn_aircraft_part_model.setToolTip(
            "下载航空部位模型 YOLO-World-s（约 49MB，AGPL-3.0 权重），精准识别飞机座舱/机头/机身文字/尾喷口/垂尾"
        )
        self.btn_aircraft_part_model.clicked.connect(self.download_aircraft_part_model_requested)
        model_row_specialized.addWidget(self.btn_aircraft_part_model)

        model_row_specialized.addStretch(1)
        drawer_layout.addLayout(model_row_specialized)

        th_layout = QHBoxLayout()
        th_layout.setSpacing(12)

        self.lbl_blur_val = QLabel(f"模糊敏感度 (<{self._thresholds.blur_sharpness_threshold:.0f}):")
        self.slider_blur = QSlider(Qt.Orientation.Horizontal)
        self.slider_blur.setRange(5, 70)
        self.slider_blur.setValue(int(self._thresholds.blur_sharpness_threshold))
        self.slider_blur.setFixedWidth(120)
        self.slider_blur.valueChanged.connect(self._on_slider_moved)

        self.lbl_over_val = QLabel(f"过曝比例 (≥{int(self._thresholds.overexposed_ratio_threshold * 100)}%):")
        self.slider_over = QSlider(Qt.Orientation.Horizontal)
        self.slider_over.setRange(10, 80)
        self.slider_over.setValue(int(self._thresholds.overexposed_ratio_threshold * 100))
        self.slider_over.setFixedWidth(110)
        self.slider_over.valueChanged.connect(self._on_slider_moved)

        self.lbl_under_val = QLabel(f"欠曝比例 (≥{int(self._thresholds.underexposed_ratio_threshold * 100)}%):")
        self.slider_under = QSlider(Qt.Orientation.Horizontal)
        self.slider_under.setRange(20, 95)
        self.slider_under.setValue(int(self._thresholds.underexposed_ratio_threshold * 100))
        self.slider_under.setFixedWidth(100)
        self.slider_under.valueChanged.connect(self._on_slider_moved)

        self.lbl_aes_val = QLabel(f"美学底线 ({self._thresholds.aesthetic_min_score:+.2f}):")
        self.slider_aesthetic = QSlider(Qt.Orientation.Horizontal)
        self.slider_aesthetic.setRange(-50, 30)
        self.slider_aesthetic.setValue(int(round(self._thresholds.aesthetic_min_score * 100)))
        self.slider_aesthetic.setFixedWidth(100)
        self.slider_aesthetic.valueChanged.connect(self._on_slider_moved)

        self.lbl_eye_val = QLabel(f"闭眼阈值 (<{self._thresholds.eye_openness_min:.2f}):")
        self.slider_eye = QSlider(Qt.Orientation.Horizontal)
        self.slider_eye.setRange(8, 22)
        self.slider_eye.setValue(int(round(self._thresholds.eye_openness_min * 100)))
        self.slider_eye.setFixedWidth(90)
        self.slider_eye.valueChanged.connect(self._on_slider_moved)

        th_layout.addWidget(self.lbl_blur_val)
        th_layout.addWidget(self.slider_blur)
        th_layout.addWidget(self.lbl_over_val)
        th_layout.addWidget(self.slider_over)
        th_layout.addWidget(self.lbl_under_val)
        th_layout.addWidget(self.slider_under)
        th_layout.addWidget(self.lbl_aes_val)
        th_layout.addWidget(self.slider_aesthetic)
        th_layout.addWidget(self.lbl_eye_val)
        th_layout.addWidget(self.slider_eye)
        th_layout.addStretch(1)
        drawer_layout.addLayout(th_layout)

        root_layout.addWidget(self.threshold_panel)

    def _toggle_threshold_panel(self, checked: bool) -> None:
        self.threshold_panel.setVisible(checked)
        self.btn_toggle_sliders.setText("设置与阈值 ▴" if checked else "设置与阈值 ▾")

    def selected_yolo_variant(self) -> str:
        """Return currently selected YOLO model variant key."""
        val = self.combo_yolo_variant.currentData()
        return str(val) if val in YOLO_MODEL_VARIANTS else "yolov8n"

    def _on_yolo_variant_combo_changed(self) -> None:
        variant = self.selected_yolo_variant()
        available = (get_models_dir() / get_yolo_model_filename(variant)).is_file()
        self.refresh_model_status(available, variant=variant)
        self.yolo_variant_changed.emit(variant)

    def refresh_model_status(
        self,
        available: bool,
        provider_badge: str = "",
        *,
        downloading: bool = False,
        progress_pct: int | None = None,
        variant: str | None = None,
    ) -> None:
        """Update the YOLO model button text and enabled state."""
        if downloading:
            text = f"下载中… {progress_pct}%" if progress_pct is not None else "下载中…"
            self.btn_yolo_model.setText(text)
            self.btn_yolo_model.setEnabled(False)
            return
        if available:
            text = f"YOLO 模型: 已就绪 ({provider_badge})" if provider_badge else "YOLO 模型: 已就绪"
            self.btn_yolo_model.setText(text)
            self.btn_yolo_model.setEnabled(False)
            return
        active_variant = variant if variant in YOLO_MODEL_VARIANTS else "yolov8n"
        if active_variant == "yolo11s":
            self.btn_yolo_model.setText("下载 YOLO11s (~36MB)")
        elif active_variant == "yolo11m":
            self.btn_yolo_model.setText("下载 YOLO11m (~77MB)")
        else:
            self.btn_yolo_model.setText("下载物体识别模型 (~12MB)")
        self.btn_yolo_model.setEnabled(True)

    def refresh_face_model_status(
        self,
        available: bool,
        *,
        downloading: bool = False,
    ) -> None:
        """Update the YuNet face model entry; hide it when Apple Vision or the model is ready."""
        if is_vision_available():
            self.btn_face_model.setVisible(False)
            return
        if downloading:
            self.btn_face_model.setText("下载人像眼部模型…")
            self.btn_face_model.setVisible(True)
            self.btn_face_model.setEnabled(False)
            return
        if available:
            self.btn_face_model.setText("人像眼部模型: 已就绪")
            self.btn_face_model.setVisible(False)
            self.btn_face_model.setEnabled(False)
            return
        self.btn_face_model.setText("下载人像眼部模型 (~0.2MB)")
        self.btn_face_model.setVisible(True)
        self.btn_face_model.setEnabled(True)

    def refresh_bird_eye_model_status(
        self,
        available: bool,
        *,
        downloading: bool = False,
        progress_pct: int | None = None,
    ) -> None:
        """Update the CUB-200 bird-eye model entry."""
        if downloading:
            text = f"下载鸟眼模型… {progress_pct}%" if progress_pct is not None else "下载鸟眼模型…"
            self.btn_bird_eye_model.setText(text)
            self.btn_bird_eye_model.setEnabled(False)
            return
        if available:
            self.btn_bird_eye_model.setText("鸟眼模型: 已就绪")
            self.btn_bird_eye_model.setEnabled(False)
            return
        self.btn_bird_eye_model.setText("下载鸟眼模型 (~47MB)")
        self.btn_bird_eye_model.setEnabled(True)

    def refresh_animal_eye_model_status(
        self,
        available: bool,
        *,
        downloading: bool = False,
        progress_pct: int | None = None,
    ) -> None:
        """Update the RTMPose AP-10K mammal-eye model entry."""
        if downloading:
            text = (
                f"下载动物眼模型… {progress_pct}%"
                if progress_pct is not None
                else "下载动物眼模型…"
            )
            self.btn_animal_eye_model.setText(text)
            self.btn_animal_eye_model.setEnabled(False)
            return
        if available:
            self.btn_animal_eye_model.setText("动物眼模型: 已就绪")
            self.btn_animal_eye_model.setEnabled(False)
            return
        self.btn_animal_eye_model.setText("下载动物眼模型 (~51MB)")
        self.btn_animal_eye_model.setEnabled(True)

    def refresh_saliency_model_status(
        self,
        available: bool,
        *,
        downloading: bool = False,
        progress_pct: int | None = None,
    ) -> None:
        """Update the U2-Net-P generic subject saliency model entry."""
        if downloading:
            text = (
                f"下载主体模型… {progress_pct}%"
                if progress_pct is not None
                else "下载主体模型…"
            )
            self.btn_saliency_model.setText(text)
            self.btn_saliency_model.setEnabled(False)
            return
        if available:
            self.btn_saliency_model.setText("主体模型: 已就绪")
            self.btn_saliency_model.setEnabled(False)
            return
        self.btn_saliency_model.setText("下载通用主体模型 (~4.4MB)")
        self.btn_saliency_model.setEnabled(True)

    def refresh_aircraft_part_model_status(
        self,
        available: bool,
        *,
        downloading: bool = False,
        progress_pct: int | None = None,
    ) -> None:
        """Update the YOLO-World-s aircraft part model entry."""
        if downloading:
            text = (
                f"飞机部位下载中… {progress_pct}%"
                if progress_pct is not None
                else "飞机部位下载中…"
            )
            self.btn_aircraft_part_model.setText(text)
            self.btn_aircraft_part_model.setEnabled(False)
            return
        if available:
            self.btn_aircraft_part_model.setText("飞机部位: 已就绪")
            self.btn_aircraft_part_model.setEnabled(False)
            return
        self.btn_aircraft_part_model.setText("下载飞机部位模型 (~49MB)")
        self.btn_aircraft_part_model.setEnabled(True)

    def refresh_ai_backend_status(self) -> None:
        """Update the shared AI checkbox from the active cross-platform backend."""
        if is_vision_available():
            label = "Apple Vision"
        elif is_ai_backend_available():
            label = get_ai_backend_label() or "本地 AI"
        else:
            label = ""

        if label:
            self.chk_apple_vision.setText(f"本地 AI 增强 ({label})")
            self.chk_apple_vision.setEnabled(True)
            self.chk_apple_vision.setChecked(self._thresholds.enable_apple_vision)
            self.chk_apple_vision.setToolTip(
                f"使用 {label} 检测闭眼、人脸失焦、低美学废片及语义连拍"
            )
            self._thresholds.enable_apple_vision = self.chk_apple_vision.isChecked()
        else:
            self.chk_apple_vision.setText("本地 AI 增强 (未下载模型)")
            self.chk_apple_vision.setEnabled(False)
            self.chk_apple_vision.setChecked(False)
            self.chk_apple_vision.setToolTip("当前系统无可用本地 AI 模型")
            self._thresholds.enable_apple_vision = False

    def _on_vision_toggled(self, checked: bool) -> None:
        self._thresholds.enable_apple_vision = checked

    def _on_slider_moved(self) -> None:
        blur = float(self.slider_blur.value())
        over = self.slider_over.value() / 100.0
        under = self.slider_under.value() / 100.0
        aes = self.slider_aesthetic.value() / 100.0
        eye = self.slider_eye.value() / 100.0
        self.lbl_blur_val.setText(f"模糊敏感度 (<{blur:.0f}):")
        self.lbl_over_val.setText(f"过曝比例 (≥{self.slider_over.value()}%):")
        self.lbl_under_val.setText(f"欠曝比例 (≥{self.slider_under.value()}%):")
        self.lbl_aes_val.setText(f"美学底线 ({aes:+.2f}):")
        self.lbl_eye_val.setText(f"闭眼阈值 (<{eye:.2f}):")
        self._thresholds.blur_sharpness_threshold = blur
        self._thresholds.overexposed_ratio_threshold = over
        self._thresholds.underexposed_ratio_threshold = under
        self._thresholds.aesthetic_min_score = aes
        self._thresholds.eye_openness_min = eye
        self._threshold_timer.start()

    def _reset_thresholds(self) -> None:
        defaults = QualityThresholds()
        self.slider_blur.setValue(int(defaults.blur_sharpness_threshold))
        self.slider_over.setValue(int(defaults.overexposed_ratio_threshold * 100))
        self.slider_under.setValue(int(defaults.underexposed_ratio_threshold * 100))
        self.slider_aesthetic.setValue(int(round(defaults.aesthetic_min_score * 100)))
        self.slider_eye.setValue(int(round(defaults.eye_openness_min * 100)))

    def _emit_thresholds(self) -> None:
        self.thresholds_changed.emit(self._thresholds)

    def current_thresholds(self) -> QualityThresholds:
        return self._thresholds

    def selected_workers_override(self) -> int | None:
        val = self.combo_workers.currentData()
        return int(val) if val and int(val) > 0 else None

    def selected_root_id(self) -> int | None:
        val = self.combo_roots.currentData()
        if val is None or int(val) <= 0:
            return None
        return int(val)

    def set_roots(self, roots: list[ScanRoot], select_root_id: int | None = None) -> None:
        self.combo_roots.blockSignals(True)
        self.combo_roots.clear()
        self.combo_roots.addItem("全部已扫描目录", -1)
        target_idx = 0
        for idx, r in enumerate(roots, start=1):
            tag = " [SMB/网络]" if r.is_network else " [本地]"
            self.combo_roots.addItem(f"{r.path}{tag}", r.id)
            if select_root_id is not None and r.id == select_root_id:
                target_idx = idx
        self.combo_roots.setCurrentIndex(target_idx)
        self.combo_roots.blockSignals(False)

    def _on_root_combo_changed(self) -> None:
        rid = self.selected_root_id()
        self.root_selected.emit(rid if rid is not None else -1)
        self._emit_criteria()

    def _sync_category_ui(self) -> None:
        for key, btn in self._pill_buttons.items():
            btn.setChecked(key == self._current_category)
        for key, act in self._sub_category_actions.items():
            act.setChecked(key == self._current_category)

        if self._current_category in self._sub_titles:
            title = self._sub_titles[self._current_category]
            cnt = self._last_counts.get(self._current_category, 0)
            self.btn_sub_category.setChecked(True)
            self.btn_sub_category.setText(f"{title} ({cnt}) ▾")
        else:
            self.btn_sub_category.setChecked(False)
            self.btn_sub_category.setText("细分类 ▾")

    def select_category(self, category: str) -> None:
        self._current_category = category
        self._sync_category_ui()
        self._emit_criteria()

    def build_criteria(self) -> FilterCriteria:
        return FilterCriteria(
            root_id=self.selected_root_id(),
            category=self._current_category,
            search_text=self.edit_search.text(),
            sort_by=str(self.combo_sort.currentData() or "quality_asc"),
            rating_filter=str(self.combo_rating.currentData() or "all"),
            hide_paired_jpg=self.chk_hide_paired_jpg.isChecked(),
        )

    def _emit_criteria(self) -> None:
        self.criteria_changed.emit(self.build_criteria())

    def update_counts(self, counts: dict[str, int]) -> None:
        self._last_counts = counts
        for key, btn in self._pill_buttons.items():
            title = self._primary_titles[key]
            btn.setText(f"{title} ({counts.get(key, 0)})")
        for key, act in self._sub_category_actions.items():
            title = self._sub_titles[key]
            act.setText(f"{title} ({counts.get(key, 0)})")
        self._sync_category_ui()

        reject_cnt = counts.get("reject", 0)
        reject_bytes = counts.get("reject_bytes", 0)
        self.btn_cleanup.setEnabled(reject_cnt > 0)
        if reject_cnt > 0:
            self.btn_cleanup.setText(f"清理待删 ({reject_cnt} · {format_bytes(reject_bytes)})")
        else:
            self.btn_cleanup.setText("清理待删 (0)")

        non_keep_cnt = counts.get("non_keep", 0)
        self.btn_cleanup_non_kept.setEnabled(non_keep_cnt > 0)
        self.btn_cleanup_non_kept.setText(f"清理所有非保留 ({non_keep_cnt})")

    def set_scanning_state(self, active: bool, paused: bool = False) -> None:
        self.btn_choose_dir.setEnabled(not active)
        self.btn_scan.setEnabled(not active)
        self.btn_force_reanalyze.setEnabled(not active)
        self.btn_pause.setVisible(active)
        self.btn_pause.setEnabled(active)
        self.btn_cancel.setVisible(active)
        self.btn_cancel.setEnabled(active)
        self.progress_bar.setVisible(active)
        self.btn_pause.setText("继续" if paused else "暂停")

    def stop_timers(self) -> None:
        self._threshold_timer.stop()
        self._search_timer.stop()
