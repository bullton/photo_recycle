"""Cross-platform Windows compatibility tests (runnable on macOS/Linux/Windows)."""

from __future__ import annotations

import os
import shutil
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from photo_recycle.core.deleter import _unlink_safe
from photo_recycle.core.formats import (
    _default_win_fs_name,
    detect_volume_info,
    discover_directory_assets,
    is_ignored_entry,
)
from photo_recycle.core.win_fs import to_fs_path
from photo_recycle.storage.portable_index import _from_rel_posix, _to_rel_posix


def test_windows_volume_detection_unc_mapped_and_local() -> None:
    # 1. UNC network share
    v_unc = detect_volume_info(
        Path(r"\\NAS\Photos\非航拍\2025"),
        platform_override="win32",
    )
    assert v_unc.is_network is True
    assert v_unc.supports_trash is False
    assert v_unc.fs_type == "smb"
    assert v_unc.recommended_workers == 3

    # 2. Mapped network drive letter (DRIVE_REMOTE == 4)
    v_mapped = detect_volume_info(
        Path(r"Z:\图片归档\非航拍"),
        platform_override="win32",
        win_drive_type_fn=lambda root: 4 if root.upper().startswith("Z:") else 3,
    )
    assert v_mapped.is_network is True
    assert v_mapped.supports_trash is False
    assert v_mapped.fs_type == "smb"
    assert v_mapped.recommended_workers == 3

    # 3. Local fixed drive (DRIVE_FIXED == 3)
    v_local = detect_volume_info(
        Path(r"D:\Photos"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 3,
    )
    assert v_local.is_network is False
    assert v_local.supports_trash is True
    assert v_local.fs_type == "ntfs"
    assert v_local.recommended_workers >= 2


def test_unlink_safe_removes_readonly_file(tmp_path: Path) -> None:
    f = tmp_path / "readonly.dng"
    f.write_bytes(b"data")
    os.chmod(f, stat.S_IREAD)
    assert f.exists()
    _unlink_safe(f)
    assert not f.exists()


def test_portable_index_relative_paths_have_no_backslash_leaks(tmp_path: Path) -> None:
    root = tmp_path / "非航拍"
    sub = root / "20241116_珠海航展"
    sub.mkdir(parents=True)
    photo = sub / "IMG_0001.CR3"
    photo.write_bytes(b"raw")

    rel = _to_rel_posix(str(photo), str(root.resolve()))
    assert rel == "20241116_珠海航展/IMG_0001.CR3"
    assert "\\" not in rel

    mapped = _from_rel_posix(rel, root.resolve())
    assert mapped == photo.resolve()

    # Reject path traversal
    assert _from_rel_posix("../escape.jpg", root.resolve()) is None


def test_windows_removable_drive_disables_trash_and_detects_exfat() -> None:
    v_sd = detect_volume_info(
        Path(r"E:\DCIM\100CANON"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 2,  # DRIVE_REMOVABLE
        win_fs_name_fn=lambda _root: "exFAT",
    )
    assert v_sd.mount_point == "E:"
    assert v_sd.is_network is False
    assert v_sd.supports_trash is False
    assert v_sd.fs_type == "exfat"
    assert 2 <= v_sd.recommended_workers <= 4

    v_sd_fallback = detect_volume_info(
        Path(r"F:\DCIM"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 2,
        win_fs_name_fn=lambda _root: "",
    )
    assert v_sd_fallback.fs_type == "exfat"
    assert v_sd_fallback.supports_trash is False

    v_cd = detect_volume_info(
        Path(r"G:\Archive"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 5,  # DRIVE_CDROM
    )
    assert v_cd.is_network is False
    assert v_cd.supports_trash is False
    assert v_cd.fs_type == "cdfs"
    assert v_cd.recommended_workers == 2


def test_windows_system_and_nas_dirs_are_ignored() -> None:
    ignored_names = [
        "$RECYCLE.BIN",
        "$recycle.bin",
        "System Volume Information",
        "system volume information",
        "$WinREAgent",
        "$SysReset",
        "Config.Msi",
        "Recovery",
        "RECYCLER",
        "@eaDir",
        "@EADIR",
        "#recycle",
        "#RECYCLE",
        "#snapshot",
        "#SNAPSHOT",
        "_photorecycle_trash",
        "_PhotoRecycle_Trash",
        "_PhotoRecycle_Data",
        "_photorecycle_data",
    ]
    for name in ignored_names:
        assert is_ignored_entry(name) is True, f"Expected {name!r} to be ignored"

    assert is_ignored_entry("IMG_0001.CR3") is False
    assert is_ignored_entry("2025_Trip") is False


def test_windows_volume_detection_handles_extended_unc_prefix() -> None:
    v_ext_unc = detect_volume_info(
        Path(r"\\?\UNC\NAS\Photos\2025"),
        platform_override="win32",
    )
    assert v_ext_unc.is_network is True
    assert v_ext_unc.supports_trash is False
    assert v_ext_unc.fs_type == "smb"
    assert v_ext_unc.recommended_workers == 3
    assert v_ext_unc.mount_point == r"\\NAS\Photos"

    v_ext_local = detect_volume_info(
        Path(r"\\?\d:\Photos\2025"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 3,  # DRIVE_FIXED
        win_fs_name_fn=lambda _root: "NTFS",
    )
    assert v_ext_local.is_network is False
    assert v_ext_local.supports_trash is True
    assert v_ext_local.fs_type == "ntfs"
    assert v_ext_local.mount_point == "D:"


def test_discover_directory_assets_strips_extended_prefix_and_long_paths(tmp_path: Path) -> None:
    def _assert_no_extended_prefix(scan_target: Path) -> None:
        assets, subdirs = discover_directory_assets(scan_target)
        assert len(assets) == 2
        assert [sd.name for sd in subdirs] == ["child"]
        for asset in assets:
            assert not asset.path.startswith("\\\\?\\")
            assert not asset.dir_path.startswith("\\\\?\\")
            assert not asset.paired_path.startswith("\\\\?\\")
            assert all(not s.startswith("\\\\?\\") for s in asset.sidecars)
        for sd in subdirs:
            assert not str(sd).startswith("\\\\?\\")

    # 1. Standard dir (with extended \\?\ prefix when running on Windows)
    shoot = tmp_path / "shoot_ext"
    shoot.mkdir()
    (shoot / "IMG_0001.CR3").write_bytes(b"RAW")
    (shoot / "IMG_0001.JPG").write_bytes(b"JPG")
    (shoot / "IMG_0001.xmp").write_text("<xmp/>", encoding="utf-8")
    (shoot / "child").mkdir()
    (shoot / "$RECYCLE.BIN").mkdir()
    (shoot / "@eaDir").mkdir()
    (shoot / "#recycle").mkdir()

    target = Path(f"\\\\?\\{shoot}") if sys.platform == "win32" else shoot
    _assert_no_extended_prefix(target)

    # 2. Real >= 240-char long path on Windows
    if sys.platform == "win32":
        long_base = tmp_path / ("a" * 50)
        long_dir = long_base
        while len(str(long_dir)) < 250:
            long_dir = long_dir / ("b" * 50)
        fs_long_dir = to_fs_path(long_dir)
        try:
            os.makedirs(fs_long_dir, exist_ok=True)
            os.makedirs(to_fs_path(long_dir / "child"), exist_ok=True)
            os.makedirs(to_fs_path(long_dir / "#snapshot"), exist_ok=True)
            for fname, payload in [
                ("IMG_0002.CR3", b"RAW"),
                ("IMG_0002.JPG", b"JPG"),
                ("IMG_0002.xmp", b"<xmp/>"),
            ]:
                with open(to_fs_path(long_dir / fname), "wb") as fp:
                    fp.write(payload)

            assert len(str(long_dir)) >= 240
            _assert_no_extended_prefix(long_dir)
        finally:
            shutil.rmtree(to_fs_path(long_base), ignore_errors=True)


def test_windows_fixed_drive_custom_fs_and_default_failure_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Custom filesystem name on DRIVE_FIXED (3) is lowercased and keeps trash enabled
    v_refs = detect_volume_info(
        Path(r"H:\Archive"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 3,  # DRIVE_FIXED
        win_fs_name_fn=lambda _root: "ReFS",
    )
    assert v_refs.mount_point == "H:"
    assert v_refs.is_network is False
    assert v_refs.supports_trash is True
    assert v_refs.fs_type == "refs"

    # Simulate GetVolumeInformationW failure -> _default_win_fs_name returns ""
    fake_kernel32 = SimpleNamespace(GetVolumeInformationW=lambda *_args: 0)
    fake_ctypes = SimpleNamespace(
        create_unicode_buffer=lambda _n: SimpleNamespace(value=""),
        c_wchar_p=lambda s: s,
        windll=SimpleNamespace(kernel32=fake_kernel32),
    )
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    assert _default_win_fs_name("E:\\") == ""

    v_rem_fail = detect_volume_info(
        Path(r"E:\DCIM"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 2,  # DRIVE_REMOVABLE using default fs callback
    )
    assert v_rem_fail.fs_type == "exfat"
    assert v_rem_fail.supports_trash is False

    v_fix_fail = detect_volume_info(
        Path(r"D:\Photos"),
        platform_override="win32",
        win_drive_type_fn=lambda _root: 3,  # DRIVE_FIXED using default fs callback
    )
    assert v_fix_fail.fs_type == "ntfs"
    assert v_fix_fail.supports_trash is True
