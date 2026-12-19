"""Unit tests for core/win_fs.py."""

from __future__ import annotations

import errno
import os
from pathlib import Path
import shutil
import stat
import time

import pytest

from photo_recycle.core import win_fs


def _make_winerror(winerror: int, msg: str = "transient", *, cls: type[OSError] = PermissionError) -> OSError:
    exc = cls(msg)
    exc.winerror = winerror  # type: ignore[attr-defined]
    return exc


def test_normalize_display_path_drive_root_unc_and_extended_prefix() -> None:
    assert (
        win_fs.normalize_display_path(r"\\?\UNC\nas\Photos\2025\a.jpg", platform_override="win32")
        == r"\\nas\Photos\2025\a.jpg"
    )
    assert (
        win_fs.normalize_display_path(r"\\?\d:\Photos\a.jpg", platform_override="win32")
        == r"D:\Photos\a.jpg"
    )
    assert (
        win_fs.normalize_display_path(r"d:/Photos//Sub/", platform_override="win32")
        == r"D:\Photos\Sub"
    )
    assert (
        win_fs.normalize_display_path("d:\\", platform_override="win32")
        == "D:\\"
    )
    assert (
        win_fs.normalize_display_path(r"\\?\d:" + "\\", platform_override="win32")
        == "D:\\"
    )
    assert (
        win_fs.normalize_display_path("/Users/demo//Photos/", platform_override="darwin")
        == os.path.normpath("/Users/demo//Photos/")
    )


def test_normalize_path_key_case_insensitivity() -> None:
    k1 = win_fs.normalize_path_key(r"d:/Photos/Trip/IMG_0001.JPG", platform_override="win32")
    k2 = win_fs.normalize_path_key(r"\\?\D:\photos\trip\img_0001.jpg", platform_override="win32")
    assert k1 == k2 == r"d:\photos\trip\img_0001.jpg"

    p1 = win_fs.normalize_path_key("/Photos/Trip/IMG.JPG", platform_override="darwin")
    p2 = win_fs.normalize_path_key("/Photos/trip/img.jpg", platform_override="darwin")
    assert p1 != p2


def test_to_fs_path_long_local_and_unc_paths() -> None:
    short_local = r"d:/Photos/short.jpg"
    assert (
        win_fs.to_fs_path(short_local, platform_override="win32")
        == r"D:\Photos\short.jpg"
    )

    rel_long = "a\\" * 130 + "b.jpg"
    assert len(rel_long) >= 240
    assert (
        win_fs.to_fs_path(rel_long, platform_override="win32")
        == win_fs.normalize_display_path(rel_long, platform_override="win32")
    )

    long_local = "d:\\" + ("nested\\" * 36) + "photo.jpg"
    assert len(long_local) >= 240
    assert (
        win_fs.to_fs_path(long_local, platform_override="win32")
        == "\\\\?\\" + win_fs.normalize_display_path(long_local, platform_override="win32")
    )

    long_unc = r"\\NAS\Share\\" + ("nested\\" * 36) + "photo.jpg"
    norm_unc = win_fs.normalize_display_path(long_unc, platform_override="win32")
    assert len(norm_unc) >= 240
    assert (
        win_fs.to_fs_path(long_unc, platform_override="win32")
        == "\\\\?\\UNC\\" + norm_unc[2:]
    )

    # POSIX returns original string unchanged
    posix_raw = "/tmp/a//b/c.jpg"
    assert win_fs.to_fs_path(posix_raw, platform_override="darwin") == posix_raw


def test_to_shell_path_strips_extended_prefixes() -> None:
    assert (
        win_fs.to_shell_path(r"\\?\UNC\NAS\Share\a.jpg", platform_override="win32")
        == r"\\NAS\Share\a.jpg"
    )
    assert (
        win_fs.to_shell_path(r"\\?\d:/Photos/a.jpg", platform_override="win32")
        == r"D:\Photos\a.jpg"
    )


def test_unlink_safe_readonly_and_transient_retry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = tmp_path / "locked.jpg"
    target.write_bytes(b"data")

    calls = {"unlink": 0, "chmod": 0, "sleep": 0}
    chmod_modes: list[int] = []

    def fake_unlink(p: str) -> None:
        calls["unlink"] += 1
        if calls["unlink"] <= 2:
            raise _make_winerror(32, "sharing violation", cls=PermissionError)

    def fake_chmod(p: str, mode: int) -> None:
        calls["chmod"] += 1
        chmod_modes.append(mode)

    def fake_sleep(sec: float) -> None:
        calls["sleep"] += 1

    monkeypatch.setattr(os, "unlink", fake_unlink)
    monkeypatch.setattr(os, "chmod", fake_chmod)
    monkeypatch.setattr(time, "sleep", fake_sleep)

    win_fs.unlink_safe(target, retries=4, base_delay_sec=0.01)
    assert calls["unlink"] == 3
    assert calls["chmod"] == 1
    assert chmod_modes == [stat.S_IWRITE | stat.S_IREAD]
    assert calls["sleep"] == 2

    # FileNotFoundError must raise immediately with zero retries
    fnf_calls = {"unlink": 0}

    def fake_unlink_fnf(p: str) -> None:
        fnf_calls["unlink"] += 1
        raise FileNotFoundError(p)

    monkeypatch.setattr(os, "unlink", fake_unlink_fnf)
    with pytest.raises(FileNotFoundError):
        win_fs.unlink_safe(tmp_path / "missing.jpg", retries=4, base_delay_sec=0.01)
    assert fnf_calls["unlink"] == 1

    # Retries exhausted must re-raise last OSError
    def fake_unlink_always_locked(p: str) -> None:
        raise _make_winerror(33, "lock violation", cls=PermissionError)

    monkeypatch.setattr(os, "unlink", fake_unlink_always_locked)
    with pytest.raises(PermissionError) as exc_info:
        win_fs.unlink_safe(target, retries=2, base_delay_sec=0.01)
    assert getattr(exc_info.value, "winerror", None) == 33


def test_atomic_replace_safe_retries_and_succeeds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    src = tmp_path / "src.tmp"
    dst = tmp_path / "dst.jpg"
    src.write_bytes(b"hello")

    calls = {"replace": 0, "sleep": 0}

    def fake_replace(s: str, d: str) -> None:
        calls["replace"] += 1
        if calls["replace"] <= 2:
            raise _make_winerror(5, "access denied", cls=PermissionError)

    def fake_sleep(sec: float) -> None:
        calls["sleep"] += 1

    monkeypatch.setattr(os, "replace", fake_replace)
    monkeypatch.setattr(time, "sleep", fake_sleep)

    win_fs.atomic_replace_safe(src, dst, retries=4, base_delay_sec=0.01)
    assert calls["replace"] == 3
    assert calls["sleep"] == 2

    # FileNotFoundError must raise immediately with zero retries
    fnf_calls = {"replace": 0}

    def fake_replace_fnf(s: str, d: str) -> None:
        fnf_calls["replace"] += 1
        raise FileNotFoundError(s)

    monkeypatch.setattr(os, "replace", fake_replace_fnf)
    with pytest.raises(FileNotFoundError):
        win_fs.atomic_replace_safe(src, dst, retries=4, base_delay_sec=0.01)
    assert fnf_calls["replace"] == 1

    # EXDEV / winerror 17 falls back to shutil.move
    moved: list[tuple[str, str]] = []

    def fake_replace_exdev(s: str, d: str) -> None:
        exc = OSError(errno.EXDEV, "cross-device link")
        exc.winerror = 17  # type: ignore[attr-defined]
        raise exc

    def fake_move(s: str, d: str) -> str:
        moved.append((s, d))
        return d

    monkeypatch.setattr(os, "replace", fake_replace_exdev)
    monkeypatch.setattr(shutil, "move", fake_move)
    win_fs.atomic_replace_safe(src, dst, retries=4, base_delay_sec=0.01)
    assert len(moved) == 1

    # Retries exhausted must re-raise last OSError
    assert win_fs.is_retryable_fs_error(_make_winerror(5))
    assert win_fs.is_retryable_fs_error(_make_winerror(32))
    assert win_fs.is_retryable_fs_error(_make_winerror(33))
    assert not win_fs.is_retryable_fs_error(_make_winerror(17))

    def fake_replace_always_denied(s: str, d: str) -> None:
        raise _make_winerror(5, "still locked", cls=PermissionError)

    monkeypatch.setattr(os, "replace", fake_replace_always_denied)
    with pytest.raises(PermissionError) as exc_info:
        win_fs.atomic_replace_safe(src, dst, retries=2, base_delay_sec=0.01)
    assert getattr(exc_info.value, "winerror", None) == 5
