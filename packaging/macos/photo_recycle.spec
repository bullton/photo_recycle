# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 6.x --onedir + .app bundle specification for PhotoRecycle on macOS."""

from __future__ import annotations

import re
from pathlib import Path

from PyInstaller.building.datastruct import TOC
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

REPO_ROOT = Path(SPECPATH).resolve().parents[1]
ENTRY_SCRIPT = str(REPO_ROOT / "src" / "photo_recycle" / "main.py")
ICON_PATH = str(REPO_ROOT / "assets" / "icon.icns")


def _read_app_version() -> str:
    init_text = (REPO_ROOT / "src" / "photo_recycle" / "__init__.py").read_text(
        encoding="utf-8"
    )
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_text)
    if not match:
        raise RuntimeError("Could not parse __version__ from src/photo_recycle/__init__.py")
    return match.group(1)


def _is_onnx_entry(entry: tuple[object, ...]) -> bool:
    """Return True if a datas TOC/tuple entry references an .onnx model file."""
    return any(str(part).lower().endswith(".onnx") for part in entry[:2])


APP_VERSION = _read_app_version()

datas: list[tuple[str, str]] = [
    (str(REPO_ROOT / "assets" / "icon.png"), "assets"),
    (str(REPO_ROOT / "assets" / "icon.icns"), "assets"),
    (
        str(
            REPO_ROOT
            / "src"
            / "photo_recycle"
            / "core"
            / "ai"
            / "aircraft_prompts_clip_vitb32.npz"
        ),
        "photo_recycle/core/ai",
    ),
]

binaries: list[tuple[str, str]] = []

for _pkg in ("rawpy", "pillow_heif", "onnxruntime", "cv2"):
    binaries += collect_dynamic_libs(_pkg)
    datas += collect_data_files(_pkg)

# Never bundle any .onnx model weights or package test datasets (e.g. onnxruntime/datasets/*.onnx).
datas = [entry for entry in datas if not _is_onnx_entry(entry)]

hiddenimports: list[str] = [
    *collect_submodules("photo_recycle"),
    "pillow_heif",
    "rawpy",
    "exifread",
    "send2trash",
    "onnxruntime",
    "cv2",
    # macOS Apple Vision / PyObjC dynamic framework bindings
    *collect_submodules("objc"),
    *collect_submodules("CoreFoundation"),
    *collect_submodules("Foundation"),
    *collect_submodules("AppKit"),
    *collect_submodules("CoreML"),
    *collect_submodules("Quartz"),
    *collect_submodules("Vision"),
]

excludes: list[str] = [
    # Unused heavy stdlib / scientific / test packages
    "tkinter",
    "matplotlib",
    "scipy",
    "pytest",
    "_pytest",
    # Unused heavy PySide6 / Qt modules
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
]

a = Analysis(
    [ENTRY_SCRIPT],
    pathex=[str(REPO_ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# Guard against transitive PyInstaller hooks re-introducing any .onnx files.
a.datas = TOC([entry for entry in a.datas if not _is_onnx_entry(entry)])

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PhotoRecycle",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon=ICON_PATH,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PhotoRecycle",
)

app = BUNDLE(
    coll,
    name="PhotoRecycle.app",
    icon=ICON_PATH,
    bundle_identifier="com.bullton.photorecycle",
    version=APP_VERSION,
    info_plist={
        "CFBundleName": "PhotoRecycle",
        "CFBundleDisplayName": "PhotoRecycle",
        "CFBundleIdentifier": "com.bullton.photorecycle",
        "CFBundleVersion": APP_VERSION,
        "CFBundleShortVersionString": APP_VERSION,
        "NSHighResolutionCapable": True,
        "NSSupportsAutomaticGraphicsSwitching": True,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.photography",
        "NSAppleEventsUsageDescription": (
            "PhotoRecycle needs permission to reveal photos in Finder."
        ),
    },
)
