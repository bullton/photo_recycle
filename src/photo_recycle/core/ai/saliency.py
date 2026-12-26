"""U2-Net-P (320x320) deep saliency foreground segmentation detector (zero extra deps)."""

from __future__ import annotations

import contextlib
import math
import os
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from photo_recycle.config import (
    SALIENCY_MODEL_FILENAME,
    get_models_dir,
    get_saliency_model_urls,
)
from photo_recycle.core.ai.ort_provider import create_ort_session
from photo_recycle.core.win_fs import atomic_replace_safe, to_fs_path, unlink_safe

_DOWNLOAD_CHUNK_SIZE: int = 64 * 1024
_MIN_SALIENCY_MODEL_BYTES: int = 3_000_000
_SALIENCY_INPUT_SIZE: int = 320
_SALIENCY_MEAN: np.ndarray = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_SALIENCY_STD: np.ndarray = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def _remove_file(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError, OSError):
        unlink_safe(path)


def extract_subject_from_saliency_mask(
    mask: np.ndarray,
    *,
    min_area_ratio: float = 0.01,
    max_area_ratio: float = 0.95,
) -> tuple[tuple[float, float, float, float], np.ndarray] | None:
    """
    Extract the dominant foreground subject from a 2D soft saliency mask in [0, 1].
    Returns (norm_box=(x0, y0, x1, y1), clean_soft_mask) or None when no clear subject exists.
    """
    if mask is None:
        return None
    arr = np.asarray(mask, dtype=np.float32)
    if arr.ndim != 2 or arr.size == 0:
        return None
    m = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=0.0)
    m = np.clip(m, 0.0, 1.0)
    if float(m.max()) < 0.25 or float(m.std()) < 0.05:
        return None

    h, w = m.shape
    u8 = np.clip(np.rint(m * 255.0), 0, 255).astype(np.uint8)
    otsu_t, _ = cv2.threshold(u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thresh = max(0.35, float(otsu_t) / 255.0)

    binary = (m >= thresh).astype(np.uint8) * 255
    close_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    open_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, close_kernel)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, open_kernel)

    num, labels, stats, _centroids = cv2.connectedComponentsWithStats(binary, 8)
    total = float(h * w)
    best_idx = -1
    best_score = -1.0
    best_coords: tuple[int, int, int, int] = (0, 0, 0, 0)

    for idx in range(1, num):
        bx, by, bw, bh, area = (int(v) for v in stats[idx][:5])
        if area <= 0:
            continue
        area_ratio = float(area) / total
        if area_ratio < min_area_ratio or area_ratio > max_area_ratio:
            continue
        cx = (bx + bw * 0.5) / float(w)
        cy = (by + bh * 0.5) / float(h)
        d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
        center_prior = math.exp(-d2 / 0.35)
        score = area_ratio * (0.65 + 0.35 * center_prior)
        if score > best_score:
            best_score = score
            best_idx = idx
            best_coords = (bx, by, bw, bh)

    if best_idx < 0:
        return None

    bx, by, bw, bh = best_coords
    x0 = max(0.0, min(1.0, bx / float(w)))
    y0 = max(0.0, min(1.0, by / float(h)))
    x1 = max(0.0, min(1.0, (bx + bw) / float(w)))
    y1 = max(0.0, min(1.0, (by + bh) / float(h)))
    norm_box = (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))
    clean_mask = np.clip(m * (labels == best_idx).astype(np.float32), 0.0, 1.0).astype(np.float32)
    return norm_box, clean_mask


class U2NetPSaliencyDetector:
    """Thread-safe lazy U2-Net-P (320x320) generic foreground saliency detector."""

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
            else (get_models_dir() / SALIENCY_MODEL_FILENAME)
        )

    def is_available(self) -> bool:
        """Lightweight existence check without creating an ORT session."""
        try:
            return os.path.isfile(to_fs_path(self._resolve_path()))
        except OSError:
            return False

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
            if not os.path.isfile(to_fs_path(model_path)):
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

    def reset_load_state(self) -> None:
        with self._lock:
            self._session = None
            self._active_provider = ""
            self._input_name = ""
            self._load_attempted = False

    def predict_mask(self, rgb: np.ndarray) -> np.ndarray | None:
        """Run U2-Net-P inference and return a normalized float32 [0, 1] saliency mask."""
        if rgb is None or rgb.size == 0 or not self._ensure_loaded() or self._session is None:
            return None
        work = cv2.cvtColor(rgb, cv2.COLOR_GRAY2RGB) if rgb.ndim == 2 else rgb
        if work.ndim != 3 or work.shape[2] < 3:
            return None
        if work.shape[2] > 3:
            work = work[:, :, :3]

        resized = cv2.resize(
            work,
            (_SALIENCY_INPUT_SIZE, _SALIENCY_INPUT_SIZE),
            interpolation=cv2.INTER_LINEAR,
        )
        arr = resized.astype(np.float32)
        denom = max(float(arr.max()), 1e-6)
        x = arr / denom
        x = (x - _SALIENCY_MEAN) / _SALIENCY_STD
        blob = np.transpose(x, (2, 0, 1))[np.newaxis, ...].astype(np.float32)

        try:
            if self._active_provider == "DmlExecutionProvider":
                with self._infer_lock:
                    ort_outs = self._session.run(None, {self._input_name: blob})
            else:
                ort_outs = self._session.run(None, {self._input_name: blob})
        except Exception:
            return None
        if not ort_outs:
            return None

        raw = np.asarray(ort_outs[0], dtype=np.float32)
        if raw.ndim >= 4:
            pred = np.squeeze(raw[:, 0, :, :])
        else:
            pred = np.squeeze(raw)
        if pred.ndim != 2 or pred.size == 0:
            return None
        mi = float(pred.min())
        ma = float(pred.max())
        if not np.isfinite((mi, ma)).all() or (ma - mi) <= 1e-6:
            return None
        return np.clip((pred - mi) / (ma - mi), 0.0, 1.0).astype(np.float32)

    def detect_subject(
        self,
        rgb: np.ndarray,
    ) -> tuple[tuple[float, float, float, float], np.ndarray] | None:
        """Predict saliency mask and extract the dominant foreground subject box and soft mask."""
        mask = self.predict_mask(rgb)
        if mask is None:
            return None
        return extract_subject_from_saliency_mask(mask)


_DEFAULT_DETECTOR: U2NetPSaliencyDetector | None = None
_DEFAULT_LOCK = threading.Lock()


def get_saliency_detector() -> U2NetPSaliencyDetector:
    """Return the process-wide lazy U2-Net-P saliency detector singleton."""
    global _DEFAULT_DETECTOR
    if _DEFAULT_DETECTOR is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_DETECTOR is None:
                _DEFAULT_DETECTOR = U2NetPSaliencyDetector()
    return _DEFAULT_DETECTOR


def _download_to_tmp(
    source_url: str,
    tmp: Path,
    *,
    timeout: float,
    progress_cb: Callable[[int, int], None] | None,
    cancel_event: threading.Event | None,
) -> None:
    with urllib.request.urlopen(source_url, timeout=timeout) as response:
        raw_total = (
            response.headers.get("Content-Length") if getattr(response, "headers", None) else None
        )
        try:
            total = int(raw_total) if raw_total is not None else 0
        except (TypeError, ValueError):
            total = 0
        downloaded = 0
        with tmp.open("wb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("Saliency model download cancelled")
                chunk = response.read(_DOWNLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Saliency model download cancelled")


def download_saliency_model(
    dest_path: Path | None = None,
    url: str | None = None,
    *,
    timeout: float = 20.0,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download u2netp.onnx atomically with mirror fallback, size check, and singleton reset."""
    target = dest_path if dest_path is not None else (get_models_dir() / SALIENCY_MODEL_FILENAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".onnx.tmp")

    candidates = [url] if url else get_saliency_model_urls()
    last_error: Exception | None = None
    try:
        for candidate in candidates:
            _remove_file(tmp)
            try:
                _download_to_tmp(
                    candidate,
                    tmp,
                    timeout=timeout,
                    progress_cb=progress_cb,
                    cancel_event=cancel_event,
                )
                if not tmp.exists() or tmp.stat().st_size < _MIN_SALIENCY_MODEL_BYTES:
                    raise RuntimeError(f"Downloaded saliency model looks invalid: {tmp}")
            except RuntimeError as exc:
                _remove_file(tmp)
                if str(exc) == "Saliency model download cancelled":
                    raise
                last_error = exc
                continue
            except Exception as exc:  # noqa: BLE001 - retry the next mirror URL
                _remove_file(tmp)
                last_error = exc
                continue

            atomic_replace_safe(tmp, target)
            default_path = get_models_dir() / SALIENCY_MODEL_FILENAME
            try:
                is_default_target = target.resolve() == default_path.resolve()
            except OSError:
                is_default_target = False
            if is_default_target and _DEFAULT_DETECTOR is not None:
                _DEFAULT_DETECTOR.reset_load_state()
            return target

        if last_error is not None:
            raise RuntimeError(f"Failed to download saliency model: {last_error}") from last_error
        raise RuntimeError("Failed to download saliency model: no candidate URLs available")
    finally:
        _remove_file(tmp)
