"""macOS Apple Vision (Neural Engine) native AI quality, portrait, eye-AF, and saliency analyzer."""

from __future__ import annotations

import math
import sys
import threading

import cv2
import numpy as np

from photo_recycle.core.quality import compute_roi_sharpness
from photo_recycle.models.types import FocusResult, VisionMetrics

_VISION_AVAILABLE = False
if sys.platform == "darwin":
    try:
        import Foundation
        import objc
        import Vision

        _VISION_AVAILABLE = True
    except Exception:
        _VISION_AVAILABLE = False

# Limit concurrent ANE Vision pipelines to avoid memory/driver contention across workers
_VISION_SEM = threading.Semaphore(2)

_ANIMAL_ZH_MAP = {
    "cat": "猫",
    "dog": "狗",
}


def is_vision_available() -> bool:
    """Return True if macOS Apple Vision PyObjC bindings are available."""
    return _VISION_AVAILABLE


def _eye_aspect_ratio(points: list[tuple[float, float]]) -> float | None:
    """
    Compute rotation-invariant Eye Aspect Ratio (height / width) for a 2D eye contour.
    Works reliably even when the subject's head is tilted.
    """
    if len(points) < 4:
        return None
    best_len_sq = -1.0
    p_a = points[0]
    p_b = points[1]
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        for j in range(i + 1, n):
            dx = points[j][0] - x1
            dy = points[j][1] - y1
            d2 = dx * dx + dy * dy
            if d2 > best_len_sq:
                best_len_sq = d2
                p_a = (x1, y1)
                p_b = points[j]
    length = math.sqrt(max(0.0, best_len_sq))
    if length <= 1e-6:
        return None

    nx = -(p_b[1] - p_a[1]) / length
    ny = (p_b[0] - p_a[0]) / length
    projs = [x * nx + y * ny for x, y in points]
    height = max(projs) - min(projs)
    return max(0.0, height / length)


def _vision_box_to_norm(bbox) -> tuple[float, float, float, float]:
    """Convert Vision normalized bottom-left CGRect into top-left normalized (x0, y0, x1, y1)."""
    bx = float(bbox.origin.x)
    by = float(bbox.origin.y)
    bw = float(bbox.size.width)
    bh = float(bbox.size.height)
    x0 = max(0.0, min(1.0, bx))
    x1 = max(x0, min(1.0, bx + bw))
    y0 = max(0.0, min(1.0, 1.0 - (by + bh)))
    y1 = max(y0, min(1.0, 1.0 - by))
    return round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)


def _vision_box_to_pixels(bbox, width: int, height: int) -> tuple[int, int, int, int]:
    """Convert Vision normalized bottom-left CGRect into pixel (x0, y0, x1, y1) top-left coords."""
    x0_n, y0_n, x1_n, y1_n = _vision_box_to_norm(bbox)
    x0 = max(0, min(width - 1, int(round(x0_n * width))))
    x1 = max(x0 + 1, min(width, int(round(x1_n * width))))
    y0 = max(0, min(height - 1, int(round(y0_n * height))))
    y1 = max(y0 + 1, min(height, int(round(y1_n * height))))
    return x0, y0, x1, y1


def _vision_landmark_to_image_norm(
    bbox_origin_x: float,
    bbox_origin_y: float,
    bbox_w: float,
    bbox_h: float,
    lx: float,
    ly: float,
) -> tuple[float, float]:
    """Convert face-bbox-normalized bottom-left landmark point to full-image top-left [0, 1]."""
    ix = max(0.0, min(1.0, float(bbox_origin_x) + float(lx) * float(bbox_w)))
    iy = max(0.0, min(1.0, 1.0 - (float(bbox_origin_y) + float(ly) * float(bbox_h))))
    return ix, iy


def _extract_region_points(region) -> list[tuple[float, float]]:
    if region is None:
        return []
    try:
        cnt = int(region.pointCount())
    except Exception:
        return []
    pts: list[tuple[float, float]] = []
    for idx in range(cnt):
        try:
            pt = region.pointAtIndex_(idx)
            pts.append((float(pt.x), float(pt.y)))
        except Exception:
            continue
    return pts


def _mean_landmark_center(
    points: list[tuple[float, float]],
    bx: float,
    by: float,
    bw: float,
    bh: float,
) -> tuple[float, float] | None:
    if not points:
        return None
    lx = sum(p[0] for p in points) / len(points)
    ly = sum(p[1] for p in points) / len(points)
    return _vision_landmark_to_image_norm(bx, by, bw, bh, lx, ly)


def _pick_best_eye_focus(
    gray: np.ndarray,
    face_entries: list[dict],
) -> FocusResult | None:
    """Select the primary face and return its sharpest eye/pupil center (or upper face center)."""
    if not face_entries:
        return None

    best_entry: dict | None = None
    best_score = -1.0
    for entry in face_entries:
        x0, y0, x1, y1 = entry["box"]
        area = max(0.0, (x1 - x0) * (y1 - y0))
        if area <= 0.0:
            continue
        cx = (x0 + x1) * 0.5
        cy = (y0 + y1) * 0.5
        d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
        center_prior = math.exp(-d2 / 0.25)
        score = area * (0.75 + 0.25 * center_prior)
        if score > best_score:
            best_score = score
            best_entry = entry

    if best_entry is None:
        return None

    box = best_entry["box"]
    eyes: list[tuple[float, float]] = best_entry.get("eyes", [])
    if eyes and gray.size > 0:
        h, w = gray.shape[:2]
        rad = max(8, int(min(h, w) * 0.02))
        best_eye = eyes[0]
        best_energy = -1.0
        for ex, ey in eyes:
            px = int(round(ex * w))
            py = int(round(ey * h))
            rx0, rx1 = max(0, px - rad), min(w, px + rad + 1)
            ry0, ry1 = max(0, py - rad), min(h, py + rad + 1)
            if rx1 <= rx0 or ry1 <= ry0:
                continue
            patch = gray[ry0:ry1, rx0:rx1]
            energy = float(cv2.Laplacian(patch, cv2.CV_32F).var())
            if energy > best_energy:
                best_energy = energy
                best_eye = (ex, ey)
        return FocusResult(
            x=round(best_eye[0], 4),
            y=round(best_eye[1], 4),
            label="人眼",
            source="vision_eye",
            confidence=0.95,
            box=box,
        )

    x0, y0, x1, y1 = box
    cx = (x0 + x1) * 0.5
    upper_y = y0 + (y1 - y0) * 0.38
    return FocusResult(
        x=round(cx, 4),
        y=round(upper_y, 4),
        label="人脸",
        source="vision_face",
        confidence=0.85,
        box=box,
    )


def _run_vision_batch(
    rgb: np.ndarray,
    *,
    include_aesthetics_and_features: bool,
    iso_value: int | None = None,
    high_iso_threshold: int = 3200,
) -> VisionMetrics | None:
    if not _VISION_AVAILABLE:
        return None

    h, w = rgb.shape[:2]
    if h < 16 or w < 16:
        return None

    work_rgb = rgb
    if max(h, w) > 1024:
        scale = 1024.0 / float(max(h, w))
        work_rgb = cv2.resize(
            rgb,
            (max(16, int(round(w * scale))), max(16, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    wh, ww = work_rgb.shape[:2]

    ok_enc, jpg_buf = cv2.imencode(
        ".jpg",
        work_rgb[:, :, ::-1],
        [cv2.IMWRITE_JPEG_QUALITY, 90],
    )
    if not ok_enc:
        return None
    jpg_bytes = jpg_buf.tobytes()

    with _VISION_SEM:
        with objc.autorelease_pool():
            try:
                ns_data = Foundation.NSData.dataWithBytes_length_(jpg_bytes, len(jpg_bytes))
                handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(ns_data, None)

                requests = []
                req_aes = None
                req_fq = None
                req_fp = None

                if include_aesthetics_and_features:
                    aes_cls = getattr(Vision, "VNCalculateImageAestheticsScoresRequest", None)
                    req_aes = aes_cls.alloc().init() if aes_cls is not None else None
                    if req_aes is not None:
                        requests.append(req_aes)

                    fq_cls = getattr(Vision, "VNDetectFaceCaptureQualityRequest", None)
                    req_fq = fq_cls.alloc().init() if fq_cls is not None else None
                    if req_fq is not None:
                        requests.append(req_fq)

                    fp_cls = getattr(Vision, "VNGenerateImageFeaturePrintRequest", None)
                    req_fp = fp_cls.alloc().init() if fp_cls is not None else None
                    if req_fp is not None:
                        requests.append(req_fp)

                lm_cls = getattr(Vision, "VNDetectFaceLandmarksRequest", None)
                req_lm = lm_cls.alloc().init() if lm_cls is not None else None
                if req_lm is not None:
                    requests.append(req_lm)

                animal_cls = getattr(Vision, "VNRecognizeAnimalsRequest", None)
                req_animal = animal_cls.alloc().init() if animal_cls is not None else None
                if req_animal is not None:
                    requests.append(req_animal)

                sal_cls = getattr(Vision, "VNGenerateObjectnessBasedSaliencyImageRequest", None)
                req_sal = sal_cls.alloc().init() if sal_cls is not None else None
                if req_sal is not None:
                    requests.append(req_sal)

                if not requests:
                    return None

                ok, _err = handler.performRequests_error_(requests, None)
                if not ok:
                    return None

                aesthetic_score: float | None = None
                is_utility = False
                if req_aes is not None:
                    res = req_aes.results()
                    if res:
                        obs = res[0]
                        aesthetic_score = round(float(obs.overallScore()), 4)
                        is_utility = bool(obs.isUtility())

                face_count = 0
                face_quality: float | None = None
                face_boxes: list[tuple[int, int, int, int]] = []
                if req_fq is not None:
                    fq_res = req_fq.results() or []
                    face_count = len(fq_res)
                    best_fq: float | None = None
                    for obs in fq_res:
                        bbox = obs.boundingBox()
                        if float(bbox.size.width) < 0.05 or float(bbox.size.height) < 0.05:
                            continue
                        face_boxes.append(_vision_box_to_pixels(bbox, ww, wh))
                        q_obj = obs.faceCaptureQuality()
                        if q_obj is not None:
                            qv = float(q_obj)
                            if best_fq is None or qv > best_fq:
                                best_fq = round(qv, 4)
                    face_quality = best_fq

                min_eye_openness: float | None = None
                face_entries: list[dict] = []
                if req_lm is not None:
                    lm_res = req_lm.results() or []
                    if face_count == 0 and lm_res:
                        face_count = len(lm_res)
                    for obs in lm_res:
                        bbox = obs.boundingBox()
                        bx = float(bbox.origin.x)
                        by = float(bbox.origin.y)
                        bw = float(bbox.size.width)
                        bh = float(bbox.size.height)
                        if bw < 0.04 or bh < 0.04:
                            continue
                        if bw >= 0.06 and bh >= 0.06 and not face_boxes:
                            face_boxes.append(_vision_box_to_pixels(bbox, ww, wh))

                        eyes_norm: list[tuple[float, float]] = []
                        lm = obs.landmarks()
                        if lm is not None:
                            l_eye_pts = _extract_region_points(lm.leftEye())
                            r_eye_pts = _extract_region_points(lm.rightEye())
                            l_pupil_pts = _extract_region_points(getattr(lm, "leftPupil", lambda: None)())
                            r_pupil_pts = _extract_region_points(getattr(lm, "rightPupil", lambda: None)())

                            l_center = _mean_landmark_center(l_pupil_pts or l_eye_pts, bx, by, bw, bh)
                            r_center = _mean_landmark_center(r_pupil_pts or r_eye_pts, bx, by, bw, bh)
                            if l_center is not None:
                                eyes_norm.append(l_center)
                            if r_center is not None:
                                eyes_norm.append(r_center)

                            l_ear = _eye_aspect_ratio(l_eye_pts)
                            r_ear = _eye_aspect_ratio(r_eye_pts)
                            ears = [e for e in (l_ear, r_ear) if e is not None]
                            if ears:
                                face_ear = sum(ears) / len(ears)
                                if min_eye_openness is None or face_ear < min_eye_openness:
                                    min_eye_openness = round(face_ear, 4)

                        face_entries.append(
                            {
                                "box": _vision_box_to_norm(bbox),
                                "eyes": eyes_norm,
                            }
                        )

                animal_boxes: list[tuple[str, float, tuple[float, float, float, float]]] = []
                if req_animal is not None:
                    for obs in req_animal.results() or []:
                        labels = obs.labels() or []
                        best_lbl = "动物"
                        best_conf = 0.0
                        for lbl_obj in labels:
                            ident = str(lbl_obj.identifier()).lower()
                            conf = float(lbl_obj.confidence())
                            if conf > best_conf:
                                best_conf = conf
                                best_lbl = _ANIMAL_ZH_MAP.get(ident, ident)
                        if best_conf >= 0.35:
                            animal_boxes.append((best_lbl, round(best_conf, 4), _vision_box_to_norm(obs.boundingBox())))

                saliency_boxes: list[tuple[float, float, float, float]] = []
                if req_sal is not None:
                    for obs in req_sal.results() or []:
                        sal_objs = obs.salientObjects() or []
                        for so in sal_objs:
                            saliency_boxes.append(_vision_box_to_norm(so.boundingBox()))

                feature_vec: bytes | None = None
                if req_fp is not None:
                    fp_res = req_fp.results()
                    if fp_res:
                        fp_obs = fp_res[0]
                        elem_type = int(fp_obs.elementType())
                        raw_bytes = bytes(fp_obs.data())
                        dtype = np.float64 if elem_type == 2 else np.float32
                        vec = np.frombuffer(raw_bytes, dtype=dtype).astype(np.float32)
                        norm = float(np.linalg.norm(vec))
                        if norm > 1e-8:
                            vec = vec / norm
                        feature_vec = vec.astype(np.float16).tobytes()

            except Exception:
                return None

    gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
    eye_focus = _pick_best_eye_focus(gray, face_entries)

    face_sharpness: float | None = None
    if include_aesthetics_and_features and face_boxes:
        face_sharpness = compute_roi_sharpness(
            gray,
            face_boxes,
            iso_value=iso_value,
            high_iso_threshold=high_iso_threshold,
        )

    return VisionMetrics(
        aesthetic_score=aesthetic_score,
        is_utility=is_utility,
        face_count=face_count,
        face_quality=face_quality,
        face_sharpness=face_sharpness,
        min_eye_openness=min_eye_openness,
        feature_vec=feature_vec,
        eye_focus=eye_focus,
        animal_boxes=animal_boxes,
        saliency_boxes=saliency_boxes,
    )


def analyze_with_apple_vision(
    rgb: np.ndarray,
    *,
    iso_value: int | None = None,
    high_iso_threshold: int = 3200,
) -> VisionMetrics | None:
    """
    Run Apple Vision Aesthetics, Face Capture Quality, Eye Landmarks, FeaturePrint,
    Animal Recognition, and Object Saliency in one ANE batch.
    """
    return _run_vision_batch(
        rgb,
        include_aesthetics_and_features=True,
        iso_value=iso_value,
        high_iso_threshold=high_iso_threshold,
    )


def detect_vision_focus_candidates(rgb: np.ndarray) -> VisionMetrics | None:
    """Lightweight Apple Vision focus-only pass (Eye-AF landmarks + animals + saliency)."""
    return _run_vision_batch(rgb, include_aesthetics_and_features=False)
