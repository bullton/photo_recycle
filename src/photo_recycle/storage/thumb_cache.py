"""Local SSD sharded WebP thumbnail cache."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from photo_recycle.config import THUMB_MAX_DIM, THUMB_WEBP_QUALITY, get_cache_dir
from photo_recycle.core.win_fs import atomic_replace_safe, unlink_safe


class ThumbCache:
    """Thread-safe sharded WebP thumbnail store on local SSD."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        base = cache_dir or get_cache_dir()
        self.thumbs_root = base / "thumbs"
        self.thumbs_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(path: str, mtime_ns: int, file_size: int) -> str:
        """Compute deterministic cache key for a specific file version."""
        raw = f"{path}|{mtime_ns}|{file_size}".encode("utf-8", errors="surrogateescape")
        return hashlib.sha1(raw).hexdigest()

    def path_for_key(self, key: str) -> Path:
        """Return sharded path for a thumbnail key."""
        shard = key[:2] if len(key) >= 2 else "00"
        return self.thumbs_root / shard / f"{key}.webp"

    def exists(self, key: str) -> bool:
        """Check whether thumbnail already exists locally."""
        if not key:
            return False
        return self.path_for_key(key).is_file()

    def get_thumb_path(self, key: str) -> Path | None:
        """Return existing thumbnail path or None."""
        p = self.path_for_key(key)
        return p if p.is_file() else None

    def save_rgb(
        self,
        key: str,
        rgb: np.ndarray,
        max_dim: int = THUMB_MAX_DIM,
        quality: int = THUMB_WEBP_QUALITY,
    ) -> Path:
        """Downscale RGB uint8 array and atomically write a WebP thumbnail."""
        dest = self.path_for_key(key)
        dest.parent.mkdir(parents=True, exist_ok=True)

        img = Image.fromarray(rgb, mode="RGB")
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".webp", dir=str(dest.parent))
        os.close(fd)
        try:
            img.save(tmp_name, format="WEBP", quality=quality, method=4)
            atomic_replace_safe(tmp_name, dest)
        except Exception:
            try:
                unlink_safe(tmp_name)
            except FileNotFoundError:
                pass
            raise
        return dest
