"""Cross-platform portrait backend using the lightweight OpenCV Zoo YuNet ONNX face detector."""

from __future__ import annotations

import contextlib
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from photo_recycle.config import (
    YUNET_MODEL_FILENAME,
    get_models_dir,
    get_yunet_model_urls,
)
from photo_recycle.core.quality import compute_roi_sharpness
from photo_recycle.core.vision_ai import _pick_best_eye_focus
from photo_recycle.core.win_fs import atomic_replace_safe, to_fs_path, unlink_safe
from photo_recycle.models.types import VisionMetrics

_DOWNLOAD_CHUNK_SIZE: int = 64 * 1024
_MIN_MODEL_BYTES: int = 100_000
_WORK_MAX_DIM: int = 1024


def parse_yunet_faces(
    faces: np.ndarray | None,
    img_w: int,
    img_h: int,
    gray: np.ndarray,
    *,
    iso_value: int | None = None,
    high_iso_threshold: int = 3200,
    min_conf: float = 0.60,
) -> VisionMetrics:
    """Convert YuNet raw (N, 15) detections into VisionMetrics with Tier-1 eye focus."""
    width = max(1, int(img_w))
    height = max(1, int(img_h))
    face_boxes_px: list[tuple[int, int, int, int]] = []
    face_entries: list[dict] = []
    confidences: list[float] = []

    if faces is not None:
        raw = np.asarray(faces, dtype=np.float32)
        if raw.ndim == 1 and raw.size >= 15:
            raw = raw.reshape(1, -1)
        if raw.ndim == 2 and raw.shape[1] >= 15:
            for row in raw:
                score = float(row[14])
                if not np.isfinite(score) or score < min_conf:
                    continue
                x, y, bw, bh = (float(row[0]), float(row[1]), float(row[2]), float(row[3]))
                if not np.isfinite((x, y, bw, bh)).all() or bw <= 0.0 or bh <= 0.0:
                    continue
                x0 = max(0.0, min(float(width), x))
                y0 = max(0.0, min(float(height), y))
                x1 = max(0.0, min(float(width), x + bw))
                y1 = max(0.0, min(float(height), y + bh))
                if x1 <= x0 or y1 <= y0:
                    continue

                face_boxes_px.append(
                    (int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))
                )
                eye_points: list[tuple[float, float]] = []
                for ex, ey in ((float(row[4]), float(row[5])), (float(row[6]), float(row[7]))):
                    if not np.isfinite((ex, ey)).all():
                        continue
                    eye_points.append(
                        (
                            round(max(0.0, min(1.0, ex / width)), 4),
                            round(max(0.0, min(1.0, ey / height)), 4),
                        )
                    )
                face_entries.append(
                    {
                        "box": (
                            round(x0 / width, 4),
                            round(y0 / height, 4),
                            round(x1 / width, 4),
                            round(y1 / height, 4),
                        ),
                        "eyes": eye_points,
                    }
                )
                confidences.append(score)

    face_sharpness = (
        compute_roi_sharpness(
            gray,
            face_boxes_px,
            iso_value=iso_value,
            high_iso_threshold=high_iso_threshold,
        )
        if face_boxes_px and gray.size > 0
        else None
    )
    eye_focus = _pick_best_eye_focus(gray, face_entries) if face_entries and gray.size > 0 else None

    return VisionMetrics(
        face_count=len(face_boxes_px),
        face_quality=round(max(confidences), 4) if confidences else None,
        face_sharpness=face_sharpness,
        min_eye_openness=None,
        eye_focus=eye_focus,
    )


def _remove_tmp(tmp: Path) -> None:
    with contextlib.suppress(FileNotFoundError, OSError):
        unlink_safe(tmp)


@contextlib.contextmanager
def _suppress_opencv_warnings():
    """Temporarily set OpenCV log level to ERROR during FaceDetectorYN creation."""
    cv_logging = getattr(getattr(cv2, "utils", None), "logging", None)
    get_level = getattr(cv_logging, "getLogLevel", None)
    set_level = getattr(cv_logging, "setLogLevel", None)
    err_level = getattr(cv_logging, "LOG_LEVEL_ERROR", None)
    if get_level is None or set_level is None or err_level is None:
        yield
        return
    prev_level = None
    try:
        prev_level = get_level()
        if prev_level > err_level:
            set_level(err_level)
    except Exception:  # noqa: BLE001 - best-effort log silencing
        prev_level = None
    try:
        yield
    finally:
        if prev_level is not None:
            with contextlib.suppress(Exception):
                set_level(prev_level)


def download_yunet_model(
    dest_path: Path | None = None,
    url: str | None = None,
    *,
    timeout: float = 20.0,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download the YuNet ONNX model atomically with mirror fallback, progress and cancellation."""
    if dest_path is None:
        target = get_models_dir() / YUNET_MODEL_FILENAME
    else:
        target = dest_path
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".onnx.tmp")

    candidates = [url] if url else get_yunet_model_urls()
    last_error: Exception | None = None
    for candidate in candidates:
        _remove_tmp(tmp)
        try:
            with urllib.request.urlopen(candidate, timeout=timeout) as response:
                raw_total = response.headers.get("Content-Length") if getattr(response, "headers", None) else None
                try:
                    total = int(raw_total) if raw_total is not None else 0
                except (TypeError, ValueError):
                    total = 0
                downloaded = 0
                with tmp.open("wb") as handle:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise RuntimeError("YuNet model download cancelled")
                        chunk = response.read(_DOWNLOAD_CHUNK_SIZE)
                        if not chunk:
                            break
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb is not None:
                            progress_cb(downloaded, total)
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("YuNet model download cancelled")
            if not tmp.exists() or tmp.stat().st_size < _MIN_MODEL_BYTES:
                raise RuntimeError(f"Downloaded YuNet model looks invalid: {tmp}")
        except RuntimeError as exc:
            _remove_tmp(tmp)
            if str(exc) == "YuNet model download cancelled":
                raise
            last_error = exc
            continue
        except Exception as exc:  # noqa: BLE001 - retry the next mirror URL
            _remove_tmp(tmp)
            last_error = exc
            continue

        atomic_replace_safe(tmp, target)
        default_path = get_models_dir() / YUNET_MODEL_FILENAME
        try:
            is_default_target = target.resolve() == default_path.resolve()
        except OSError:
            is_default_target = False
        if is_default_target and _DEFAULT_BACKEND is not None:
            _DEFAULT_BACKEND.reset_load_state()
        return target

    _remove_tmp(tmp)
    if last_error is not None:
        raise RuntimeError(f"Failed to download YuNet model: {last_error}") from last_error
    raise RuntimeError("Failed to download YuNet model: no candidate URLs available")


class OnnxFaceBackend:
    """YuNet-based cross-platform face/eye focus backend (zero heavy dependencies)."""

    name: str = "onnx_face"
    display_name: str = "ONNX 人像"

    def __init__(self, model_path: Path | None = None) -> None:
        self._explicit_path = model_path
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._detector = None
        self._load_attempted = False

    def _resolve_path(self) -> Path:
        return (
            self._explicit_path
            if self._explicit_path is not None
            else (get_models_dir() / YUNET_MODEL_FILENAME)
        )

    def _ensure_detector(self):
        if self._detector is not None:
            return self._detector
        if self._load_attempted:
            return None
        with self._lock:
            if self._detector is not None:
                return self._detector
            if self._load_attempted:
                return None
            self._load_attempted = True
            model_path = self._resolve_path()
            if not model_path.is_file():
                return None
            with _suppress_opencv_warnings():
                try:
                    buffer = np.frombuffer(
                        Path(to_fs_path(model_path)).read_bytes(),
                        dtype=np.uint8,
                    )
                    detector = cv2.FaceDetectorYN.create(
                        "onnx",
                        buffer,
                        np.array([], dtype=np.uint8),
                        (320, 320),
                    )
                except Exception:
                    try:
                        detector = cv2.FaceDetectorYN.create(str(model_path), "", (320, 320))
                    except Exception:
                        return None
            self._detector = detector
            return detector

    def reset_load_state(self) -> None:
        """Drop the cached detector so a newly downloaded model loads immediately."""
        with self._lock:
            self._detector = None
            self._load_attempted = False

    def is_available(self) -> bool:
        return self._ensure_detector() is not None

    def analyze(
        self,
        rgb: np.ndarray,
        *,
        iso_value: int | None = None,
        high_iso_threshold: int = 3200,
    ) -> VisionMetrics | None:
        if not self.is_available():
            return None
        if rgb.ndim == 2:
            work_rgb = cv2.cvtColor(rgb, cv2.COLOR_GRAY2RGB)
        else:
            work_rgb = rgb
        orig_h, orig_w = work_rgb.shape[:2]
        if orig_h < 16 or orig_w < 16:
            return None
        if max(orig_h, orig_w) > _WORK_MAX_DIM:
            scale = _WORK_MAX_DIM / float(max(orig_h, orig_w))
            work_rgb = cv2.resize(
                work_rgb,
                (max(16, int(round(orig_w * scale))), max(16, int(round(orig_h * scale)))),
                interpolation=cv2.INTER_AREA,
            )
        work_h, work_w = work_rgb.shape[:2]
        work_bgr = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)

        detector = self._ensure_detector()
        if detector is None:
            return None
        try:
            with self._infer_lock:
                detector.setInputSize((work_w, work_h))
                _retval, faces = detector.detect(work_bgr)
        except Exception:
            return None

        return parse_yunet_faces(
            faces,
            work_w,
            work_h,
            gray,
            iso_value=iso_value,
            high_iso_threshold=high_iso_threshold,
        )

    def detect_focus_candidates(self, rgb: np.ndarray) -> VisionMetrics | None:
        if not self.is_available():
            return None
        return self.analyze(rgb)


_DEFAULT_BACKEND: OnnxFaceBackend | None = None
_DEFAULT_LOCK = threading.Lock()


def get_onnx_face_backend() -> OnnxFaceBackend:
    """Return the shared lazy OnnxFaceBackend singleton."""
    global _DEFAULT_BACKEND
    if _DEFAULT_BACKEND is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_BACKEND is None:
                _DEFAULT_BACKEND = OnnxFaceBackend()
    return _DEFAULT_BACKEND


if __name__ == "__main__":
    out_path = download_yunet_model()
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Downloaded YuNet ONNX ({size_kb:.1f} KB) -> {out_path}")
