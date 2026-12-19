"""Portable pure-metadata index stored inside <photo_root>/_PhotoRecycle_Data/index.json.gz."""

from __future__ import annotations

import base64
import gzip
import json
import os
import posixpath
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

from photo_recycle.config import PORTABLE_DATA_DIR_NAME, PORTABLE_INDEX_FILENAME
from photo_recycle.core.win_fs import (
    atomic_replace_safe,
    normalize_display_path,
    normalize_path_key,
    to_fs_path,
    unlink_safe,
)
from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache

_SCHEMA_VERSION = 1


def get_portable_index_path(root_dir: Path) -> Path:
    """Return path to <root_dir>/_PhotoRecycle_Data/index.json.gz."""
    return root_dir.expanduser().resolve() / PORTABLE_DATA_DIR_NAME / PORTABLE_INDEX_FILENAME


def _to_rel_posix(
    path_str: str,
    resolved_root_str: str,
    *,
    platform_override: str | None = None,
) -> str | None:
    """Convert path_str under resolved_root_str to POSIX relative path (case-insensitive prefix on Windows, preserving filename casing)."""
    if not path_str:
        return None
    plat = sys.platform if platform_override is None else platform_override
    is_win = plat == "win32"
    sep = "\\" if is_win else "/"

    if is_win:
        norm_p = normalize_display_path(path_str, platform_override=platform_override)
        norm_r = normalize_display_path(resolved_root_str, platform_override=platform_override)
        key_p = normalize_path_key(norm_p, platform_override=platform_override)
        key_r = normalize_path_key(norm_r, platform_override=platform_override)
    elif platform_override is not None:
        norm_p = posixpath.normpath(path_str)
        norm_r = posixpath.normpath(resolved_root_str)
        key_p = norm_p
        key_r = norm_r
    else:
        norm_p = normalize_display_path(path_str)
        norm_r = normalize_display_path(resolved_root_str)
        key_p = normalize_path_key(norm_p)
        key_r = normalize_path_key(norm_r)

    if key_p == key_r:
        return ""
    prefix_key = key_r if key_r.endswith(sep) else (key_r + sep)
    if key_p.startswith(prefix_key):
        rel = norm_p[len(prefix_key) :]
        return rel.replace("\\", "/") if is_win else rel.replace(sep, "/")
    # Fallback for mixed slash separators or macOS symlink aliases using lexical relpath only
    if platform_override is None:
        try:
            rel_lex = os.path.relpath(norm_p, norm_r)
        except ValueError:
            return None
        if rel_lex == ".":
            return ""
        if rel_lex == ".." or rel_lex.startswith(".." + os.sep):
            return None
        return rel_lex.replace(os.sep, "/")
    return None


def _from_rel_posix(rel_posix: str, resolved_root: Path) -> Path | None:
    """Safely map a POSIX relative path back onto resolved_root WITHOUT touching disk/SMB."""
    if not rel_posix:
        return resolved_root
    pure = PurePosixPath(rel_posix)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return Path(os.path.normpath(os.path.join(str(resolved_root), *pure.parts)))


def export_root_portable_index(
    db: PhotoDatabase,
    root_id: int,
    root_dir: Path,
) -> Path | None:
    """
    Atomically write pure analysis metadata (NO thumbnails, NO absolute paths)
    into <root_dir>/_PhotoRecycle_Data/index.json.gz.
    Returns written Path on success, or None if root is missing/read-only.
    """
    resolved_root = root_dir.expanduser().resolve()
    if not resolved_root.is_dir():
        return None

    resolved_root_str = str(resolved_root)
    photos = db.get_photos_under_dir(resolved_root_str)
    scanned_dirs = db.get_scanned_dirs_under_dir(resolved_root_str)

    portable_dirs: dict[str, list[str]] = {}
    for d_str, subs in scanned_dirs.items():
        d_rel = _to_rel_posix(d_str, resolved_root_str)
        if d_rel is None:
            continue
        sub_rels: list[str] = []
        for s_str in subs:
            sr = _to_rel_posix(s_str, resolved_root_str)
            if sr is not None:
                sub_rels.append(sr)
        portable_dirs[d_rel] = sub_rels

    portable_photos: list[dict[str, object]] = []
    for rec in photos:
        rel_path = _to_rel_posix(rec.path, resolved_root_str)
        if not rel_path:
            continue
        rel_dir = _to_rel_posix(rec.dir_path, resolved_root_str)
        if rel_dir is None:
            rel_dir = PurePosixPath(rel_path).parent.as_posix()
            if rel_dir == ".":
                rel_dir = ""

        paired_rel = _to_rel_posix(rec.paired_path, resolved_root_str) if rec.paired_path else ""
        sidecar_rels = [
            sr for s in rec.sidecars if (sr := _to_rel_posix(s, resolved_root_str))
        ]

        portable_photos.append(
            {
                "rel_path": rel_path,
                "rel_dir": rel_dir,
                "filename": rec.filename,
                "stem": rec.stem,
                "ext": rec.ext,
                "is_raw": rec.is_raw,
                "file_size": rec.file_size,
                "mtime_ns": rec.mtime_ns,
                "capture_ts": rec.capture_ts,
                "width": rec.width,
                "height": rec.height,
                "camera_model": rec.camera_model,
                "exif": rec.exif,
                "has_pair_key": bool(rec.pair_key),
                "paired_rel": paired_rel or "",
                "sidecar_rels": sidecar_rels,
                "sharpness_score": rec.sharpness_score,
                "laplacian_top_k": rec.laplacian_top_k,
                "tenengrad_top_k": rec.tenengrad_top_k,
                "overexposed_ratio": rec.overexposed_ratio,
                "underexposed_ratio": rec.underexposed_ratio,
                "mean_luma": rec.mean_luma,
                "luma_std": rec.luma_std,
                "entropy": rec.entropy,
                "histogram": rec.histogram,
                "quality_score": rec.quality_score,
                "defect_flags": int(rec.defect_flags),
                "dhash": rec.dhash,
                "phash": rec.phash,
                "burst_group_id": rec.burst_group_id,
                "is_burst_best": rec.is_burst_best,
                "rating": int(rec.rating),
                "iso_value": rec.iso_value,
                "safe_shutter_risk": rec.safe_shutter_risk,
                "aesthetic_score": rec.aesthetic_score,
                "is_utility": rec.is_utility,
                "face_count": int(rec.face_count),
                "face_quality": rec.face_quality,
                "face_sharpness": rec.face_sharpness,
                "min_eye_openness": rec.min_eye_openness,
                "vision_checked": rec.vision_checked,
                "focus_x": rec.focus_x,
                "focus_y": rec.focus_y,
                "focus_label": rec.focus_label,
                "review_status": str(rec.review_status),
                "scan_status": rec.scan_status,
                "error_msg": rec.error_msg,
            }
        )

    payload = {
        "schema_version": _SCHEMA_VERSION,
        "exported_at": time.time(),
        "scanned_dirs": portable_dirs,
        "photos": portable_photos,
    }

    dest = resolved_root / PORTABLE_DATA_DIR_NAME / PORTABLE_INDEX_FILENAME
    try:
        fs_parent = to_fs_path(dest.parent)
        os.makedirs(fs_parent, exist_ok=True)
        raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        gz_bytes = gzip.compress(raw_json, compresslevel=6)
        fd, tmp_name = tempfile.mkstemp(prefix=".index_", suffix=".tmp", dir=fs_parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(gz_bytes)
            atomic_replace_safe(tmp_name, dest)
        except Exception:
            try:
                unlink_safe(tmp_name)
            except OSError:
                pass
            raise
        return dest
    except OSError:
        return None


def import_root_portable_index(
    db: PhotoDatabase,
    thumb_cache: ThumbCache,
    root_id: int,
    root_dir: Path,
) -> tuple[int, int]:
    """
    Import pure portable metadata from <root_dir>/_PhotoRecycle_Data/index.json.gz into local DB,
    remapping POSIX relative paths onto the current machine's resolved_root.
    Returns (imported_photo_count, imported_dir_count).
    """
    resolved_root = root_dir.expanduser().resolve()
    idx_path = resolved_root / PORTABLE_DATA_DIR_NAME / PORTABLE_INDEX_FILENAME
    fs_idx_path = to_fs_path(idx_path)
    if not os.path.isfile(fs_idx_path):
        return 0, 0

    try:
        with open(fs_idx_path, "rb") as f:
            raw_gz = f.read()
        payload = json.loads(gzip.decompress(raw_gz).decode("utf-8"))
    except Exception:
        return 0, 0

    if not isinstance(payload, dict) or int(payload.get("schema_version", 0)) != _SCHEMA_VERSION:
        return 0, 0

    exported_at = float(payload.get("exported_at", 0.0) or 0.0)
    local_count = db.get_root_photo_count(root_id)
    root_info = db.get_root_by_id(root_id)
    local_ts = float(root_info.last_scan_ts) if root_info is not None else 0.0
    overwrite_existing = (local_count == 0) or (exported_at > local_ts + 0.5)

    raw_photos = payload.get("photos") or []
    records: list[PhotoRecord] = []
    for item in raw_photos:
        if not isinstance(item, dict):
            continue
        rel_path = str(item.get("rel_path") or "")
        if not rel_path:
            continue
        abs_path_obj = _from_rel_posix(rel_path, resolved_root)
        if abs_path_obj is None:
            continue
        abs_path = str(abs_path_obj)
        rel_dir = str(item.get("rel_dir") or "")
        abs_dir_obj = _from_rel_posix(rel_dir, resolved_root) or abs_path_obj.parent
        abs_dir = str(abs_dir_obj)

        filename = str(item.get("filename") or abs_path_obj.name)
        stem = str(item.get("stem") or abs_path_obj.stem)
        ext = str(item.get("ext") or abs_path_obj.suffix.lower())
        file_size = int(item.get("file_size", 0) or 0)
        mtime_ns = int(item.get("mtime_ns", 0) or 0)

        pair_key = f"{abs_dir}\0{stem.lower()}" if item.get("has_pair_key", True) else ""
        paired_rel = str(item.get("paired_rel") or "")
        paired_path = ""
        if paired_rel:
            paired_obj = _from_rel_posix(paired_rel, resolved_root)
            if paired_obj is not None:
                paired_path = str(paired_obj)

        sidecars: list[str] = []
        for sr in item.get("sidecar_rels") or []:
            so = _from_rel_posix(str(sr), resolved_root)
            if so is not None:
                sidecars.append(str(so))

        feat_b64 = item.get("feature_vec_b64")
        feat_bytes: bytes | None = None
        if isinstance(feat_b64, str) and feat_b64:
            try:
                feat_bytes = base64.b64decode(feat_b64.encode("ascii"))
            except Exception:
                feat_bytes = None

        status_raw = str(item.get("review_status") or ReviewStatus.UNREVIEWED)
        try:
            review_status = ReviewStatus(status_raw)
        except ValueError:
            review_status = ReviewStatus.UNREVIEWED

        thumb_key = thumb_cache.make_key(abs_path, mtime_ns, file_size)
        records.append(
            PhotoRecord(
                id=0,
                root_id=root_id,
                path=abs_path,
                dir_path=abs_dir,
                filename=filename,
                stem=stem,
                ext=ext,
                is_raw=bool(item.get("is_raw", False)),
                file_size=file_size,
                mtime_ns=mtime_ns,
                capture_ts=float(item.get("capture_ts", 0.0) or 0.0),
                width=int(item.get("width", 0) or 0),
                height=int(item.get("height", 0) or 0),
                camera_model=str(item.get("camera_model") or ""),
                exif=dict(item.get("exif") or {}),
                pair_key=pair_key,
                paired_path=paired_path,
                sidecars=sidecars,
                sharpness_score=float(item.get("sharpness_score", 0.0) or 0.0),
                laplacian_top_k=float(item.get("laplacian_top_k", 0.0) or 0.0),
                tenengrad_top_k=float(item.get("tenengrad_top_k", 0.0) or 0.0),
                overexposed_ratio=float(item.get("overexposed_ratio", 0.0) or 0.0),
                underexposed_ratio=float(item.get("underexposed_ratio", 0.0) or 0.0),
                mean_luma=float(item.get("mean_luma", 0.0) or 0.0),
                luma_std=float(item.get("luma_std", 0.0) or 0.0),
                entropy=float(item.get("entropy", 0.0) or 0.0),
                histogram=[int(x) for x in (item.get("histogram") or [])],
                quality_score=float(item.get("quality_score", 0.0) or 0.0),
                defect_flags=int(item.get("defect_flags", 0) or 0),
                dhash=str(item.get("dhash") or ""),
                phash=str(item.get("phash") or ""),
                burst_group_id=int(item["burst_group_id"]) if item.get("burst_group_id") is not None else None,
                is_burst_best=bool(item.get("is_burst_best", False)),
                rating=int(item.get("rating", 0) or 0),
                iso_value=int(item["iso_value"]) if item.get("iso_value") is not None else None,
                safe_shutter_risk=bool(item.get("safe_shutter_risk", False)),
                aesthetic_score=float(item["aesthetic_score"]) if item.get("aesthetic_score") is not None else None,
                is_utility=bool(item.get("is_utility", False)),
                face_count=int(item.get("face_count", 0) or 0),
                face_quality=float(item["face_quality"]) if item.get("face_quality") is not None else None,
                face_sharpness=float(item["face_sharpness"]) if item.get("face_sharpness") is not None else None,
                min_eye_openness=float(item["min_eye_openness"]) if item.get("min_eye_openness") is not None else None,
                feature_vec=feat_bytes,
                vision_checked=bool(item.get("vision_checked", False)),
                focus_x=float(item["focus_x"]) if item.get("focus_x") is not None else None,
                focus_y=float(item["focus_y"]) if item.get("focus_y") is not None else None,
                focus_label=str(item.get("focus_label") or ""),
                review_status=review_status,
                thumb_key=thumb_key,
                scan_status=str(item.get("scan_status") or "done"),
                error_msg=str(item.get("error_msg") or ""),
            )
        )

    imported_photos = db.upsert_imported_photos_batch(records, overwrite_existing=overwrite_existing)

    raw_dirs = payload.get("scanned_dirs") or {}
    local_dirs = db.get_scanned_dirs(root_id)
    dirs_to_mark: list[tuple[str, list[str]]] = []
    if isinstance(raw_dirs, dict):
        for d_rel, sub_rels in raw_dirs.items():
            d_obj = _from_rel_posix(str(d_rel), resolved_root)
            if d_obj is None:
                continue
            d_str = str(d_obj)
            if not overwrite_existing and d_str in local_dirs:
                continue
            remapped_subs: list[str] = []
            for sr in (sub_rels or []):
                so = _from_rel_posix(str(sr), resolved_root)
                if so is not None:
                    remapped_subs.append(str(so))
            dirs_to_mark.append((d_str, remapped_subs))
    if dirs_to_mark:
        db.mark_dirs_scanned(root_id, dirs_to_mark)

    if imported_photos > 0 or dirs_to_mark:
        db.touch_root_scan_time(root_id)

    return imported_photos, len(dirs_to_mark)
