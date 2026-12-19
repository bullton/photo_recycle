"""High-speed concurrent two-stage deletion engine with RAW+XMP/JPG linkage, SMB quarantine, and undo."""

from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from send2trash import send2trash

from photo_recycle.config import QUARANTINE_DIR_NAME
from photo_recycle.core.formats import detect_volume_info, is_ignored_entry
from photo_recycle.core.win_fs import (
    atomic_replace_safe,
    normalize_display_path,
    normalize_path_key,
    to_fs_path,
    to_shell_path,
    unlink_safe,
)
from photo_recycle.models.types import (
    DeleteMode,
    DeletePlan,
    DeletePlanItem,
    DeleteResult,
    DeletionLogEntry,
    PhotoRecord,
    ReviewStatus,
    VolumeInfo,
)
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.ui.win_native import system_trash_name


def _safe_file_size(path: Path, fallback: int = 0) -> int:
    try:
        return int(os.stat(to_fs_path(path)).st_size)
    except OSError:
        return fallback


def build_delete_plan(
    db: PhotoDatabase,
    photo_ids: list[int],
    include_paired_raw_jpg: bool = True,
    include_xmp: bool = True,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> DeletePlan:
    """
    Expand marked photo IDs into physical file items including linked .xmp and optional RAW+JPG pairs.
    Caches os.scandir once per unique directory for 100x+ speedup on SMB shares.
    """
    primaries = db.get_photos_by_ids(photo_ids)
    primary_id_set = {p.id for p in primaries}

    paired_records: list[PhotoRecord] = []
    if include_paired_raw_jpg:
        pair_keys = [p.pair_key for p in primaries if p.pair_key]
        if pair_keys:
            candidates = db.get_paired_photos(pair_keys)
            paired_records = [
                c
                for c in candidates
                if c.id not in primary_id_set and c.review_status != ReviewStatus.KEEP
            ]

    root_cache: dict[int, tuple[str, VolumeInfo]] = {}

    def _get_root_vol(rec: PhotoRecord) -> tuple[str, VolumeInfo]:
        cached = root_cache.get(rec.root_id)
        if cached is not None:
            return cached
        root_obj = db.get_root_by_id(rec.root_id)
        root_path = root_obj.path if root_obj else rec.dir_path
        vol = detect_volume_info(Path(root_path))
        root_cache[rec.root_id] = (root_path, vol)
        return root_path, vol

    # Map dir_path -> {lower_filename: full_path} scanned at most ONCE per directory
    dir_cache: dict[str, dict[str, str]] = {}

    def _get_dir_entries(dir_str: str) -> dict[str, str]:
        cached = dir_cache.get(dir_str)
        if cached is not None:
            return cached
        entries: dict[str, str] = {}
        try:
            with os.scandir(to_fs_path(dir_str)) as it:
                for entry in it:
                    if is_ignored_entry(entry.name):
                        continue
                    try:
                        if entry.is_file(follow_symlinks=False):
                            entries[entry.name.lower()] = normalize_display_path(entry.path)
                    except OSError:
                        continue
        except OSError:
            pass
        dir_cache[dir_str] = entries
        return entries

    seen_paths: set[str] = set()
    items: list[DeletePlanItem] = []
    primary_count = 0
    paired_count = 0
    sidecar_count = 0
    total_bytes = 0
    has_network = False
    trash_supported = True

    all_records: list[tuple[PhotoRecord, str]] = [
        *((rec, "primary") for rec in primaries),
        *((rec, "paired") for rec in paired_records),
    ]
    total_records = len(all_records)

    for idx, (rec, role) in enumerate(all_records, start=1):
        if cancel_event is not None and cancel_event.is_set():
            break
        if progress_cb is not None and (idx == 1 or idx == total_records or idx % 25 == 0):
            progress_cb(idx, total_records)

        root_path, vol = _get_root_vol(rec)
        if vol.is_network:
            has_network = True
        if not vol.supports_trash:
            trash_supported = False

        dir_entries = _get_dir_entries(rec.dir_path)
        fname_lower = rec.filename.lower()
        found_path = dir_entries.get(fname_lower)
        if found_path is None and os.path.exists(to_fs_path(rec.path)):
            found_path = rec.path

        rec_key = normalize_path_key(rec.path)
        if found_path is not None and rec_key not in seen_paths:
            seen_paths.add(rec_key)
            sz = rec.file_size if rec.file_size > 0 else _safe_file_size(Path(rec.path), 0)
            items.append(
                DeletePlanItem(
                    photo_id=rec.id,
                    root_id=rec.root_id,
                    root_path=root_path,
                    path=rec.path,
                    role=role,
                    file_size=sz,
                    is_network=vol.is_network,
                    supports_trash=vol.supports_trash,
                )
            )
            total_bytes += sz
            if role == "primary":
                primary_count += 1
            else:
                paired_count += 1

        if include_xmp:
            sidecar_candidates: list[str] = list(rec.sidecars)
            stem_xmp = dir_entries.get(f"{rec.stem.lower()}.xmp")
            exact_xmp = dir_entries.get(f"{fname_lower}.xmp")
            if stem_xmp and stem_xmp not in sidecar_candidates:
                sidecar_candidates.append(stem_xmp)
            if exact_xmp and exact_xmp not in sidecar_candidates:
                sidecar_candidates.append(exact_xmp)

            for sc_path in sidecar_candidates:
                sc_key = normalize_path_key(sc_path)
                if sc_key in seen_paths:
                    continue
                sp = Path(sc_path)
                sc_entries = _get_dir_entries(str(sp.parent))
                if sp.name.lower() not in sc_entries and not os.path.exists(to_fs_path(sp)):
                    continue
                seen_paths.add(sc_key)
                sz = _safe_file_size(sp, 0)
                items.append(
                    DeletePlanItem(
                        photo_id=rec.id,
                        root_id=rec.root_id,
                        root_path=root_path,
                        path=sc_path,
                        role="sidecar",
                        file_size=sz,
                        is_network=vol.is_network,
                        supports_trash=vol.supports_trash,
                    )
                )
                total_bytes += sz
                sidecar_count += 1

    warnings: list[str] = []
    if has_network:
        trash_name = system_trash_name()
        warnings.append(
            f"检测到 SMB/网络共享卷：网络共享盘通常不支持系统{trash_name}，建议使用“移入同卷隔离区”（原子移动、可随时恢复）或确认后永久删除。"
        )

    return DeletePlan(
        items=items,
        primary_photo_ids=[p.id for p in primaries],
        paired_photo_ids=[p.id for p in paired_records],
        primary_count=primary_count,
        paired_count=paired_count,
        sidecar_count=sidecar_count,
        total_bytes=total_bytes,
        has_network_volumes=has_network,
        trash_supported=trash_supported,
        warnings=warnings,
    )


def _unique_quarantine_dest(base_dest: Path) -> Path:
    if not os.path.exists(to_fs_path(base_dest)):
        return base_dest
    stem = base_dest.stem
    suffix = base_dest.suffix
    parent = base_dest.parent
    counter = 1
    while True:
        cand = parent / f"{stem} ({counter}){suffix}"
        if not os.path.exists(to_fs_path(cand)):
            return cand
        counter += 1


def _ensure_parent_dir(
    parent: Path,
    created_dirs: set[Path],
    dir_lock: threading.Lock,
) -> None:
    if parent in created_dirs:
        return
    with dir_lock:
        if parent not in created_dirs:
            os.makedirs(to_fs_path(parent), exist_ok=True)
            created_dirs.add(parent)


def _unlink_safe(path: Path) -> None:
    """Unlink a file using win_fs.unlink_safe (clears read-only bit and retries WinError 5/32/33)."""
    unlink_safe(path)


def _send2trash_safe(paths: str | list[str]) -> None:
    """
    Normalize paths with to_shell_path() (no \\\\?\\ prefix) and ensure COM STA initialization
    on Windows worker threads before calling send2trash().
    """
    if isinstance(paths, list):
        clean_paths: str | list[str] = [to_shell_path(p) for p in paths]
    else:
        clean_paths = to_shell_path(paths)

    if sys.platform == "win32":
        import ctypes

        ole32 = ctypes.windll.ole32
        hr = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
        hr_signed = ctypes.c_int32(hr).value if isinstance(hr, int) else -1
        try:
            send2trash(clean_paths)
        finally:
            if hr_signed >= 0:
                ole32.CoUninitialize()
    else:
        send2trash(clean_paths)


def _move_same_volume_first(
    src: Path,
    dest: Path,
    created_dirs: set[Path] | None = None,
    dir_lock: threading.Lock | None = None,
) -> None:
    """Use atomic_replace_safe on same volume (instant on SMB), fallback to shutil.move on EXDEV."""
    if created_dirs is not None and dir_lock is not None:
        _ensure_parent_dir(dest.parent, created_dirs, dir_lock)
    else:
        os.makedirs(to_fs_path(dest.parent), exist_ok=True)
    atomic_replace_safe(src, dest)


def execute_delete_plan(
    db: PhotoDatabase,
    plan: DeletePlan,
    mode: DeleteMode,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int = 4,
    detail_cb: Callable[[int, int, int, int, int, str], None] | None = None,
) -> DeleteResult:
    """
    Execute a confirmed DeletePlan using Trash, Same-Volume Quarantine, or Permanent delete.
    Uses bounded thread concurrency, directory creation caching, batched SQLite commits, and cancellation.
    """
    batch_id = uuid.uuid4().hex[:12]
    total = len(plan.items)
    succeeded = 0
    failed = 0
    reclaimed = 0
    errors: list[str] = []
    deleted_photo_ids: set[int] = set()
    failed_photo_ids: set[int] = set()
    pending_photo_ids: set[int] = set()
    pending_logs: list[tuple[str, int | None, int, str, str, str, int, str, float]] = []
    now = time.time()

    # Pre-resolve scan roots once instead of resolving per file
    resolved_roots: dict[str, Path] = {}
    for item in plan.items:
        if item.root_path and item.root_path not in resolved_roots:
            try:
                resolved_roots[item.root_path] = Path(item.root_path).resolve()
            except OSError:
                resolved_roots[item.root_path] = Path(item.root_path)

    created_dirs: set[Path] = set()
    dir_lock = threading.Lock()
    last_emit_ts = 0.0

    def _emit_progress(done_count: int, filename: str, force: bool = False) -> None:
        nonlocal last_emit_ts
        if progress_cb is None and detail_cb is None:
            return
        t = time.monotonic()
        if (
            force
            or done_count <= 1
            or done_count == total
            or total <= 100
            or done_count % 32 == 0
            or (t - last_emit_ts) >= 0.05
        ):
            last_emit_ts = t
            if progress_cb is not None:
                progress_cb(done_count, total, filename)
            if detail_cb is not None:
                detail_cb(done_count, total, succeeded, failed, reclaimed, filename)

    def _flush_db(force: bool = False) -> None:
        if not force and len(pending_logs) < 100 and len(pending_photo_ids) < 100:
            return
        to_mark = sorted(pending_photo_ids - failed_photo_ids)
        if to_mark:
            db.mark_deleted(to_mark)
            pending_photo_ids.difference_update(to_mark)
        if pending_logs:
            db.record_deletion_logs(pending_logs)
            pending_logs.clear()

    def _relative_for_quarantine(src: Path, root_str: str) -> Path:
        try:
            return src.relative_to(root_str)
        except ValueError:
            res_root = resolved_roots.get(root_str)
            if res_root is not None:
                try:
                    return src.relative_to(res_root)
                except ValueError:
                    pass
            return Path(src.name)

    def _process_one(item: DeletePlanItem) -> tuple[DeletePlanItem, str, str | None, bool]:
        """Return (item, quarantine_path, error_msg_or_None, was_missing)."""
        src = Path(item.path)
        try:
            quar_path_str = ""
            if mode == DeleteMode.TRASH:
                _send2trash_safe(str(src))
            elif mode == DeleteMode.QUARANTINE:
                root_p = resolved_roots.get(item.root_path, Path(item.root_path))
                rel = _relative_for_quarantine(src, item.root_path)
                dest = _unique_quarantine_dest(root_p / QUARANTINE_DIR_NAME / rel)
                _move_same_volume_first(src, dest, created_dirs=created_dirs, dir_lock=dir_lock)
                quar_path_str = str(dest)
            elif mode == DeleteMode.PERMANENT:
                _unlink_safe(src)
            else:
                raise ValueError(f"Unsupported delete mode: {mode}")
            return item, quar_path_str, None, False
        except FileNotFoundError:
            return item, "", None, True
        except Exception as exc:
            return item, "", f"{item.path}: {exc}", False

    def _record_outcome(item: DeletePlanItem, quar_path: str, err: str | None, missing: bool) -> None:
        nonlocal succeeded, failed, reclaimed
        if err is not None:
            failed += 1
            errors.append(err)
            if item.photo_id is not None and item.role in ("primary", "paired"):
                failed_photo_ids.add(item.photo_id)
                pending_photo_ids.discard(item.photo_id)
            return

        if missing:
            if item.photo_id is not None and item.role in ("primary", "paired"):
                deleted_photo_ids.add(item.photo_id)
                pending_photo_ids.add(item.photo_id)
            return

        succeeded += 1
        reclaimed += item.file_size
        if item.photo_id is not None and item.role in ("primary", "paired"):
            deleted_photo_ids.add(item.photo_id)
            pending_photo_ids.add(item.photo_id)
        pending_logs.append(
            (
                batch_id,
                item.photo_id,
                item.root_id,
                item.path,
                quar_path,
                item.role,
                item.file_size,
                str(mode),
                now,
            )
        )

    done_count = 0
    _emit_progress(0, "正在启动清理…", force=True)
    try:
        if mode == DeleteMode.TRASH:
            chunk_size = 8
            for start in range(0, total, chunk_size):
                if cancel_event is not None and cancel_event.is_set():
                    break
                chunk = plan.items[start : start + chunk_size]
                paths = [str(it.path) for it in chunk]
                try:
                    _send2trash_safe(paths)
                    for it in chunk:
                        _record_outcome(it, "", None, False)
                        done_count += 1
                        _emit_progress(done_count, Path(it.path).name)
                except Exception:
                    # Isolate failures within chunk
                    for it in chunk:
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        res_it, qp, err, missing = _process_one(it)
                        _record_outcome(res_it, qp, err, missing)
                        done_count += 1
                        _emit_progress(done_count, Path(it.path).name)
                _flush_db()
        else:
            workers = max(1, min(max_workers, total))
            wave_size = 64
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for start in range(0, total, wave_size):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    wave = plan.items[start : start + wave_size]
                    futures = [pool.submit(_process_one, it) for it in wave]
                    for fut in as_completed(futures):
                        res_it, qp, err, missing = fut.result()
                        _record_outcome(res_it, qp, err, missing)
                        done_count += 1
                        _emit_progress(done_count, Path(res_it.path).name)
                    _flush_db()
    finally:
        _flush_db(force=True)
        _emit_progress(done_count, "完成", force=True)

    final_deleted_ids = sorted(deleted_photo_ids - failed_photo_ids)
    return DeleteResult(
        mode=mode,
        batch_id=batch_id,
        succeeded_files=succeeded,
        failed_files=failed,
        reclaimed_bytes=reclaimed,
        deleted_photo_ids=final_deleted_ids,
        errors=errors,
    )


def restore_quarantine_entries(
    db: PhotoDatabase,
    log_ids: list[int],
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int = 4,
) -> tuple[int, list[str]]:
    """Restore quarantined files back to their original locations and unmark DB status."""
    entries = db.get_quarantined_entries_by_ids(log_ids)
    total = len(entries)
    if total == 0:
        return 0, []

    restored_log_ids: list[int] = []
    restored_photo_ids: list[int] = []
    errors: list[str] = []
    created_dirs: set[Path] = set()
    dir_lock = threading.Lock()
    done_count = 0
    last_emit = 0.0

    def _restore_one(entry: DeletionLogEntry) -> tuple[DeletionLogEntry, str | None]:
        q_path = Path(entry.quarantine_path)
        orig_path = Path(entry.original_path)
        if not os.path.exists(to_fs_path(q_path)):
            return entry, f"隔离区文件不存在: {q_path}"
        if os.path.exists(to_fs_path(orig_path)):
            return entry, f"原路径已存在同名文件，无法覆盖恢复: {orig_path}"
        try:
            _move_same_volume_first(q_path, orig_path, created_dirs=created_dirs, dir_lock=dir_lock)
            return entry, None
        except Exception as exc:
            return entry, f"恢复失败 {q_path.name}: {exc}"

    workers = max(1, min(max_workers, total))
    wave_size = 64
    if progress_cb is not None:
        progress_cb(0, total, "正在启动恢复…")
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, total, wave_size):
                if cancel_event is not None and cancel_event.is_set():
                    break
                wave = entries[start : start + wave_size]
                futures = [pool.submit(_restore_one, e) for e in wave]
                for fut in as_completed(futures):
                    entry, err = fut.result()
                    done_count += 1
                    if err is not None:
                        errors.append(err)
                    else:
                        restored_log_ids.append(entry.id)
                        if entry.photo_id is not None and entry.role in ("primary", "paired"):
                            restored_photo_ids.append(entry.photo_id)
                    if progress_cb is not None:
                        t = time.monotonic()
                        if done_count == 1 or done_count == total or total <= 100 or done_count % 32 == 0 or (t - last_emit) >= 0.05:
                            last_emit = t
                            progress_cb(done_count, total, Path(entry.original_path).name)
    finally:
        if restored_log_ids or restored_photo_ids:
            db.mark_log_restored(restored_log_ids, list(dict.fromkeys(restored_photo_ids)))

    return len(restored_log_ids), errors


def empty_quarantine(
    db: PhotoDatabase,
    root_path: Path,
    root_id: int | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int = 4,
) -> tuple[int, int, list[str]]:
    """Permanently delete all files inside <root_path>/_PhotoRecycle_Trash concurrently."""
    quarantine_dir = root_path / QUARANTINE_DIR_NAME
    deleted_files = 0
    freed_bytes = 0
    errors: list[str] = []

    if not os.path.isdir(to_fs_path(quarantine_dir)):
        db.mark_quarantine_emptied(root_id=root_id)
        return 0, 0, []

    if progress_cb is not None:
        progress_cb(0, 0, "正在统计隔离区文件…")

    file_paths: list[Path] = []
    dir_paths: list[Path] = []
    for dirpath, _, filenames in os.walk(to_fs_path(quarantine_dir), topdown=False):
        if cancel_event is not None and cancel_event.is_set():
            return 0, 0, []
        for fname in filenames:
            file_paths.append(Path(dirpath) / fname)
        dir_paths.append(Path(dirpath))

    total = len(file_paths)
    if progress_cb is not None:
        progress_cb(0, total, "开始清空…")
    done_count = 0
    last_emit = 0.0
    cancelled = False

    def _unlink_one(fpath: Path) -> tuple[Path, int, str | None]:
        try:
            sz = _safe_file_size(fpath, 0)
            _unlink_safe(fpath)
            return fpath, sz, None
        except FileNotFoundError:
            return fpath, 0, None
        except Exception as exc:
            return fpath, 0, f"{fpath}: {exc}"

    if total > 0:
        workers = max(1, min(max_workers, total))
        wave_size = 64
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, total, wave_size):
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                wave = file_paths[start : start + wave_size]
                futures = [pool.submit(_unlink_one, fp) for fp in wave]
                for fut in as_completed(futures):
                    fp, sz, err = fut.result()
                    done_count += 1
                    if err is not None:
                        errors.append(err)
                    else:
                        deleted_files += 1
                        freed_bytes += sz
                    if progress_cb is not None:
                        t = time.monotonic()
                        if done_count == 1 or done_count == total or total <= 100 or done_count % 32 == 0 or (t - last_emit) >= 0.05:
                            last_emit = t
                            progress_cb(done_count, total, fp.name)

    if not cancelled:
        for d in dir_paths:
            try:
                os.rmdir(to_fs_path(d))
            except OSError:
                pass
        if not errors:
            db.mark_quarantine_emptied(root_id=root_id)

    return deleted_files, freed_bytes, errors
