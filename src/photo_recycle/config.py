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


def get_yolo_model_urls() -> list[str]:
    """Return ordered, deduplicated candidate URLs for yolov8n.onnx."""
    urls: list[str] = []
    endpoint = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if endpoint:
        urls.append(f"{endpoint.rstrip('/')}/Kalray/yolov8/resolve/main/yolov8n.onnx")
    urls.extend([YOLO_MODEL_URL, YOLO_MODEL_MIRROR_URL])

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


def get_app_dir() -> Path:
    """Return application installation/project root directory."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _legacy_user_cache_dir() -> Path:
    """Return previous OS-level cache directory for one-time migration."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "PhotoRecycle"
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "PhotoRecycle"
    xdg = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(xdg) / "photo_recycle"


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
      2. <app_dir>/data if writable (runs _migrate_legacy_cache_once)
      3. <_legacy_user_cache_dir()>/data fallback when app_dir is read-only
    """
    override = os.environ.get("PHOTO_RECYCLE_CACHE_DIR", "").strip()
    if override:
        base = Path(override).expanduser()
        base.mkdir(parents=True, exist_ok=True)
        return base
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
