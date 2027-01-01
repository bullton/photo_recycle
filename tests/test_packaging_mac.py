"""Cross-platform tests for macOS .app / .dmg PyInstaller packaging and frozen bundle paths."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from photo_recycle import config

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_macos_app_bundle_frozen_uses_application_support_data_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_exe = tmp_path / "Applications" / "PhotoRecycle.app" / "Contents" / "MacOS" / "PhotoRecycle"
    app_exe.parent.mkdir(parents=True)
    app_exe.write_bytes(b"")

    app_support = tmp_path / "Library" / "Application Support" / "PhotoRecycle"
    env_override = tmp_path / "CustomCache"
    migrated: list[Path] = []

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app_exe))
    monkeypatch.setattr(config, "_macos_app_support_dir", lambda: app_support)
    monkeypatch.setattr(config, "_migrate_legacy_cache_once", lambda p: migrated.append(p))
    monkeypatch.delenv("PHOTO_RECYCLE_CACHE_DIR", raising=False)

    assert config._is_macos_app_bundle_frozen() is True
    chosen = config.get_cache_dir()
    assert chosen == app_support / "data"
    assert chosen.is_dir()
    assert migrated == [app_support / "data"]
    # Must NEVER create a data/ directory inside .app/Contents/MacOS
    assert not (app_exe.parent / "data").exists()

    # Env override still takes highest priority
    monkeypatch.setenv("PHOTO_RECYCLE_CACHE_DIR", str(env_override))
    assert config.get_cache_dir() == env_override
    assert env_override.is_dir()

    # Plain executable outside a .app bundle does NOT trigger macOS bundle mode
    plain_exe = tmp_path / "opt" / "PhotoRecycle" / "PhotoRecycle"
    plain_exe.parent.mkdir(parents=True)
    plain_exe.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(plain_exe))
    assert config._is_macos_app_bundle_frozen() is False

    # Non-macOS platforms never trigger macOS bundle mode
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(app_exe))
    assert config._is_macos_app_bundle_frozen() is False


def test_macos_pyinstaller_spec_declares_bundle_assets_vision_and_excludes() -> None:
    spec_path = REPO_ROOT / "packaging" / "macos" / "photo_recycle.spec"
    assert spec_path.is_file()
    source = spec_path.read_text(encoding="utf-8")

    # Must be valid Python syntax
    ast.parse(source, filename=str(spec_path))

    # --onedir + .app BUNDLE mode with GUI subsystem
    assert "COLLECT(" in source
    assert "BUNDLE(" in source
    assert "exclude_binaries=True" in source
    assert "console=False" in source
    assert 'name="PhotoRecycle.app"' in source
    assert "CFBundleIdentifier" in source
    assert "CFBundleShortVersionString" in source
    assert "NSHighResolutionCapable" in source
    assert "LSMinimumSystemVersion" in source

    # Required bundled assets
    assert "icon.icns" in source
    assert "icon.png" in source
    assert "aircraft_prompts_clip_vitb32.npz" in source
    assert "photo_recycle/core/ai" in source

    # Native libraries + macOS Apple Vision PyObjC bindings
    assert "collect_dynamic_libs" in source
    assert "collect_data_files" in source
    assert "collect_submodules" in source
    for pkg in (
        "rawpy",
        "pillow_heif",
        "onnxruntime",
        "cv2",
        "objc",
        "CoreFoundation",
        "Foundation",
        "AppKit",
        "CoreML",
        "Quartz",
        "Vision",
    ):
        assert f'"{pkg}"' in source

    # Must filter out .onnx model weights
    assert ".onnx" in source

    # Heavy unused modules excluded
    for excluded in (
        "tkinter",
        "matplotlib",
        "scipy",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQml",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtCharts",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtDesigner",
        "PySide6.QtTest",
        "PySide6.QtBluetooth",
        "PySide6.QtSql",
    ):
        assert f'"{excluded}"' in source


def test_build_macos_sh_syntax_and_workflow() -> None:
    sh_path = REPO_ROOT / "scripts" / "build_macos.sh"
    assert sh_path.is_file()
    text = sh_path.read_text(encoding="utf-8")

    assert "set -euo pipefail" in text
    assert "--skip-dmg" in text
    assert "--skip-smoke-test" in text
    assert "--sign-identity" in text
    assert "photo_recycle.spec" in text
    assert "codesign --force --deep" in text
    assert "codesign --verify --deep --strict" in text
    assert "hdiutil create" in text
    assert "ditto" in text
    assert "/Applications" in text
    assert "*.onnx" in text
    assert "macos-${ARCH}.dmg" in text

    if sys.platform != "win32" and shutil.which("bash"):
        proc = subprocess.run(
            ["bash", "-n", str(sh_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"bash syntax error: {proc.stderr or proc.stdout}"


def test_macos_icns_asset_valid() -> None:
    icns_path = REPO_ROOT / "assets" / "icon.icns"
    assert icns_path.is_file()
    header = icns_path.read_bytes()[:4]
    assert header == b"icns"
