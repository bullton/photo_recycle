"""Format recognition, XMP sidecar discovery, RAW+JPG pairing, and SMB volume detection."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from photo_recycle.config import (
    ALL_IMAGE_EXTENSIONS,
    PORTABLE_DATA_DIR_NAME,
    QUARANTINE_DIR_NAME,
    RAW_EXTENSIONS,
    SIDECAR_EXTENSIONS,
)
from photo_recycle.core.win_fs import normalize_display_path, to_fs_path
from photo_recycle.models.types import VolumeInfo

NETWORK_FS_TYPES: frozenset[str] = frozenset(
    {"smbfs", "afpfs", "nfs", "cifs", "webdav", "fuse.sshfs", "smb"}
)

_IGNORED_FILENAMES: frozenset[str] = frozenset(
    {
        ".ds_store",
        "thumbs.db",
        "desktop.ini",
        "$recycle.bin",
        "system volume information",
        "$winreagent",
        "$sysreset",
        "config.msi",
        "recovery",
        "recycler",
        "@eadir",
        "#recycle",
        "#snapshot",
    }
)
_MOUNT_LINE_RE = re.compile(r"^.+?\s+on\s+(.+?)\s+\(([^,)]+)")


@dataclass(slots=True)
class DiscoveredAsset:
    """Image file discovered in a directory with linked XMP sidecars and RAW+JPG pair info."""

    path: str
    dir_path: str
    filename: str
    stem: str
    ext: str
    is_raw: bool
    file_size: int
    mtime_ns: int
    pair_key: str
    paired_path: str = ""
    sidecars: list[str] = field(default_factory=list)


def is_ignored_entry(name: str) -> bool:
    """Return True for macOS AppleDouble files, Windows/NAS system dirs, quarantine dirs, and hidden dot entries."""
    if not name:
        return True
    low = name.lower()
    if low == QUARANTINE_DIR_NAME.lower() or low == PORTABLE_DATA_DIR_NAME.lower():
        return True
    if name.startswith("._") or name.startswith("."):
        return True
    if low in _IGNORED_FILENAMES:
        return True
    return False


def is_raw_file(path: Path | str) -> bool:
    return Path(path).suffix.lower() in RAW_EXTENSIONS


def is_supported_image(path: Path | str) -> bool:
    return Path(path).suffix.lower() in ALL_IMAGE_EXTENSIONS


def discover_directory_assets(dir_path: Path) -> tuple[list[DiscoveredAsset], list[Path]]:
    """
    Scan a single directory with one os.scandir call (SMB-optimized).

    Returns (discovered_image_assets, subdirectories_to_recurse).
    """
    images_raw: list[tuple[os.DirEntry[str], str, str, str, bool]] = []
    sidecar_map: dict[str, list[str]] = {}
    subdirs: list[Path] = []
    dir_str = normalize_display_path(dir_path)
    scan_dir = to_fs_path(dir_str)

    try:
        with os.scandir(scan_dir) as it:
            for entry in it:
                name = entry.name
                if is_ignored_entry(name):
                    continue
                clean_path = normalize_display_path(entry.path)
                try:
                    if entry.is_dir(follow_symlinks=False):
                        subdirs.append(Path(clean_path))
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue

                p = Path(clean_path)
                ext = p.suffix.lower()
                if ext in ALL_IMAGE_EXTENSIONS:
                    images_raw.append((entry, clean_path, p.stem, ext, ext in RAW_EXTENSIONS))
                elif ext in SIDECAR_EXTENSIONS:
                    sidecar_map.setdefault(name.lower(), []).append(clean_path)
    except OSError:
        return [], []

    # Group by pair_key = dir_path + "\0" + stem.lower()
    groups: dict[str, list[DiscoveredAsset]] = {}
    assets: list[DiscoveredAsset] = []

    for entry, clean_path, stem, ext, is_raw in images_raw:
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        stem_lower = stem.lower()
        pair_key = f"{dir_str}\0{stem_lower}"
        asset = DiscoveredAsset(
            path=clean_path,
            dir_path=dir_str,
            filename=entry.name,
            stem=stem,
            ext=ext,
            is_raw=is_raw,
            file_size=int(st.st_size),
            mtime_ns=int(st.st_mtime_ns),
            pair_key=pair_key,
        )
        assets.append(asset)
        groups.setdefault(pair_key, []).append(asset)

    # Pair RAW + raster and bind XMP sidecars
    for pair_key, group in groups.items():
        raw_assets = [a for a in group if a.is_raw]
        raster_assets = [a for a in group if not a.is_raw]

        if raw_assets and raster_assets:
            primary_raw = raw_assets[0]
            primary_raster = raster_assets[0]
            for r in raw_assets:
                r.paired_path = primary_raster.path
            for j in raster_assets:
                j.paired_path = primary_raw.path

        # Attach exact filename.ext.xmp sidecars
        stem_xmp_key = f"{group[0].stem.lower()}.xmp"
        stem_xmp_paths = sidecar_map.get(stem_xmp_key, [])

        for asset in group:
            exact_xmp_key = f"{asset.filename.lower()}.xmp"
            exact_xmp_paths = sidecar_map.get(exact_xmp_key, [])
            combined: list[str] = []
            for xp in exact_xmp_paths:
                if xp not in combined:
                    combined.append(xp)
            # Shared stem.xmp belongs to RAW when RAW exists, or to raster if standalone
            if asset.is_raw or not raw_assets:
                for xp in stem_xmp_paths:
                    if xp not in combined:
                        combined.append(xp)
            asset.sidecars = sorted(combined)

    return assets, subdirs


def find_sidecars_for_file(photo_path: Path) -> list[str]:
    """Perform fresh directory lookup for any .xmp sidecars belonging to photo_path."""
    parent = photo_path.parent
    if not parent.is_dir():
        return []
    stem_xmp = f"{photo_path.stem.lower()}.xmp"
    exact_xmp = f"{photo_path.name.lower()}.xmp"
    found: list[str] = []
    try:
        with os.scandir(str(parent)) as it:
            for entry in it:
                if is_ignored_entry(entry.name):
                    continue
                low = entry.name.lower()
                if low == stem_xmp or low == exact_xmp:
                    found.append(entry.path)
    except OSError:
        return []
    return sorted(found)


def parse_mount_table(mount_output: str) -> list[tuple[str, str]]:
    """Parse `mount` command stdout into [(mount_point, fs_type), ...]."""
    entries: list[tuple[str, str]] = []
    for line in mount_output.splitlines():
        m = _MOUNT_LINE_RE.match(line.strip())
        if m:
            mount_point = m.group(1).strip()
            fs_type = m.group(2).strip().lower()
            entries.append((mount_point, fs_type))
    return entries


def _default_win_drive_type(drive_root: str) -> int:
    """Query Win32 GetDriveTypeW (returns 4 for DRIVE_REMOTE)."""
    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetDriveTypeW(drive_root))
    except Exception:
        return 0


def _default_win_fs_name(drive_root: str) -> str:
    """Query Win32 GetVolumeInformationW to return lowercase fs name ('ntfs', 'exfat', 'fat32', etc.)."""
    try:
        import ctypes

        fs_name_buf = ctypes.create_unicode_buffer(256)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            None,
            0,
            None,
            None,
            None,
            fs_name_buf,
            len(fs_name_buf),
        )
        if ok and fs_name_buf.value:
            return fs_name_buf.value.strip().lower()
    except Exception:
        pass
    return ""


def detect_volume_info(
    path: Path,
    mount_output_override: str | None = None,
    *,
    platform_override: str | None = None,
    win_drive_type_fn: Callable[[str], int] | None = None,
    win_fs_name_fn: Callable[[str], str] | None = None,
) -> VolumeInfo:
    """Detect whether path resides on a local disk or network share (SMB/AFP/NFS)."""
    platform_name = platform_override or sys.platform
    raw_str = str(path) if platform_override is not None else str(path.expanduser().resolve())
    cpu_workers = min(8, max(2, os.cpu_count() or 4))

    if platform_name == "win32":
        norm = normalize_display_path(raw_str, platform_override="win32")
        is_unc = norm.startswith("\\\\")
        if is_unc:
            parts = [p for p in norm.split("\\") if p]
            mount_point = f"\\\\{parts[0]}\\{parts[1]}" if len(parts) >= 2 else norm
            return VolumeInfo(
                mount_point=mount_point,
                fs_type="smb",
                is_network=True,
                supports_trash=False,
                recommended_workers=3,
            )

        drive_root = (norm[:2] + "\\") if (len(norm) >= 2 and norm[1] == ":") else norm[:3]
        mount_point = drive_root.rstrip("\\") if len(drive_root) >= 2 else norm
        dt_fn = win_drive_type_fn or _default_win_drive_type
        fs_fn = win_fs_name_fn or _default_win_fs_name
        drive_type = dt_fn(drive_root)
        if drive_type == 4:  # DRIVE_REMOTE
            return VolumeInfo(
                mount_point=mount_point,
                fs_type="smb",
                is_network=True,
                supports_trash=False,
                recommended_workers=3,
            )
        if drive_type == 2:  # DRIVE_REMOVABLE (SD card / USB drive)
            fs_name = (fs_fn(drive_root) or "").strip().lower() or "exfat"
            return VolumeInfo(
                mount_point=mount_point,
                fs_type=fs_name,
                is_network=False,
                supports_trash=False,
                recommended_workers=min(4, cpu_workers),
            )
        if drive_type == 5:  # DRIVE_CDROM
            return VolumeInfo(
                mount_point=mount_point,
                fs_type="cdfs",
                is_network=False,
                supports_trash=False,
                recommended_workers=2,
            )
        fs_name = (fs_fn(drive_root) or "").strip().lower() or "ntfs"
        return VolumeInfo(
            mount_point=mount_point,
            fs_type=fs_name,
            is_network=False,
            supports_trash=True,
            recommended_workers=cpu_workers,
        )

    resolved = raw_str.replace("\\", "/") if platform_override is not None else raw_str

    mount_out = mount_output_override
    if mount_out is None:
        mount_bin = "/sbin/mount" if os.path.exists("/sbin/mount") else "mount"
        try:
            res = subprocess.run(
                [mount_bin],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            mount_out = res.stdout
        except OSError:
            mount_out = ""

    best_mount = "/"
    best_fs = "apfs" if platform_name == "darwin" else "ext4"
    best_len = -1

    for mp, fs_type in parse_mount_table(mount_out):
        mp_norm = mp.rstrip("/") or "/"
        if mp_norm == "/":
            matched = True
        else:
            matched = resolved == mp_norm or resolved.startswith(mp_norm + "/")
        if matched and len(mp_norm) > best_len:
            best_len = len(mp_norm)
            best_mount = mp_norm
            best_fs = fs_type

    is_net = best_fs in NETWORK_FS_TYPES
    return VolumeInfo(
        mount_point=best_mount,
        fs_type=best_fs,
        is_network=is_net,
        supports_trash=not is_net,
        recommended_workers=3 if is_net else cpu_workers,
    )
