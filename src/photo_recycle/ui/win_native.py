"""Platform-native UI adapters for Windows, macOS, and Linux."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import TYPE_CHECKING

from photo_recycle.core.win_fs import to_fs_path, to_shell_path

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1 = 19


def _effective_platform(platform_override: str | None) -> str:
    return sys.platform if platform_override is None else platform_override


def is_macos() -> bool:
    """Return True when running on macOS (sys.platform == 'darwin')."""
    return sys.platform == "darwin"


def is_windows() -> bool:
    """Return True when running on Windows (sys.platform == 'win32')."""
    return sys.platform == "win32"


def primary_modifier_name(*, platform_override: str | None = None) -> str:
    """Return 'Cmd' on macOS and 'Ctrl' on Windows/Linux."""
    return "Cmd" if _effective_platform(platform_override) == "darwin" else "Ctrl"


def system_trash_name(*, platform_override: str | None = None) -> str:
    """Return '废纸篓' on macOS and '回收站' on Windows/Linux."""
    return "废纸篓" if _effective_platform(platform_override) == "darwin" else "回收站"


def file_manager_name(*, platform_override: str | None = None) -> str:
    """Return '访达' on macOS, '资源管理器' on Windows, '文件管理器' on Linux."""
    plat = _effective_platform(platform_override)
    if plat == "darwin":
        return "访达"
    if plat == "win32":
        return "资源管理器"
    return "文件管理器"


def apply_dark_title_bar(widget: QWidget) -> bool:
    """
    Enable Windows 10 (1809+) / Windows 11 DWM Immersive Dark Mode on a top-level QWidget.
    Tries DWMWA_USE_IMMERSIVE_DARK_MODE = 20 then fallback 19.
    Safe no-op returning False on non-Windows or if hwnd == 0 / DWM call fails.
    """
    if sys.platform != "win32":
        return False
    try:
        hwnd = int(widget.winId())
        if hwnd == 0:
            return False

        import ctypes

        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        hwnd_ptr = ctypes.c_void_p(hwnd)
        for attr in (_DWMWA_USE_IMMERSIVE_DARK_MODE, _DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1):
            hr = dwmapi.DwmSetWindowAttribute(
                hwnd_ptr,
                attr,
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if hr == 0:
                return True
        return False
    except Exception:
        return False


def reveal_in_file_manager(
    path: Path | str,
    *,
    platform_override: str | None = None,
) -> bool:
    """
    Open OS file manager and highlight `path` (or open folder if `path` is a directory).
    - Windows: `explorer /select,<shell_path>` for files, `explorer <shell_path>` for directories.
    - macOS: `open -R <path>` for files, `open <path>` for directories.
    - Linux: `xdg-open <dir_or_parent>`.
    If target does not exist, falls back to the nearest existing parent directory;
    returns False if no existing ancestor is found or subprocess.Popen raises OSError.
    """
    plat = _effective_platform(platform_override)
    target = Path(path)
    fs_target = to_fs_path(target)

    if os.path.exists(fs_target):
        is_dir = os.path.isdir(fs_target)
    else:
        current = target.parent
        found: Path | None = None
        while True:
            if os.path.isdir(to_fs_path(current)):
                found = current
                break
            parent = current.parent
            if parent == current:
                break
            current = parent
        if found is None:
            return False
        target = found
        is_dir = True

    if plat == "win32":
        shell_path = to_shell_path(target, platform_override="win32")
        cmd = ["explorer", shell_path] if is_dir else ["explorer", f"/select,{shell_path}"]
    elif plat == "darwin":
        cmd = ["open", str(target)] if is_dir else ["open", "-R", str(target)]
    else:
        cmd = ["xdg-open", str(target if is_dir else target.parent)]

    try:
        subprocess.Popen(cmd)
        return True
    except OSError:
        return False
