"""Unified AI backend package: ONNX Runtime providers and ordered AI backend routing."""

from __future__ import annotations

import numpy as np

from photo_recycle.core.ai.apple_vision import AppleVisionBackend
from photo_recycle.core.ai.base import AIBackend
from photo_recycle.core.ai.onnx_face import OnnxFaceBackend, get_onnx_face_backend
from photo_recycle.core.ai.ort_provider import (
    PREFERRED_ORDER,
    create_ort_session,
    describe_active_provider,
    select_ort_providers,
)
from photo_recycle.models.types import VisionMetrics

_BACKENDS: list[AIBackend] = []


def register_ai_backend(backend: AIBackend, *, prepend: bool = False) -> None:
    """Register an AI backend, replacing any existing backend with the same name."""
    unregister_ai_backend(backend.name)
    if prepend:
        _BACKENDS.insert(0, backend)
    else:
        _BACKENDS.append(backend)


def unregister_ai_backend(name: str) -> None:
    """Remove every registered backend whose name matches."""
    _BACKENDS[:] = [backend for backend in _BACKENDS if backend.name != name]


def get_active_ai_backend() -> AIBackend | None:
    """Return the first registered backend that reports itself available."""
    for backend in _BACKENDS:
        try:
            if backend.is_available():
                return backend
        except Exception:  # noqa: BLE001 - a broken backend must not block fallbacks
            continue
    return None


def is_ai_backend_available() -> bool:
    """Return True when at least one registered AI backend is available."""
    return get_active_ai_backend() is not None


def get_ai_backend_label() -> str:
    """Return the active backend display name, or an empty string when none is available."""
    backend = get_active_ai_backend()
    return backend.display_name if backend is not None else ""


def analyze_with_ai(
    rgb: np.ndarray,
    *,
    iso_value: int | None = None,
    high_iso_threshold: int = 3200,
) -> VisionMetrics | None:
    """Route a full portrait/aesthetic analysis to the active AI backend."""
    backend = get_active_ai_backend()
    if backend is None:
        return None
    try:
        return backend.analyze(
            rgb,
            iso_value=iso_value,
            high_iso_threshold=high_iso_threshold,
        )
    except Exception:  # noqa: BLE001 - AI failures degrade gracefully to CV-only analysis
        return None


def detect_ai_focus_candidates(rgb: np.ndarray) -> VisionMetrics | None:
    """Route a focus-only pass to the active AI backend."""
    backend = get_active_ai_backend()
    if backend is None:
        return None
    try:
        return backend.detect_focus_candidates(rgb)
    except Exception:  # noqa: BLE001 - AI failures degrade gracefully to YOLO/sharpness tiers
        return None


register_ai_backend(AppleVisionBackend())
register_ai_backend(get_onnx_face_backend())

__all__ = [
    "AIBackend",
    "AppleVisionBackend",
    "OnnxFaceBackend",
    "PREFERRED_ORDER",
    "analyze_with_ai",
    "create_ort_session",
    "describe_active_provider",
    "detect_ai_focus_candidates",
    "get_active_ai_backend",
    "get_ai_backend_label",
    "is_ai_backend_available",
    "register_ai_backend",
    "select_ort_providers",
    "unregister_ai_backend",
]
