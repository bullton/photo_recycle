"""Windows-safe path normalization, extended long paths, and retryable atomic file operations."""

from __future__ import annotations

import errno
import ntpath
import os
from pathlib import Path
import shutil
import stat
import sys
import time

_RETRYABLE_WINERRORS: frozenset[int] = frozenset({
    5,   # ERROR_ACCESS_DENIED (AV/indexer temporary lock)
    32,  # ERROR_SHARING_VIOLATION (file in use)
    33,  # ERROR_LOCK_VIOLATION
})


def _is_windows(platform_override: str | None) -> bool:
    plat = sys.platform if platform_override is None else platform_override
    return plat == "win32"


def normalize_display_path(
    path: Path | str,
    *,
    platform_override: str | None = None,
) -> str:
    """
    Normalize path string for UI display and SQLite storage WITHOUT stripping mapped drive letters
    or adding \\\\?\\ prefixes.
    - On Windows: converts `/` to `\\`, strips `\\\\?\\` or `\\\\?\\UNC\\` prefix if present,
      uppercases drive letter (`d:\\foo` -> `D:\\foo`), normalizes redundant separators while
      preserving UNC leading `\\\\server\\share`.
    - On POSIX: uses `os.path.normpath(str(path))`.
    """
    raw = str(path)
    if not _is_windows(platform_override):
        return os.path.normpath(raw)

    raw = raw.replace("/", "\\")
    if raw[:8].lower() == "\\\\?\\unc\\":
        raw = "\\\\" + raw[8:]
    elif raw.startswith("\\\\?\\"):
        raw = raw[4:]

    normalized = ntpath.normpath(raw)
    if len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha():
        normalized = normalized[0].upper() + normalized[1:]
    return normalized


def normalize_path_key(
    path: Path | str,
    *,
    platform_override: str | None = None,
) -> str:
    """
    Return canonical lookup key for dict/set comparisons.
    - On Windows: `normalize_display_path(...).lower()` (case-insensitive NTFS/SMB).
    - On POSIX: `normalize_display_path(...)`.
    """
    display = normalize_display_path(path, platform_override=platform_override)
    if _is_windows(platform_override):
        return display.lower()
    return display


def to_fs_path(
    path: Path | str,
    *,
    platform_override: str | None = None,
    long_path_threshold: int = 240,
) -> str:
    """
    Convert path to an OS filesystem call path.
    - On Windows: if normalized path length >= long_path_threshold and not already prefixed with `\\\\?\\`:
      - UNC `\\\\server\\share\\...` -> `\\\\?\\UNC\\server\\share\\...`
      - Drive `C:\\...` -> `\\\\?\\C:\\...`
    - Relative paths or paths below threshold return normalized string unchanged.
    - On POSIX: return `str(path)` unchanged.
    """
    if not _is_windows(platform_override):
        return str(path)

    normalized = normalize_display_path(path, platform_override=platform_override)
    if len(normalized) >= long_path_threshold and not normalized.startswith("\\\\?\\"):
        if normalized.startswith("\\\\"):
            return "\\\\?\\UNC\\" + normalized[2:]
        if (
            len(normalized) >= 3
            and normalized[0].isalpha()
            and normalized[1] == ":"
            and normalized[2] == "\\"
        ):
            return "\\\\?\\" + normalized
    return normalized


def to_shell_path(
    path: Path | str,
    *,
    platform_override: str | None = None,
) -> str:
    """
    Return path safe for Windows Shell APIs (send2trash / explorer.exe):
    always strips `\\\\?\\` / `\\\\?\\UNC\\` and uses backslashes on Windows.
    """
    return normalize_display_path(path, platform_override=platform_override)


def is_retryable_fs_error(exc: OSError) -> bool:
    """Return True when exc is a transient Windows sharing/AV lock error (WinError 5/32/33)."""
    return getattr(exc, "winerror", None) in _RETRYABLE_WINERRORS


def atomic_replace_safe(
    src: Path | str,
    dst: Path | str,
    *,
    retries: int = 4,
    base_delay_sec: float = 0.06,
) -> None:
    """
    Move/replace `src` -> `dst` using `to_fs_path()` and exponential backoff retries on
    transient Windows sharing/access errors (WinError 5/32/33).
    Falls back to `shutil.move` on cross-device error (errno.EXDEV / winerror 17).
    """
    fs_src = to_fs_path(src)
    fs_dst = to_fs_path(dst)
    for attempt in range(retries + 1):
        try:
            os.replace(fs_src, fs_dst)
            return
        except FileNotFoundError:
            raise
        except OSError as exc:
            if exc.errno == errno.EXDEV or getattr(exc, "winerror", None) == 17:
                shutil.move(fs_src, fs_dst)
                return
            if attempt < retries and is_retryable_fs_error(exc):
                time.sleep(base_delay_sec * (2 ** attempt))
                continue
            raise


def unlink_safe(
    path: Path | str,
    *,
    retries: int = 4,
    base_delay_sec: float = 0.06,
) -> None:
    """
    Delete file using `to_fs_path()`:
    - Clears read-only bit (`stat.S_IWRITE | stat.S_IREAD`) on PermissionError.
    - Retries with backoff on transient Windows sharing/AV lock errors.
    """
    fs_path = to_fs_path(path)
    cleared_readonly = False
    for attempt in range(retries + 1):
        try:
            os.unlink(fs_path)
            return
        except FileNotFoundError:
            raise
        except OSError as exc:
            just_cleared = False
            if isinstance(exc, PermissionError) and not cleared_readonly:
                try:
                    os.chmod(fs_path, stat.S_IWRITE | stat.S_IREAD)
                    cleared_readonly = True
                    just_cleared = True
                except OSError:
                    pass
            if attempt < retries and (just_cleared or is_retryable_fs_error(exc)):
                time.sleep(base_delay_sec * (2 ** attempt))
                continue
            raise
