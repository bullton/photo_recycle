"""Unified AI backend protocol shared by Apple Vision and cross-platform backends."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import numpy as np

from photo_recycle.models.types import VisionMetrics


@runtime_checkable
class AIBackend(Protocol):
    """Contract implemented by every portrait/aesthetic/focus AI backend."""

    @property
    def name(self) -> str: ...

    @property
    def display_name(self) -> str: ...

    def is_available(self) -> bool: ...

    def analyze(
        self,
        rgb: np.ndarray,
        *,
        iso_value: int | None = None,
        high_iso_threshold: int = 3200,
    ) -> VisionMetrics | None: ...

    def detect_focus_candidates(self, rgb: np.ndarray) -> VisionMetrics | None: ...
