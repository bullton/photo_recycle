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


def test_send2trash_safe_strips_extended_prefix_before_calling_send2trash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import photo_recycle.core.deleter as deleter_mod

    received: list[str | list[str]] = []
    monkeypatch.setattr(deleter_mod, "send2trash", lambda p: received.append(p))

    if sys.platform == "win32":
        deleter_mod._send2trash_safe(r"\\?\d:\Photos/2025\IMG_0001.CR3")
        deleter_mod._send2trash_safe(
            [
                r"\\?\UNC\nas\share\IMG_0002.JPG",
                r"\\?\E:\DCIM/100CANON/IMG_0003.CR3",
            ]
        )
        assert received == [
            r"D:\Photos\2025\IMG_0001.CR3",
            [
                r"\\nas\share\IMG_0002.JPG",
                r"E:\DCIM\100CANON\IMG_0003.CR3",
            ],
        ]
    else:
        deleter_mod._send2trash_safe("/Volumes/Photos/IMG_0001.CR3")
        assert received == ["/Volumes/Photos/IMG_0001.CR3"]


def test_decode_raw_long_or_unicode_path_uses_file_object_on_windows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import numpy as np

    import photo_recycle.core.decoder as decoder_mod
    from photo_recycle.models.types import ExifInfo

    real_platform = sys.platform
    seen_args: list[object] = []

    class _FakeRawCtx:
        def __enter__(self) -> _FakeRawCtx:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    def _fake_imread(arg: object) -> _FakeRawCtx:
        seen_args.append(arg)
        return _FakeRawCtx()

    monkeypatch.setattr(decoder_mod.sys, "platform", "win32")
    if real_platform != "win32":
        monkeypatch.setattr(
            decoder_mod,
            "to_fs_path",
            lambda p, **_kw: to_fs_path(p, platform_override=real_platform),
        )
    monkeypatch.setattr(decoder_mod.rawpy, "imread", _fake_imread)
    monkeypatch.setattr(
        decoder_mod,
        "_decode_raw_opened",
        lambda *_args, **_kwargs: (np.zeros((2, 2, 3), dtype=np.uint8), 2, 2),
    )

    exif = ExifInfo(capture_ts=0.0)

    # 1. Unicode (non-ASCII) path
    unicode_file = tmp_path / "中文照片.CR3"
    unicode_file.write_bytes(b"FAKE_RAW")
    decoder_mod._decode_raw(unicode_file, max_dim=None, full_res=False, exif=exif)
    assert len(seen_args) == 1
    assert not isinstance(seen_args[0], (str, Path))
    assert hasattr(seen_args[0], "read")

    # 2. Long ASCII path (>= 240 chars)
    long_base = tmp_path / ("a" * 50)
    long_dir = long_base
    while len(str(long_dir / "IMG_LONG.CR3")) < 250:
        long_dir = long_dir / ("b" * 50)
    long_file = long_dir / "IMG_LONG.CR3"
    fs_long_dir = to_fs_path(long_dir, platform_override=real_platform)
    try:
        os.makedirs(fs_long_dir, exist_ok=True)
        with open(to_fs_path(long_file, platform_override=real_platform), "wb") as fp:
            fp.write(b"FAKE_RAW_LONG")
        assert len(str(long_file)) >= 240
        decoder_mod._decode_raw(long_file, max_dim=None, full_res=False, exif=exif)
        assert len(seen_args) == 2
        assert not isinstance(seen_args[1], (str, Path))
        assert hasattr(seen_args[1], "read")
    finally:
        shutil.rmtree(to_fs_path(long_base, platform_override=real_platform), ignore_errors=True)


def test_send2trash_safe_com_pairing_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    import photo_recycle.core.deleter as deleter_mod

    monkeypatch.setattr(deleter_mod.sys, "platform", "win32")
    monkeypatch.setattr(deleter_mod, "to_shell_path", lambda p: str(p))
    monkeypatch.setattr(deleter_mod, "send2trash", lambda _p: None)

    for hr_val, expect_uninit in [
        (0, 1),             # S_OK
        (1, 1),             # S_FALSE
        (-2147417850, 0),   # RPC_E_CHANGED_MODE (signed)
        (0x80010106, 0),    # RPC_E_CHANGED_MODE (unsigned 32-bit)
    ]:
        events: list[str] = []

        def _fake_co_init(_reserved: object, mode: int, _hr: int = hr_val) -> int:
            assert mode == 0x2  # COINIT_APARTMENTTHREADED
            events.append("init")
            return _hr

        def _fake_co_uninit() -> None:
            events.append("uninit")

        fake_ctypes = SimpleNamespace(
            c_int32=ctypes.c_int32,
            windll=SimpleNamespace(
                ole32=SimpleNamespace(
                    CoInitializeEx=_fake_co_init,
                    CoUninitialize=_fake_co_uninit,
                )
            ),
        )
        monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
        deleter_mod._send2trash_safe("IMG_0001.CR3")
        assert events.count("init") == 1
        assert events.count("uninit") == expect_uninit


def test_thumb_cache_save_uses_atomic_replace_safe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import numpy as np

    import photo_recycle.storage.thumb_cache as thumb_mod
    from photo_recycle.core.win_fs import atomic_replace_safe as real_atomic_replace

    calls: list[tuple[str, Path]] = []

    def _spy_atomic_replace(src: str | Path, dst: str | Path, **kwargs: object) -> None:
        calls.append((str(src), Path(dst)))
        real_atomic_replace(src, dst, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(thumb_mod, "atomic_replace_safe", _spy_atomic_replace)

    cache = thumb_mod.ThumbCache(cache_dir=tmp_path)
    rgb = np.zeros((16, 16, 3), dtype=np.uint8)
    key = cache.make_key("D:/Photos/IMG_0001.JPG", 12345, 6789)
    dest = cache.save_rgb(key, rgb)

    assert dest.is_file()
    assert len(calls) == 1
    assert calls[0][1] == dest


def test_config_cache_dir_falls_back_when_app_dir_readonly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import photo_recycle.config as config_mod

    app_dir = tmp_path / "ProgramFiles" / "PhotoRecycle"
    legacy_dir = tmp_path / "LocalAppData" / "PhotoRecycle"
    env_override_dir = tmp_path / "EnvCache"

    monkeypatch.setattr(config_mod, "get_app_dir", lambda: app_dir)
    monkeypatch.setattr(config_mod, "_legacy_user_cache_dir", lambda: legacy_dir)
    monkeypatch.delenv("PHOTO_RECYCLE_CACHE_DIR", raising=False)

    migrated_calls: list[Path] = []
    monkeypatch.setattr(config_mod, "_migrate_legacy_cache_once", lambda p: migrated_calls.append(p))

    real_write_bytes = Path.write_bytes

    def _deny_app_data_write(self: Path, data: bytes) -> int:
        if self.parent == app_dir / "data":
            raise PermissionError("Read-only installation directory")
        return real_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", _deny_app_data_write)

    assert config_mod._is_dir_writable(app_dir / "data") is False
    assert not list((app_dir / "data").glob(".write_test_*"))

    fallback = config_mod.get_cache_dir()
    assert fallback == legacy_dir / "data"
    assert fallback.is_dir()
    assert migrated_calls == []

    # Env override still has highest priority
    monkeypatch.setenv("PHOTO_RECYCLE_CACHE_DIR", str(env_override_dir))
    chosen = config_mod.get_cache_dir()
    assert chosen == env_override_dir
    assert chosen.is_dir()


def test_portable_index_rel_posix_handles_windows_drive_case_mismatch() -> None:
    assert (
        _to_rel_posix(r"d:\Photos\Sub\IMG_01.CR3", r"D:\Photos", platform_override="win32")
        == "Sub/IMG_01.CR3"
    )
    assert (
        _to_rel_posix(r"d:\Photos\Sub\a.jpg", r"D:\photos", platform_override="win32")
        == "Sub/a.jpg"
    )
    assert (
        _to_rel_posix(r"d:\Sub\a.jpg", "D:\\", platform_override="win32")
        == "Sub/a.jpg"
    )
    assert _to_rel_posix(r"d:\Photos", r"D:\Photos", platform_override="win32") == ""
    assert _to_rel_posix(r"D:\Photos2\a.jpg", r"D:\Photos", platform_override="win32") is None
    assert _to_rel_posix(r"C:\Photos\a.jpg", r"D:\Photos", platform_override="win32") is None
    assert (
        _to_rel_posix("/Volumes/Photos/a.jpg", "/Volumes/photos", platform_override="darwin")
        is None
    )
    assert _to_rel_posix("/a/b.jpg", "/", platform_override="posix") == "a/b.jpg"


def test_database_dir_scope_clause_windows_drive_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import photo_recycle.storage.database as db_mod
    from photo_recycle.core.win_fs import normalize_display_path as real_norm

    if sys.platform == "win32":
        sql, params = db_mod._dir_scope_clause("", ["d:\\", "D:\\"], include_subdirs=True)
        assert sql == "(dir_path = ? OR dir_path LIKE ? ESCAPE '\\')"
        assert params == ["D:\\", "D:\\\\%"]
    else:
        sql_posix, params_posix = db_mod._dir_scope_clause("", "/", include_subdirs=True)
        assert sql_posix == "(dir_path = ? OR dir_path LIKE ? ESCAPE '\\')"
        assert params_posix == ["/", "/%"]

        class _FakePath:
            def __init__(self, raw: str) -> None:
                self._raw = raw

            def expanduser(self) -> _FakePath:
                return self

            def resolve(self) -> str:
                return self._raw

        monkeypatch.setattr(db_mod, "Path", _FakePath)
        monkeypatch.setattr(db_mod.os, "sep", "\\")
        monkeypatch.setattr(
            db_mod,
            "normalize_display_path",
            lambda p, **_kw: real_norm(p, platform_override="win32"),
        )
        sql, params = db_mod._dir_scope_clause("", ["d:\\", "D:\\"], include_subdirs=True)
        assert sql == "(dir_path = ? OR dir_path LIKE ? ESCAPE '\\')"
        assert params == ["D:\\", "D:\\\\%"]
