"""Tests for Plan 1 (Apple Vision AI, semantic clustering, portrait/aesthetic) and Plan 2 (high-ISO, safe-shutter)."""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import cv2
import numpy as np

from photo_recycle.config import QualityThresholds
from photo_recycle.core.ai import (
    analyze_with_ai,
    detect_ai_focus_candidates,
    get_active_ai_backend,
    get_ai_backend_label,
    is_ai_backend_available,
    register_ai_backend,
    unregister_ai_backend,
)
from photo_recycle.core.ai.apple_vision import AppleVisionBackend
from photo_recycle.core.ai.base import AIBackend
from photo_recycle.core.clustering import cluster_photos
from photo_recycle.core.quality import (
    analyze_image_quality,
    compute_block_top_k_sharpness,
    evaluate_defects,
    is_safe_shutter_risk,
)
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.core.vision_ai import _eye_aspect_ratio, analyze_with_apple_vision
from photo_recycle.models.types import (
    DefectFlag,
    FilterCriteria,
    FocusResult,
    PhotoRecord,
    VisionMetrics,
)
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from tests.conftest import make_blurred_rgb, make_sharp_rgb, make_solid_rgb, save_rgb_as_jpg


def test_high_iso_denoising_prevents_grain_false_sharpness() -> None:
    th = QualityThresholds()
    blur = make_blurred_rgb(ksize=39)
    rng = np.random.default_rng(123)
    # Add heavy high-ISO sensor grain to a blurred image
    noise = rng.normal(0.0, 18.0, size=blur.shape)
    noisy_blur = np.clip(blur.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    gray_noisy_blur = cv2.cvtColor(noisy_blur, cv2.COLOR_RGB2GRAY)

    # Without high-ISO denoising, grain inflates sharpness; with ISO=12800 denoising it drops sharply
    raw_score, _, _ = compute_block_top_k_sharpness(gray_noisy_blur, iso_value=None)
    iso_score, _, _ = compute_block_top_k_sharpness(gray_noisy_blur, iso_value=12800)
    assert raw_score > iso_score + 15.0

    m_iso = analyze_image_quality(noisy_blur, th, iso_value=12800)
    assert m_iso.defect_flags & DefectFlag.BLURRY

    # Genuine sharp photo at high ISO should still pass as sharp
    sharp = make_sharp_rgb(seed=55)
    noisy_sharp = np.clip(sharp.astype(np.float32) + noise * 0.5, 0, 255).astype(np.uint8)
    m_sharp = analyze_image_quality(noisy_sharp, th, iso_value=6400)
    assert not (m_sharp.defect_flags & DefectFlag.BLURRY)


def test_safe_shutter_risk_and_borderline_blur() -> None:
    assert is_safe_shutter_risk(85.0, 1.0 / 15.0) is True
    assert is_safe_shutter_risk(85.0, 1.0 / 250.0) is False
    assert is_safe_shutter_risk(None, 1.0 / 10.0) is False

    th = QualityThresholds(blur_sharpness_threshold=30.0)
    # Borderline sharpness 34.0 passes normally, but triggers BLURRY when shutter is too slow
    flags_normal, _ = evaluate_defects(34.0, 0.0, 0.0, 120.0, 45.0, 5.0, th, safe_shutter_risk=False)
    flags_shaky, _ = evaluate_defects(34.0, 0.0, 0.0, 120.0, 45.0, 5.0, th, safe_shutter_risk=True)
    assert not (flags_normal & DefectFlag.BLURRY)
    assert flags_shaky & DefectFlag.BLURRY


def test_eye_aspect_ratio_rotation_invariant() -> None:
    # Open eye contour (width=1.0, height=0.35)
    open_pts = [(0.0, 0.0), (0.3, 0.17), (0.7, 0.17), (1.0, 0.0), (0.7, -0.17), (0.3, -0.17)]
    ear_open = _eye_aspect_ratio(open_pts)
    assert ear_open is not None and ear_open > 0.30

    # Rotate head by 35 degrees — ratio must stay identical!
    ang = math.radians(35.0)
    rot_pts = [
        (x * math.cos(ang) - y * math.sin(ang), x * math.sin(ang) + y * math.cos(ang))
        for x, y in open_pts
    ]
    ear_rot = _eye_aspect_ratio(rot_pts)
    assert ear_rot is not None and abs(ear_rot - ear_open) < 1e-6

    # Closed eye contour (height=0.06)
    closed_pts = [(0.0, 0.0), (0.3, 0.03), (0.7, 0.03), (1.0, 0.0), (0.7, -0.03), (0.3, -0.03)]
    ear_closed = _eye_aspect_ratio(closed_pts)
    assert ear_closed is not None and ear_closed < 0.10


def test_portrait_and_aesthetic_defects_and_semantic_burst_clustering() -> None:
    th = QualityThresholds()
    # Two frames with DIFFERENT dHash (unrelated random bit patterns) but identical normalized feature_vec
    vec = np.ones(128, dtype=np.float32)
    vec /= np.linalg.norm(vec)
    vec_bytes = vec.astype(np.float16).tobytes()

    f_closed, s_closed = evaluate_defects(
        85.0, 0.0, 0.0, 120.0, 45.0, 5.0, th,
        face_count=1, face_quality=0.65, face_sharpness=70.0, min_eye_openness=0.08,
    )
    assert f_closed & DefectFlag.EYES_CLOSED

    f_open, s_open = evaluate_defects(
        80.0, 0.0, 0.0, 120.0, 45.0, 5.0, th,
        face_count=1, face_quality=0.75, face_sharpness=75.0, min_eye_openness=0.28,
    )
    assert not (f_open & DefectFlag.EYES_CLOSED)
    assert s_open > s_closed

    f_util, _ = evaluate_defects(
        80.0, 0.0, 0.0, 120.0, 45.0, 5.0, th,
        aesthetic_score=-0.40, is_utility=True,
    )
    assert f_util & DefectFlag.UTILITY_OR_LOW_AESTHETIC

    r_closed = PhotoRecord(
        id=1, root_id=1, path="/p/A.jpg", dir_path="/p", filename="A.jpg", stem="A", ext=".jpg",
        is_raw=False, file_size=1000, mtime_ns=1, capture_ts=100.0, width=800, height=600,
        sharpness_score=85.0, quality_score=s_closed, defect_flags=f_closed,
        dhash="0000000000000000", phash="0000000000000000",
        face_count=1, face_quality=0.65, min_eye_openness=0.08, feature_vec=vec_bytes,
    )
    r_open = PhotoRecord(
        id=2, root_id=1, path="/p/B.jpg", dir_path="/p", filename="B.jpg", stem="B", ext=".jpg",
        is_raw=False, file_size=1000, mtime_ns=2, capture_ts=101.0, width=800, height=600,
        sharpness_score=80.0, quality_score=s_open, defect_flags=f_open,
        dhash="ffffffffffffffff", phash="ffffffffffffffff",
        face_count=1, face_quality=0.75, min_eye_openness=0.28, feature_vec=vec_bytes,
    )

    updates = cluster_photos([r_closed, r_open], th)
    by_id = {pid: (gid, best, flags) for gid, best, flags, pid in updates}
    assert by_id[1][0] == by_id[2][0] and by_id[1][0] is not None
    # Open-eye frame must win over closed-eye frame despite slightly lower overall sharpness
    assert by_id[2][1] == 1
    assert by_id[1][1] == 0
    assert by_id[1][2] & DefectFlag.BURST_REDUNDANT


def test_apple_vision_migration_and_backfill(tmp_path: Path, monkeypatch) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setenv("PHOTO_RECYCLE_CACHE_DIR", str(cache_dir))

    lib = tmp_path / "vis_lib"
    lib.mkdir()
    jpg = save_rgb_as_jpg(make_sharp_rgb(seed=9), lib / "V01.jpg")
    st = jpg.stat()
    cache = ThumbCache(cache_dir)
    tkey = cache.make_key(str(jpg.resolve()), int(st.st_mtime_ns), int(st.st_size))
    cache.save_rgb(tkey, make_sharp_rgb(seed=9))

    # Legacy DB missing Vision columns
    db_path = cache_dir / "vis_legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE scan_roots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL UNIQUE,
            volume_type TEXT NOT NULL DEFAULT '',
            is_network INTEGER NOT NULL DEFAULT 0,
            last_scan_ts REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE photos (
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
            review_status TEXT NOT NULL DEFAULT 'unreviewed',
            thumb_key TEXT NOT NULL DEFAULT '',
            scan_status TEXT NOT NULL DEFAULT 'done',
            error_msg TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.execute("INSERT INTO scan_roots (path) VALUES (?)", (str(lib.resolve()),))
    conn.execute(
        """
        INSERT INTO photos (
            root_id, path, dir_path, filename, stem, ext, file_size, mtime_ns,
            sharpness_score, mean_luma, luma_std, entropy, quality_score,
            thumb_key, scan_status, review_status
        ) VALUES (1, ?, ?, 'V01.jpg', 'V01', '.jpg', ?, ?, 80.0, 120.0, 45.0, 5.0, 80.0, ?, 'done', 'unreviewed')
        """,
        (str(jpg.resolve()), str(lib.resolve()), int(st.st_size), int(st.st_mtime_ns), tkey),
    )
    conn.commit()
    conn.close()

    # Mock Vision backend so backfill is deterministic even inside restricted sandboxes
    import photo_recycle.core.scanner as scanner_mod

    monkeypatch.setattr(scanner_mod, "is_vision_available", lambda: True)
    monkeypatch.setattr(
        scanner_mod,
        "analyze_with_apple_vision",
        lambda rgb, **kw: VisionMetrics(
            aesthetic_score=-0.35,
            is_utility=True,
            face_count=1,
            face_quality=0.60,
            face_sharpness=65.0,
            min_eye_openness=0.09,
            feature_vec=b"\x00\x3c" * 16,
        ),
    )

    db = PhotoDatabase(db_path)
    try:
        scanner = PhotoScanner(db, cache, QualityThresholds(enable_apple_vision=True))
        prog = scanner.scan_directory(lib, workers_override=2)
        assert prog.skipped_unchanged == 1
        assert prog.processed == 0

        rows = db.query_photos(FilterCriteria(category="portrait"))
        assert len(rows) == 1
        assert rows[0].vision_checked is True
        assert rows[0].defect_flags & DefectFlag.EYES_CLOSED
        assert rows[0].defect_flags & DefectFlag.UTILITY_OR_LOW_AESTHETIC
        assert len(db.query_photos(FilterCriteria(category="low_aesthetic"))) == 1
    finally:
        db.close()


def test_real_apple_vision_smoke_if_permitted() -> None:
    """Calls real macOS Apple Vision when not blocked by an enclosing OS sandbox."""
    res_sharp = analyze_with_apple_vision(make_sharp_rgb())
    if res_sharp is None:
        # Running inside restricted sandbox where CVPixelBuffer/ANE Mach service is blocked
        return
    assert res_sharp.aesthetic_score is not None
    assert -1.0 <= res_sharp.aesthetic_score <= 1.0
    assert res_sharp.feature_vec is not None and len(res_sharp.feature_vec) > 0

    res_solid = analyze_with_apple_vision(make_solid_rgb())
    assert res_solid is not None
    assert res_solid.aesthetic_score is not None
    assert res_solid.aesthetic_score < 0.0


def test_ai_backend_protocol_and_router_fallback(tmp_path: Path, monkeypatch) -> None:
    assert isinstance(AppleVisionBackend(), AIBackend)

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setenv("PHOTO_RECYCLE_CACHE_DIR", str(cache_dir))

    lib = tmp_path / "ai_lib"
    lib.mkdir()
    save_rgb_as_jpg(make_sharp_rgb(seed=21), lib / "AI01.jpg")

    analyze_metrics = VisionMetrics(
        aesthetic_score=-0.35,
        is_utility=True,
        face_count=1,
        face_quality=0.60,
        face_sharpness=65.0,
        min_eye_openness=0.09,
        feature_vec=b"\x00\x3c" * 16,
    )
    focus_metrics = VisionMetrics(
        eye_focus=FocusResult(x=0.42, y=0.31, label="人眼", source="vision_eye", confidence=0.95)
    )

    class FakeBackend:
        def __init__(self) -> None:
            self.analyze_calls = 0
            self.focus_calls = 0

        @property
        def name(self) -> str:
            return "fake_test_backend"

        @property
        def display_name(self) -> str:
            return "Fake Vision"

        def is_available(self) -> bool:
            return True

        def analyze(self, rgb, *, iso_value=None, high_iso_threshold=3200) -> VisionMetrics:
            self.analyze_calls += 1
            return analyze_metrics

        def detect_focus_candidates(self, rgb) -> VisionMetrics:
            self.focus_calls += 1
            return focus_metrics

    import photo_recycle.core.focus_detector as focus_mod
    import photo_recycle.core.scanner as scanner_mod

    # Simulate a non-macOS host: Apple Vision unavailable, routed backend takes over.
    monkeypatch.setattr(scanner_mod, "is_vision_available", lambda: False)
    monkeypatch.setattr(focus_mod, "is_vision_available", lambda: False)

    backend = FakeBackend()
    register_ai_backend(backend, prepend=True)
    try:
        assert is_ai_backend_available()
        assert get_active_ai_backend() is backend
        assert get_ai_backend_label() == "Fake Vision"

        rgb = make_sharp_rgb(seed=21)
        assert analyze_with_ai(rgb) is analyze_metrics
        assert detect_ai_focus_candidates(rgb) is focus_metrics
        assert backend.focus_calls == 1

        db = PhotoDatabase(cache_dir / "fake_ai.db")
        try:
            scanner = PhotoScanner(db, ThumbCache(cache_dir), QualityThresholds(enable_apple_vision=True))
            prog = scanner.scan_directory(lib, workers_override=2)
            assert prog.processed == 1

            rows = db.query_photos(FilterCriteria(category="portrait"))
            assert len(rows) == 1
            assert rows[0].vision_checked is True
            assert rows[0].defect_flags & DefectFlag.EYES_CLOSED
            assert rows[0].defect_flags & DefectFlag.UTILITY_OR_LOW_AESTHETIC
        finally:
            db.close()
    finally:
        unregister_ai_backend("fake_test_backend")

    assert get_active_ai_backend() is not backend
