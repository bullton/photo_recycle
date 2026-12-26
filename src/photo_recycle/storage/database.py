"""SQLite WAL database for multi-TB photo indexing, triage status, and deletion audit."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, Sequence, TypeVar

from photo_recycle.config import QualityThresholds, get_db_path
from photo_recycle.core.win_fs import normalize_display_path
from photo_recycle.models.types import (
    DefectFlag,
    DeletionLogEntry,
    FilterCriteria,
    PhotoRecord,
    ReviewStatus,
    ScanRoot,
    VolumeInfo,
)

_T = TypeVar("_T")


def _chunks(seq: Sequence[_T], size: int = 500) -> list[Sequence[_T]]:
    """Split a sequence into SQLite-safe chunks below the variable binding limit."""
    return [seq[i : i + size] for i in range(0, len(seq), size)]


def _dir_scope_clause(
    alias: str,
    dir_path: str | Sequence[str] | None,
    include_subdirs: bool,
) -> tuple[str | None, list[object]]:
    """Build SQL predicate restricting queries to one or more dir_paths (optionally with subdirs)."""
    if not dir_path:
        return None, []
    raw_list = [dir_path] if isinstance(dir_path, str) else list(dir_path)
    norms: list[str] = []
    seen: set[str] = set()
    for p in raw_list:
        if not p:
            continue
        norm = normalize_display_path(Path(p).expanduser().resolve())
        if norm not in seen:
            seen.add(norm)
            norms.append(norm)
    if not norms:
        return None, []

    col = f"{alias}.dir_path" if alias else "dir_path"
    if not include_subdirs:
        if len(norms) == 1:
            return f"{col} = ?", [norms[0]]
        placeholders = ",".join("?" for _ in norms)
        return f"{col} IN ({placeholders})", list(norms)

    sub_clauses: list[str] = []
    params: list[object] = []
    for norm in norms:
        base = norm if norm.endswith(os.sep) else (norm + os.sep)
        escaped = base.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sub_clauses.append(f"({col} = ? OR {col} LIKE ? ESCAPE '\\')")
        params.extend((norm, escaped))
    if len(sub_clauses) == 1:
        return sub_clauses[0], params
    return "(" + " OR ".join(sub_clauses) + ")", params


def _row_to_record(row: sqlite3.Row) -> PhotoRecord:
    """Convert a sqlite3.Row into a PhotoRecord dataclass."""
    try:
        exif = json.loads(row["exif_json"] or "{}")
    except json.JSONDecodeError:
        exif = {}
    try:
        sidecars = json.loads(row["sidecars_json"] or "[]")
    except json.JSONDecodeError:
        sidecars = []
    try:
        histogram = json.loads(row["histogram_json"] or "[]")
    except json.JSONDecodeError:
        histogram = []

    return PhotoRecord(
        id=row["id"],
        root_id=row["root_id"],
        path=row["path"],
        dir_path=row["dir_path"],
        filename=row["filename"],
        stem=row["stem"],
        ext=row["ext"],
        is_raw=bool(row["is_raw"]),
        file_size=row["file_size"],
        mtime_ns=row["mtime_ns"],
        capture_ts=row["capture_ts"],
        width=row["width"],
        height=row["height"],
        camera_model=row["camera_model"] or "",
        exif=exif,
        pair_key=row["pair_key"] or "",
        paired_path=row["paired_path"] or "",
        sidecars=sidecars,
        sharpness_score=float(row["sharpness_score"]),
        laplacian_top_k=float(row["laplacian_top_k"]),
        tenengrad_top_k=float(row["tenengrad_top_k"]),
        overexposed_ratio=float(row["overexposed_ratio"]),
        underexposed_ratio=float(row["underexposed_ratio"]),
        mean_luma=float(row["mean_luma"]),
        luma_std=float(row["luma_std"]),
        entropy=float(row["entropy"]),
        histogram=histogram,
        quality_score=float(row["quality_score"]),
        defect_flags=int(row["defect_flags"]),
        dhash=row["dhash"] or "",
        phash=row["phash"] or "",
        burst_group_id=row["burst_group_id"],
        is_burst_best=bool(row["is_burst_best"]),
        rating=int(row["rating"]) if "rating" in row.keys() else 0,
        iso_value=row["iso_value"] if "iso_value" in row.keys() else None,
        safe_shutter_risk=bool(row["safe_shutter_risk"]) if "safe_shutter_risk" in row.keys() else False,
        aesthetic_score=row["aesthetic_score"] if "aesthetic_score" in row.keys() else None,
        is_utility=bool(row["is_utility"]) if "is_utility" in row.keys() else False,
        face_count=int(row["face_count"] or 0) if "face_count" in row.keys() else 0,
        face_quality=row["face_quality"] if "face_quality" in row.keys() else None,
        face_sharpness=row["face_sharpness"] if "face_sharpness" in row.keys() else None,
        min_eye_openness=row["min_eye_openness"] if "min_eye_openness" in row.keys() else None,
        feature_vec=bytes(row["feature_vec"]) if ("feature_vec" in row.keys() and row["feature_vec"] is not None) else None,
        vision_checked=bool(row["vision_checked"]) if "vision_checked" in row.keys() else False,
        focus_x=float(row["focus_x"]) if ("focus_x" in row.keys() and row["focus_x"] is not None) else None,
        focus_y=float(row["focus_y"]) if ("focus_y" in row.keys() and row["focus_y"] is not None) else None,
        focus_label=str(row["focus_label"] or "") if "focus_label" in row.keys() else "",
        review_status=ReviewStatus(row["review_status"]),
        thumb_key=row["thumb_key"] or "",
        scan_status=row["scan_status"] or "done",
        error_msg=row["error_msg"] or "",
    )


class PhotoDatabase:
    """Thread-safe SQLite WAL store for photo metrics, review state, and deletion logs."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=30.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=10000;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS scan_roots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL UNIQUE,
                    volume_type TEXT NOT NULL DEFAULT '',
                    is_network INTEGER NOT NULL DEFAULT 0,
                    last_scan_ts REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    root_id INTEGER NOT NULL REFERENCES scan_roots(id) ON DELETE CASCADE,
                    path TEXT NOT NULL UNIQUE,
                    dir_path TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    stem TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    is_raw INTEGER NOT NULL DEFAULT 0,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    mtime_ns INTEGER NOT NULL DEFAULT 0,
                    capture_ts REAL NOT NULL DEFAULT 0,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    camera_model TEXT NOT NULL DEFAULT '',
                    exif_json TEXT NOT NULL DEFAULT '{}',
                    pair_key TEXT NOT NULL DEFAULT '',
                    paired_path TEXT NOT NULL DEFAULT '',
                    sidecars_json TEXT NOT NULL DEFAULT '[]',
                    sharpness_score REAL NOT NULL DEFAULT 0,
                    laplacian_top_k REAL NOT NULL DEFAULT 0,
                    tenengrad_top_k REAL NOT NULL DEFAULT 0,
                    overexposed_ratio REAL NOT NULL DEFAULT 0,
                    underexposed_ratio REAL NOT NULL DEFAULT 0,
                    mean_luma REAL NOT NULL DEFAULT 0,
                    luma_std REAL NOT NULL DEFAULT 0,
                    entropy REAL NOT NULL DEFAULT 0,
                    histogram_json TEXT NOT NULL DEFAULT '[]',
                    quality_score REAL NOT NULL DEFAULT 0,
                    defect_flags INTEGER NOT NULL DEFAULT 0,
                    dhash TEXT NOT NULL DEFAULT '',
                    phash TEXT NOT NULL DEFAULT '',
                    burst_group_id INTEGER,
                    is_burst_best INTEGER NOT NULL DEFAULT 0,
                    rating INTEGER NOT NULL DEFAULT 0,
                    rating_checked INTEGER NOT NULL DEFAULT 1,
                    iso_value INTEGER,
                    safe_shutter_risk INTEGER NOT NULL DEFAULT 0,
                    aesthetic_score REAL,
                    is_utility INTEGER NOT NULL DEFAULT 0,
                    face_count INTEGER NOT NULL DEFAULT 0,
                    face_quality REAL,
                    face_sharpness REAL,
                    min_eye_openness REAL,
                    feature_vec BLOB,
                    vision_checked INTEGER NOT NULL DEFAULT 0,
                    focus_x REAL,
                    focus_y REAL,
                    focus_label TEXT NOT NULL DEFAULT '',
                    review_status TEXT NOT NULL DEFAULT 'unreviewed',
                    thumb_key TEXT NOT NULL DEFAULT '',
                    scan_status TEXT NOT NULL DEFAULT 'done',
                    error_msg TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_photos_root_status
                    ON photos(root_id, review_status);
                CREATE INDEX IF NOT EXISTS idx_photos_dir
                    ON photos(dir_path);
                CREATE INDEX IF NOT EXISTS idx_photos_burst
                    ON photos(burst_group_id);
                CREATE INDEX IF NOT EXISTS idx_photos_quality
                    ON photos(quality_score);
                CREATE INDEX IF NOT EXISTS idx_photos_sharpness
                    ON photos(sharpness_score);
                CREATE INDEX IF NOT EXISTS idx_photos_pair
                    ON photos(pair_key);

                CREATE TABLE IF NOT EXISTS scanned_dirs (
                    root_id INTEGER NOT NULL REFERENCES scan_roots(id) ON DELETE CASCADE,
                    dir_path TEXT NOT NULL,
                    subdirs_json TEXT NOT NULL DEFAULT '[]',
                    last_scan_ts REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (root_id, dir_path)
                );

                CREATE INDEX IF NOT EXISTS idx_scanned_dirs_root
                    ON scanned_dirs(root_id);

                CREATE TABLE IF NOT EXISTS deletion_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL,
                    photo_id INTEGER,
                    root_id INTEGER NOT NULL,
                    original_path TEXT NOT NULL,
                    quarantine_path TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'primary',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    mode TEXT NOT NULL,
                    deleted_at REAL NOT NULL,
                    restored_at REAL
                );

                CREATE INDEX IF NOT EXISTS idx_del_log_mode_restored
                    ON deletion_log(mode, restored_at);
                """
            )
            cols = {r["name"] for r in cur.execute("PRAGMA table_info(photos)").fetchall()}
            if "rating" not in cols:
                cur.execute("ALTER TABLE photos ADD COLUMN rating INTEGER NOT NULL DEFAULT 0;")
            if "rating_checked" not in cols:
                cur.execute("ALTER TABLE photos ADD COLUMN rating_checked INTEGER NOT NULL DEFAULT 0;")
            for col_name, col_def in (
                ("iso_value", "INTEGER"),
                ("safe_shutter_risk", "INTEGER NOT NULL DEFAULT 0"),
                ("aesthetic_score", "REAL"),
                ("is_utility", "INTEGER NOT NULL DEFAULT 0"),
                ("face_count", "INTEGER NOT NULL DEFAULT 0"),
                ("face_quality", "REAL"),
                ("face_sharpness", "REAL"),
                ("min_eye_openness", "REAL"),
                ("feature_vec", "BLOB"),
                ("vision_checked", "INTEGER NOT NULL DEFAULT 0"),
                ("focus_x", "REAL"),
                ("focus_y", "REAL"),
                ("focus_label", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in cols:
                    cur.execute(f"ALTER TABLE photos ADD COLUMN {col_name} {col_def};")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_photos_rating ON photos(rating);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_photos_aesthetic ON photos(aesthetic_score);")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_or_create_root(self, path: str, volume_info: VolumeInfo) -> int:
        """Register or update a scan root and return its row id."""
        norm_path = normalize_display_path(Path(path).expanduser().resolve())
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                INSERT INTO scan_roots (path, volume_type, is_network, last_scan_ts)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    volume_type = excluded.volume_type,
                    is_network = excluded.is_network
                """,
                (norm_path, volume_info.fs_type, int(volume_info.is_network), time.time()),
            )
            self._conn.commit()
            row = cur.execute("SELECT id FROM scan_roots WHERE path = ?", (norm_path,)).fetchone()
            assert row is not None
            return int(row["id"])

    def touch_root_scan_time(self, root_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE scan_roots SET last_scan_ts = ? WHERE id = ?",
                (time.time(), root_id),
            )
            self._conn.commit()

    def list_roots(self) -> list[ScanRoot]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, path, volume_type, is_network, last_scan_ts "
                "FROM scan_roots ORDER BY last_scan_ts DESC"
            ).fetchall()
            return [
                ScanRoot(
                    id=int(r["id"]),
                    path=r["path"],
                    volume_type=r["volume_type"],
                    is_network=bool(r["is_network"]),
                    last_scan_ts=float(r["last_scan_ts"]),
                )
                for r in rows
            ]

    def get_root_by_id(self, root_id: int) -> ScanRoot | None:
        with self._lock:
            r = self._conn.execute(
                "SELECT id, path, volume_type, is_network, last_scan_ts FROM scan_roots WHERE id = ?",
                (root_id,),
            ).fetchone()
            if not r:
                return None
            return ScanRoot(
                id=int(r["id"]),
                path=r["path"],
                volume_type=r["volume_type"],
                is_network=bool(r["is_network"]),
                last_scan_ts=float(r["last_scan_ts"]),
            )

    def get_existing_file_index(
        self,
        root_id: int,
        target_dir: str | None = None,
        recursive: bool = True,
    ) -> dict[str, tuple[int, int, str, str, int, int, int]]:
        """Map path -> (file_size, mtime_ns, scan_status, review_status, rating_checked, vision_checked, id) for incremental scan."""
        clauses = ["root_id = ?"]
        params: list[object] = [root_id]
        dir_sql, dir_params = _dir_scope_clause("", target_dir, recursive)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, path, file_size, mtime_ns, scan_status, review_status, rating_checked, vision_checked "
                f"FROM photos WHERE {' AND '.join(clauses)}",
                params,
            ).fetchall()
            return {
                r["path"]: (
                    int(r["file_size"]),
                    int(r["mtime_ns"]),
                    r["scan_status"],
                    r["review_status"],
                    int(r["rating_checked"]),
                    int(r["vision_checked"]),
                    int(r["id"]),
                )
                for r in rows
            }

    def get_dir_photo_counts(self, root_id: int | None = None) -> dict[str, int]:
        """Return {dir_path: active_photo_count} from local SQLite for folder tree badges."""
        clauses = ["review_status != 'deleted'"]
        params: list[object] = []
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        sql = f"SELECT dir_path, COUNT(*) AS cnt FROM photos WHERE {' AND '.join(clauses)} GROUP BY dir_path"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return {r["dir_path"]: int(r["cnt"]) for r in rows}

    def mark_dirs_scanned(
        self,
        root_id: int,
        dirs_with_subdirs: Sequence[tuple[str, Sequence[str]]],
    ) -> None:
        """Record walked directories and their immediate subdirectories as completed scans."""
        if not dirs_with_subdirs:
            return
        now_ts = time.time()
        rows: list[tuple[int, str, str, float]] = []
        for dir_p, subs in dirs_with_subdirs:
            norm_dir = str(Path(dir_p).expanduser().resolve())
            norm_subs = [str(Path(s).expanduser().resolve()) for s in subs]
            rows.append((root_id, norm_dir, json.dumps(norm_subs, ensure_ascii=False), now_ts))
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO scanned_dirs (root_id, dir_path, subdirs_json, last_scan_ts)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(root_id, dir_path) DO UPDATE SET
                    subdirs_json = excluded.subdirs_json,
                    last_scan_ts = excluded.last_scan_ts
                """,
                rows,
            )
            self._conn.commit()

    def get_scanned_dirs(self, root_id: int | None = None) -> dict[str, list[str]]:
        """Return {dir_path: [immediate_subdir_paths]} for completed directory scans."""
        clauses: list[str] = []
        params: list[object] = []
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT dir_path, subdirs_json FROM scanned_dirs{where_sql}"
        out: dict[str, list[str]] = {}
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        for r in rows:
            try:
                subs = json.loads(r["subdirs_json"] or "[]")
            except json.JSONDecodeError:
                subs = []
            out[str(r["dir_path"])] = [str(s) for s in subs]
        return out

    def update_vision_batch(
        self,
        updates: list[tuple[float | None, int, int, float | None, float | None, float | None, bytes | None, int, float, int]],
    ) -> None:
        """Batch backfill Vision signals & updated defects for unchanged files."""
        if not updates:
            return
        with self._lock:
            self._conn.executemany(
                """
                UPDATE photos
                SET aesthetic_score = ?, is_utility = ?, face_count = ?,
                    face_quality = ?, face_sharpness = ?, min_eye_openness = ?,
                    feature_vec = ?, defect_flags = ?, quality_score = ?,
                    vision_checked = 1
                WHERE id = ?
                """,
                updates,
            )
            self._conn.commit()

    def update_ratings_batch(self, updates: list[tuple[int, int]]) -> None:
        """Batch update (rating, photo_id) and mark rating_checked = 1."""
        if not updates:
            return
        with self._lock:
            self._conn.executemany(
                "UPDATE photos SET rating = ?, rating_checked = 1 WHERE id = ?",
                updates,
            )
            self._conn.commit()

    def update_photo_rating_metadata(
        self,
        photo_id: int,
        rating: int,
        *,
        sidecars: list[str] | None = None,
        file_size: int | None = None,
        mtime_ns: int | None = None,
    ) -> None:
        """Update photo rating, rating_checked=1, and optionally sidecars_json / file_size / mtime_ns."""
        clamped = max(0, min(5, int(rating)))
        sets = ["rating = ?", "rating_checked = 1"]
        params: list[object] = [clamped]
        if sidecars is not None:
            sets.append("sidecars_json = ?")
            params.append(json.dumps(sidecars, ensure_ascii=False))
        if file_size is not None:
            sets.append("file_size = ?")
            params.append(int(file_size))
        if mtime_ns is not None:
            sets.append("mtime_ns = ?")
            params.append(int(mtime_ns))
        params.append(int(photo_id))
        with self._lock:
            self._conn.execute(
                f"UPDATE photos SET {', '.join(sets)} WHERE id = ?",
                params,
            )
            self._conn.commit()

    def update_photo_focus(
        self,
        photo_id: int,
        focus_x: float,
        focus_y: float,
        focus_label: str,
    ) -> None:
        """Persist lazily detected subject focus coordinates for an existing photo record."""
        with self._lock:
            self._conn.execute(
                "UPDATE photos SET focus_x = ?, focus_y = ?, focus_label = ? WHERE id = ?",
                (float(focus_x), float(focus_y), str(focus_label), int(photo_id)),
            )
            self._conn.commit()

    def sync_paired_ratings(
        self,
        root_id: int,
        target_dir: str | None = None,
        recursive: bool = True,
    ) -> None:
        """Propagate max star rating across paired RAW+JPG assets sharing pair_key."""
        clauses = [
            "root_id = ?",
            "pair_key != ''",
            "review_status != 'deleted'",
            "EXISTS (SELECT 1 FROM photos p3 WHERE p3.root_id = photos.root_id "
            "AND p3.pair_key = photos.pair_key AND p3.review_status != 'deleted' "
            "AND p3.rating > photos.rating)",
        ]
        params: list[object] = [root_id]
        dir_sql, dir_params = _dir_scope_clause("", target_dir, recursive)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            self._conn.execute(
                f"""
                UPDATE photos
                SET rating = (
                    SELECT MAX(p2.rating)
                    FROM photos p2
                    WHERE p2.root_id = photos.root_id
                      AND p2.pair_key = photos.pair_key
                      AND p2.review_status != 'deleted'
                )
                WHERE {' AND '.join(clauses)}
                """,
                params,
            )
            self._conn.commit()

    def update_asset_links(
        self,
        updates: list[tuple[str, str, str, int]],
    ) -> None:
        """Update paired_path, sidecars_json, pair_key for unchanged files whose sidecar/pair changed."""
        if not updates:
            return
        with self._lock:
            self._conn.executemany(
                "UPDATE photos SET pair_key = ?, paired_path = ?, sidecars_json = ? WHERE id = ?",
                updates,
            )
            self._conn.commit()

    def upsert_photos_batch(self, records: list[PhotoRecord]) -> None:
        """Insert or update a batch of analyzed photo records atomically."""
        if not records:
            return
        params = [
            (
                rec.root_id,
                rec.path,
                rec.dir_path,
                rec.filename,
                rec.stem,
                rec.ext,
                int(rec.is_raw),
                rec.file_size,
                rec.mtime_ns,
                rec.capture_ts,
                rec.width,
                rec.height,
                rec.camera_model,
                json.dumps(rec.exif, ensure_ascii=False),
                rec.pair_key,
                rec.paired_path,
                json.dumps(rec.sidecars, ensure_ascii=False),
                rec.sharpness_score,
                rec.laplacian_top_k,
                rec.tenengrad_top_k,
                rec.overexposed_ratio,
                rec.underexposed_ratio,
                rec.mean_luma,
                rec.luma_std,
                rec.entropy,
                json.dumps(rec.histogram),
                rec.quality_score,
                int(rec.defect_flags),
                rec.dhash,
                rec.phash,
                rec.burst_group_id,
                int(rec.is_burst_best),
                int(rec.rating),
                1,
                rec.iso_value,
                int(rec.safe_shutter_risk),
                rec.aesthetic_score,
                int(rec.is_utility),
                rec.face_count,
                rec.face_quality,
                rec.face_sharpness,
                rec.min_eye_openness,
                rec.feature_vec,
                int(rec.vision_checked),
                rec.focus_x,
                rec.focus_y,
                rec.focus_label,
                str(rec.review_status),
                rec.thumb_key,
                rec.scan_status,
                rec.error_msg,
            )
            for rec in records
        ]
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO photos (
                    root_id, path, dir_path, filename, stem, ext, is_raw,
                    file_size, mtime_ns, capture_ts, width, height, camera_model,
                    exif_json, pair_key, paired_path, sidecars_json,
                    sharpness_score, laplacian_top_k, tenengrad_top_k,
                    overexposed_ratio, underexposed_ratio, mean_luma, luma_std,
                    entropy, histogram_json, quality_score, defect_flags,
                    dhash, phash, burst_group_id, is_burst_best,
                    rating, rating_checked, iso_value, safe_shutter_risk,
                    aesthetic_score, is_utility, face_count, face_quality,
                    face_sharpness, min_eye_openness, feature_vec, vision_checked,
                    focus_x, focus_y, focus_label,
                    review_status, thumb_key, scan_status, error_msg
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?
                )
                ON CONFLICT(path) DO UPDATE SET
                    root_id = excluded.root_id,
                    dir_path = excluded.dir_path,
                    filename = excluded.filename,
                    stem = excluded.stem,
                    ext = excluded.ext,
                    is_raw = excluded.is_raw,
                    file_size = excluded.file_size,
                    mtime_ns = excluded.mtime_ns,
                    capture_ts = excluded.capture_ts,
                    width = excluded.width,
                    height = excluded.height,
                    camera_model = excluded.camera_model,
                    exif_json = excluded.exif_json,
                    pair_key = excluded.pair_key,
                    paired_path = excluded.paired_path,
                    sidecars_json = excluded.sidecars_json,
                    sharpness_score = excluded.sharpness_score,
                    laplacian_top_k = excluded.laplacian_top_k,
                    tenengrad_top_k = excluded.tenengrad_top_k,
                    overexposed_ratio = excluded.overexposed_ratio,
                    underexposed_ratio = excluded.underexposed_ratio,
                    mean_luma = excluded.mean_luma,
                    luma_std = excluded.luma_std,
                    entropy = excluded.entropy,
                    histogram_json = excluded.histogram_json,
                    quality_score = excluded.quality_score,
                    defect_flags = excluded.defect_flags,
                    dhash = excluded.dhash,
                    phash = excluded.phash,
                    rating = excluded.rating,
                    rating_checked = excluded.rating_checked,
                    iso_value = excluded.iso_value,
                    safe_shutter_risk = excluded.safe_shutter_risk,
                    aesthetic_score = excluded.aesthetic_score,
                    is_utility = excluded.is_utility,
                    face_count = excluded.face_count,
                    face_quality = excluded.face_quality,
                    face_sharpness = excluded.face_sharpness,
                    min_eye_openness = excluded.min_eye_openness,
                    feature_vec = excluded.feature_vec,
                    vision_checked = excluded.vision_checked,
                    focus_x = excluded.focus_x,
                    focus_y = excluded.focus_y,
                    focus_label = excluded.focus_label,
                    thumb_key = excluded.thumb_key,
                    scan_status = excluded.scan_status,
                    error_msg = excluded.error_msg,
                    review_status = CASE
                        WHEN photos.review_status = 'deleted' THEN 'unreviewed'
                        ELSE photos.review_status
                    END
                """,
                params,
            )
            self._conn.commit()

    def get_all_root_photos(self, root_id: int) -> list[PhotoRecord]:
        """Return all non-deleted photo records belonging to root_id."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM photos WHERE root_id = ? AND review_status != 'deleted' ORDER BY path ASC",
                (root_id,),
            ).fetchall()
            return [_row_to_record(r) for r in rows]

    def get_photos_under_dir(self, dir_path: str) -> list[PhotoRecord]:
        """Return all non-deleted photos under dir_path across any root_id (for portable export merge)."""
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs=True)
        if not dir_sql:
            return []
        sql = f"SELECT * FROM photos WHERE review_status != 'deleted' AND {dir_sql} ORDER BY path ASC"
        with self._lock:
            rows = self._conn.execute(sql, dir_params).fetchall()
            return [_row_to_record(r) for r in rows]

    def get_scanned_dirs_under_dir(self, dir_path: str) -> dict[str, list[str]]:
        """Return {dir_path: [immediate_subdirs]} for all scanned dirs under dir_path across any root_id."""
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs=True)
        if not dir_sql:
            return {}
        sql = f"SELECT dir_path, subdirs_json FROM scanned_dirs WHERE {dir_sql} ORDER BY last_scan_ts ASC"
        out: dict[str, list[str]] = {}
        with self._lock:
            rows = self._conn.execute(sql, dir_params).fetchall()
        for r in rows:
            try:
                subs = json.loads(r["subdirs_json"] or "[]")
            except json.JSONDecodeError:
                subs = []
            out[str(r["dir_path"])] = [str(s) for s in subs]
        return out

    def get_root_photo_count(self, root_id: int) -> int:
        """Return count of non-deleted photos indexed under root_id."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM photos WHERE root_id = ? AND review_status != 'deleted'",
                (root_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def upsert_imported_photos_batch(
        self,
        records: list[PhotoRecord],
        overwrite_existing: bool = False,
    ) -> int:
        """Import portable PhotoRecords; preserves local rows unless overwrite_existing=True."""
        if not records:
            return 0
        params = [
            (
                rec.root_id,
                rec.path,
                rec.dir_path,
                rec.filename,
                rec.stem,
                rec.ext,
                int(rec.is_raw),
                rec.file_size,
                rec.mtime_ns,
                rec.capture_ts,
                rec.width,
                rec.height,
                rec.camera_model,
                json.dumps(rec.exif, ensure_ascii=False),
                rec.pair_key,
                rec.paired_path,
                json.dumps(rec.sidecars, ensure_ascii=False),
                rec.sharpness_score,
                rec.laplacian_top_k,
                rec.tenengrad_top_k,
                rec.overexposed_ratio,
                rec.underexposed_ratio,
                rec.mean_luma,
                rec.luma_std,
                rec.entropy,
                json.dumps(rec.histogram),
                rec.quality_score,
                int(rec.defect_flags),
                rec.dhash,
                rec.phash,
                rec.burst_group_id,
                int(rec.is_burst_best),
                int(rec.rating),
                1,
                rec.iso_value,
                int(rec.safe_shutter_risk),
                rec.aesthetic_score,
                int(rec.is_utility),
                rec.face_count,
                rec.face_quality,
                rec.face_sharpness,
                rec.min_eye_openness,
                rec.feature_vec,
                int(rec.vision_checked),
                rec.focus_x,
                rec.focus_y,
                rec.focus_label,
                str(rec.review_status),
                rec.thumb_key,
                rec.scan_status,
                rec.error_msg,
            )
            for rec in records
        ]
        conflict_sql = (
            """
            ON CONFLICT(path) DO UPDATE SET
                root_id = excluded.root_id,
                dir_path = excluded.dir_path,
                filename = excluded.filename,
                stem = excluded.stem,
                ext = excluded.ext,
                is_raw = excluded.is_raw,
                file_size = excluded.file_size,
                mtime_ns = excluded.mtime_ns,
                capture_ts = excluded.capture_ts,
                width = excluded.width,
                height = excluded.height,
                camera_model = excluded.camera_model,
                exif_json = excluded.exif_json,
                pair_key = excluded.pair_key,
                paired_path = excluded.paired_path,
                sidecars_json = excluded.sidecars_json,
                sharpness_score = excluded.sharpness_score,
                laplacian_top_k = excluded.laplacian_top_k,
                tenengrad_top_k = excluded.tenengrad_top_k,
                overexposed_ratio = excluded.overexposed_ratio,
                underexposed_ratio = excluded.underexposed_ratio,
                mean_luma = excluded.mean_luma,
                luma_std = excluded.luma_std,
                entropy = excluded.entropy,
                histogram_json = excluded.histogram_json,
                quality_score = excluded.quality_score,
                defect_flags = excluded.defect_flags,
                dhash = excluded.dhash,
                phash = excluded.phash,
                burst_group_id = excluded.burst_group_id,
                is_burst_best = excluded.is_burst_best,
                rating = excluded.rating,
                rating_checked = excluded.rating_checked,
                iso_value = excluded.iso_value,
                safe_shutter_risk = excluded.safe_shutter_risk,
                aesthetic_score = excluded.aesthetic_score,
                is_utility = excluded.is_utility,
                face_count = excluded.face_count,
                face_quality = excluded.face_quality,
                face_sharpness = excluded.face_sharpness,
                min_eye_openness = excluded.min_eye_openness,
                feature_vec = excluded.feature_vec,
                vision_checked = excluded.vision_checked,
                focus_x = excluded.focus_x,
                focus_y = excluded.focus_y,
                focus_label = excluded.focus_label,
                review_status = excluded.review_status,
                thumb_key = excluded.thumb_key,
                scan_status = excluded.scan_status,
                error_msg = excluded.error_msg
            """
            if overwrite_existing
            else "ON CONFLICT(path) DO NOTHING"
        )
        with self._lock:
            before = self._conn.total_changes
            self._conn.executemany(
                f"""
                INSERT INTO photos (
                    root_id, path, dir_path, filename, stem, ext, is_raw,
                    file_size, mtime_ns, capture_ts, width, height, camera_model,
                    exif_json, pair_key, paired_path, sidecars_json,
                    sharpness_score, laplacian_top_k, tenengrad_top_k,
                    overexposed_ratio, underexposed_ratio, mean_luma, luma_std,
                    entropy, histogram_json, quality_score, defect_flags,
                    dhash, phash, burst_group_id, is_burst_best,
                    rating, rating_checked, iso_value, safe_shutter_risk,
                    aesthetic_score, is_utility, face_count, face_quality,
                    face_sharpness, min_eye_openness, feature_vec, vision_checked,
                    focus_x, focus_y, focus_label,
                    review_status, thumb_key, scan_status, error_msg
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?
                )
                {conflict_sql}
                """,
                params,
            )
            self._conn.commit()
            return int(self._conn.total_changes - before)

    def remove_missing_paths(
        self,
        root_id: int,
        valid_paths: set[str],
        target_dir: str | None = None,
        recursive: bool = True,
    ) -> int:
        """Delete stale non-deleted records whose files no longer exist on disk within target_dir scope."""
        clauses = ["root_id = ?", "review_status != 'deleted'"]
        params: list[object] = [root_id]
        dir_sql, dir_params = _dir_scope_clause("", target_dir, recursive)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, path FROM photos WHERE {' AND '.join(clauses)}",
                params,
            ).fetchall()
            stale_ids = [(int(r["id"]),) for r in rows if r["path"] not in valid_paths]
            if not stale_ids:
                return 0
            self._conn.executemany("DELETE FROM photos WHERE id = ?", stale_ids)
            self._conn.commit()
            return len(stale_ids)

    def get_active_photos_for_clustering(
        self,
        root_id: int,
        target_dir: str | None = None,
        recursive: bool = True,
    ) -> list[PhotoRecord]:
        """Fetch active scanned photos for burst & duplicate clustering."""
        clauses = ["root_id = ?", "review_status != 'deleted'", "scan_status = 'done'"]
        params: list[object] = [root_id]
        dir_sql, dir_params = _dir_scope_clause("", target_dir, recursive)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT * FROM photos
                WHERE {' AND '.join(clauses)}
                ORDER BY dir_path ASC, capture_ts ASC, filename ASC
                """,
                params,
            ).fetchall()
            return [_row_to_record(r) for r in rows]

    def update_burst_results(self, updates: list[tuple[int | None, int, int, int]]) -> None:
        """Batch update (burst_group_id, is_burst_best, defect_flags, id)."""
        if not updates:
            return
        with self._lock:
            self._conn.executemany(
                """
                UPDATE photos
                SET burst_group_id = ?, is_burst_best = ?, defect_flags = ?
                WHERE id = ?
                """,
                updates,
            )
            self._conn.commit()

    def recompute_defects_with_thresholds(
        self,
        root_id: int | None,
        thresholds: QualityThresholds,
        evaluator: Callable[..., tuple[int, float]],
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> int:
        """Re-evaluate quality flags & scores from stored raw + Vision metrics without rescanning."""
        clauses = ["review_status != 'deleted'", "scan_status = 'done'"]
        params: list[object] = []
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            sql = (
                "SELECT id, sharpness_score, overexposed_ratio, underexposed_ratio, "
                "mean_luma, luma_std, entropy, quality_score, defect_flags, "
                "safe_shutter_risk, aesthetic_score, is_utility, face_count, "
                "face_quality, face_sharpness, min_eye_openness FROM photos "
                f"WHERE {' AND '.join(clauses)}"
            )
            rows = self._conn.execute(sql, params).fetchall()
            updates: list[tuple[int, float, int]] = []
            for r in rows:
                new_flags, new_score = evaluator(
                    float(r["sharpness_score"]),
                    float(r["overexposed_ratio"]),
                    float(r["underexposed_ratio"]),
                    float(r["mean_luma"]),
                    float(r["luma_std"]),
                    float(r["entropy"]),
                    thresholds,
                    int(r["defect_flags"]),
                    safe_shutter_risk=bool(r["safe_shutter_risk"]),
                    aesthetic_score=r["aesthetic_score"],
                    is_utility=bool(r["is_utility"]),
                    face_count=int(r["face_count"] or 0),
                    face_quality=r["face_quality"],
                    face_sharpness=r["face_sharpness"],
                    min_eye_openness=r["min_eye_openness"],
                )
                if new_flags != int(r["defect_flags"]) or abs(new_score - float(r["quality_score"])) > 0.01:
                    updates.append((new_flags, new_score, int(r["id"])))
            if updates:
                self._conn.executemany(
                    "UPDATE photos SET defect_flags = ?, quality_score = ? WHERE id = ?",
                    updates,
                )
                self._conn.commit()
            return len(updates)

    def _build_where_clause(self, criteria: FilterCriteria) -> tuple[str, list[object]]:
        clauses = ["p.review_status != 'deleted'"]
        params: list[object] = []

        if criteria.root_id is not None:
            clauses.append("p.root_id = ?")
            params.append(criteria.root_id)

        dir_sql, dir_params = _dir_scope_clause(
            "p",
            criteria.dir_paths if criteria.dir_paths else criteria.dir_path,
            criteria.include_subdirs,
        )
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)

        if criteria.hide_paired_jpg:
            clauses.append(
                "(p.is_raw = 1 OR p.paired_path = '' OR NOT EXISTS ("
                "SELECT 1 FROM photos r WHERE r.root_id = p.root_id AND r.pair_key = p.pair_key "
                "AND r.is_raw = 1 AND r.review_status != 'deleted'))"
            )

        cat = criteria.category
        if cat == "suspect":
            clauses.append("p.defect_flags != 0")
        elif cat == "blurry":
            clauses.append("(p.defect_flags & ?) != 0")
            params.append(int(DefectFlag.BLURRY))
        elif cat == "exposure":
            mask = int(
                DefectFlag.OVEREXPOSED
                | DefectFlag.UNDEREXPOSED
                | DefectFlag.DARK_OR_LENSCAP
                | DefectFlag.LOW_INFO_SOLID
            )
            clauses.append("(p.defect_flags & ?) != 0")
            params.append(mask)
        elif cat == "burst":
            mask = int(DefectFlag.BURST_REDUNDANT | DefectFlag.EXACT_DUPLICATE)
            clauses.append("(p.defect_flags & ?) != 0")
            params.append(mask)
        elif cat == "portrait":
            mask = int(DefectFlag.EYES_CLOSED | DefectFlag.FACE_BLURRY)
            clauses.append("(p.defect_flags & ?) != 0")
            params.append(mask)
        elif cat == "low_aesthetic":
            clauses.append("(p.defect_flags & ?) != 0")
            params.append(int(DefectFlag.UTILITY_OR_LOW_AESTHETIC))
        elif cat == "reject":
            clauses.append("p.review_status = 'reject'")
        elif cat == "keep":
            clauses.append("p.review_status = 'keep'")
        elif cat == "unreviewed":
            clauses.append("p.review_status = 'unreviewed'")

        if criteria.search_text.strip():
            like = f"%{criteria.search_text.strip()}%"
            clauses.append("(p.filename LIKE ? OR p.dir_path LIKE ? OR p.camera_model LIKE ?)")
            params.extend([like, like, like])

        rf = criteria.rating_filter
        if rf == "rated":
            clauses.append("p.rating >= 1")
        elif rf == "unrated":
            clauses.append("p.rating = 0")
        elif rf == "2+":
            clauses.append("p.rating >= 2")
        elif rf == "3+":
            clauses.append("p.rating >= 3")
        elif rf == "4+":
            clauses.append("p.rating >= 4")
        elif rf == "5":
            clauses.append("p.rating >= 5")

        return " AND ".join(clauses), params

    def query_photos(self, criteria: FilterCriteria) -> list[PhotoRecord]:
        """Query filtered & sorted photos for the virtual grid model."""
        where_sql, params = self._build_where_clause(criteria)
        order_map = {
            "quality_asc": "p.quality_score ASC, p.capture_ts DESC",
            "quality_desc": "p.quality_score DESC, p.capture_ts DESC",
            "sharpness_asc": "p.sharpness_score ASC, p.capture_ts DESC",
            "aesthetic_asc": "COALESCE(p.aesthetic_score, 99.0) ASC, p.quality_score ASC",
            "aesthetic_desc": "COALESCE(p.aesthetic_score, -99.0) DESC, p.quality_score DESC",
            "rating_desc": "p.rating DESC, p.quality_score DESC, p.capture_ts DESC",
            "rating_asc": "p.rating ASC, p.quality_score ASC, p.capture_ts DESC",
            "capture_desc": "p.capture_ts DESC, p.filename ASC",
            "capture_asc": "p.capture_ts ASC, p.filename ASC",
            "name_asc": "p.filename ASC",
            "size_desc": "p.file_size DESC",
        }
        order_sql = order_map.get(criteria.sort_by, "p.quality_score ASC, p.capture_ts DESC")
        sql = f"SELECT p.* FROM photos p WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?"
        params.extend([criteria.limit, criteria.offset])

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [_row_to_record(r) for r in rows]

    def get_category_counts(
        self,
        root_id: int | None = None,
        hide_paired_jpg: bool = True,
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> dict[str, int]:
        """Compute counts for every filter pill in a single SQL pass."""
        base_clauses = ["p.review_status != 'deleted'"]
        params: list[object] = []
        if root_id is not None:
            base_clauses.append("p.root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("p", dir_path, include_subdirs)
        if dir_sql:
            base_clauses.append(dir_sql)
            params.extend(dir_params)
        if hide_paired_jpg:
            base_clauses.append(
                "(p.is_raw = 1 OR p.paired_path = '' OR NOT EXISTS ("
                "SELECT 1 FROM photos r WHERE r.root_id = p.root_id AND r.pair_key = p.pair_key "
                "AND r.is_raw = 1 AND r.review_status != 'deleted'))"
            )
        where_sql = " AND ".join(base_clauses)
        exp_mask = int(
            DefectFlag.OVEREXPOSED
            | DefectFlag.UNDEREXPOSED
            | DefectFlag.DARK_OR_LENSCAP
            | DefectFlag.LOW_INFO_SOLID
        )
        burst_mask = int(DefectFlag.BURST_REDUNDANT | DefectFlag.EXACT_DUPLICATE)
        blur_mask = int(DefectFlag.BLURRY)
        portrait_mask = int(DefectFlag.EYES_CLOSED | DefectFlag.FACE_BLURRY)
        aesthetic_mask = int(DefectFlag.UTILITY_OR_LOW_AESTHETIC)

        sql = f"""
        SELECT
            COUNT(*) AS total_cnt,
            SUM(CASE WHEN p.defect_flags != 0 THEN 1 ELSE 0 END) AS suspect_cnt,
            SUM(CASE WHEN (p.defect_flags & {blur_mask}) != 0 THEN 1 ELSE 0 END) AS blurry_cnt,
            SUM(CASE WHEN (p.defect_flags & {exp_mask}) != 0 THEN 1 ELSE 0 END) AS exposure_cnt,
            SUM(CASE WHEN (p.defect_flags & {burst_mask}) != 0 THEN 1 ELSE 0 END) AS burst_cnt,
            SUM(CASE WHEN (p.defect_flags & {portrait_mask}) != 0 THEN 1 ELSE 0 END) AS portrait_cnt,
            SUM(CASE WHEN (p.defect_flags & {aesthetic_mask}) != 0 THEN 1 ELSE 0 END) AS low_aesthetic_cnt,
            SUM(CASE WHEN p.review_status = 'reject' THEN 1 ELSE 0 END) AS reject_cnt,
            SUM(CASE WHEN p.review_status = 'keep' THEN 1 ELSE 0 END) AS keep_cnt,
            SUM(CASE WHEN p.review_status = 'unreviewed' THEN 1 ELSE 0 END) AS unreviewed_cnt,
            COALESCE(SUM(CASE WHEN p.review_status = 'reject' THEN p.file_size ELSE 0 END), 0) AS reject_bytes
        FROM photos p
        WHERE {where_sql}
        """
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            assert row is not None
            total_cnt = int(row["total_cnt"] or 0)
            keep_cnt = int(row["keep_cnt"] or 0)
            return {
                "all": total_cnt,
                "suspect": int(row["suspect_cnt"] or 0),
                "blurry": int(row["blurry_cnt"] or 0),
                "exposure": int(row["exposure_cnt"] or 0),
                "burst": int(row["burst_cnt"] or 0),
                "portrait": int(row["portrait_cnt"] or 0),
                "low_aesthetic": int(row["low_aesthetic_cnt"] or 0),
                "reject": int(row["reject_cnt"] or 0),
                "keep": keep_cnt,
                "unreviewed": int(row["unreviewed_cnt"] or 0),
                "non_keep": max(0, total_cnt - keep_cnt),
                "reject_bytes": int(row["reject_bytes"] or 0),
            }

    def get_photo_by_id(self, photo_id: int) -> PhotoRecord | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
            return _row_to_record(r) if r else None

    def get_photos_by_ids(self, photo_ids: list[int]) -> list[PhotoRecord]:
        if not photo_ids:
            return []
        unique_ids = list(dict.fromkeys(photo_ids))
        results: list[PhotoRecord] = []
        with self._lock:
            for chunk in _chunks(unique_ids):
                placeholders = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"SELECT * FROM photos WHERE id IN ({placeholders})",
                    list(chunk),
                ).fetchall()
                results.extend(_row_to_record(r) for r in rows)
        return results

    def get_rejected_photo_ids(
        self,
        root_id: int | None = None,
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> list[int]:
        clauses = ["review_status = 'reject'"]
        params: list[object] = []
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id FROM photos WHERE {' AND '.join(clauses)}",
                params,
            ).fetchall()
            return [int(r["id"]) for r in rows]

    def get_non_kept_photo_ids(
        self,
        root_id: int | None = None,
        hide_paired_jpg: bool = True,
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> list[int]:
        """Return IDs of unreviewed/rejected photos, protecting kept items and their RAW+JPG pairs."""
        clauses = [
            "p.review_status IN ('unreviewed', 'reject')",
            "(p.pair_key = '' OR NOT EXISTS ("
            "SELECT 1 FROM photos k WHERE k.root_id = p.root_id AND k.pair_key = p.pair_key "
            "AND k.review_status = 'keep'))",
        ]
        params: list[object] = []
        if root_id is not None:
            clauses.append("p.root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("p", dir_path, include_subdirs)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        if hide_paired_jpg:
            clauses.append(
                "(p.is_raw = 1 OR p.paired_path = '' OR NOT EXISTS ("
                "SELECT 1 FROM photos r WHERE r.root_id = p.root_id AND r.pair_key = p.pair_key "
                "AND r.is_raw = 1 AND r.review_status != 'deleted'))"
            )
        sql = f"SELECT p.id FROM photos p WHERE {' AND '.join(clauses)}"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [int(r["id"]) for r in rows]

    def get_burst_group_photos(self, burst_group_id: int) -> list[PhotoRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM photos
                WHERE burst_group_id = ? AND review_status != 'deleted'
                ORDER BY capture_ts ASC, filename ASC
                """,
                (burst_group_id,),
            ).fetchall()
            return [_row_to_record(r) for r in rows]

    def get_paired_photos(self, pair_keys: list[str], root_id: int | None = None) -> list[PhotoRecord]:
        if not pair_keys:
            return []
        unique_keys = list(dict.fromkeys(pair_keys))
        results: list[PhotoRecord] = []
        with self._lock:
            for chunk in _chunks(unique_keys):
                placeholders = ",".join("?" for _ in chunk)
                sql = f"SELECT * FROM photos WHERE pair_key IN ({placeholders}) AND review_status != 'deleted'"
                params: list[object] = list(chunk)
                if root_id is not None:
                    sql += " AND root_id = ?"
                    params.append(root_id)
                rows = self._conn.execute(sql, params).fetchall()
                results.extend(_row_to_record(r) for r in rows)
        return results

    def set_review_status(self, photo_ids: list[int], status: ReviewStatus) -> int:
        if not photo_ids:
            return 0
        unique_ids = list(dict.fromkeys(photo_ids))
        updated = 0
        with self._lock:
            for chunk in _chunks(unique_ids):
                placeholders = ",".join("?" for _ in chunk)
                cur = self._conn.execute(
                    f"UPDATE photos SET review_status = ? WHERE id IN ({placeholders}) AND review_status != 'deleted'",
                    [str(status), *chunk],
                )
                updated += cur.rowcount
            self._conn.commit()
            return updated

    def mark_rated_as_keep(
        self,
        root_id: int | None = None,
        min_rating: int = 1,
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> int:
        """Mark all photos with star rating >= min_rating as KEEP (except already deleted)."""
        clauses = ["review_status != 'deleted'", "review_status != 'keep'", "rating >= ?"]
        params: list[object] = [min_rating]
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE photos SET review_status = 'keep' WHERE {' AND '.join(clauses)}",
                params,
            )
            self._conn.commit()
            return cur.rowcount

    def mark_extension_as_keep(
        self,
        ext: str,
        root_id: int | None = None,
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> int:
        """Mark all non-deleted photos matching ext (e.g. '.dng') as KEEP."""
        norm_ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        clauses = ["review_status != 'deleted'", "review_status != 'keep'", "LOWER(ext) = ?"]
        params: list[object] = [norm_ext]
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE photos SET review_status = 'keep' WHERE {' AND '.join(clauses)}",
                params,
            )
            self._conn.commit()
            return cur.rowcount

    def mark_burst_non_best_reject(
        self,
        root_id: int | None = None,
        dir_path: str | Sequence[str] | None = None,
        include_subdirs: bool = False,
    ) -> int:
        """Mark all burst-redundant (non-best) photos as reject."""
        clauses = [
            "review_status = 'unreviewed'",
            "(defect_flags & ?) != 0",
            "is_burst_best = 0",
        ]
        params: list[object] = [int(DefectFlag.BURST_REDUNDANT)]
        if root_id is not None:
            clauses.append("root_id = ?")
            params.append(root_id)
        dir_sql, dir_params = _dir_scope_clause("", dir_path, include_subdirs)
        if dir_sql:
            clauses.append(dir_sql)
            params.extend(dir_params)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE photos SET review_status = 'reject' WHERE {' AND '.join(clauses)}",
                params,
            )
            self._conn.commit()
            return cur.rowcount

    def mark_deleted(self, photo_ids: list[int]) -> None:
        if not photo_ids:
            return
        unique_ids = list(dict.fromkeys(photo_ids))
        with self._lock:
            for chunk in _chunks(unique_ids):
                placeholders = ",".join("?" for _ in chunk)
                self._conn.execute(
                    f"UPDATE photos SET review_status = 'deleted' WHERE id IN ({placeholders})",
                    list(chunk),
                )
            self._conn.commit()

    def record_deletion_logs(
        self,
        entries: list[tuple[str, int | None, int, str, str, str, int, str, float]],
    ) -> None:
        """Insert deletion log tuples: (batch_id, photo_id, root_id, orig, quar, role, size, mode, ts)."""
        if not entries:
            return
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO deletion_log (
                    batch_id, photo_id, root_id, original_path, quarantine_path,
                    role, file_size, mode, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                entries,
            )
            self._conn.commit()

    def list_quarantined_entries(self, root_id: int | None = None) -> list[DeletionLogEntry]:
        with self._lock:
            sql = (
                "SELECT * FROM deletion_log "
                "WHERE mode = 'quarantine' AND restored_at IS NULL AND quarantine_path != ''"
            )
            params: list[object] = []
            if root_id is not None:
                sql += " AND root_id = ?"
                params.append(root_id)
            sql += " ORDER BY deleted_at DESC, id DESC"
            rows = self._conn.execute(sql, params).fetchall()
            return [
                DeletionLogEntry(
                    id=int(r["id"]),
                    batch_id=r["batch_id"],
                    photo_id=r["photo_id"],
                    root_id=int(r["root_id"]),
                    original_path=r["original_path"],
                    quarantine_path=r["quarantine_path"],
                    role=r["role"],
                    file_size=int(r["file_size"]),
                    mode=r["mode"],
                    deleted_at=float(r["deleted_at"]),
                    restored_at=r["restored_at"],
                )
                for r in rows
            ]

    def get_quarantined_entries_by_ids(self, log_ids: list[int]) -> list[DeletionLogEntry]:
        if not log_ids:
            return []
        unique_ids = list(dict.fromkeys(log_ids))
        entries: list[DeletionLogEntry] = []
        with self._lock:
            for chunk in _chunks(unique_ids):
                placeholders = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"SELECT * FROM deletion_log WHERE id IN ({placeholders}) AND restored_at IS NULL",
                    list(chunk),
                ).fetchall()
                entries.extend(
                    DeletionLogEntry(
                        id=int(r["id"]),
                        batch_id=r["batch_id"],
                        photo_id=r["photo_id"],
                        root_id=int(r["root_id"]),
                        original_path=r["original_path"],
                        quarantine_path=r["quarantine_path"],
                        role=r["role"],
                        file_size=int(r["file_size"]),
                        mode=r["mode"],
                        deleted_at=float(r["deleted_at"]),
                        restored_at=r["restored_at"],
                    )
                    for r in rows
                )
        return entries

    def mark_log_restored(self, log_ids: list[int], photo_ids: list[int]) -> None:
        now = time.time()
        with self._lock:
            for chunk in _chunks(list(dict.fromkeys(log_ids))):
                ph = ",".join("?" for _ in chunk)
                self._conn.execute(
                    f"UPDATE deletion_log SET restored_at = ? WHERE id IN ({ph})",
                    [now, *chunk],
                )
            for chunk in _chunks(list(dict.fromkeys(photo_ids))):
                ph2 = ",".join("?" for _ in chunk)
                self._conn.execute(
                    f"UPDATE photos SET review_status = 'unreviewed' WHERE id IN ({ph2})",
                    list(chunk),
                )
            self._conn.commit()

    def mark_quarantine_emptied(self, root_id: int | None = None) -> None:
        now = time.time()
        with self._lock:
            sql = (
                "UPDATE deletion_log SET mode = 'permanent', quarantine_path = '', restored_at = COALESCE(restored_at, ?) "
                "WHERE mode = 'quarantine' AND restored_at IS NULL"
            )
            params: list[object] = [now]
            if root_id is not None:
                sql += " AND root_id = ?"
                params.append(root_id)
            self._conn.execute(sql, params)
            self._conn.commit()
