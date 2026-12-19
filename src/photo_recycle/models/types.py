"""Typed data models, enums, and defect label helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntFlag, StrEnum


class DefectFlag(IntFlag):
    """Bitmask flags describing detected photo defects."""

    NONE = 0
    BLURRY = 1 << 0
    OVEREXPOSED = 1 << 1
    UNDEREXPOSED = 1 << 2
    DARK_OR_LENSCAP = 1 << 3
    LOW_INFO_SOLID = 1 << 4
    BURST_REDUNDANT = 1 << 5
    EXACT_DUPLICATE = 1 << 6
    EYES_CLOSED = 1 << 7
    FACE_BLURRY = 1 << 8
    UTILITY_OR_LOW_AESTHETIC = 1 << 9

    @property
    def quality_mask(self) -> int:
        """Mask covering purely image-quality (non-clustering) defect bits."""
        return int(
            DefectFlag.BLURRY
            | DefectFlag.OVEREXPOSED
            | DefectFlag.UNDEREXPOSED
            | DefectFlag.DARK_OR_LENSCAP
            | DefectFlag.LOW_INFO_SOLID
            | DefectFlag.EYES_CLOSED
            | DefectFlag.FACE_BLURRY
            | DefectFlag.UTILITY_OR_LOW_AESTHETIC
        )


DEFECT_LABELS: tuple[tuple[DefectFlag, str], ...] = (
    (DefectFlag.DARK_OR_LENSCAP, "全黑/镜头盖"),
    (DefectFlag.LOW_INFO_SOLID, "纯色低信息"),
    (DefectFlag.EYES_CLOSED, "闭眼"),
    (DefectFlag.FACE_BLURRY, "人脸失焦"),
    (DefectFlag.BLURRY, "失焦模糊"),
    (DefectFlag.OVEREXPOSED, "严重过曝"),
    (DefectFlag.UNDEREXPOSED, "严重欠曝"),
    (DefectFlag.UTILITY_OR_LOW_AESTHETIC, "低美学/废片"),
    (DefectFlag.EXACT_DUPLICATE, "重复图"),
    (DefectFlag.BURST_REDUNDANT, "连拍冗余"),
)


def format_defect_labels(flags: int) -> list[str]:
    """Return human-readable Chinese defect tags for a bitmask."""
    flag_val = DefectFlag(flags)
    return [label for bit, label in DEFECT_LABELS if flag_val & bit]


class ReviewStatus(StrEnum):
    """User triage decision persisted in SQLite."""

    UNREVIEWED = "unreviewed"
    KEEP = "keep"
    REJECT = "reject"
    DELETED = "deleted"


class DeleteMode(StrEnum):
    """Supported physical cleanup execution modes."""

    TRASH = "trash"
    QUARANTINE = "quarantine"
    PERMANENT = "permanent"


@dataclass(slots=True)
class VolumeInfo:
    """Filesystem / mount metadata used for SMB concurrency and trash safety."""

    mount_point: str
    fs_type: str
    is_network: bool
    supports_trash: bool
    recommended_workers: int


@dataclass(slots=True)
class ScanRoot:
    """Registered scan directory root."""

    id: int
    path: str
    volume_type: str
    is_network: bool
    last_scan_ts: float


@dataclass(slots=True)
class ExifInfo:
    """Extracted camera & capture metadata."""

    capture_ts: float
    camera_model: str = ""
    lens_model: str = ""
    f_number: str = ""
    exposure_time: str = ""
    iso: str = ""
    focal_length: str = ""
    orientation: int = 1
    rating: int = 0
    iso_int: int | None = None
    focal_length_mm: float | None = None
    exposure_time_sec: float | None = None


@dataclass(slots=True)
class FocusResult:
    """Detected subject/focus point in normalized top-left coordinates [0, 1]."""

    x: float
    y: float
    label: str
    source: str  # vision_eye | vision_face | yolo | vision_animal | vision_saliency | sharpness | center
    confidence: float = 0.0
    box: tuple[float, float, float, float] | None = None


@dataclass(slots=True)
class VisionMetrics:
    """Signals extracted by macOS Apple Vision (Neural Engine)."""

    aesthetic_score: float | None = None
    is_utility: bool = False
    face_count: int = 0
    face_quality: float | None = None
    face_sharpness: float | None = None
    min_eye_openness: float | None = None
    feature_vec: bytes | None = None
    eye_focus: FocusResult | None = None
    animal_boxes: list[tuple[str, float, tuple[float, float, float, float]]] = field(default_factory=list)
    saliency_boxes: list[tuple[float, float, float, float]] = field(default_factory=list)


@dataclass(slots=True)
class QualityMetrics:
    """Raw computed quality signals & perceptual hashes."""

    sharpness_score: float
    laplacian_top_k: float
    tenengrad_top_k: float
    overexposed_ratio: float
    underexposed_ratio: float
    mean_luma: float
    luma_std: float
    entropy: float
    histogram: list[int]
    dhash: str
    phash: str
    quality_score: float
    defect_flags: int


@dataclass(slots=True)
class PhotoRecord:
    """Complete photo record stored in SQLite and rendered in UI."""

    id: int
    root_id: int
    path: str
    dir_path: str
    filename: str
    stem: str
    ext: str
    is_raw: bool
    file_size: int
    mtime_ns: int
    capture_ts: float
    width: int
    height: int
    camera_model: str = ""
    exif: dict[str, str] = field(default_factory=dict)
    pair_key: str = ""
    paired_path: str = ""
    sidecars: list[str] = field(default_factory=list)
    sharpness_score: float = 0.0
    laplacian_top_k: float = 0.0
    tenengrad_top_k: float = 0.0
    overexposed_ratio: float = 0.0
    underexposed_ratio: float = 0.0
    mean_luma: float = 0.0
    luma_std: float = 0.0
    entropy: float = 0.0
    histogram: list[int] = field(default_factory=list)
    quality_score: float = 0.0
    defect_flags: int = 0
    dhash: str = ""
    phash: str = ""
    burst_group_id: int | None = None
    is_burst_best: bool = False
    rating: int = 0
    iso_value: int | None = None
    safe_shutter_risk: bool = False
    aesthetic_score: float | None = None
    is_utility: bool = False
    face_count: int = 0
    face_quality: float | None = None
    face_sharpness: float | None = None
    min_eye_openness: float | None = None
    feature_vec: bytes | None = None
    vision_checked: bool = False
    focus_x: float | None = None
    focus_y: float | None = None
    focus_label: str = ""
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED
    thumb_key: str = ""
    scan_status: str = "done"
    error_msg: str = ""

    @property
    def star_text(self) -> str:
        return "★" * max(0, min(5, self.rating))

    @property
    def defect_labels(self) -> list[str]:
        return format_defect_labels(self.defect_flags)

    @property
    def has_any_defect(self) -> bool:
        return self.defect_flags != 0

    @property
    def format_badge(self) -> str:
        ext_label = self.ext.lstrip(".").upper()
        parts = [ext_label]
        if self.paired_path:
            parts.append("JPG" if self.is_raw else "RAW")
        if self.sidecars:
            parts.append("XMP")
        return "+".join(parts)


@dataclass(slots=True)
class FilterCriteria:
    """UI query criteria for virtual list filtering & sorting."""

    root_id: int | None = None
    dir_path: str | None = None
    dir_paths: list[str] = field(default_factory=list)
    include_subdirs: bool = False
    category: str = "all"  # all | suspect | blurry | exposure | portrait | low_aesthetic | burst | reject | keep | unreviewed
    search_text: str = ""
    sort_by: str = "quality_asc"  # quality_asc | quality_desc | capture_asc | capture_desc | sharpness_asc | name_asc | rating_desc | rating_asc
    rating_filter: str = "all"  # all | rated | unrated | 2+ | 3+ | 4+ | 5
    hide_paired_jpg: bool = True
    limit: int = 100_000
    offset: int = 0


@dataclass(slots=True)
class DeletePlanItem:
    """Single physical file scheduled for cleanup."""

    photo_id: int | None
    root_id: int
    root_path: str
    path: str
    role: str  # primary | paired | sidecar
    file_size: int
    is_network: bool
    supports_trash: bool


@dataclass(slots=True)
class DeletePlan:
    """Aggregated deletion manifest before user confirmation."""

    items: list[DeletePlanItem]
    primary_photo_ids: list[int]
    paired_photo_ids: list[int]
    primary_count: int
    paired_count: int
    sidecar_count: int
    total_bytes: int
    has_network_volumes: bool
    trash_supported: bool
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DeleteResult:
    """Summary of executed deletion/quarantine batch."""

    mode: DeleteMode
    batch_id: str
    succeeded_files: int
    failed_files: int
    reclaimed_bytes: int
    deleted_photo_ids: list[int]
    errors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DeletionLogEntry:
    """Audit log entry for quarantined/deleted files."""

    id: int
    batch_id: str
    photo_id: int | None
    root_id: int
    original_path: str
    quarantine_path: str
    role: str
    file_size: int
    mode: str
    deleted_at: float
    restored_at: float | None
