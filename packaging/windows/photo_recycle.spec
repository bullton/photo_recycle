# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 6.x --onedir specification for PhotoRecycle on Windows."""

from __future__ import annotations

from pathlib import Path

from PyInstaller.building.datastruct import TOC
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

REPO_ROOT = Path(SPECPATH).resolve().parents[1]
ENTRY_SCRIPT = str(REPO_ROOT / "src" / "photo_recycle" / "main.py")
ICON_PATH = str(REPO_ROOT / "assets" / "icon.ico")


def _is_onnx_entry(entry: tuple[object, ...]) -> bool:
    """Return True if a datas TOC/tuple entry references an .onnx model file."""
    return any(str(part).lower().endswith(".onnx") for part in entry[:2])


datas: list[tuple[str, str]] = [
    (str(REPO_ROOT / "assets" / "icon.ico"), "assets"),
    (str(REPO_ROOT / "assets" / "icon.png"), "assets"),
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
]

excludes: list[str] = [
    # Unused heavy stdlib / scientific packages
    "tkinter",
    "matplotlib",
    "scipy",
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
    # macOS-only frameworks
    "objc",
    "Foundation",
    "Vision",
    "Quartz",
    "AppKit",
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
