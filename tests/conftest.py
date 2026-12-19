"""Shared pytest fixtures and synthetic photo generators."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate SQLite DB & WebP thumbnail cache inside tmp_path."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PHOTO_RECYCLE_CACHE_DIR", str(cache_dir))
    return cache_dir


@pytest.fixture
def db_and_cache(isolated_env: Path) -> tuple[PhotoDatabase, ThumbCache]:
    db = PhotoDatabase(isolated_env / "test.db")
    cache = ThumbCache(isolated_env)
    yield db, cache
    db.close()


def make_sharp_rgb(w: int = 800, h: int = 600, seed: int = 42) -> np.ndarray:
    """Generate a richly textured sharp RGB image."""
    rng = np.random.default_rng(seed)
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :] = (40, 80, 120)
    # Draw crisp geometric patterns & fine grid lines
    for y in range(20, h - 20, 24):
        cv2.line(img, (20, y), (w - 20, y), (220, 230, 240), 2)
    for x in range(20, w - 20, 24):
        cv2.line(img, (x, 20), (x, h - 20), (240, 190, 90), 2)
    for _ in range(120):
        cx = int(rng.integers(40, w - 40))
        cy = int(rng.integers(40, h - 40))
        rad = int(rng.integers(4, 18))
        col = tuple(int(c) for c in rng.integers(60, 250, size=3))
        cv2.circle(img, (cx, cy), rad, col, -1)
    return img


def make_blurred_rgb(w: int = 800, h: int = 600, ksize: int = 35, seed: int = 42) -> np.ndarray:
    """Generate an out-of-focus / heavily blurred RGB image."""
    sharp = make_sharp_rgb(w, h, seed=seed)
    return cv2.GaussianBlur(sharp, (ksize, ksize), 12.0)


def make_bokeh_portrait_rgb(w: int = 800, h: int = 600) -> np.ndarray:
    """Generate an image with 80% smooth bokeh background + 20% tack-sharp center subject."""
    bg = make_blurred_rgb(w, h, ksize=51)
    sharp = make_sharp_rgb(w, h, seed=99)
    # Keep only ~18% center region sharp
    y0, y1 = int(h * 0.30), int(h * 0.70)
    x0, x1 = int(w * 0.30), int(w * 0.70)
    out = bg.copy()
    out[y0:y1, x0:x1] = sharp[y0:y1, x0:x1]
    return out


def make_overexposed_rgb(w: int = 800, h: int = 600) -> np.ndarray:
    """Generate a severely blown-out image (>70% clipped highlights)."""
    img = make_sharp_rgb(w, h)
    img = np.clip(img.astype(np.int32) + 210, 0, 255).astype(np.uint8)
    img[: int(h * 0.75), :] = 254
    return img


def make_underexposed_rgb(w: int = 800, h: int = 600) -> np.ndarray:
    """Generate a severely underexposed dark image (not a pure-black lens cap)."""
    img = (make_sharp_rgb(w, h).astype(np.float32) * 0.45).astype(np.uint8)
    img[: int(h * 0.72), :] = 2
    return img


def make_lenscap_rgb(w: int = 800, h: int = 600) -> np.ndarray:
    """Generate a near-black lens-cap / pocket shot."""
    rng = np.random.default_rng(7)
    return rng.integers(0, 5, size=(h, w, 3), dtype=np.uint8)


def make_solid_rgb(w: int = 800, h: int = 600) -> np.ndarray:
    """Generate a flat low-entropy mid-gray image."""
    img = np.full((h, w, 3), 130, dtype=np.uint8)
    img[10:20, 10:20] = 132
    return img


def save_rgb_as_jpg(rgb: np.ndarray, path: Path, quality: int = 92) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb, mode="RGB").save(path, format="JPEG", quality=quality)
    return path
