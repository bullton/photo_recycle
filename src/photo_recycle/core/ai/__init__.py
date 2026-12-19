"""Unified AI backend package: ONNX Runtime provider routing and future backends."""

from __future__ import annotations

from photo_recycle.core.ai.ort_provider import (
    PREFERRED_ORDER,
    create_ort_session,
    describe_active_provider,
    select_ort_providers,
)

__all__ = [
    "PREFERRED_ORDER",
    "create_ort_session",
    "describe_active_provider",
    "select_ort_providers",
]
