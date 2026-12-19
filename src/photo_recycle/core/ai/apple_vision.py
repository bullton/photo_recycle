"""Apple Vision backend adapter delegating to the existing macOS native analyzer."""

from __future__ import annotations

import numpy as np

from photo_recycle.core import vision_ai
from photo_recycle.models.types import VisionMetrics


class AppleVisionBackend:
    """AIBackend implementation wrapping macOS Apple Vision PyObjC functions losslessly."""

    @property
    def name(self) -> str:
        return "apple_vision"

    @property
    def display_name(self) -> str:
        return "Apple Vision"

    def is_available(self) -> bool:
        return vision_ai.is_vision_available()

    def analyze(
        self,
        rgb: np.ndarray,
        *,
        iso_value: int | None = None,
        high_iso_threshold: int = 3200,
    ) -> VisionMetrics | None:
        return vision_ai.analyze_with_apple_vision(
            rgb,
            iso_value=iso_value,
            high_iso_threshold=high_iso_threshold,
        )

    def detect_focus_candidates(self, rgb: np.ndarray) -> VisionMetrics | None:
        return vision_ai.detect_vision_focus_candidates(rgb)
