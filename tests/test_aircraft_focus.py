"""Deterministic unit tests for US-27 aircraft contour mask & pose-aware focus engine."""

from __future__ import annotations

from pathlib import Path
import threading
import urllib.error

import cv2
import numpy as np
import pytest

from photo_recycle import config as pr_config
from photo_recycle.core import aircraft_focus, focus_detector
from photo_recycle.core.aircraft_focus import (
    AIRCRAFT_PART_LABELS,
    AIRCRAFT_PART_PROMPTS,
    AIRPLANE_CLASS_ID,
    AircraftPartDetection,
    AircraftPartDetector,
    decode_aircraft_world_output,
    detect_aircraft_focus,
    download_aircraft_part_model,
    estimate_aircraft_view,
    extract_aircraft_mask,
    load_aircraft_prompt_embeddings,
    select_primary_aircraft_part,
)
from photo_recycle.core.yolo_detector import YoloDetection
from photo_recycle.models.types import FocusResult, VisionMetrics
from photo_recycle.ui.inspector_panel import _focus_label_tier


def _make_sky(w: int = 640, h: int = 400) -> np.ndarray:
    """Create a calm blue sky background."""
    img = np.empty((h, w, 3), dtype=np.uint8)
    img[:, :, 0] = 155
    img[:, :, 1] = 195
    img[:, :, 2] = 235
    return img


def _draw_side_left_airliner(img: np.ndarray, *, with_livery: bool = True) -> tuple[float, float, float, float]:
    """Draw a white side-view airliner facing left with tall right tail, dark cockpit & livery."""
    # Fuselage rectangle
    cv2.rectangle(img, (120, 210), (500, 270), (242, 244, 248), thickness=-1)
    # Tapered streamlined nose cone on the left
    nose_pts = np.array([[60, 246], [120, 210], [120, 270]], dtype=np.int32)
    cv2.fillConvexPoly(img, nose_pts, (242, 244, 248))
    # Tall vertical stabilizer on the right (tail)
    tail_pts = np.array([[430, 210], [490, 95], [520, 95], [505, 210]], dtype=np.int32)
    cv2.fillConvexPoly(img, tail_pts, (220, 224, 232))
    # Slight lower wing fairing
    cv2.ellipse(img, (320, 270), (55, 14), 0, 0, 180, (205, 210, 218), thickness=-1)
    # High-contrast dark cockpit windshield near the nose (front upper)
    cockpit_pts = np.array([[108, 228], [148, 216], [156, 230], [116, 234]], dtype=np.int32)
    cv2.fillConvexPoly(img, cockpit_pts, (24, 30, 42))
    # Crisp livery lettering stripes & window row on front-middle fuselage
    if with_livery:
        for x in range(175, 305, 14):
            cv2.rectangle(img, (x, 226), (x + 8, 246), (22, 58, 128), thickness=-1)
            cv2.rectangle(img, (x + 2, 248), (x + 7, 256), (30, 34, 42), thickness=-1)

    h, w = img.shape[:2]
    return (50 / w, 85 / h, 535 / w, 295 / h)


def _draw_front_aircraft(img: np.ndarray) -> tuple[float, float, float, float]:
    """Draw a symmetrical head-on aircraft silhouette with thin wings & dark center cockpit window."""
    # Wide thin horizontal wings
    cv2.rectangle(img, (90, 215), (550, 235), (236, 238, 242), thickness=-1)
    # Engine nacelles under wings (symmetrical)
    cv2.circle(img, (215, 242), 14, (80, 86, 94), thickness=-1)
    cv2.circle(img, (425, 242), 14, (80, 86, 94), thickness=-1)
    # Tall vertical stabilizer behind center fuselage
    cv2.rectangle(img, (310, 120), (330, 185), (225, 228, 234), thickness=-1)
    # Central round fuselage
    cv2.ellipse(img, (320, 222), (48, 52), 0, 0, 360, (244, 246, 250), thickness=-1)
    # Prominent dark center-upper cockpit windshield
    cv2.rectangle(img, (292, 192), (348, 212), (18, 24, 34), thickness=-1)
    # Bright crisp divider frame inside windshield
    cv2.line(img, (320, 192), (320, 212), (220, 226, 234), 2)
    cv2.line(img, (306, 192), (306, 212), (220, 226, 234), 1)
    cv2.line(img, (334, 192), (334, 212), (220, 226, 234), 1)

    h, w = img.shape[:2]
    return (80 / w, 110 / h, 560 / w, 285 / h)


def _draw_rear_fighter_afterburner(img: np.ndarray) -> tuple[float, float, float, float, tuple[int, int]]:
    """Draw a rear-view fighter jet with metallic exhaust nozzle and blazing afterburner flame."""
    # Darker dusk sky for strong afterburner contrast
    img[:, :, 0] = 65
    img[:, :, 1] = 85
    img[:, :, 2] = 120
    # Wide fighter wings + vertical tails
    wing_pts = np.array([[130, 230], [510, 230], [470, 212], [170, 212]], dtype=np.int32)
    cv2.fillConvexPoly(img, wing_pts, (125, 132, 142))
    cv2.fillConvexPoly(img, np.array([[268, 210], [282, 140], [292, 140], [288, 210]], dtype=np.int32), (118, 125, 136))
    cv2.fillConvexPoly(img, np.array([[352, 210], [348, 140], [358, 140], [372, 210]], dtype=np.int32), (118, 125, 136))
    # Rear fuselage body
    cv2.ellipse(img, (320, 224), (62, 34), 0, 0, 360, (132, 138, 148), thickness=-1)
    # Bright metallic outer nozzle rim & dark neutral inner nozzle ring
    nozzle_center = (320, 226)
    cv2.circle(img, nozzle_center, 26, (185, 190, 198), thickness=-1)
    cv2.circle(img, nozzle_center, 21, (38, 40, 44), thickness=-1)
    # Blazing orange-red afterburner ring with incandescent yellow-white core inside nozzle
    cv2.circle(img, nozzle_center, 14, (255, 110, 20), thickness=-1)
    cv2.circle(img, nozzle_center, 8, (255, 244, 175), thickness=-1)

    h, w = img.shape[:2]
    return (115 / w, 130 / h, 525 / w, 275 / h, nozzle_center)


def test_side_aircraft_identifies_nose_side_and_focuses_cockpit_or_livery(monkeypatch) -> None:
    img = _make_sky(640, 400)
    box = _draw_side_left_airliner(img, with_livery=True)

    # Extract mask on expanded ROI and verify view/orientation
    rx0, ry0, rx1, ry1 = 35, 65, 555, 315
    mask = extract_aircraft_mask(img[ry0:ry1, rx0:rx1])
    assert mask is not None
    view, _angle, head_dir = estimate_aircraft_view(mask, img[ry0:ry1, rx0:rx1])
    assert view == "side_left"
    assert head_dir[0] < -0.5

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in AIRCRAFT_PART_LABELS
    assert res.label in {"飞机机头", "飞机座舱", "机身文字"}
    assert res.box == box
    # Focus must land on nose/cockpit/front-middle fuselage (x < 0.52), NOT on right tail (x > 0.67)
    assert 0.08 <= res.x <= 0.52
    assert 0.48 <= res.y <= 0.70

    # Also verify focus_detector Tier 2 routes airplane class_id=4 through detect_aircraft_focus
    class _PlaneYolo:
        def detect(self, _rgb):
            return [
                YoloDetection(
                    class_id=AIRPLANE_CLASS_ID,
                    label="飞机",
                    confidence=0.92,
                    box=box,
                    priority_weight=1.20,
                )
            ]

    monkeypatch.setattr(focus_detector, "get_yolo_detector", lambda: _PlaneYolo())
    cascaded = focus_detector.detect_smart_focus(
        img,
        vision_metrics=VisionMetrics(),
        enable_vision=False,
        enable_yolo=True,
    )
    assert cascaded.source == "aircraft_heuristic"
    assert cascaded.label in {"飞机机头", "飞机座舱", "机身文字"}

    # Small ROI (< 48px) returns None so focus_detector seamlessly falls back to YOLO refine
    assert detect_aircraft_focus(img, (0.1, 0.1, 0.15, 0.18)) is None


def test_front_aircraft_focuses_center_cockpit_window() -> None:
    img = _make_sky(640, 400)
    box = _draw_front_aircraft(img)

    rx0, ry0, rx1, ry1 = 60, 95, 580, 300
    mask = extract_aircraft_mask(img[ry0:ry1, rx0:rx1])
    assert mask is not None
    view, _angle, _head_dir = estimate_aircraft_view(mask, img[ry0:ry1, rx0:rx1])
    assert view == "front"

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in {"飞机座舱", "机头舷窗"}
    # Windshield is centered at x=320/640=0.50, y=202/400=0.505
    assert abs(res.x - 0.50) <= 0.08
    assert abs(res.y - 0.505) <= 0.08


def test_rear_fighter_with_afterburner_focuses_exhaust_nozzle() -> None:
    img = _make_sky(640, 400)
    x0, y0, x1, y1, (nx, ny) = _draw_rear_fighter_afterburner(img)
    box = (x0, y0, x1, y1)

    rx0, ry0, rx1, ry1 = 95, 115, 545, 290
    mask = extract_aircraft_mask(img[ry0:ry1, rx0:rx1])
    assert mask is not None
    view, _angle, _head_dir = estimate_aircraft_view(mask, img[ry0:ry1, rx0:rx1])
    assert view == "rear"

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label == "飞机尾喷口"
    assert abs(res.x - (nx / 640.0)) <= 0.07
    assert abs(res.y - (ny / 400.0)) <= 0.07


def test_aircraft_mask_rejects_sharp_background_clutter() -> None:
    img = _make_sky(640, 400)
    box = _draw_side_left_airliner(img, with_livery=True)

    # Paint harsh high-contrast checkerboard clutter (simulating sharp branches/fences) in sky corners
    cb_size = 70
    yy, xx = np.indices((cb_size, cb_size))
    cb = ((((yy // 4) + (xx // 4)) % 2) * 255).astype(np.uint8)
    cb_rgb = np.stack([cb, cb, cb], axis=2)
    # Place clutter strictly inside the sky corners of the aircraft bounding box (without touching fuselage/tail)
    corners = [(50, 85), (140, 85), (230, 85)]
    for cx, cy in corners:
        img[cy : cy + cb_size, cx : cx + cb_size] = cb_rgb
    # Smaller clutter block in bottom-left sky corner
    img[278:328, 12:82] = cb_rgb[:50, :]
    # Also sharp clutter in far upper-right corner outside tail
    img[65:135, 535:585] = cb_rgb[:, :50]

    # Validate mask excludes cluttered sky corners
    x0 = int(round(box[0] * 640))
    y0 = int(round(box[1] * 400))
    x1 = int(round(box[2] * 640))
    y1 = int(round(box[3] * 400))
    pad_x = int(round(0.08 * (x1 - x0)))
    pad_y = int(round(0.08 * (y1 - y0)))
    roi = img[max(0, y0 - pad_y) : min(400, y1 + pad_y), max(0, x0 - pad_x) : min(640, x1 + pad_x)]
    mask = extract_aircraft_mask(roi)
    assert mask is not None
    # Top-left sky corner of ROI contains clutter; mask must be zeroed there
    assert float(mask[pad_y + 15, pad_x + 15]) < 0.1
    assert float(mask[pad_y + 15, pad_x + 110]) < 0.1

    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in AIRCRAFT_PART_LABELS
    # Focus must remain on the aircraft fuselage/cockpit/livery, never pulled into corner clutter
    assert 0.12 <= res.x <= 0.55
    assert 0.48 <= res.y <= 0.70

    # Also verify valid saliency_mask_roi is honored when passed explicitly
    sal = np.zeros(roi.shape[:2], dtype=np.float32)
    sal[60:180, 120:360] = 0.90
    sal_mask = extract_aircraft_mask(roi, saliency_mask_roi=sal)
    assert sal_mask is not None
    assert float(sal_mask[10, 10]) < 0.05
    assert float(sal_mask[120, 240]) > 0.80


def test_inspector_focus_tier_treats_aircraft_parts_as_tier3_upgrade() -> None:
    assert AIRCRAFT_PART_LABELS == {
        "飞机机头",
        "飞机座舱",
        "机头舷窗",
        "机身文字",
        "飞机尾喷口",
        "飞机垂尾",
    }
    for part_label in AIRCRAFT_PART_LABELS:
        assert _focus_label_tier(part_label) == 3

    # Coarse YOLO "飞机" remains Tier 2 so 2048px full-res refinement can upgrade it to Tier 3
    assert _focus_label_tier("飞机") == 2
    assert _focus_label_tier("飞机座舱") > _focus_label_tier("飞机")
    assert _focus_label_tier("人眼") == 3
    assert _focus_label_tier("主体") == 1
    assert _focus_label_tier("中心") == 0


def test_aircraft_prompt_embeddings_file_valid_and_semantically_coherent() -> None:
    npz_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "photo_recycle"
        / "core"
        / "ai"
        / "aircraft_prompts_clip_vitb32.npz"
    )
    assert npz_path.is_file()
    assert npz_path.stat().st_size < 20_000

    with np.load(npz_path, allow_pickle=False) as raw:
        assert "prompts" in raw and "embeddings" in raw
        assert [str(p) for p in raw["prompts"].tolist()] == [p[0] for p in AIRCRAFT_PART_PROMPTS]
        assert raw["embeddings"].dtype == np.float16

    txt_feats = load_aircraft_prompt_embeddings()
    assert txt_feats.dtype == np.float32
    assert txt_feats.shape == (1, 6, 512)
    assert np.all(np.isfinite(txt_feats))

    emb = txt_feats[0]
    norms = np.linalg.norm(emb, axis=-1)
    assert np.all((norms >= 0.98) & (norms <= 1.02))

    cos_cockpit_windows = float(np.dot(emb[0], emb[1]))
    cos_cockpit_nozzle = float(np.dot(emb[0], emb[4]))
    assert cos_cockpit_windows > 0.70
    assert cos_cockpit_nozzle < cos_cockpit_windows


def test_decode_aircraft_world_output_applies_sigmoid_and_nms() -> None:
    # Original ROI 400x200 letterboxed to 640x640 -> scale=1.6, pad_x=0, pad_y=160
    orig_w, orig_h = 400, 200
    scale, pad_x, pad_y = 1.6, 0, 160

    # Output layout: [1, 4 + 6, num_anchors] with raw logits (< 0 and > 1)
    raw = np.full((1, 10, 4), -5.0, dtype=np.float32)

    # Anchor 0: high-logit cockpit centered at orig (80, 70) -> canvas (128, 272), size (64, 48)
    raw[0, :4, 0] = [128.0, 272.0, 64.0, 48.0]
    raw[0, 4 + 0, 0] = 2.5  # sigmoid ~ 0.9241

    # Anchor 1: overlapping lower-logit cockpit duplicate (must be suppressed by NMS)
    raw[0, :4, 1] = [132.0, 274.0, 64.0, 48.0]
    raw[0, 4 + 0, 1] = 1.2  # sigmoid ~ 0.7685

    # Anchor 2: distinct vertical tail fin at orig (320, 60) -> canvas (512, 256), size (96, 80)
    raw[0, :4, 2] = [512.0, 256.0, 96.0, 80.0]
    raw[0, 4 + 5, 2] = 1.8  # sigmoid ~ 0.8581

    # Anchor 3: below-threshold noise box
    raw[0, :4, 3] = [320.0, 320.0, 40.0, 40.0]
    raw[0, 4 + 2, 3] = -3.0  # sigmoid ~ 0.0474

    parts = decode_aircraft_world_output(
        raw, orig_w=orig_w, orig_h=orig_h, scale=scale, pad_x=pad_x, pad_y=pad_y
    )
    assert len(parts) == 2
    by_label = {p.label: p for p in parts}
    assert set(by_label.keys()) == {"飞机座舱", "飞机垂尾"}

    cockpit = by_label["飞机座舱"]
    assert abs(cockpit.confidence - 0.9241) < 0.01
    assert cockpit.box[0] == pytest.approx(0.15, abs=0.01)
    assert cockpit.box[1] == pytest.approx(0.275, abs=0.01)
    assert cockpit.box[2] == pytest.approx(0.25, abs=0.01)
    assert cockpit.box[3] == pytest.approx(0.425, abs=0.01)

    tail = by_label["飞机垂尾"]
    assert abs(tail.confidence - 0.8581) < 0.01
    assert tail.box[0] == pytest.approx(0.725, abs=0.01)
    assert tail.box[1] == pytest.approx(0.175, abs=0.01)
    assert tail.box[2] == pytest.approx(0.875, abs=0.01)
    assert tail.box[3] == pytest.approx(0.425, abs=0.01)

    # Already-probability input in [0, 1] must NOT be double-sigmoided
    prob = np.zeros((1, 10, 1), dtype=np.float32)
    prob[0, :4, 0] = [128.0, 272.0, 64.0, 48.0]
    prob[0, 4 + 0, 0] = 0.82
    prob_parts = decode_aircraft_world_output(
        prob, orig_w=orig_w, orig_h=orig_h, scale=scale, pad_x=pad_x, pad_y=pad_y
    )
    assert len(prob_parts) == 1
    assert prob_parts[0].confidence == pytest.approx(0.82, abs=0.001)


def test_select_primary_aircraft_part_prefers_sharp_cockpit_and_handles_rear() -> None:
    assert select_primary_aircraft_part([]) is None

    # Create synthetic ROI (400x300) with crisp checkerboard in left region & smooth gray elsewhere
    roi = np.full((300, 400, 3), 128, dtype=np.uint8)
    cb_y, cb_x = np.indices((90, 90))
    cb = ((((cb_y // 4) + (cb_x // 4)) % 2) * 255).astype(np.uint8)
    roi[90:180, 40:130] = np.stack([cb, cb, cb], axis=2)

    cockpit = AircraftPartDetection(
        part_index=0,
        label="飞机座舱",
        confidence=0.72,
        box=(0.10, 0.30, 0.325, 0.60),
        priority_weight=1.35,
    )
    blurry_tail = AircraftPartDetection(
        part_index=5,
        label="飞机垂尾",
        confidence=0.78,
        box=(0.72, 0.15, 0.94, 0.55),
        priority_weight=1.02,
    )
    assert select_primary_aircraft_part([cockpit, blurry_tail], roi) is cockpit

    # Rear view: sharp exhaust nozzle vs blurry vertical tail -> selects exhaust nozzle
    rear_roi = np.full((300, 400, 3), 128, dtype=np.uint8)
    rear_roi[130:220, 155:245] = np.stack([cb, cb, cb], axis=2)
    nozzle = AircraftPartDetection(
        part_index=4,
        label="飞机尾喷口",
        confidence=0.66,
        box=(0.3875, 0.4333, 0.6125, 0.7333),
        priority_weight=1.12,
    )
    rear_tail = AircraftPartDetection(
        part_index=5,
        label="飞机垂尾",
        confidence=0.68,
        box=(0.3875, 0.0667, 0.6125, 0.3667),
        priority_weight=1.02,
    )
    assert select_primary_aircraft_part([nozzle, rear_tail], rear_roi) is nozzle

    # Rear view: sharp vertical tail vs blurry exhaust nozzle -> selects vertical tail
    rear_tail_sharp_roi = np.full((300, 400, 3), 128, dtype=np.uint8)
    rear_tail_sharp_roi[20:110, 155:245] = np.stack([cb, cb, cb], axis=2)
    assert select_primary_aircraft_part([nozzle, rear_tail], rear_tail_sharp_roi) is rear_tail


def test_aircraft_part_download_reset_and_cascade_fallback_to_heuristic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHOTO_RECYCLE_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("PHOTO_RECYCLE_HF_ENDPOINT", "https://mirror.example.local")
    urls = pr_config.get_aircraft_part_model_urls()
    assert urls[0].startswith("https://mirror.example.local/")
    assert pr_config.AIRCRAFT_PART_MODEL_URL in urls
    assert pr_config.AIRCRAFT_PART_MODEL_MIRROR_URL in urls

    monkeypatch.setattr(aircraft_focus, "_MIN_AIRCRAFT_PART_MODEL_BYTES", 32)
    payload = b"ONNX" * 32
    seen_urls: list[str] = []

    class _FakeResp:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self._offset = 0
            self.headers = {"Content-Length": str(len(data))}

        def read(self, size: int = -1) -> bytes:
            if self._offset >= len(self._data):
                return b""
            chunk = self._data[self._offset : self._offset + (size if size > 0 else len(self._data))]
            self._offset += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def _fake_urlopen(url: str, timeout: float = 20.0):
        seen_urls.append(url)
        if len(seen_urls) == 1:
            raise urllib.error.URLError("primary down")
        return _FakeResp(payload)

    monkeypatch.setattr(aircraft_focus.urllib.request, "urlopen", _fake_urlopen)

    # Seed singleton and mark it as already load-attempted to confirm reset_load_state fires
    det = aircraft_focus.get_aircraft_part_detector()
    det._load_attempted = True
    target = download_aircraft_part_model()
    assert target.is_file()
    assert target.read_bytes() == payload
    assert not target.with_suffix(".onnx.tmp").exists()
    assert len(seen_urls) == 2
    assert det._load_attempted is False

    # Cancellation cleans up temporary file cleanly
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        download_aircraft_part_model(dest_path=tmp_path / "cancel.onnx", cancel_event=cancel)
    assert not (tmp_path / "cancel.onnx.tmp").exists()
    assert not (tmp_path / "cancel.onnx").exists()

    # End-to-end cascade: Plan B hit returns aircraft_part_onnx; Plan B miss falls back to Plan A
    img = _make_sky(640, 400)
    box = _draw_side_left_airliner(img, with_livery=True)

    # Verify AircraftPartDetector dynamic input binding + DirectML lock + refine_focus_in_box
    class _FakeInput:
        def __init__(self, name: str) -> None:
            self.name = name

    class _FakeSession:
        def __init__(self) -> None:
            self.last_feed: dict[str, np.ndarray] = {}

        def get_inputs(self):
            return [_FakeInput("images"), _FakeInput("txt_feats")]

        def run(self, _outputs, feed):
            self.last_feed = feed
            # Output a single strong cockpit detection inside letterboxed ROI
            out = np.full((1, 10, 1), -5.0, dtype=np.float32)
            out[0, :4, 0] = [140.0, 320.0, 120.0, 90.0]
            out[0, 4 + 0, 0] = 2.4
            return [out]

    fake_sess = _FakeSession()
    fake_det = AircraftPartDetector(model_path=target)
    monkeypatch.setattr(
        aircraft_focus,
        "create_ort_session",
        lambda *_a, **_kw: (fake_sess, "DmlExecutionProvider"),
    )
    monkeypatch.setattr(aircraft_focus, "get_aircraft_part_detector", lambda: fake_det)

    onnx_res = detect_aircraft_focus(img, box)
    assert onnx_res is not None
    assert onnx_res.source == "aircraft_part_onnx"
    assert onnx_res.label == "飞机座舱"
    assert set(fake_sess.last_feed.keys()) == {"images", "txt_feats"}
    assert fake_sess.last_feed["images"].shape == (1, 3, 640, 640)
    assert fake_sess.last_feed["txt_feats"].shape == (1, 6, 512)

    # When Plan B returns None (missing model or no detections), fall back seamlessly to Plan A
    class _NoneDetector:
        def detect_focus(self, _rgb, _box):
            return None

    monkeypatch.setattr(aircraft_focus, "get_aircraft_part_detector", lambda: _NoneDetector())
    fallback_res = detect_aircraft_focus(img, box)
    assert fallback_res is not None
    assert fallback_res.source == "aircraft_heuristic"
    assert fallback_res.label in {"飞机机头", "飞机座舱", "机身文字"}

    # Restore clean default singleton reference for other tests
    aircraft_focus._DEFAULT_AIRCRAFT_DETECTOR = None


def test_filter_bar_aircraft_part_model_button_states_and_signal(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from photo_recycle.ui.filter_bar import FilterBar

    monkeypatch.setenv("PHOTO_RECYCLE_MODEL_DIR", str(tmp_path))
    bar = FilterBar()
    qtbot.addWidget(bar)

    # Missing model -> enabled download button, clicking emits signal
    assert bar.btn_aircraft_part_model.text() == "下载飞机部位模型 (~49MB)"
    assert bar.btn_aircraft_part_model.isEnabled() is True
    assert "YOLO-World-s" in bar.btn_aircraft_part_model.toolTip()

    emitted: list[bool] = []
    bar.download_aircraft_part_model_requested.connect(lambda: emitted.append(True))
    bar.btn_aircraft_part_model.click()
    assert emitted == [True]

    # Downloading with/without progress percentage -> disabled
    bar.refresh_aircraft_part_model_status(False, downloading=True, progress_pct=42)
    assert bar.btn_aircraft_part_model.text() == "飞机部位下载中… 42%"
    assert bar.btn_aircraft_part_model.isEnabled() is False

    bar.refresh_aircraft_part_model_status(False, downloading=True, progress_pct=None)
    assert bar.btn_aircraft_part_model.text() == "飞机部位下载中…"
    assert bar.btn_aircraft_part_model.isEnabled() is False

    # Ready -> disabled with ready label
    bar.refresh_aircraft_part_model_status(True)
    assert bar.btn_aircraft_part_model.text() == "飞机部位: 已就绪"
    assert bar.btn_aircraft_part_model.isEnabled() is False


def test_version_0_3_1_consistency() -> None:
    import tomllib
    import photo_recycle

    root = Path(__file__).resolve().parents[1]
    pyproject_data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    changelog_text = (root / "CHANGELOG.md").read_text(encoding="utf-8")

    assert photo_recycle.__version__ == pyproject_data["project"]["version"]
    assert f"## [{photo_recycle.__version__}]" in changelog_text
    assert "## [0.3.1]" in changelog_text


def test_aircraft_world_rejects_whole_plane_box_and_uses_tail_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Oversized whole-plane YOLO-World boxes must be rejected; localized tail fin anchors nose side."""
    # 1. select_primary_aircraft_part rejects 0.80 full-aircraft hallucination
    whole_plane = AircraftPartDetection(
        part_index=1,
        label="机头舷窗",
        confidence=0.82,
        box=(0.04, 0.05, 0.96, 0.92),
        priority_weight=1.30,
    )
    assert select_primary_aircraft_part([whole_plane]) is None

    # 2. When YOLO-World returns only a whole-plane hallucination + localized LEFT tail fin,
    #    detect_aircraft_focus must reject the whole-plane box and orient Plan A to the RIGHT nose.
    img = _make_sky(640, 400)
    box_left = _draw_side_left_airliner(img, with_livery=True)
    # Flip horizontally so nose is on the RIGHT and tail is on the LEFT
    img_right = np.ascontiguousarray(img[:, ::-1, :])
    box_right = (
        round(1.0 - box_left[2], 4),
        box_left[1],
        round(1.0 - box_left[0], 4),
        box_left[3],
    )

    tail_left = AircraftPartDetection(
        part_index=5,
        label="飞机垂尾",
        confidence=0.32,
        box=(0.06, 0.05, 0.24, 0.90),
        priority_weight=1.02,
    )

    class _TailOnlyWorldDetector:
        def detect_parts_in_roi(self, rgb, b, *, conf_thresh=0.12):
            return [tail_left], rgb, (0, 0, rgb.shape[1], rgb.shape[0])

    monkeypatch.setattr(aircraft_focus, "get_aircraft_part_detector", lambda: _TailOnlyWorldDetector())
    res = detect_aircraft_focus(img_right, box_right)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label in {"飞机座舱", "飞机机头", "机身文字"}
    # Focus must land on the RIGHT nose/front fuselage, never on the LEFT tail or center wing
    assert res.x >= 0.62


def test_side_airliner_with_red_livery_and_sharp_wing_gear_avoids_wing_and_false_rear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red/yellow tail livery + sharp central wing/landing gear must not trigger rear view or hijack focus."""
    img = _make_sky(640, 400)
    box = _draw_side_left_airliner(img, with_livery=True)

    # Paint bright red/yellow airline livery on the rear fuselage/tail (like Hainan Airlines)
    cv2.rectangle(img, (410, 215), (535, 255), (235, 45, 25), -1)
    cv2.rectangle(img, (440, 222), (510, 240), (250, 220, 40), -1)
    # Add ultra-sharp dark landing gear & engine clutter at the mid-fuselage belly (x=290..370)
    for gx in range(295, 365, 6):
        cv2.line(img, (gx, 248), (gx, 282), (18, 18, 22), 2)
    cv2.circle(img, (325, 274), 12, (15, 15, 18), -1)
    cv2.circle(img, (352, 274), 12, (15, 15, 18), -1)

    class _NoWorldDetector:
        def detect_parts_in_roi(self, rgb, b, *, conf_thresh=0.12):
            return None

    monkeypatch.setattr(aircraft_focus, "get_aircraft_part_detector", lambda: _NoWorldDetector())
    res = detect_aircraft_focus(img, box)
    assert res is not None
    assert res.source == "aircraft_heuristic"
    assert res.label != "飞机尾喷口"
    assert res.label in {"飞机座舱", "飞机机头", "机身文字"}
    # Focus stays strictly on front nose/cockpit/livery (x <= 0.42), never pulled into wing/gear (x ~ 0.50..0.58)
    assert res.x <= 0.42
    assert res.y <= 0.66


def test_aircraft_part_detector_excludes_coreml_runtime_incompatible_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """YOLO-World builds a CoreML session but fails at inference; the loader must skip CoreML."""
    model_path = tmp_path / "world.onnx"
    model_path.write_bytes(b"fake")
    captured: dict[str, object] = {}

    class _FakeInput:
        def __init__(self, name: str) -> None:
            self.name = name

    class _FakeSession:
        def get_inputs(self):
            return [_FakeInput("images"), _FakeInput("txt_feats")]

    def _fake_create(_path, **kwargs):
        captured.update(kwargs)
        return _FakeSession(), "CPUExecutionProvider"

    monkeypatch.setattr(aircraft_focus, "create_ort_session", _fake_create)
    monkeypatch.setattr(
        aircraft_focus,
        "load_aircraft_prompt_embeddings",
        lambda _path=None: np.zeros((1, 6, 512), dtype=np.float32),
    )

    detector = AircraftPartDetector(model_path=model_path)
    assert detector._ensure_loaded() is True
    assert captured.get("excluded_providers") == ("CoreMLExecutionProvider",)
    assert detector._active_provider == "CPUExecutionProvider"
