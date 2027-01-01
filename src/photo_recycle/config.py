"""Configuration constants, format definitions, and default quality thresholds."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

RASTER_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".tif",
        ".tiff",
        ".bmp",
        ".heic",
        ".heif",
        ".avif",
    }
)

RAW_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".cr2",
        ".cr3",
        ".crw",
        ".nef",
        ".nrw",
        ".arw",
        ".sr2",
        ".srf",
        ".raf",
        ".orf",
        ".rw2",
        ".dng",
        ".rwl",
        ".pef",
        ".3fr",
        ".iiq",
        ".srw",
        ".x3f",
    }
)

ALL_IMAGE_EXTENSIONS: frozenset[str] = RASTER_EXTENSIONS | RAW_EXTENSIONS
SIDECAR_EXTENSIONS: frozenset[str] = frozenset({".xmp"})

QUARANTINE_DIR_NAME: str = "_PhotoRecycle_Trash"
PORTABLE_DATA_DIR_NAME: str = "_PhotoRecycle_Data"
PORTABLE_INDEX_FILENAME: str = "index.json.gz"
DB_FILENAME: str = "photo_recycle.db"
THUMB_MAX_DIM: int = 400
THUMB_WEBP_QUALITY: int = 80
ANALYSIS_MAX_DIM: int = 1024
YOLO_MODEL_FILENAME: str = "yolov8n.onnx"
YOLO_MODEL_URL: str = "https://huggingface.co/Kalray/yolov8/resolve/main/yolov8n.onnx"
YOLO_MODEL_MIRROR_URL: str = "https://hf-mirror.com/Kalray/yolov8/resolve/main/yolov8n.onnx"
YOLO_MODEL_VARIANTS: dict[str, dict[str, object]] = {
    "yolov8n": {
        "filename": "yolov8n.onnx",
        "label": "YOLOv8n 轻量 (~12MB)",
        "size_mb": 12,
        "min_bytes": 1_000_000,
        "hf_repo": "Kalray/yolov8",
        "hf_path": "yolov8n.onnx",
    },
    "yolo11s": {
        "filename": "yolo11s.onnx",
        "label": "YOLO11s 高精 (~36MB)",
        "size_mb": 36,
        "min_bytes": 15_000_000,
        "hf_repo": "deepghs/yolos",
        "hf_path": "yolo11s/model.onnx",
    },
    "yolo11m": {
        "filename": "yolo11m.onnx",
        "label": "YOLO11m 旗舰 (~77MB)",
        "size_mb": 77,
        "min_bytes": 30_000_000,
        "hf_repo": "deepghs/yolos",
        "hf_path": "yolo11m/model.onnx",
    },
}


def get_yolo_model_filename(variant: str = "yolov8n") -> str:
    """Return local ONNX filename for the given YOLO variant (unknown falls back to yolov8n)."""
    spec = YOLO_MODEL_VARIANTS.get(variant) or YOLO_MODEL_VARIANTS["yolov8n"]
    return str(spec["filename"])


def get_yolo_model_urls(variant: str = "yolov8n") -> list[str]:
    """Return ordered, deduplicated candidate URLs for the requested YOLO variant."""
    spec = YOLO_MODEL_VARIANTS.get(variant) or YOLO_MODEL_VARIANTS["yolov8n"]
    hf_repo = str(spec["hf_repo"])
    hf_path = str(spec["hf_path"])
    urls: list[str] = []
    endpoint = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if endpoint:
        urls.append(f"{endpoint.rstrip('/')}/{hf_repo}/resolve/main/{hf_path}")
    urls.extend(
        [
            f"https://huggingface.co/{hf_repo}/resolve/main/{hf_path}",
            f"https://hf-mirror.com/{hf_repo}/resolve/main/{hf_path}",
        ]
    )

    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in urls:
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


YUNET_MODEL_FILENAME: str = "face_detection_yunet_2023mar.onnx"
YUNET_MODEL_URL: str = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
YUNET_MODEL_MIRROR_URL: str = (
    "https://ghfast.top/https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
)


def get_yunet_model_urls() -> list[str]:
    """Return ordered, deduplicated candidate URLs for the YuNet face model."""
    ordered: list[str] = []
    seen: set[str] = set()
    for candidate in (YUNET_MODEL_URL, YUNET_MODEL_MIRROR_URL):
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


BIRD_EYE_MODEL_FILENAME: str = "cub200_keypoint_resnet50_slim_fp16w.onnx"
BIRD_EYE_MODEL_URL: str = (
    "https://huggingface.co/jamesphotography/SuperPicky-models/resolve/main/"
    "cub200_keypoint_resnet50_slim_fp16w.onnx"
)
BIRD_EYE_MODEL_MIRROR_URL: str = (
    "https://hf-mirror.com/jamesphotography/SuperPicky-models/resolve/main/"
    "cub200_keypoint_resnet50_slim_fp16w.onnx"
)


def get_bird_eye_model_urls() -> list[str]:
    """Return ordered, deduplicated candidate URLs for the CUB-200 bird-eye model."""
    urls: list[str] = []
    endpoint = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if endpoint:
        urls.append(
            f"{endpoint.rstrip('/')}/jamesphotography/SuperPicky-models/resolve/main/"
            "cub200_keypoint_resnet50_slim_fp16w.onnx"
        )
    urls.extend([BIRD_EYE_MODEL_URL, BIRD_EYE_MODEL_MIRROR_URL])
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in urls:
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


ANIMAL_EYE_MODEL_FILENAME: str = "rtmpose_ap10k.onnx"
ANIMAL_EYE_MODEL_ZIP_URL: str = (
    "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/"
    "rtmpose-m_simcc-ap10k_pt-aic-coco_210e-256x256-7a041aa1_20230206.zip"
)
ANIMAL_EYE_MODEL_HF_URL: str = (
    "https://huggingface.co/Tau-J/RTMPose/resolve/main/rtmposev1/onnx_sdk/"
    "rtmpose-m_simcc-ap10k_pt-aic-coco_210e-256x256-7a041aa1_20230206.zip"
)
ANIMAL_EYE_MODEL_MIRROR_URL: str = (
    "https://hf-mirror.com/Tau-J/RTMPose/resolve/main/rtmposev1/onnx_sdk/"
    "rtmpose-m_simcc-ap10k_pt-aic-coco_210e-256x256-7a041aa1_20230206.zip"
)


def get_animal_eye_model_urls() -> list[str]:
    """Return ordered, deduplicated candidate ZIP URLs for the RTMPose AP-10K model."""
    urls: list[str] = []
    endpoint = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if endpoint:
        urls.append(
            f"{endpoint.rstrip('/')}/Tau-J/RTMPose/resolve/main/rtmposev1/onnx_sdk/"
            "rtmpose-m_simcc-ap10k_pt-aic-coco_210e-256x256-7a041aa1_20230206.zip"
        )
    urls.extend(
        [
            ANIMAL_EYE_MODEL_ZIP_URL,
            ANIMAL_EYE_MODEL_HF_URL,
            ANIMAL_EYE_MODEL_MIRROR_URL,
        ]
    )
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in urls:
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


SALIENCY_MODEL_FILENAME: str = "u2netp.onnx"
SALIENCY_MODEL_URL: str = (
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
)
SALIENCY_MODEL_HF_URL: str = (
    "https://huggingface.co/nfa04/u2netp-onnx/resolve/main/u2netp.onnx"
)
SALIENCY_MODEL_MIRROR_URL: str = (
    "https://hf-mirror.com/nfa04/u2netp-onnx/resolve/main/u2netp.onnx"
)


def get_saliency_model_urls() -> list[str]:
    """Return ordered, deduplicated candidate URLs for u2netp.onnx."""
    urls: list[str] = []
    endpoint = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if endpoint:
        urls.append(f"{endpoint.rstrip('/')}/nfa04/u2netp-onnx/resolve/main/u2netp.onnx")
    urls.extend([SALIENCY_MODEL_URL, SALIENCY_MODEL_HF_URL, SALIENCY_MODEL_MIRROR_URL])
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in urls:
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


AIRCRAFT_PART_MODEL_FILENAME: str = "yolov8s-worldv2.onnx"
AIRCRAFT_PART_MODEL_URL: str = (
    "https://huggingface.co/Instemic/yolo-world-onnx/resolve/main/yolov8s-worldv2.onnx"
)
AIRCRAFT_PART_MODEL_MIRROR_URL: str = (
    "https://hf-mirror.com/Instemic/yolo-world-onnx/resolve/main/yolov8s-worldv2.onnx"
)


def get_aircraft_part_model_urls() -> list[str]:
    """Return ordered, deduplicated candidate URLs for yolov8s-worldv2.onnx."""
    urls: list[str] = []
    endpoint = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if endpoint:
        urls.append(
            f"{endpoint.rstrip('/')}/Instemic/yolo-world-onnx/resolve/main/yolov8s-worldv2.onnx"
        )
    urls.extend([AIRCRAFT_PART_MODEL_URL, AIRCRAFT_PART_MODEL_MIRROR_URL])
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in urls:
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


def get_app_dir() -> Path:
    """Return application installation/project root directory."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_resource_dir() -> Path:
    """
    Return read-only bundled resource root directory.
    - When frozen by PyInstaller (sys.frozen is True and sys._MEIPASS is set),
      returns Path(sys._MEIPASS) (e.g. <dist>/PhotoRecycle/_internal in PyInstaller 6.x).
    - Otherwise returns get_app_dir() (project root in source mode).
    """
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
    return get_app_dir()


def resolve_bundled_resource(*parts: str) -> Path:
    """
    Resolve a bundled read-only resource path relative to resource root.
    Checks get_resource_dir().joinpath(*parts) first, then get_app_dir().joinpath(*parts),
    returning the first existing path (or the primary candidate if neither exists).
    """
    primary = get_resource_dir().joinpath(*parts)
    if primary.exists():
        return primary
    fallback = get_app_dir().joinpath(*parts)
    if fallback.exists():
        return fallback
    return primary


def _legacy_user_cache_dir() -> Path:
    """Return previous OS-level cache directory for one-time migration."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "PhotoRecycle"
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "PhotoRecycle"
    xdg = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(xdg) / "photo_recycle"


def _macos_app_support_dir() -> Path:
    """Return standard macOS persistent Application Support directory."""
    return Path.home() / "Library" / "Application Support" / "PhotoRecycle"


def _is_macos_app_bundle_frozen() -> bool:
    """Return True when running as a frozen macOS .app bundle (Contents/MacOS/<exe>)."""
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return False
    try:
        parts = Path(sys.executable).resolve().parts
    except OSError:
        parts = Path(sys.executable).parts
    return (
        len(parts) >= 4
        and parts[-2] == "MacOS"
        and parts[-3] == "Contents"
        and parts[-4].endswith(".app")
    )


def _migrate_legacy_cache_once(target_dir: Path) -> None:
    """Copy existing DB & YOLO model from legacy OS cache into <app_dir>/data on first run."""
    legacy_dir = _legacy_user_cache_dir()
    try:
        if not legacy_dir.is_dir() or legacy_dir.resolve() == target_dir.resolve():
            return
    except OSError:
        return

    # Migrate YOLOv8n model if missing locally
    legacy_model = legacy_dir / "models" / YOLO_MODEL_FILENAME
    target_model = target_dir / "models" / YOLO_MODEL_FILENAME
    if legacy_model.is_file() and not target_model.is_file():
        try:
            target_model.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy_model, target_model)
        except OSError:
            pass

    # Migrate SQLite DB (and WAL/SHM sidecars if present) if missing locally
    legacy_db = legacy_dir / DB_FILENAME
    target_db = target_dir / DB_FILENAME
    if legacy_db.is_file() and not target_db.is_file():
        for suffix in ("", "-wal", "-shm"):
            src = legacy_dir / f"{DB_FILENAME}{suffix}"
            dst = target_dir / f"{DB_FILENAME}{suffix}"
            if src.is_file() and not dst.is_file():
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass


def _is_dir_writable(dir_path: Path) -> bool:
    """Create dir_path if needed and probe write/delete permission via a temp file."""
    probe = dir_path / f".write_test_{os.getpid()}"
    try:
        dir_path.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def get_cache_dir() -> Path:
    """
    Return runtime data directory.
    Priority:
      1. PHOTO_RECYCLE_CACHE_DIR env override
      2. Frozen macOS .app bundle: ~/Library/Application Support/PhotoRecycle/data
         (never mutates signed .app/Contents/MacOS and survives app upgrades)
      3. <app_dir>/data if writable (runs _migrate_legacy_cache_once)
      4. <_legacy_user_cache_dir()>/data fallback when app_dir is read-only
    """
    override = os.environ.get("PHOTO_RECYCLE_CACHE_DIR", "").strip()
    if override:
        base = Path(override).expanduser()
        base.mkdir(parents=True, exist_ok=True)
        return base
    if _is_macos_app_bundle_frozen():
        app_support_data = _macos_app_support_dir() / "data"
        app_support_data.mkdir(parents=True, exist_ok=True)
        _migrate_legacy_cache_once(app_support_data)
        return app_support_data
    app_data = get_app_dir() / "data"
    if _is_dir_writable(app_data):
        _migrate_legacy_cache_once(app_data)
        return app_data
    fallback = _legacy_user_cache_dir() / "data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def get_db_path() -> Path:
    """Return SQLite database path inside local cache dir."""
    return get_cache_dir() / DB_FILENAME


def get_models_dir() -> Path:
    """Return local directory for ONNX models (honors PHOTO_RECYCLE_MODEL_DIR)."""
    override = os.environ.get("PHOTO_RECYCLE_MODEL_DIR", "").strip()
    base = Path(override).expanduser() if override else (get_cache_dir() / "models")
    base.mkdir(parents=True, exist_ok=True)
    return base


@dataclass(slots=True)
class QualityThresholds:
    """Tunable thresholds for automatic defect and burst detection."""

    blur_sharpness_threshold: float = 30.0
    overexposed_ratio_threshold: float = 0.35
    overexposed_mean_luma_min: float = 215.0
    underexposed_ratio_threshold: float = 0.65
    underexposed_mean_luma_max: float = 35.0
    dark_mean_luma_max: float = 15.0
    dark_luma_std_max: float = 12.0
    solid_entropy_max: float = 3.0
    solid_luma_std_max: float = 10.0
    burst_time_window_sec: float = 3.0
    burst_dhash_max_dist: int = 18
    duplicate_dhash_max_dist: int = 4
    # Plan 2: High-ISO anti-noise
    high_iso_denoise_threshold: int = 3200
    # Plan 1: Apple Vision Native AI
    enable_apple_vision: bool = True
    aesthetic_min_score: float = -0.15
    face_quality_min: float = 0.25
    face_sharpness_min: float = 28.0
    eye_openness_min: float = 0.14
    semantic_burst_cosine_min: float = 0.86
    # Plan B: YOLO ONNX subject focus detection
    enable_yolo_focus: bool = True
    yolo_model_variant: str = "yolov8n"
