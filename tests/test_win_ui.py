"""Tests for Windows/cross-platform native UI adapters in ui/win_native.py."""

from __future__ import annotations

import ast
from pathlib import Path
import sys

from PySide6.QtWidgets import QWidget
import pytest

from photo_recycle.core.win_fs import to_shell_path
from photo_recycle.ui import win_native


def test_platform_text_helpers_win_and_mac() -> None:
    assert win_native.primary_modifier_name(platform_override="win32") == "Ctrl"
    assert win_native.primary_modifier_name(platform_override="darwin") == "Cmd"
    assert win_native.primary_modifier_name(platform_override="linux") == "Ctrl"

    assert win_native.system_trash_name(platform_override="win32") == "回收站"
    assert win_native.system_trash_name(platform_override="darwin") == "废纸篓"
    assert win_native.system_trash_name(platform_override="linux") == "回收站"

    assert win_native.file_manager_name(platform_override="win32") == "资源管理器"
    assert win_native.file_manager_name(platform_override="darwin") == "访达"
    assert win_native.file_manager_name(platform_override="linux") == "文件管理器"

    # Verify no top-level runtime PySide6 or Win32 imports exist in win_native.py
    source_path = Path(win_native.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
            assert not any(name.startswith("PySide6") or name == "ctypes" for name in names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("PySide6")
            assert node.module != "ctypes"


def test_apply_dark_title_bar_safe_on_qwidget(
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()

    result = win_native.apply_dark_title_bar(widget)
    assert isinstance(result, bool)

    monkeypatch.setattr(sys, "platform", "darwin")
    assert win_native.apply_dark_title_bar(widget) is False


def test_reveal_in_file_manager_builds_windows_explorer_select_args(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_popen(args: list[str], *a, **kw):
        calls.append(args)
        return None

    monkeypatch.setattr(win_native.subprocess, "Popen", fake_popen)

    photo_dir = tmp_path / "album"
    photo_dir.mkdir()
    photo_file = photo_dir / "IMG_0001.JPG"
    photo_file.write_bytes(b"data")

    # 1. Existing file on Windows -> explorer /select,<shell_path> (no space, no \\?\)
    assert win_native.reveal_in_file_manager(photo_file, platform_override="win32") is True
    expected_file = to_shell_path(photo_file, platform_override="win32")
    assert calls[-1] == ["explorer", f"/select,{expected_file}"]
    assert not calls[-1][1].startswith("/select, ")
    assert "\\\\?\\" not in calls[-1][1]

    # 2. Existing directory on Windows -> explorer <shell_path>
    assert win_native.reveal_in_file_manager(photo_dir, platform_override="win32") is True
    expected_dir = to_shell_path(photo_dir, platform_override="win32")
    assert calls[-1] == ["explorer", expected_dir]
    assert "\\\\?\\" not in calls[-1][1]

    # 3. Extended \\?\ path on real Windows still strips \\?\ for explorer
    if sys.platform == "win32":
        ext_path = f"\\\\?\\{expected_file}"
        assert win_native.reveal_in_file_manager(ext_path, platform_override="win32") is True
        assert calls[-1] == ["explorer", f"/select,{expected_file}"]
        assert "\\\\?\\" not in calls[-1][1]

    # 4. Non-existent nested path falls back to nearest existing parent directory
    missing = photo_dir / "missing" / "deep" / "ghost.jpg"
    assert win_native.reveal_in_file_manager(missing, platform_override="win32") is True
    assert calls[-1] == ["explorer", expected_dir]

    # 5. macOS and Linux command construction
    assert win_native.reveal_in_file_manager(photo_file, platform_override="darwin") is True
    assert calls[-1] == ["open", "-R", str(photo_file)]
    assert win_native.reveal_in_file_manager(photo_dir, platform_override="darwin") is True
    assert calls[-1] == ["open", str(photo_dir)]
    assert win_native.reveal_in_file_manager(photo_file, platform_override="linux") is True
    assert calls[-1] == ["xdg-open", str(photo_dir)]

    # 6. OSError from Popen returns False
    def failing_popen(args: list[str], *a, **kw):
        raise OSError("explorer not found")

    monkeypatch.setattr(win_native.subprocess, "Popen", failing_popen)
    assert win_native.reveal_in_file_manager(photo_file, platform_override="win32") is False
