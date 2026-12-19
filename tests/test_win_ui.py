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


def test_dark_stylesheet_uses_windows_fonts_and_no_apple_system() -> None:
    from photo_recycle.ui.theme import (
        DARK_STYLESHEET,
        build_dark_stylesheet,
        format_bytes,
        get_ui_font_family,
    )

    assert '"Microsoft YaHei UI"' in get_ui_font_family(platform_override="win32")
    assert '"PingFang SC"' in get_ui_font_family(platform_override="darwin")
    assert '"Noto Sans CJK SC"' in get_ui_font_family(platform_override="linux")

    win_qss = build_dark_stylesheet(platform_override="win32")
    mac_qss = build_dark_stylesheet(platform_override="darwin")
    linux_qss = build_dark_stylesheet(platform_override="linux")

    assert '"Microsoft YaHei UI"' in win_qss
    assert '"PingFang SC"' in mac_qss
    assert '"Noto Sans CJK SC"' in linux_qss

    for qss in (win_qss, mac_qss, linux_qss, DARK_STYLESHEET):
        assert "-apple-system" not in qss
        assert "BlinkMacSystemFont" not in qss

    for selector in (
        "QToolTip",
        "QComboBox QAbstractItemView",
        "QHeaderView::section",
        "QTableWidget",
        "QCheckBox::indicator",
        "QRadioButton::indicator",
        "QScrollBar:horizontal",
        "PrimaryBtn",
        "DangerBtn",
        "KeepBtn",
        "PhotoGridView",
        "FolderTreeWidget",
        "FilterBar",
        "InspectorPanel",
        "InspectorTabs",
    ):
        assert selector in win_qss, f"Missing selector in QSS: {selector}"

    assert format_bytes(1024) == "1.0 KB"


def test_dark_palette_and_fusion_style_applied(qapp) -> None:
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QStyleFactory

    from photo_recycle import main as app_main
    from photo_recycle.ui.theme import build_dark_palette

    palette = build_dark_palette()
    assert palette.color(QPalette.ColorRole.Window).name().upper() == "#1E1E1E"
    assert palette.color(QPalette.ColorRole.WindowText).name().upper() == "#E0E0E0"
    assert palette.color(QPalette.ColorRole.Base).name().upper() == "#1B1B1D"
    assert palette.color(QPalette.ColorRole.AlternateBase).name().upper() == "#252526"
    assert palette.color(QPalette.ColorRole.ToolTipBase).name().upper() == "#2B2B30"
    assert palette.color(QPalette.ColorRole.ToolTipText).name().upper() == "#ECECF0"
    assert palette.color(QPalette.ColorRole.Text).name().upper() == "#E0E0E0"
    assert palette.color(QPalette.ColorRole.Button).name().upper() == "#323236"
    assert palette.color(QPalette.ColorRole.ButtonText).name().upper() == "#E8E8E8"
    assert palette.color(QPalette.ColorRole.Highlight).name().upper() == "#0E639C"
    assert palette.color(QPalette.ColorRole.HighlightedText).name().upper() == "#FFFFFF"

    # Verify Fusion style can be instantiated locally without mutating global qapp style/palette
    prev_style = qapp.style().objectName()
    fusion = QStyleFactory.create("Fusion")
    assert fusion is not None
    assert fusion.objectName().lower() == "fusion"
    assert qapp.style().objectName() == prev_style

    # Verify main.py guards: PassThrough under win32 before QApplication(), Fusion under != darwin
    main_source = Path(app_main.__file__).read_text(encoding="utf-8")
    tree = ast.parse(main_source, filename=str(app_main.__file__))
    main_fn = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    assert main_source.index("PassThrough") < main_source.index("QApplication(sys.argv)")

    win32_if_blocks = [
        node
        for node in ast.walk(main_fn)
        if isinstance(node, ast.If)
        and "win32" in ast.unparse(node.test)
        and "PassThrough" in ast.unparse(node)
    ]
    assert win32_if_blocks, "PassThrough must be guarded by if sys.platform == 'win32':"

    non_darwin_if_blocks = [
        node
        for node in ast.walk(main_fn)
        if isinstance(node, ast.If)
        and "darwin" in ast.unparse(node.test)
        and "!=" in ast.unparse(node.test)
        and "Fusion" in ast.unparse(node)
        and "build_dark_palette" in ast.unparse(node)
    ]
    assert non_darwin_if_blocks, "Fusion + build_dark_palette must be guarded by if sys.platform != 'darwin':"
