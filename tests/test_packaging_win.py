"""Cross-platform tests for Windows PyInstaller packaging and frozen resource resolution (US-31)."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from photo_recycle import config, main as main_module
from photo_recycle.core import aircraft_focus

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_get_resource_dir_and_resolve_bundled_resource_source_and_frozen(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_dir = tmp_path / "app"
    meipass = app_dir / "_internal"
    (app_dir / "assets").mkdir(parents=True)
    (meipass / "assets").mkdir(parents=True)

    # Source mode (not frozen)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(config, "get_app_dir", lambda: app_dir)

    assert config.get_resource_dir() == app_dir
    source_icon = app_dir / "assets" / "icon.ico"
    source_icon.write_bytes(b"source-ico")
    assert config.resolve_bundled_resource("assets", "icon.ico") == source_icon

    # Frozen mode with _MEIPASS resource present -> prefers _MEIPASS
    frozen_icon = meipass / "assets" / "icon.ico"
    frozen_icon.write_bytes(b"frozen-ico")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)

    assert config.get_resource_dir() == meipass
    assert config.resolve_bundled_resource("assets", "icon.ico") == frozen_icon

    # Frozen mode with resource missing in _MEIPASS -> falls back to get_app_dir()
    app_only = app_dir / "assets" / "app_only.png"
    app_only.write_bytes(b"app-only")
    assert config.resolve_bundled_resource("assets", "app_only.png") == app_only

    # Neither exists -> returns primary candidate under _MEIPASS
    missing = config.resolve_bundled_resource("assets", "nonexistent.bin")
    assert missing == meipass / "assets" / "nonexistent.bin"

    # Frozen mode without _MEIPASS attribute -> falls back to get_app_dir()
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    assert config.get_resource_dir() == app_dir


def test_load_aircraft_prompt_embeddings_falls_back_to_meipass_when_frozen(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_npz = (
        REPO_ROOT
        / "src"
        / "photo_recycle"
        / "core"
        / "ai"
        / "aircraft_prompts_clip_vitb32.npz"
    )
    assert src_npz.is_file()

    meipass = tmp_path / "dist" / "PhotoRecycle" / "_internal"
    bundled_npz = meipass / "photo_recycle" / "core" / "ai" / "aircraft_prompts_clip_vitb32.npz"
    bundled_npz.parent.mkdir(parents=True)
    shutil.copy2(src_npz, bundled_npz)

    missing_source_npz = tmp_path / "does_not_exist" / "aircraft_prompts_clip_vitb32.npz"
    monkeypatch.setattr(aircraft_focus, "_DEFAULT_PROMPT_EMBEDDINGS_PATH", missing_source_npz)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)

    assert aircraft_focus.get_default_prompt_embeddings_path() == bundled_npz
    emb = aircraft_focus.load_aircraft_prompt_embeddings()
    assert emb.shape == (1, 6, 512)
    assert emb.dtype == np.float32
    assert np.all(np.isfinite(emb))
    norms = np.linalg.norm(emb[0], axis=-1)
    assert np.allclose(norms, 1.0, atol=1e-5)


def test_main_version_safe_when_stdout_is_none_and_uses_bundled_icon(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # --version must not raise when sys.stdout is None (Windows console=False)
    monkeypatch.setattr(sys, "stdout", None)
    assert main_module.main(["--version"]) == 0
    assert main_module.main(["-V"]) == 0

    # Verify icon lookup uses resolve_bundled_resource("assets", icon_name)
    resolved_calls: list[tuple[str, ...]] = []
    icon_file = tmp_path / "icon.ico"
    icon_file.write_bytes(b"fake-ico")
    captured_icons: list[str] = []

    def fake_resolve(*parts: str) -> Path:
        resolved_calls.append(parts)
        if parts == ("assets", "icon.ico"):
            return icon_file
        return tmp_path / "missing"

    class FakeApp:
        def __init__(self, _argv: list[str]) -> None:
            pass

        def setApplicationName(self, _name: str) -> None:
            pass

        def setApplicationVersion(self, _ver: str) -> None:
            pass

        def setStyle(self, _style: str) -> None:
            pass

        def setPalette(self, _palette: object) -> None:
            pass

        def setStyleSheet(self, _css: str) -> None:
            pass

        def setWindowIcon(self, icon: object) -> None:
            captured_icons.append(getattr(icon, "path", ""))

        def exec(self) -> int:
            return 0

        @staticmethod
        def setHighDpiScaleFactorRoundingPolicy(_policy: object) -> None:
            pass

    class FakeWindow:
        def show(self) -> None:
            pass

    monkeypatch.setattr(main_module, "resolve_bundled_resource", fake_resolve)
    monkeypatch.setattr(main_module, "QApplication", FakeApp)
    monkeypatch.setattr(main_module, "QIcon", lambda path: SimpleNamespace(path=path))
    monkeypatch.setattr(main_module, "MainWindow", FakeWindow)

    assert main_module.main([]) == 0
    assert resolved_calls == [("assets", "icon.ico")]
    assert captured_icons == [str(icon_file)]


def test_windows_pyinstaller_spec_declares_required_assets_and_excludes() -> None:
    spec_path = REPO_ROOT / "packaging" / "windows" / "photo_recycle.spec"
    assert spec_path.is_file()
    source = spec_path.read_text(encoding="utf-8")

    # Must be valid Python syntax
    ast.parse(source, filename=str(spec_path))

    # --onedir mode with GUI subsystem (no --onefile, no hardcoded contents_directory='.')
    assert "COLLECT(" in source
    assert "exclude_binaries=True" in source
    assert "console=False" in source
    assert 'name="PhotoRecycle"' in source
    assert "contents_directory" not in source

    # Required explicit bundled assets
    assert "icon.ico" in source
    assert "icon.png" in source
    assert "aircraft_prompts_clip_vitb32.npz" in source
    assert "photo_recycle/core/ai" in source

    # Native libraries / data collection hooks
    assert "collect_dynamic_libs" in source
    assert "collect_data_files" in source
    assert "collect_submodules" in source
    for pkg in ("rawpy", "pillow_heif", "onnxruntime", "cv2"):
        assert f'"{pkg}"' in source

    # Must filter out .onnx model files
    assert ".onnx" in source

    # Heavy unused modules & macOS-only frameworks excluded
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
        "objc",
        "Foundation",
        "Vision",
        "Quartz",
        "AppKit",
    ):
        assert f'"{excluded}"' in source


def test_build_windows_ps1_syntax_and_parameters() -> None:
    ps1_path = REPO_ROOT / "scripts" / "build_windows.ps1"
    assert ps1_path.is_file()
    text = ps1_path.read_text(encoding="utf-8")

    # Required parameters and strict error handling
    assert '$ErrorActionPreference = "Stop"' in text
    assert '[ValidateSet("cpu", "dml")]' in text
    assert "[string]$OrtBackend" in text
    assert "[switch]$SkipZip" in text
    assert "[switch]$SkipSmokeTest" in text

    # No bash command chaining operators outside comments
    code_lines = [
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    ]
    code_body = "\n".join(code_lines)
    assert re.search(r"&&|\|\|", code_body) is None

    # Key build workflow assertions
    assert "photo_recycle.spec" in text
    assert "uv run --frozen --python 3.12 --with pyinstaller" in text
    assert "build\\venv-dml" in text
    assert "onnxruntime-directml" in text
    assert "Start-Process" in text
    assert "-RedirectStandardOutput" in text
    assert "Compress-Archive" in text
    assert "*.onnx" in text
    assert "win64-portable.zip" in text
    assert "win64-dml-portable.zip" in text

    # On Windows, verify real PowerShell 5.1 parser reports zero syntax errors
    if sys.platform == "win32" and shutil.which("powershell"):
        escaped = str(ps1_path).replace("'", "''")
        ps_cmd = (
            "$tokens = $null; $errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{escaped}', [ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors -and $errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"PowerShell parse error: {proc.stderr or proc.stdout}"
