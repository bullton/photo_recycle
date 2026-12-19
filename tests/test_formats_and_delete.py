"""Tests for RAW+XMP discovery, SMB mount detection, quarantine move/restore/empty, and permanent delete."""

from __future__ import annotations

from pathlib import Path

from photo_recycle.config import QUARANTINE_DIR_NAME
from photo_recycle.core.deleter import (
    build_delete_plan,
    empty_quarantine,
    execute_delete_plan,
    restore_quarantine_entries,
)
from photo_recycle.core.formats import detect_volume_info, discover_directory_assets
from photo_recycle.models.types import DeleteMode, PhotoRecord, ReviewStatus, VolumeInfo
from photo_recycle.storage.database import PhotoDatabase
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def test_discover_assets_ignores_appledouble_and_links_xmp_and_pairs(tmp_path: Path) -> None:
    shoot = tmp_path / "shoot"
    shoot.mkdir()

    # Valid RAW + JPG + two XMP naming conventions + macOS ._ AppleDouble junk
    raw_p = shoot / "IMG_0001.CR3"
    raw_p.write_bytes(b"MOCK_RAW")
    jpg_p = save_rgb_as_jpg(make_sharp_rgb(), shoot / "IMG_0001.JPG")
    xmp1 = shoot / "IMG_0001.xmp"
    xmp1.write_text("<xmp>1</xmp>")
    xmp2 = shoot / "IMG_0001.CR3.XMP"
    xmp2.write_text("<xmp>2</xmp>")
    (shoot / "._IMG_0001.CR3").write_bytes(b"appledouble")
    (shoot / ".DS_Store").write_bytes(b"dsstore")
    (shoot / QUARANTINE_DIR_NAME).mkdir()

    assets, subdirs = discover_directory_assets(shoot)
    assert subdirs == []
    assert len(assets) == 2

    by_name = {a.filename: a for a in assets}
    assert "._IMG_0001.CR3" not in by_name
    assert by_name["IMG_0001.CR3"].is_raw is True
    assert by_name["IMG_0001.CR3"].paired_path == str(jpg_p)
    assert sorted(by_name["IMG_0001.CR3"].sidecars) == sorted([str(xmp1), str(xmp2)])

    assert by_name["IMG_0001.JPG"].is_raw is False
    assert by_name["IMG_0001.JPG"].paired_path == str(raw_p)


def test_smb_volume_detection() -> None:
    mock_mount = (
        "/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\n"
        "//user@nas.local/Photos on /Volumes/Photos (smbfs, nodev, nosuid, mounted by bullton)\n"
    )
    smb_vol = detect_volume_info(
        Path("/Volumes/Photos/2025/Japan"),
        mount_output_override=mock_mount,
        platform_override="darwin",
    )
    assert smb_vol.is_network is True
    assert smb_vol.fs_type == "smbfs"
    assert smb_vol.supports_trash is False
    assert smb_vol.recommended_workers == 3

    local_vol = detect_volume_info(
        Path("/Users/bullton/Pictures"),
        mount_output_override=mock_mount,
        platform_override="darwin",
    )
    assert local_vol.is_network is False
    assert local_vol.supports_trash is True
    assert local_vol.recommended_workers >= 2


def test_quarantine_restore_empty_and_permanent_delete_with_xmp(
    db_and_cache: tuple[PhotoDatabase, object],
    tmp_path: Path,
) -> None:
    db, _ = db_and_cache
    lib = tmp_path / "nas_share"
    sub = lib / "2025" / "Tokyo"
    sub.mkdir(parents=True)

    raw_p = sub / "DSC001.ARW"
    raw_p.write_bytes(b"R" * 1024)
    jpg_p = save_rgb_as_jpg(make_sharp_rgb(), sub / "DSC001.JPG")
    xmp_p = sub / "DSC001.xmp"
    xmp_p.write_text("<xmp>sidecar</xmp>")

    vol = VolumeInfo(mount_point=str(lib), fs_type="smbfs", is_network=True, supports_trash=False, recommended_workers=3)
    root_id = db.get_or_create_root(str(lib), vol)
    pair_key = f"{sub}\0dsc001"
    db.upsert_photos_batch(
        [
            PhotoRecord(
                id=0,
                root_id=root_id,
                path=str(raw_p),
                dir_path=str(sub),
                filename="DSC001.ARW",
                stem="DSC001",
                ext=".arw",
                is_raw=True,
                file_size=raw_p.stat().st_size,
                mtime_ns=1,
                capture_ts=1.0,
                width=800,
                height=600,
                pair_key=pair_key,
                paired_path=str(jpg_p),
                sidecars=[str(xmp_p)],
                review_status=ReviewStatus.REJECT,
            ),
            PhotoRecord(
                id=0,
                root_id=root_id,
                path=str(jpg_p),
                dir_path=str(sub),
                filename="DSC001.JPG",
                stem="DSC001",
                ext=".jpg",
                is_raw=False,
                file_size=jpg_p.stat().st_size,
                mtime_ns=1,
                capture_ts=1.0,
                width=800,
                height=600,
                pair_key=pair_key,
                paired_path=str(raw_p),
                review_status=ReviewStatus.UNREVIEWED,
            ),
        ]
    )

    rej_ids = db.get_rejected_photo_ids(root_id)
    plan = build_delete_plan(db, rej_ids, include_paired_raw_jpg=True, include_xmp=True)
    assert plan.primary_count == 1
    assert plan.paired_count == 1
    assert plan.sidecar_count == 1
    assert len(plan.items) == 3

    # 1. Move to same-volume quarantine
    res = execute_delete_plan(db, plan, DeleteMode.QUARANTINE)
    assert res.succeeded_files == 3
    assert res.failed_files == 0
    assert not raw_p.exists() and not jpg_p.exists() and not xmp_p.exists()

    q_dir = lib.resolve() / QUARANTINE_DIR_NAME / "2025" / "Tokyo"
    assert (q_dir / "DSC001.ARW").exists()
    assert (q_dir / "DSC001.JPG").exists()
    assert (q_dir / "DSC001.xmp").exists()

    # 2. Restore from quarantine
    entries = db.list_quarantined_entries(root_id)
    assert len(entries) == 3
    restored_cnt, errs = restore_quarantine_entries(db, [e.id for e in entries])
    assert errs == []
    assert restored_cnt == 3
    assert raw_p.exists() and jpg_p.exists() and xmp_p.exists()

    # 3. Quarantine again and empty permanently
    db.set_review_status(rej_ids, ReviewStatus.REJECT)
    plan2 = build_delete_plan(db, rej_ids, include_paired_raw_jpg=True, include_xmp=True)
    execute_delete_plan(db, plan2, DeleteMode.QUARANTINE)
    del_files, freed_bytes, empty_errs = empty_quarantine(db, lib.resolve(), root_id=root_id)
    assert empty_errs == []
    assert del_files == 3
    assert freed_bytes > 1024
    assert not (lib.resolve() / QUARANTINE_DIR_NAME).exists()


def test_cleanup_non_kept_protects_kept_raw_and_paired_jpg(
    db_and_cache: tuple[PhotoDatabase, object],
    tmp_path: Path,
) -> None:
    db, _ = db_and_cache
    lib = tmp_path / "positive_cull"
    lib.mkdir()

    # 1) Kept RAW + paired JPG + XMP (must be completely protected)
    kept_raw = lib / "KEEP_01.CR3"
    kept_raw.write_bytes(b"KEPT_RAW")
    kept_jpg = save_rgb_as_jpg(make_sharp_rgb(seed=1), lib / "KEEP_01.JPG")
    kept_xmp = lib / "KEEP_01.xmp"
    kept_xmp.write_text("<xmp>keep</xmp>")

    # 2) Unreviewed RAW + paired JPG + XMP (must be included for cleanup)
    drop_raw = lib / "DROP_02.CR3"
    drop_raw.write_bytes(b"DROP_RAW")
    drop_jpg = save_rgb_as_jpg(make_sharp_rgb(seed=2), lib / "DROP_02.JPG")
    drop_xmp = lib / "DROP_02.xmp"
    drop_xmp.write_text("<xmp>drop</xmp>")

    # 3) Explicitly rejected standalone JPG
    rej_jpg = save_rgb_as_jpg(make_sharp_rgb(seed=3), lib / "REJ_03.JPG")

    vol = VolumeInfo(mount_point=str(lib), fs_type="apfs", is_network=False, supports_trash=True, recommended_workers=4)
    root_id = db.get_or_create_root(str(lib), vol)
    pk_keep = f"{lib}\0keep_01"
    pk_drop = f"{lib}\0drop_02"
    db.upsert_photos_batch(
        [
            PhotoRecord(
                id=0, root_id=root_id, path=str(kept_raw), dir_path=str(lib),
                filename="KEEP_01.CR3", stem="KEEP_01", ext=".cr3", is_raw=True,
                file_size=8, mtime_ns=1, capture_ts=1.0, width=800, height=600,
                pair_key=pk_keep, paired_path=str(kept_jpg), sidecars=[str(kept_xmp)],
                review_status=ReviewStatus.KEEP,
            ),
            PhotoRecord(
                id=0, root_id=root_id, path=str(kept_jpg), dir_path=str(lib),
                filename="KEEP_01.JPG", stem="KEEP_01", ext=".jpg", is_raw=False,
                file_size=kept_jpg.stat().st_size, mtime_ns=1, capture_ts=1.0, width=800, height=600,
                pair_key=pk_keep, paired_path=str(kept_raw),
                review_status=ReviewStatus.UNREVIEWED,
            ),
            PhotoRecord(
                id=0, root_id=root_id, path=str(drop_raw), dir_path=str(lib),
                filename="DROP_02.CR3", stem="DROP_02", ext=".cr3", is_raw=True,
                file_size=8, mtime_ns=1, capture_ts=2.0, width=800, height=600,
                pair_key=pk_drop, paired_path=str(drop_jpg), sidecars=[str(drop_xmp)],
                review_status=ReviewStatus.UNREVIEWED,
            ),
            PhotoRecord(
                id=0, root_id=root_id, path=str(drop_jpg), dir_path=str(lib),
                filename="DROP_02.JPG", stem="DROP_02", ext=".jpg", is_raw=False,
                file_size=drop_jpg.stat().st_size, mtime_ns=1, capture_ts=2.0, width=800, height=600,
                pair_key=pk_drop, paired_path=str(drop_raw),
                review_status=ReviewStatus.UNREVIEWED,
            ),
            PhotoRecord(
                id=0, root_id=root_id, path=str(rej_jpg), dir_path=str(lib),
                filename="REJ_03.JPG", stem="REJ_03", ext=".jpg", is_raw=False,
                file_size=rej_jpg.stat().st_size, mtime_ns=1, capture_ts=3.0, width=800, height=600,
                review_status=ReviewStatus.REJECT,
            ),
        ]
    )

    non_kept_ids = db.get_non_kept_photo_ids(root_id, hide_paired_jpg=True)
    # Only DROP_02.CR3 and REJ_03.JPG should be primary targets (KEEP_01.JPG is protected by pair_key)
    assert len(non_kept_ids) == 2

    plan = build_delete_plan(db, non_kept_ids, include_paired_raw_jpg=True, include_xmp=True)
    planned_paths = {item.path for item in plan.items}
    assert str(kept_raw) not in planned_paths
    assert str(kept_jpg) not in planned_paths
    assert str(kept_xmp) not in planned_paths
    assert {str(drop_raw), str(drop_jpg), str(drop_xmp), str(rej_jpg)} == planned_paths

    res = execute_delete_plan(db, plan, DeleteMode.PERMANENT)
    assert res.succeeded_files == 4
    assert kept_raw.exists() and kept_jpg.exists() and kept_xmp.exists()
    assert not drop_raw.exists() and not drop_jpg.exists() and not drop_xmp.exists() and not rej_jpg.exists()


def test_mark_dng_as_keep_and_protect_from_non_kept_cleanup(
    db_and_cache: tuple[PhotoDatabase, object],
    tmp_path: Path,
) -> None:
    db, _ = db_and_cache
    lib = tmp_path / "dng_protect"
    lib.mkdir()

    dng1 = lib / "A.dng"
    dng1.write_bytes(b"DNG1")
    dng2 = lib / "B.DNG"
    dng2.write_bytes(b"DNG2")
    jpg1 = save_rgb_as_jpg(make_sharp_rgb(seed=10), lib / "C.jpg")

    vol = VolumeInfo(mount_point=str(lib), fs_type="apfs", is_network=False, supports_trash=True, recommended_workers=4)
    root_id = db.get_or_create_root(str(lib), vol)
    db.upsert_photos_batch(
        [
            PhotoRecord(
                id=0, root_id=root_id, path=str(dng1), dir_path=str(lib),
                filename="A.dng", stem="A", ext=".dng", is_raw=True,
                file_size=4, mtime_ns=1, capture_ts=1.0, width=800, height=600,
                review_status=ReviewStatus.UNREVIEWED,
            ),
            PhotoRecord(
                id=0, root_id=root_id, path=str(dng2), dir_path=str(lib),
                filename="B.DNG", stem="B", ext=".DNG", is_raw=True,
                file_size=4, mtime_ns=1, capture_ts=2.0, width=800, height=600,
                review_status=ReviewStatus.REJECT,
            ),
            PhotoRecord(
                id=0, root_id=root_id, path=str(jpg1), dir_path=str(lib),
                filename="C.jpg", stem="C", ext=".jpg", is_raw=False,
                file_size=jpg1.stat().st_size, mtime_ns=1, capture_ts=3.0, width=800, height=600,
                review_status=ReviewStatus.UNREVIEWED,
            ),
        ]
    )

    changed = db.mark_extension_as_keep(".dng", root_id=root_id)
    assert changed == 2

    non_kept_ids = db.get_non_kept_photo_ids(root_id)
    assert len(non_kept_ids) == 1
    non_kept = db.get_photos_by_ids(non_kept_ids)
    assert non_kept[0].filename == "C.jpg"


def test_bulk_delete_large_batch_chunking_scandir_cache_and_cancel(
    db_and_cache: tuple[PhotoDatabase, object],
    tmp_path: Path,
    monkeypatch,
) -> None:
    import os
    import threading
    from photo_recycle.models.types import FilterCriteria

    db, _ = db_and_cache
    lib = tmp_path / "bulk_lib"
    dirs = [lib / "dir_a", lib / "dir_b", lib / "dir_c"]
    for d in dirs:
        d.mkdir(parents=True)

    vol = VolumeInfo(mount_point=str(lib), fs_type="apfs", is_network=False, supports_trash=True, recommended_workers=4)
    root_id = db.get_or_create_root(str(lib), vol)

    # Create 1,200 files across 3 directories (> SQLite's 999 variable limit)
    records: list[PhotoRecord] = []
    for i in range(1200):
        d = dirs[i % 3]
        fpath = d / f"IMG_{i:04d}.jpg"
        fpath.write_bytes(b"X" * 32)
        records.append(
            PhotoRecord(
                id=0, root_id=root_id, path=str(fpath), dir_path=str(d),
                filename=fpath.name, stem=fpath.stem, ext=".jpg", is_raw=False,
                file_size=32, mtime_ns=1, capture_ts=float(i), width=100, height=100,
                review_status=ReviewStatus.REJECT,
            )
        )
    db.upsert_photos_batch(records)

    rej_ids = db.get_rejected_photo_ids(root_id)
    assert len(rej_ids) == 1200

    # Verify build_delete_plan runs os.scandir at most ONCE per unique directory (3 total, not 1200!)
    orig_scandir = os.scandir
    scandir_calls = 0

    def counting_scandir(path="."):
        nonlocal scandir_calls
        scandir_calls += 1
        return orig_scandir(path)

    monkeypatch.setattr(os, "scandir", counting_scandir)
    plan = build_delete_plan(db, rej_ids, include_paired_raw_jpg=False, include_xmp=True)
    monkeypatch.undo()

    assert scandir_calls == 3
    assert plan.primary_count == 1200

    # Test cancelling midway: cancel after first wave
    cancel_ev = threading.Event()

    def _on_prog(done: int, total: int, _name: str) -> None:
        if done >= 64:
            cancel_ev.set()

    res_partial = execute_delete_plan(
        db,
        plan,
        DeleteMode.PERMANENT,
        progress_cb=_on_prog,
        cancel_event=cancel_ev,
        max_workers=4,
    )
    assert 64 <= res_partial.succeeded_files < 1200
    remaining = db.query_photos(FilterCriteria(root_id=root_id, category="reject"))
    assert len(remaining) == 1200 - res_partial.succeeded_files

    # Finish deleting remaining items (>1000 chunked SQLite path) and verify detail_cb
    rem_ids = db.get_rejected_photo_ids(root_id)
    plan_rem = build_delete_plan(db, rem_ids, include_paired_raw_jpg=False, include_xmp=True)
    detail_events: list[tuple[int, int, int, int, int, str]] = []
    res_rest = execute_delete_plan(
        db,
        plan_rem,
        DeleteMode.PERMANENT,
        max_workers=4,
        detail_cb=lambda d, t, ok, fail, rec, name: detail_events.append((d, t, ok, fail, rec, name)),
    )
    assert res_rest.succeeded_files == len(rem_ids)
    assert db.get_rejected_photo_ids(root_id) == []
    assert detail_events[0][:5] == (0, len(rem_ids), 0, 0, 0)
    assert detail_events[-1][:5] == (len(rem_ids), len(rem_ids), len(rem_ids), 0, len(rem_ids) * 32)
