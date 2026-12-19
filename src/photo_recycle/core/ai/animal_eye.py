"""Bird-eye CUB-200 and mammal-eye RTMPose AP-10K ONNX detectors (zero extra dependencies)."""

from __future__ import annotations

import contextlib
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import cv2
import numpy as np

from photo_recycle.config import (
    ANIMAL_EYE_MODEL_FILENAME,
    BIRD_EYE_MODEL_FILENAME,
    get_animal_eye_model_urls,
    get_bird_eye_model_urls,
    get_models_dir,
)
from photo_recycle.core.ai.ort_provider import create_ort_session
from photo_recycle.core.win_fs import atomic_replace_safe, to_fs_path, unlink_safe

_DOWNLOAD_CHUNK_SIZE: int = 64 * 1024
_MIN_BIRD_MODEL_BYTES: int = 10 * 1024 * 1024
_MIN_ANIMAL_MODEL_BYTES: int = 10 * 1024 * 1024
_BIRD_INPUT_SIZE: int = 416
_ANIMAL_INPUT_SIZE: int = 256
_ANIMAL_SPLIT_RATIO: float = 2.0


def _clamp_norm(value: float) -> float:
    return max(0.05, min(0.95, float(value)))


def _remove_file(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError, OSError):
        unlink_safe(path)


def _local_sharpness(gray: np.ndarray, x_norm: float, y_norm: float) -> float:
    """Return Laplacian variance in a small window around a normalized point."""
    if gray is None or gray.size == 0:
        return 0.0
    h, w = gray.shape[:2]
    cx = int(round(max(0.0, min(1.0, x_norm)) * (w - 1)))
    cy = int(round(max(0.0, min(1.0, y_norm)) * (h - 1)))
    radius = max(2, int(round(min(h, w) * 0.035)))
    x0, x1 = max(0, cx - radius), min(w, cx + radius + 1)
    y0, y1 = max(0, cy - radius), min(h, cy + radius + 1)
    patch = gray[y0:y1, x0:x1]
    if patch.size == 0:
        return 0.0
    lap = cv2.Laplacian(patch.astype(np.float32), cv2.CV_32F)
    return float(lap.var())


def _pick_sharpest_eye(
    candidates: list[tuple[int, float, float, float]],
    gray: np.ndarray,
) -> tuple[int, float, float, float] | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    return max(candidates, key=lambda item: _local_sharpness(gray, item[2], item[3]))


def decode_bird_keypoints(
    coords: np.ndarray,
    vis: np.ndarray,
    crop_gray: np.ndarray,
    box: tuple[float, float, float, float],
    *,
    vis_thresh: float = 0.30,
) -> tuple[float, float, float] | None:
    """Decode CUB-200 eye/beak keypoints and map the sharpest visible eye back to the full image."""
    coord_arr = np.asarray(coords, dtype=np.float32).reshape(-1, 2)
    vis_arr = np.asarray(vis, dtype=np.float32).reshape(-1)
    if coord_arr.shape[0] < 2 or vis_arr.size < 2:
        return None

    candidates: list[tuple[int, float, float, float]] = []
    for idx in (0, 1):
        if idx >= vis_arr.size:
            continue
        score = float(vis_arr[idx])
        cx, cy = float(coord_arr[idx, 0]), float(coord_arr[idx, 1])
        if not np.isfinite((score, cx, cy)).all() or score < vis_thresh:
            continue
        candidates.append((idx, score, max(0.0, min(1.0, cx)), max(0.0, min(1.0, cy))))
    chosen = _pick_sharpest_eye(candidates, crop_gray)
    if chosen is None:
        return None

    _idx, confidence, cx, cy = chosen
    x0, y0, x1, y1 = box
    norm_x = _clamp_norm(x0 + cx * (x1 - x0))
    norm_y = _clamp_norm(y0 + cy * (y1 - y0))
    return round(norm_x, 4), round(norm_y, 4), round(confidence, 4)


def decode_simcc_animal_eyes(
    simcc_x: np.ndarray,
    simcc_y: np.ndarray,
    center: tuple[float, float],
    scale: tuple[float, float],
    input_size: tuple[int, int],
    full_gray: np.ndarray,
    *,
    split_ratio: float = 2.0,
    score_thresh: float = 0.30,
) -> tuple[float, float, float] | None:
    """Decode RTMPose SimCC eye channels and map the sharpest visible eye to full-image coordinates."""
    x_arr = np.asarray(simcc_x, dtype=np.float32)
    y_arr = np.asarray(simcc_y, dtype=np.float32)
    if x_arr.ndim == 3:
        x_arr = x_arr[0]
    if y_arr.ndim == 3:
        y_arr = y_arr[0]
    if x_arr.ndim != 2 or y_arr.ndim != 2:
        return None
    if x_arr.shape[0] < 2 or y_arr.shape[0] < 2:
        return None
    if x_arr.shape[0] != 17 and x_arr.shape[1] == 17:
        x_arr = x_arr.T
    if y_arr.shape[0] != 17 and y_arr.shape[1] == 17:
        y_arr = y_arr.T

    input_w, input_h = input_size
    center_x, center_y = center
    scale_w, scale_h = scale
    full_h, full_w = full_gray.shape[:2]
    if full_h <= 0 or full_w <= 0:
        return None

    candidates: list[tuple[int, float, float, float]] = []
    for idx in (0, 1):
        x_row = x_arr[idx]
        y_row = y_arr[idx]
        x_loc = float(np.argmax(x_row)) / split_ratio
        y_loc = float(np.argmax(y_row)) / split_ratio
        max_x = float(np.max(x_row))
        max_y = float(np.max(y_row))
        score = 0.5 * (max_x + max_y)
        if not np.isfinite(score) or score < score_thresh:
            continue
        px = x_loc / float(input_w) * scale_w + center_x - scale_w / 2.0
        py = y_loc / float(input_h) * scale_h + center_y - scale_h / 2.0
        norm_x = max(0.0, min(1.0, px / float(full_w)))
        norm_y = max(0.0, min(1.0, py / float(full_h)))
        candidates.append((idx, score, norm_x, norm_y))
    chosen = _pick_sharpest_eye(candidates, full_gray)
    if chosen is None:
        return None

    _idx, confidence, norm_x, norm_y = chosen
    return round(_clamp_norm(norm_x), 4), round(_clamp_norm(norm_y), 4), round(confidence, 4)


def _extract_bird_outputs(outputs: list[np.ndarray]) -> tuple[np.ndarray | None, np.ndarray | None]:
    coord: np.ndarray | None = None
    vis: np.ndarray | None = None
    for output in outputs:
        arr = np.asarray(output, dtype=np.float32)
        squeezed = np.squeeze(arr)
        if squeezed.ndim == 2 and squeezed.shape[-1] == 2 and squeezed.shape[0] >= 3:
            coord = squeezed
        elif squeezed.ndim == 2 and squeezed.shape[-1] == 3:
            vis = squeezed
        elif squeezed.ndim == 1 and squeezed.size == 3:
            vis = squeezed
    if coord is not None and vis is None:
        vis = np.ones((coord.shape[0],), dtype=np.float32)
    return coord, vis


def _extract_simcc_outputs(
    outputs: list[np.ndarray],
) -> tuple[np.ndarray | None, np.ndarray | None]:
    simccs: list[np.ndarray] = []
    for output in outputs:
        arr = np.asarray(output, dtype=np.float32)
        if arr.ndim == 3 and arr.shape[-2] == 17 and arr.shape[-1] >= 100:
            simccs.append(arr)
    if len(simccs) < 2:
        return None, None
    return simccs[0], simccs[1]


class BirdEyeDetector:
    """Lazy CUB-200 bird-eye detector using a 416x416 ImageNet-normalized ONNX input."""

    def __init__(self, model_path: Path | None = None) -> None:
        self._explicit_path = model_path
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._session = None
        self._active_provider: str = ""
        self._input_name: str = ""
        self._load_attempted = False

    def _resolve_path(self) -> Path:
        return (
            self._explicit_path
            if self._explicit_path is not None
            else (get_models_dir() / BIRD_EYE_MODEL_FILENAME)
        )

    def _ensure_loaded(self) -> bool:
        if self._session is not None:
            return True
        if self._load_attempted:
            return False
        with self._lock:
            if self._session is not None:
                return True
            if self._load_attempted:
                return False
            self._load_attempted = True
            model_path = self._resolve_path()
            if not model_path.is_file():
                return False
            try:
                sess, provider = create_ort_session(model_path, intra_threads=2, inter_threads=1)
                self._input_name = sess.get_inputs()[0].name
                self._session = sess
                self._active_provider = provider
                return True
            except Exception:
                self._session = None
                self._active_provider = ""
                return False

    def is_available(self) -> bool:
        return self._ensure_loaded()

    def reset_load_state(self) -> None:
        with self._lock:
            self._session = None
            self._active_provider = ""
            self._load_attempted = False

    def detect_eye(
        self,
        rgb: np.ndarray,
        box: tuple[float, float, float, float],
    ) -> tuple[float, float, float] | None:
        if rgb is None or rgb.size == 0 or not self._ensure_loaded() or self._session is None:
            return None
        h, w = rgb.shape[:2]
        x0 = max(0, min(w - 1, int(round(box[0] * w))))
        y0 = max(0, min(h - 1, int(round(box[1] * h))))
        x1 = max(x0 + 1, min(w, int(round(box[2] * w))))
        y1 = max(y0 + 1, min(h, int(round(box[3] * h))))
        if x1 - x0 < 24 or y1 - y0 < 24:
            return None

        crop = rgb[y0:y1, x0:x1]
        if crop.ndim == 2:
            crop = cv2.cvtColor(crop, cv2.COLOR_GRAY2RGB)
        resized = cv2.resize(
            crop,
            (_BIRD_INPUT_SIZE, _BIRD_INPUT_SIZE),
            interpolation=cv2.INTER_LINEAR,
        )
        blob = resized.astype(np.float32) / 255.0
        blob = (blob - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array(
            [0.229, 0.224, 0.225], dtype=np.float32
        )
        blob = np.transpose(blob, (2, 0, 1))[np.newaxis, ...]

        try:
            if self._active_provider == "DmlExecutionProvider":
                with self._infer_lock:
                    outputs = self._session.run(None, {self._input_name: blob})
            else:
                outputs = self._session.run(None, {self._input_name: blob})
        except Exception:
            return None
        if not outputs:
            return None

        coord, vis = _extract_bird_outputs(outputs)
        if coord is None or vis is None:
            return None
        crop_gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        return decode_bird_keypoints(coord, vis, crop_gray, box)


class AnimalEyeDetector:
    """Lazy RTMPose AP-10K mammal-eye detector using a 256x256 affine-warped SimCC input."""

    def __init__(self, model_path: Path | None = None) -> None:
        self._explicit_path = model_path
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._session = None
        self._active_provider: str = ""
        self._input_name: str = ""
        self._load_attempted = False

    def _resolve_path(self) -> Path:
        return (
            self._explicit_path
            if self._explicit_path is not None
            else (get_models_dir() / ANIMAL_EYE_MODEL_FILENAME)
        )

    def _ensure_loaded(self) -> bool:
        if self._session is not None:
            return True
        if self._load_attempted:
            return False
        with self._lock:
            if self._session is not None:
                return True
            if self._load_attempted:
                return False
            self._load_attempted = True
            model_path = self._resolve_path()
            if not model_path.is_file():
                return False
            try:
                sess, provider = create_ort_session(model_path, intra_threads=2, inter_threads=1)
                self._input_name = sess.get_inputs()[0].name
                self._session = sess
                self._active_provider = provider
                return True
            except Exception:
                self._session = None
                self._active_provider = ""
                return False

    def is_available(self) -> bool:
        return self._ensure_loaded()

    def reset_load_state(self) -> None:
        with self._lock:
            self._session = None
            self._active_provider = ""
            self._load_attempted = False

    def detect_eye(
        self,
        rgb: np.ndarray,
        box: tuple[float, float, float, float],
    ) -> tuple[float, float, float] | None:
        if rgb is None or rgb.size == 0 or not self._ensure_loaded() or self._session is None:
            return None
        h, w = rgb.shape[:2]
        x0 = max(0.0, min(float(w - 1), box[0] * w))
        y0 = max(0.0, min(float(h - 1), box[1] * h))
        x1 = max(x0 + 1.0, min(float(w), box[2] * w))
        y1 = max(y0 + 1.0, min(float(h), box[3] * h))
        bw, bh = x1 - x0, y1 - y0
        if bw < 24 or bh < 24:
            return None

        center_x = (x0 + x1) * 0.5
        center_y = (y0 + y1) * 0.5
        scale = max(bw, bh) * 1.25
        src = np.array(
            [
                [center_x, center_y],
                [center_x, center_y + scale * 0.5],
                [center_x + scale * 0.5, center_y],
            ],
            dtype=np.float32,
        )
        half = _ANIMAL_INPUT_SIZE / 2.0
        dst = np.array(
            [[half, half], [half, half + half], [half + half, half]],
            dtype=np.float32,
        )
        matrix = cv2.getAffineTransform(src, dst)
        if rgb.ndim == 2:
            work_rgb = cv2.cvtColor(rgb, cv2.COLOR_GRAY2RGB)
        else:
            work_rgb = rgb
        warped = cv2.warpAffine(
            work_rgb,
            matrix,
            (_ANIMAL_INPUT_SIZE, _ANIMAL_INPUT_SIZE),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
        blob = (warped.astype(np.float32) - np.array([123.675, 116.28, 103.53], dtype=np.float32)) / np.array(
            [58.395, 57.12, 57.375], dtype=np.float32
        )
        blob = np.transpose(blob, (2, 0, 1))[np.newaxis, ...]

        try:
            if self._active_provider == "DmlExecutionProvider":
                with self._infer_lock:
                    outputs = self._session.run(None, {self._input_name: blob})
            else:
                outputs = self._session.run(None, {self._input_name: blob})
        except Exception:
            return None
        if not outputs:
            return None

        simcc_x, simcc_y = _extract_simcc_outputs(outputs)
        if simcc_x is None or simcc_y is None:
            return None
        full_gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
        return decode_simcc_animal_eyes(
            simcc_x,
            simcc_y,
            (center_x, center_y),
            (scale, scale),
            (_ANIMAL_INPUT_SIZE, _ANIMAL_INPUT_SIZE),
            full_gray,
        )


_DEFAULT_BIRD: BirdEyeDetector | None = None
_DEFAULT_ANIMAL: AnimalEyeDetector | None = None
_DEFAULT_LOCK = threading.Lock()


def get_bird_eye_detector() -> BirdEyeDetector:
    global _DEFAULT_BIRD
    if _DEFAULT_BIRD is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_BIRD is None:
                _DEFAULT_BIRD = BirdEyeDetector()
    return _DEFAULT_BIRD


def get_animal_eye_detector() -> AnimalEyeDetector:
    global _DEFAULT_ANIMAL
    if _DEFAULT_ANIMAL is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_ANIMAL is None:
                _DEFAULT_ANIMAL = AnimalEyeDetector()
    return _DEFAULT_ANIMAL


def _download_to_tmp(
    source_url: str,
    tmp: Path,
    *,
    timeout: float,
    progress_cb: Callable[[int, int], None] | None,
    cancel_event: threading.Event | None,
    cancel_message: str,
) -> None:
    with urllib.request.urlopen(source_url, timeout=timeout) as response:
        raw_total = response.headers.get("Content-Length") if getattr(response, "headers", None) else None
        try:
            total = int(raw_total) if raw_total is not None else 0
        except (TypeError, ValueError):
            total = 0
        downloaded = 0
        with tmp.open("wb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError(cancel_message)
                chunk = response.read(_DOWNLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError(cancel_message)


def download_bird_eye_model(
    dest_path: Path | None = None,
    url: str | None = None,
    *,
    timeout: float = 20.0,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download the CUB-200 bird-eye ONNX atomically with mirror fallback and cancellation."""
    target = dest_path if dest_path is not None else (get_models_dir() / BIRD_EYE_MODEL_FILENAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".onnx.tmp")

    candidates = [url] if url else get_bird_eye_model_urls()
    last_error: Exception | None = None
    for candidate in candidates:
        _remove_file(tmp)
        try:
            _download_to_tmp(
                candidate,
                tmp,
                timeout=timeout,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
                cancel_message="Bird eye model download cancelled",
            )
            if not tmp.exists() or tmp.stat().st_size < _MIN_BIRD_MODEL_BYTES:
                raise RuntimeError(f"Downloaded bird eye model looks invalid: {tmp}")
        except RuntimeError as exc:
            _remove_file(tmp)
            if str(exc) == "Bird eye model download cancelled":
                raise
            last_error = exc
            continue
        except Exception as exc:  # noqa: BLE001 - retry the next mirror URL
            _remove_file(tmp)
            last_error = exc
            continue

        atomic_replace_safe(tmp, target)
        default_path = get_models_dir() / BIRD_EYE_MODEL_FILENAME
        try:
            is_default_target = target.resolve() == default_path.resolve()
        except OSError:
            is_default_target = False
        if is_default_target and _DEFAULT_BIRD is not None:
            _DEFAULT_BIRD.reset_load_state()
        return target

    _remove_file(tmp)
    if last_error is not None:
        raise RuntimeError(f"Failed to download bird eye model: {last_error}") from last_error
    raise RuntimeError("Failed to download bird eye model: no candidate URLs available")


def download_animal_eye_model(
    dest_path: Path | None = None,
    url: str | None = None,
    *,
    timeout: float = 20.0,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download an RTMPose ZIP and safely extract only its end2end.onnx payload."""
    target = dest_path if dest_path is not None else (get_models_dir() / ANIMAL_EYE_MODEL_FILENAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    zip_tmp = target.with_suffix(".zip.tmp")
    onnx_tmp = target.with_suffix(".onnx.tmp")

    candidates = [url] if url else get_animal_eye_model_urls()
    last_error: Exception | None = None
    try:
        for candidate in candidates:
            _remove_file(zip_tmp)
            _remove_file(onnx_tmp)
            try:
                _download_to_tmp(
                    candidate,
                    zip_tmp,
                    timeout=timeout,
                    progress_cb=progress_cb,
                    cancel_event=cancel_event,
                    cancel_message="Animal eye model download cancelled",
                )
                with zipfile.ZipFile(str(to_fs_path(zip_tmp))) as archive:
                    entry = None
                    for info in archive.infolist():
                        if info.is_dir():
                            continue
                        name = PurePosixPath(info.filename.replace("\\", "/")).name
                        if name.endswith("end2end.onnx"):
                            entry = info
                            break
                    if entry is None:
                        raise RuntimeError("Archive does not contain end2end.onnx")
                    with archive.open(entry) as source, onnx_tmp.open("wb") as handle:
                        while True:
                            if cancel_event is not None and cancel_event.is_set():
                                raise RuntimeError("Animal eye model download cancelled")
                            chunk = source.read(_DOWNLOAD_CHUNK_SIZE)
                            if not chunk:
                                break
                            handle.write(chunk)
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("Animal eye model download cancelled")
                if not onnx_tmp.exists() or onnx_tmp.stat().st_size < _MIN_ANIMAL_MODEL_BYTES:
                    raise RuntimeError(f"Extracted animal eye model looks invalid: {onnx_tmp}")
            except RuntimeError as exc:
                _remove_file(onnx_tmp)
                if str(exc) == "Animal eye model download cancelled":
                    raise
                last_error = exc
                continue
            except Exception as exc:  # noqa: BLE001 - retry the next mirror URL
                _remove_file(onnx_tmp)
                last_error = exc
                continue

            atomic_replace_safe(onnx_tmp, target)
            default_path = get_models_dir() / ANIMAL_EYE_MODEL_FILENAME
            try:
                is_default_target = target.resolve() == default_path.resolve()
            except OSError:
                is_default_target = False
            if is_default_target and _DEFAULT_ANIMAL is not None:
                _DEFAULT_ANIMAL.reset_load_state()
            return target

        if last_error is not None:
            raise RuntimeError(f"Failed to download animal eye model: {last_error}") from last_error
        raise RuntimeError("Failed to download animal eye model: no candidate URLs available")
    finally:
        _remove_file(zip_tmp)
        _remove_file(onnx_tmp)
