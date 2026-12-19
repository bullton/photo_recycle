"""Incremental, SMB-friendly asynchronous photo scanner pipeline."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image
import numpy as np

from photo_recycle.config import QualityThresholds
from photo_recycle.core.ai import analyze_with_ai, is_ai_backend_available
from photo_recycle.core.clustering import cluster_photos
from photo_recycle.core.decoder import decode_for_analysis, extract_exif_metadata
from photo_recycle.core.focus_detector import detect_smart_focus
from photo_recycle.core.formats import DiscoveredAsset, detect_volume_info, discover_directory_assets
from photo_recycle.core.quality import analyze_image_quality, evaluate_defects, is_safe_shutter_risk
from photo_recycle.core.vision_ai import analyze_with_apple_vision, is_vision_available
from photo_recycle.models.types import PhotoRecord, ReviewStatus, VolumeInfo
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.portable_index import export_root_portable_index
from photo_recycle.storage.thumb_cache import ThumbCache


@dataclass(slots=True)
class ScanProgress:
    """Live scan telemetry reported to UI or headless callers."""

    phase: str  # walking | analyzing | clustering | done | cancelled
    discovered_total: int
    to_process: int
    processed: int
    skipped_unchanged: int
    errors: int
    elapsed_sec: float
    current_file: str = ""
    volume_info: VolumeInfo | None = None


class PhotoScanner:
    """Two-phase incremental scanner with pause/resume/cancel & SMB concurrency control."""

    def __init__(
        self,
        db: PhotoDatabase,
        thumb_cache: ThumbCache,
        thresholds: QualityThresholds | None = None,
    ) -> None:
        self.db = db
        self.thumb_cache = thumb_cache
        self.thresholds = thresholds or QualityThresholds()
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = running, clear = paused

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def _wait_if_paused(self) -> bool:
        """Block while paused; return False if cancelled."""
        while not self._pause_event.wait(timeout=0.15):
            if self._cancel_event.is_set():
                return False
        return not self._cancel_event.is_set()

    def _analyze_one(
        self,
        root_id: int,
        asset: DiscoveredAsset,
        *,
        force: bool = False,
    ) -> PhotoRecord | None:
        """Decode, evaluate quality, generate WebP thumb, and construct PhotoRecord."""
        if self._cancel_event.is_set():
            return None
        thumb_key = self.thumb_cache.make_key(asset.path, asset.mtime_ns, asset.file_size)
        try:
            rgb, orig_w, orig_h, exif = decode_for_analysis(
                Path(asset.path),
                mtime_fallback=asset.mtime_ns / 1_000_000_000.0,
                sidecars=asset.sidecars,
            )
            if force or not self.thumb_cache.exists(thumb_key):
                self.thumb_cache.save_rgb(thumb_key, rgb)

            safe_shutter = is_safe_shutter_risk(exif.focal_length_mm, exif.exposure_time_sec)
            metrics = analyze_image_quality(
                rgb,
                self.thresholds,
                iso_value=exif.iso_int,
                safe_shutter_risk=safe_shutter,
            )

            vision_checked = False
            vm = None
            aesthetic_score: float | None = None
            is_utility = False
            face_count = 0
            face_quality: float | None = None
            face_sharpness: float | None = None
            min_eye_openness: float | None = None
            feature_vec: bytes | None = None
            defect_flags = metrics.defect_flags
            quality_score = metrics.quality_score

            if self.thresholds.enable_apple_vision:
                if is_vision_available():
                    vm = analyze_with_apple_vision(
                        rgb,
                        iso_value=exif.iso_int,
                        high_iso_threshold=self.thresholds.high_iso_denoise_threshold,
                    )
                elif is_ai_backend_available():
                    vm = analyze_with_ai(
                        rgb,
                        iso_value=exif.iso_int,
                        high_iso_threshold=self.thresholds.high_iso_denoise_threshold,
                    )
                if vm is not None:
                    vision_checked = True
                    aesthetic_score = vm.aesthetic_score
                    is_utility = vm.is_utility
                    face_count = vm.face_count
                    face_quality = vm.face_quality
                    face_sharpness = vm.face_sharpness
                    min_eye_openness = vm.min_eye_openness
                    feature_vec = vm.feature_vec
                    defect_flags, quality_score = evaluate_defects(
                        sharpness_score=metrics.sharpness_score,
                        overexposed_ratio=metrics.overexposed_ratio,
                        underexposed_ratio=metrics.underexposed_ratio,
                        mean_luma=metrics.mean_luma,
                        luma_std=metrics.luma_std,
                        entropy=metrics.entropy,
                        thresholds=self.thresholds,
                        existing_flags=metrics.defect_flags,
                        safe_shutter_risk=safe_shutter,
                        aesthetic_score=aesthetic_score,
                        is_utility=is_utility,
                        face_count=face_count,
                        face_quality=face_quality,
                        face_sharpness=face_sharpness,
                        min_eye_openness=min_eye_openness,
                    )

            focus_res = detect_smart_focus(
                rgb,
                vision_metrics=vm,
                enable_vision=False,
                enable_yolo=self.thresholds.enable_yolo_focus,
            )

            exif_dict = {
                k: v
                for k, v in {
                    "camera": exif.camera_model,
                    "lens": exif.lens_model,
                    "f_number": exif.f_number,
                    "exposure": exif.exposure_time,
                    "iso": exif.iso,
                    "focal_length": exif.focal_length,
                }.items()
                if v
            }
            return PhotoRecord(
                id=0,
                root_id=root_id,
                path=asset.path,
                dir_path=asset.dir_path,
                filename=asset.filename,
                stem=asset.stem,
                ext=asset.ext,
                is_raw=asset.is_raw,
                file_size=asset.file_size,
                mtime_ns=asset.mtime_ns,
                capture_ts=exif.capture_ts,
                width=orig_w,
                height=orig_h,
                camera_model=exif.camera_model,
                exif=exif_dict,
                pair_key=asset.pair_key,
                paired_path=asset.paired_path,
                sidecars=asset.sidecars,
                sharpness_score=metrics.sharpness_score,
                laplacian_top_k=metrics.laplacian_top_k,
                tenengrad_top_k=metrics.tenengrad_top_k,
                overexposed_ratio=metrics.overexposed_ratio,
                underexposed_ratio=metrics.underexposed_ratio,
                mean_luma=metrics.mean_luma,
                luma_std=metrics.luma_std,
                entropy=metrics.entropy,
                histogram=metrics.histogram,
                quality_score=quality_score,
                defect_flags=defect_flags,
                dhash=metrics.dhash,
                phash=metrics.phash,
                burst_group_id=None,
                is_burst_best=False,
                rating=exif.rating,
                iso_value=exif.iso_int,
                safe_shutter_risk=safe_shutter,
                aesthetic_score=aesthetic_score,
                is_utility=is_utility,
                face_count=face_count,
                face_quality=face_quality,
                face_sharpness=face_sharpness,
                min_eye_openness=min_eye_openness,
                feature_vec=feature_vec,
                vision_checked=vision_checked,
                focus_x=focus_res.x,
                focus_y=focus_res.y,
                focus_label=focus_res.label,
                review_status=ReviewStatus.UNREVIEWED,
                thumb_key=thumb_key,
                scan_status="done",
                error_msg="",
            )
        except Exception as exc:
            return PhotoRecord(
                id=0,
                root_id=root_id,
                path=asset.path,
                dir_path=asset.dir_path,
                filename=asset.filename,
                stem=asset.stem,
                ext=asset.ext,
                is_raw=asset.is_raw,
                file_size=asset.file_size,
                mtime_ns=asset.mtime_ns,
                capture_ts=asset.mtime_ns / 1_000_000_000.0,
                width=0,
                height=0,
                pair_key=asset.pair_key,
                paired_path=asset.paired_path,
                sidecars=asset.sidecars,
                quality_score=50.0,
                review_status=ReviewStatus.UNREVIEWED,
                thumb_key=thumb_key,
                scan_status="error",
                error_msg=str(exc)[:300],
            )

    def scan_directory(
        self,
        root_dir: Path,
        workers_override: int | None = None,
        on_progress: Callable[[ScanProgress], None] | None = None,
        on_batch_saved: Callable[[int], None] | None = None,
        *,
        target_dir: Path | None = None,
        recursive: bool = True,
        force: bool = False,
    ) -> ScanProgress:
        """Scan root_dir (or target_dir) incrementally, optionally forcing re-analysis of every asset."""
        self._cancel_event.clear()
        self._pause_event.set()
        start_ts = time.monotonic()

        resolved_root = root_dir.expanduser().resolve()
        scan_target = (target_dir or root_dir).expanduser().resolve()
        target_str = str(scan_target)

        vol_info = detect_volume_info(resolved_root)
        root_id = self.db.get_or_create_root(str(resolved_root), vol_info)
        workers = workers_override if (workers_override and workers_override > 0) else vol_info.recommended_workers

        existing = self.db.get_existing_file_index(root_id, target_dir=target_str, recursive=recursive)

        # Phase 1: Single-pass directory tree walk
        pending_dirs: list[Path] = [scan_target]
        all_assets: list[DiscoveredAsset] = []
        valid_paths: set[str] = set()
        walked_dirs: list[tuple[str, list[str]]] = []

        while pending_dirs:
            if not self._wait_if_paused():
                prog = ScanProgress(
                    phase="cancelled",
                    discovered_total=len(all_assets),
                    to_process=0,
                    processed=0,
                    skipped_unchanged=0,
                    errors=0,
                    elapsed_sec=time.monotonic() - start_ts,
                    volume_info=vol_info,
                )
                if on_progress:
                    on_progress(prog)
                return prog

            cur_dir = pending_dirs.pop(0)
            assets, subdirs = discover_directory_assets(cur_dir)
            walked_dirs.append(
                (
                    str(cur_dir.expanduser().resolve()),
                    [str(s.expanduser().resolve()) for s in subdirs],
                )
            )
            if recursive:
                pending_dirs.extend(subdirs)
            all_assets.extend(assets)
            for a in assets:
                valid_paths.add(a.path)

            if on_progress and len(all_assets) % 200 < max(1, len(assets)):
                on_progress(
                    ScanProgress(
                        phase="walking",
                        discovered_total=len(all_assets),
                        to_process=0,
                        processed=0,
                        skipped_unchanged=0,
                        errors=0,
                        elapsed_sec=time.monotonic() - start_ts,
                        current_file=str(cur_dir),
                        volume_info=vol_info,
                    )
                )

        # Diff against SQLite index
        to_analyze: list[DiscoveredAsset] = []
        link_updates: list[tuple[str, str, str, int]] = []
        rating_updates: list[tuple[int, int]] = []
        vision_backfill_ids: list[tuple[int, str]] = []
        skipped = 0
        want_vision = self.thresholds.enable_apple_vision and (
            is_vision_available() or is_ai_backend_available()
        )

        for asset in all_assets:
            prev = None if force else existing.get(asset.path)
            if prev is not None:
                prev_size, prev_mtime, prev_status, prev_review, prev_rating_checked, prev_vision_checked, row_id = prev
                thumb_key = self.thumb_cache.make_key(asset.path, asset.mtime_ns, asset.file_size)
                thumb_ok = self.thumb_cache.exists(thumb_key)
                if (
                    prev_size == asset.file_size
                    and abs(prev_mtime - asset.mtime_ns) <= 2_000_000_000
                    and prev_status == "done"
                    and prev_review != "deleted"
                ):
                    skipped += 1
                    link_updates.append(
                        (
                            asset.pair_key,
                            asset.paired_path,
                            json.dumps(asset.sidecars, ensure_ascii=False),
                            row_id,
                        )
                    )
                    if prev_rating_checked == 0 or asset.sidecars:
                        exif = extract_exif_metadata(
                            Path(asset.path),
                            asset.mtime_ns / 1_000_000_000.0,
                            sidecars=asset.sidecars,
                        )
                        rating_updates.append((exif.rating, row_id))
                    if want_vision and prev_vision_checked == 0 and thumb_ok:
                        vision_backfill_ids.append((row_id, thumb_key))
                    continue
            to_analyze.append(asset)

        if link_updates:
            self.db.update_asset_links(link_updates)
        if rating_updates:
            self.db.update_ratings_batch(rating_updates)

        # Backfill Apple Vision metrics on previously scanned unchanged photos using local SSD WebP thumbs
        if vision_backfill_ids and not self._cancel_event.is_set():
            analyze_backend = analyze_with_apple_vision if is_vision_available() else analyze_with_ai
            vis_updates = []
            for row_id, tkey in vision_backfill_ids:
                if self._cancel_event.is_set():
                    break
                tp = self.thumb_cache.get_thumb_path(tkey)
                if tp is None:
                    continue
                rec_old = self.db.get_photo_by_id(row_id)
                if rec_old is None:
                    continue
                try:
                    with Image.open(tp) as im:
                        thumb_rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
                    vm = analyze_backend(
                        thumb_rgb,
                        iso_value=rec_old.iso_value,
                        high_iso_threshold=self.thresholds.high_iso_denoise_threshold,
                    )
                except Exception:
                    vm = None
                if vm is None:
                    continue
                new_flags, new_score = evaluate_defects(
                    sharpness_score=rec_old.sharpness_score,
                    overexposed_ratio=rec_old.overexposed_ratio,
                    underexposed_ratio=rec_old.underexposed_ratio,
                    mean_luma=rec_old.mean_luma,
                    luma_std=rec_old.luma_std,
                    entropy=rec_old.entropy,
                    thresholds=self.thresholds,
                    existing_flags=rec_old.defect_flags,
                    safe_shutter_risk=rec_old.safe_shutter_risk,
                    aesthetic_score=vm.aesthetic_score,
                    is_utility=vm.is_utility,
                    face_count=vm.face_count,
                    face_quality=vm.face_quality,
                    face_sharpness=vm.face_sharpness,
                    min_eye_openness=vm.min_eye_openness,
                )
                vis_updates.append(
                    (
                        vm.aesthetic_score,
                        int(vm.is_utility),
                        vm.face_count,
                        vm.face_quality,
                        vm.face_sharpness,
                        vm.min_eye_openness,
                        vm.feature_vec,
                        new_flags,
                        new_score,
                        row_id,
                    )
                )
                if len(vis_updates) >= 50:
                    self.db.update_vision_batch(vis_updates)
                    vis_updates.clear()
            if vis_updates:
                self.db.update_vision_batch(vis_updates)

        total_to_process = len(to_analyze)
        processed = 0
        errors = 0
        batch: list[PhotoRecord] = []
        batch_size = 30

        if on_progress:
            on_progress(
                ScanProgress(
                    phase="analyzing",
                    discovered_total=len(all_assets),
                    to_process=total_to_process,
                    processed=0,
                    skipped_unchanged=skipped,
                    errors=0,
                    elapsed_sec=time.monotonic() - start_ts,
                    volume_info=vol_info,
                )
            )

        # Phase 2: Bounded concurrent decoding + analysis
        if to_analyze:
            max_inflight = max(2, workers * 2)
            asset_iter = iter(to_analyze)
            inflight: dict[Future[PhotoRecord], DiscoveredAsset] = {}

            pool = ThreadPoolExecutor(max_workers=workers)
            try:
                # Prime initial queue
                for _ in range(min(max_inflight, total_to_process)):
                    if self._cancel_event.is_set():
                        break
                    a = next(asset_iter, None)
                    if a is None:
                        break
                    fut = pool.submit(self._analyze_one, root_id, a, force=force)
                    inflight[fut] = a

                while inflight:
                    if not self._wait_if_paused():
                        for f in inflight:
                            f.cancel()
                        break

                    done, _ = wait(inflight.keys(), timeout=0.25, return_when=FIRST_COMPLETED)
                    for fut in done:
                        asset = inflight.pop(fut)
                        try:
                            rec = fut.result()
                        except Exception as exc:
                            errors += 1
                            rec = None
                            _ = exc
                        if rec is not None:
                            if rec.scan_status == "error":
                                errors += 1
                            batch.append(rec)
                        processed += 1

                        if len(batch) >= batch_size:
                            self.db.upsert_photos_batch(batch)
                            batch.clear()
                            if on_batch_saved:
                                on_batch_saved(root_id)

                        if on_progress and (processed % 5 == 0 or processed == total_to_process):
                            on_progress(
                                ScanProgress(
                                    phase="analyzing",
                                    discovered_total=len(all_assets),
                                    to_process=total_to_process,
                                    processed=processed,
                                    skipped_unchanged=skipped,
                                    errors=errors,
                                    elapsed_sec=time.monotonic() - start_ts,
                                    current_file=asset.filename,
                                    volume_info=vol_info,
                                )
                            )

                        if not self._cancel_event.is_set():
                            nxt = next(asset_iter, None)
                            if nxt is not None:
                                inflight[pool.submit(self._analyze_one, root_id, nxt, force=force)] = nxt

                if batch:
                    self.db.upsert_photos_batch(batch)
                    batch.clear()
                    if on_batch_saved:
                        on_batch_saved(root_id)
            finally:
                cancelled = self._cancel_event.is_set()
                pool.shutdown(wait=not cancelled, cancel_futures=cancelled)

        if self._cancel_event.is_set():
            final_prog = ScanProgress(
                phase="cancelled",
                discovered_total=len(all_assets),
                to_process=total_to_process,
                processed=processed,
                skipped_unchanged=skipped,
                errors=errors,
                elapsed_sec=time.monotonic() - start_ts,
                volume_info=vol_info,
            )
            if on_progress:
                on_progress(final_prog)
            return final_prog

        # Phase 3: Remove stale missing records & compute burst/duplicate clustering
        if on_progress:
            on_progress(
                ScanProgress(
                    phase="clustering",
                    discovered_total=len(all_assets),
                    to_process=total_to_process,
                    processed=processed,
                    skipped_unchanged=skipped,
                    errors=errors,
                    elapsed_sec=time.monotonic() - start_ts,
                    volume_info=vol_info,
                )
            )

        self.db.remove_missing_paths(root_id, valid_paths, target_dir=target_str, recursive=recursive)
        self.db.sync_paired_ratings(root_id, target_dir=target_str, recursive=recursive)
        active_records = self.db.get_active_photos_for_clustering(
            root_id,
            target_dir=target_str,
            recursive=recursive,
        )
        cluster_updates = cluster_photos(active_records, self.thresholds)
        if cluster_updates:
            self.db.update_burst_results(cluster_updates)
        self.db.mark_dirs_scanned(root_id, walked_dirs)
        self.db.touch_root_scan_time(root_id)
        export_root_portable_index(self.db, root_id, resolved_root)

        final_prog = ScanProgress(
            phase="done",
            discovered_total=len(all_assets),
            to_process=total_to_process,
            processed=processed,
            skipped_unchanged=skipped,
            errors=errors,
            elapsed_sec=time.monotonic() - start_ts,
            volume_info=vol_info,
        )
        if on_progress:
            on_progress(final_prog)
        return final_prog
