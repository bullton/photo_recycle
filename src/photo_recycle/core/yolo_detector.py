"""Lightweight YOLOv8n ONNX detector covering COCO 80 classes (birds, planes, cars, boats, animals, people)."""

from __future__ import annotations

import contextlib
import math
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from photo_recycle.config import (
    YOLO_MODEL_FILENAME,
    get_models_dir,
    get_yolo_model_urls,
)
from photo_recycle.core.ai.ort_provider import create_ort_session
from photo_recycle.core.win_fs import atomic_replace_safe, unlink_safe

_DOWNLOAD_CHUNK_SIZE: int = 64 * 1024

COCO_ZH_LABELS: tuple[str, ...] = (
    "人物", "自行车", "汽车", "摩托车", "飞机", "公交车", "火车", "卡车", "船",
    "红绿灯", "消防栓", "停止标志", "停车计时器", "长椅", "鸟", "猫", "狗", "马", "羊",
    "牛", "大象", "熊", "斑马", "长颈鹿", "背包", "雨伞", "手提包", "领带", "行李箱",
    "飞盘", "滑雪板", "单板", "运动球", "风筝", "棒球棒", "棒球手套", "滑板", "冲浪板", "网球拍",
    "瓶子", "酒杯", "杯子", "叉子", "刀", "勺子", "碗", "香蕉", "苹果", "三明治",
    "橙子", "西兰花", "胡萝卜", "热狗", "披萨", "甜甜圈", "蛋糕", "椅子", "沙发", "盆栽",
    "床", "餐桌", "马桶", "电视", "笔记本", "鼠标", "遥控器", "键盘", "手机", "微波炉",
    "烤箱", "烤面包机", "水槽", "冰箱", "书", "时钟", "花瓶", "剪刀", "泰迪熊", "吹风机", "牙刷",
)

# Photography focus subjects with highest priority (wildlife, aviation, vehicles, marine)
_HIGH_PRIORITY_CLASS_IDS: frozenset[int] = frozenset({
    1, 2, 3, 4, 5, 6, 7, 8,  # bicycle, car, motorcycle, airplane, bus, train, truck, boat
    14, 15, 16, 17, 18, 19, 20, 21, 22, 23,  # bird, cat, dog, horse, sheep, cow, elephant, bear, zebra, giraffe
})

# Classes whose eyes/heads live near the upper portion of the bounding box
UPPER_FOCUS_CLASS_IDS: frozenset[int] = frozenset({
    0,  # person
    14, 15, 16, 17, 18, 19, 20, 21, 22, 23,  # bird & animals
})


@dataclass(slots=True)
class YoloDetection:
    """Single detected COCO object in normalized top-left image coordinates [0, 1]."""

    class_id: int
    label: str
    confidence: float
    box: tuple[float, float, float, float]  # x0, y0, x1, y1
    priority_weight: float = 1.0


def _class_priority_weight(class_id: int) -> float:
    if class_id in _HIGH_PRIORITY_CLASS_IDS:
        return 1.35
    if class_id == 0:
        return 1.10
    return 0.85


def _letterbox(
    rgb: np.ndarray,
    target_h: int = 640,
    target_w: int = 640,
) -> tuple[np.ndarray, float, int, int]:
    """Resize RGB image keeping aspect ratio and pad to (target_h, target_w) with gray (114)."""
    h, w = rgb.shape[:2]
    scale = min(target_w / float(max(1, w)), target_h / float(max(1, h)))
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    pad_w = max(0, target_w - new_w)
    pad_h = max(0, target_h - new_h)
    pad_left = pad_w // 2
    pad_top = pad_h // 2

    canvas = np.full((target_h, target_w, 3), 114, dtype=np.uint8)
    canvas[pad_top : pad_top + new_h, pad_left : pad_left + new_w] = resized
    return canvas, scale, pad_left, pad_top


def _decode_yolo_output(
    output: np.ndarray,
    orig_w: int,
    orig_h: int,
    scale: float,
    pad_x: int,
    pad_y: int,
    conf_thresh: float = 0.28,
    iou_thresh: float = 0.45,
) -> list[YoloDetection]:
    """Decode YOLOv8 (1, 84, N) or (1, N, 84) raw predictions into NMS-filtered YoloDetections."""
    preds = np.asarray(output, dtype=np.float32)
    if preds.ndim == 3:
        preds = preds[0]
    if preds.ndim != 2 or preds.shape[0] == 0 or preds.shape[1] == 0:
        return []
    feature_dim = 4 + len(COCO_ZH_LABELS)
    if preds.shape[0] == feature_dim and preds.shape[1] != feature_dim:
        preds = preds.T
    elif preds.shape[1] != feature_dim and preds.shape[0] <= 128 and preds.shape[1] > preds.shape[0]:
        preds = preds.T
    if preds.shape[1] < 5:
        return []

    class_scores = preds[:, 4:]
    class_ids = np.argmax(class_scores, axis=1)
    confs = class_scores[np.arange(len(class_scores)), class_ids]

    keep_mask = confs >= conf_thresh
    if not np.any(keep_mask):
        return []

    boxes_xywh = preds[keep_mask, :4]
    kept_ids = class_ids[keep_mask]
    kept_confs = confs[keep_mask]

    inv_scale = 1.0 / max(1e-6, scale)
    ow = float(max(1, orig_w))
    oh = float(max(1, orig_h))

    nms_boxes: list[list[float]] = []
    nms_scores: list[float] = []
    raw_items: list[tuple[int, float, tuple[float, float, float, float]]] = []

    for i in range(len(kept_confs)):
        cx, cy, bw, bh = boxes_xywh[i]
        x0_px = ((float(cx) - float(bw) * 0.5) - pad_x) * inv_scale
        y0_px = ((float(cy) - float(bh) * 0.5) - pad_y) * inv_scale
        w_px = float(bw) * inv_scale
        h_px = float(bh) * inv_scale

        x0 = max(0.0, min(1.0, x0_px / ow))
        y0 = max(0.0, min(1.0, y0_px / oh))
        x1 = max(x0, min(1.0, (x0_px + w_px) / ow))
        y1 = max(y0, min(1.0, (y0_px + h_px) / oh))
        if (x1 - x0) <= 0.005 or (y1 - y0) <= 0.005:
            continue

        cid = int(kept_ids[i])
        conf = float(kept_confs[i])
        nms_boxes.append([x0_px, y0_px, max(1.0, w_px), max(1.0, h_px)])
        nms_scores.append(conf)
        raw_items.append((cid, conf, (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))))

    if not nms_boxes:
        return []

    indices = cv2.dnn.NMSBoxes(nms_boxes, nms_scores, conf_thresh, iou_thresh)
    if len(indices) == 0:
        return []

    results: list[YoloDetection] = []
    for idx in np.asarray(indices).flatten():
        cid, conf, norm_box = raw_items[int(idx)]
        label = COCO_ZH_LABELS[cid] if 0 <= cid < len(COCO_ZH_LABELS) else f"物体{cid}"
        results.append(
            YoloDetection(
                class_id=cid,
                label=label,
                confidence=round(conf, 4),
                box=norm_box,
                priority_weight=_class_priority_weight(cid),
            )
        )
    return results


def select_primary_detection(detections: list[YoloDetection]) -> YoloDetection | None:
    """Rank detections by confidence, subject priority, size, and proximity to frame center."""
    best: YoloDetection | None = None
    best_score = -1.0
    for det in detections:
        x0, y0, x1, y1 = det.box
        area = max(0.0, (x1 - x0) * (y1 - y0))
        if area < 0.0008:
            continue
        cx = (x0 + x1) * 0.5
        cy = (y0 + y1) * 0.5
        d2 = (cx - 0.5) ** 2 + (cy - 0.5) ** 2
        center_prior = math.exp(-d2 / 0.28)
        score = det.confidence * det.priority_weight * (0.45 + 0.55 * math.sqrt(area)) * (0.75 + 0.25 * center_prior)
        if score > best_score:
            best_score = score
            best = det
    return best


def _remove_tmp(tmp: Path) -> None:
    """Best-effort cleanup of a partially written temporary download file."""
    with contextlib.suppress(FileNotFoundError, OSError):
        unlink_safe(tmp)


def _download_to_tmp(
    source_url: str,
    tmp: Path,
    *,
    timeout: float,
    progress_cb: Callable[[int, int], None] | None,
    cancel_event: threading.Event | None,
) -> None:
    """Stream source_url into tmp in 64KB chunks, honoring timeout and cancellation."""
    with urllib.request.urlopen(source_url, timeout=timeout) as response:
        raw_total = response.headers.get("Content-Length") if response.headers else None
        try:
            total = int(raw_total) if raw_total is not None else 0
        except (TypeError, ValueError):
            total = 0
        downloaded = 0
        with tmp.open("wb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("YOLO model download cancelled")
                chunk = response.read(_DOWNLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("YOLO model download cancelled")


def download_yolo_model(
    dest_path: Path | None = None,
    url: str | None = None,
    *,
    timeout: float = 20.0,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download YOLOv8n ONNX atomically via mirror fallback with progress and cancellation."""
    if dest_path is None:
        target = get_models_dir() / YOLO_MODEL_FILENAME
    else:
        target = dest_path
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".onnx.tmp")

    candidates = [url] if url else get_yolo_model_urls()
    last_error: Exception | None = None
    for candidate in candidates:
        _remove_tmp(tmp)
        try:
            _download_to_tmp(
                candidate,
                tmp,
                timeout=timeout,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
            if not tmp.exists() or tmp.stat().st_size < 1_000_000:
                raise RuntimeError(f"Downloaded YOLO model looks invalid: {tmp}")
        except RuntimeError as exc:
            _remove_tmp(tmp)
            if str(exc) == "YOLO model download cancelled":
                raise
            last_error = exc
            continue
        except Exception as exc:  # noqa: BLE001 - network/protocol errors trigger fallback
            _remove_tmp(tmp)
            last_error = exc
            continue

        atomic_replace_safe(tmp, target)
        if _DEFAULT_DETECTOR is not None:
            default_path = get_models_dir() / YOLO_MODEL_FILENAME
            try:
                is_default_target = target.resolve() == default_path.resolve()
            except OSError:
                is_default_target = False
            if is_default_target:
                _DEFAULT_DETECTOR.reset_load_state()
        return target

    _remove_tmp(tmp)
    if last_error is not None:
        raise RuntimeError(f"Failed to download YOLO model: {last_error}") from last_error
    raise RuntimeError("Failed to download YOLO model: no candidate URLs available")


class YoloObjectDetector:
    """Lazy, thread-safe YOLOv8n ONNX object detector."""

    def __init__(self, model_path: Path | None = None) -> None:
        self._explicit_path = model_path
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._session = None
        self._active_provider: str = ""
        self._input_name: str = ""
        self._input_h: int = 640
        self._input_w: int = 640
        self._load_attempted = False

    def _resolve_path(self) -> Path:
        return self._explicit_path if self._explicit_path is not None else (get_models_dir() / YOLO_MODEL_FILENAME)

    def _ensure_loaded(self) -> bool:
        if self._session is not None:
            return True
        if self._load_attempted:
            return False
        with self._lock:
            if self._session is not None:
                return True
            if self._load_attempted:
                return False
            self._load_attempted = True
            model_path = self._resolve_path()
            if not model_path.is_file():
                return False
            try:
                sess, active_provider = create_ort_session(model_path, intra_threads=2, inter_threads=1)
                inp = sess.get_inputs()[0]
                shape = inp.shape
                self._input_name = inp.name
                self._input_h = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) else 640
                self._input_w = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else 640
                self._active_provider = active_provider
                self._session = sess
                return True
            except Exception:
                self._session = None
                self._active_provider = ""
                return False

    @property
    def active_provider(self) -> str:
        """Return active ONNX Runtime provider name (or '' if not loaded)."""
        return self._active_provider

    def reset_load_state(self) -> None:
        """Reset load flag & cached session under lock so a newly downloaded model loads immediately."""
        with self._lock:
            self._session = None
            self._active_provider = ""
            self._load_attempted = False

    def is_available(self) -> bool:
        return self._ensure_loaded()

    def detect(self, rgb: np.ndarray, *, conf_thresh: float = 0.28) -> list[YoloDetection]:
        if rgb.size == 0 or not self._ensure_loaded() or self._session is None:
            return []
        orig_h, orig_w = rgb.shape[:2]
        if orig_h < 16 or orig_w < 16:
            return []

        padded, scale, pad_x, pad_y = _letterbox(rgb, self._input_h, self._input_w)
        blob = padded.astype(np.float32) * (1.0 / 255.0)
        blob = np.transpose(blob, (2, 0, 1))[np.newaxis, ...]

        try:
            if self._active_provider == "DmlExecutionProvider":
                with self._infer_lock:
                    outputs = self._session.run(None, {self._input_name: blob})
            else:
                outputs = self._session.run(None, {self._input_name: blob})
        except Exception:
            return []
        if not outputs:
            return []

        return _decode_yolo_output(
            outputs[0],
            orig_w=orig_w,
            orig_h=orig_h,
            scale=scale,
            pad_x=pad_x,
            pad_y=pad_y,
            conf_thresh=conf_thresh,
        )


_DEFAULT_DETECTOR: YoloObjectDetector | None = None
_DEFAULT_LOCK = threading.Lock()


def get_yolo_detector() -> YoloObjectDetector:
    """Return shared lazy-loaded YoloObjectDetector singleton."""
    global _DEFAULT_DETECTOR
    if _DEFAULT_DETECTOR is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_DETECTOR is None:
                _DEFAULT_DETECTOR = YoloObjectDetector()
    return _DEFAULT_DETECTOR


if __name__ == "__main__":
    out_path = download_yolo_model()
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Downloaded YOLOv8n ONNX ({size_mb:.2f} MB) -> {out_path}")
