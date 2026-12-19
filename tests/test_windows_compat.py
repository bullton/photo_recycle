"""Cross-platform Windows compatibility tests (runnable on macOS/Linux/Windows)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from photo_recycle.core.deleter import _unlink_safe
from photo_recycle.core.formats import detect_volume_info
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
