"""Tests for ONNX Runtime provider routing and Windows-safe model loading."""

from __future__ import annotations

import urllib.error
from pathlib import Path

import onnxruntime as ort
import pytest

from photo_recycle.config import (
    YOLO_MODEL_MIRROR_URL,
    YOLO_MODEL_URL,
    get_yolo_model_filename,
    get_yolo_model_urls,
)
from photo_recycle.core import yolo_detector
from photo_recycle.core.ai import ort_provider
from photo_recycle.ui.filter_bar import FilterBar


def test_select_ort_providers_priority_and_env_override(monkeypatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_ORT_PROVIDER", raising=False)

    available = [
        "AzureExecutionProvider",
        "CoreMLExecutionProvider",
        "DmlExecutionProvider",
        "CUDAExecutionProvider",
        "CPUExecutionProvider",
    ]
    assert ort_provider.select_ort_providers(available) == [
        "CUDAExecutionProvider",
        "DmlExecutionProvider",
        "CoreMLExecutionProvider",
        "CPUExecutionProvider",
    ]

    # Non-preferred providers are ignored, CPU is always appended as final fallback.
    assert ort_provider.select_ort_providers(
        ["AzureExecutionProvider", "DmlExecutionProvider"]
    ) == ["DmlExecutionProvider", "CPUExecutionProvider"]
    assert ort_provider.select_ort_providers(["CUDAExecutionProvider"]) == [
        "CUDAExecutionProvider",
        "CPUExecutionProvider",
    ]

    # force_cpu short-circuits any GPU selection.
    assert ort_provider.select_ort_providers(available, force_cpu=True) == ["CPUExecutionProvider"]

    # Environment override is case-insensitive.
    monkeypatch.setenv("PHOTO_RECYCLE_ORT_PROVIDER", "DML")
    assert ort_provider.select_ort_providers(available) == [
        "DmlExecutionProvider",
        "CPUExecutionProvider",
    ]
    monkeypatch.setenv("PHOTO_RECYCLE_ORT_PROVIDER", "cuda")
    assert ort_provider.select_ort_providers(available) == [
        "CUDAExecutionProvider",
        "CPUExecutionProvider",
    ]
    # Explicit CPU request and unavailable explicit GPU request both fall back to CPU.
    monkeypatch.setenv("PHOTO_RECYCLE_ORT_PROVIDER", "cpu")
    assert ort_provider.select_ort_providers(available) == ["CPUExecutionProvider"]
    monkeypatch.setenv("PHOTO_RECYCLE_ORT_PROVIDER", "cuda")
    assert ort_provider.select_ort_providers(["CPUExecutionProvider"]) == ["CPUExecutionProvider"]


def test_select_ort_providers_skips_excluded_runtime_incompatible_provider(monkeypatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_ORT_PROVIDER", raising=False)
    available = [
        "CoreMLExecutionProvider",
        "DmlExecutionProvider",
        "CUDAExecutionProvider",
        "CPUExecutionProvider",
    ]

    assert ort_provider.select_ort_providers(
        available, excluded_providers=("CoreMLExecutionProvider",)
    ) == [
        "CUDAExecutionProvider",
        "DmlExecutionProvider",
        "CPUExecutionProvider",
    ]

    # An explicit env request for the excluded provider degrades to CPU.
    monkeypatch.setenv("PHOTO_RECYCLE_ORT_PROVIDER", "coreml")
    assert ort_provider.select_ort_providers(
        available, excluded_providers=("CoreMLExecutionProvider",)
    ) == ["CPUExecutionProvider"]


def test_create_ort_session_honors_excluded_providers(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_ORT_PROVIDER", raising=False)
    model_path = tmp_path / "model.onnx"
    captured: list[list[str]] = []

    class FakeSession:
        def __init__(self, model, sess_options=None, providers=None) -> None:
            captured.append(list(providers or []))

    monkeypatch.setattr(
        ort, "get_available_providers", lambda: ["CoreMLExecutionProvider", "CPUExecutionProvider"]
    )
    monkeypatch.setattr(ort, "InferenceSession", FakeSession)

    _session, provider = ort_provider.create_ort_session(
        model_path, excluded_providers=("CoreMLExecutionProvider",)
    )

    assert captured == [["CPUExecutionProvider"]]
    assert provider == "CPUExecutionProvider"


def test_describe_active_provider_labels() -> None:
    assert ort_provider.describe_active_provider(["CUDAExecutionProvider", "CPUExecutionProvider"]) == "CUDA GPU"
    assert ort_provider.describe_active_provider(["DmlExecutionProvider", "CPUExecutionProvider"]) == "DirectML GPU"
    assert ort_provider.describe_active_provider(["CoreMLExecutionProvider", "CPUExecutionProvider"]) == "CoreML"
    assert ort_provider.describe_active_provider(["CPUExecutionProvider"]) == "CPU"
    assert ort_provider.describe_active_provider([]) == "CPU"


def test_create_ort_session_falls_back_to_cpu_when_gpu_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_ORT_PROVIDER", raising=False)
    model_path = tmp_path / "model.onnx"
    calls: list[list[str]] = []

    class FakeSession:
        def __init__(self, model, sess_options=None, providers=None) -> None:
            calls.append(list(providers or []))
            if providers and providers[0] != "CPUExecutionProvider":
                raise RuntimeError("GPU provider init failed")

    monkeypatch.setattr(ort, "get_available_providers", lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
    monkeypatch.setattr(ort, "InferenceSession", FakeSession)

    session, provider = ort_provider.create_ort_session(model_path)

    assert isinstance(session, FakeSession)
    assert provider == "CPUExecutionProvider"
    assert calls == [["CUDAExecutionProvider", "CPUExecutionProvider"], ["CPUExecutionProvider"]]


def test_create_ort_session_loads_bytes_for_windows_unicode_path(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_ORT_PROVIDER", raising=False)
    model_path = tmp_path / "模型_中文路径.onnx"
    payload = b"fake-onnx-model-bytes"
    model_path.write_bytes(payload)
    captured: dict[str, object] = {}

    class FakeSession:
        def __init__(self, model, sess_options=None, providers=None) -> None:
            captured["model"] = model
            captured["providers"] = list(providers or [])

    monkeypatch.setattr(ort_provider, "_is_windows", lambda: True)
    monkeypatch.setattr(ort, "get_available_providers", lambda: ["CPUExecutionProvider"])
    monkeypatch.setattr(ort, "InferenceSession", FakeSession)

    session, provider = ort_provider.create_ort_session(model_path)

    assert isinstance(session, FakeSession)
    assert provider == "CPUExecutionProvider"
    assert isinstance(captured["model"], bytes)
    assert captured["model"] == payload


def test_get_yolo_model_urls_honors_hf_endpoint_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_HF_ENDPOINT", raising=False)
    assert get_yolo_model_urls() == [YOLO_MODEL_URL, YOLO_MODEL_MIRROR_URL]

    monkeypatch.setenv("PHOTO_RECYCLE_HF_ENDPOINT", "https://hf.example.test/")
    assert get_yolo_model_urls() == [
        "https://hf.example.test/Kalray/yolov8/resolve/main/yolov8n.onnx",
        YOLO_MODEL_URL,
        YOLO_MODEL_MIRROR_URL,
    ]

    # Endpoint pointing at the primary host must deduplicate to the default list.
    monkeypatch.setenv("PHOTO_RECYCLE_HF_ENDPOINT", "https://huggingface.co")
    assert get_yolo_model_urls() == [YOLO_MODEL_URL, YOLO_MODEL_MIRROR_URL]


class _FakeDownloadResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._pos = 0
        self.headers = {"Content-Length": str(len(payload))}

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._payload):
            return b""
        end = len(self._payload) if size < 0 else min(len(self._payload), self._pos + size)
        chunk = self._payload[self._pos : end]
        self._pos = end
        return chunk

    def __enter__(self) -> "_FakeDownloadResponse":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


def test_download_yolo_model_falls_back_to_mirror_and_reports_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = "https://primary.example.test/yolov8n.onnx"
    mirror = "https://mirror.example.test/yolov8n.onnx"
    payload = b"\0" * 1_200_000
    calls: list[str] = []
    progress: list[tuple[int, int]] = []

    def fake_urlopen(url: str, timeout: float | None = None) -> _FakeDownloadResponse:
        calls.append(url)
        if url == primary:
            raise urllib.error.URLError("primary timed out")
        return _FakeDownloadResponse(payload)

    monkeypatch.setattr(yolo_detector, "get_yolo_model_urls", lambda: [primary, mirror])
    monkeypatch.setattr(yolo_detector, "get_models_dir", lambda: tmp_path / "models")
    monkeypatch.setattr(yolo_detector.urllib.request, "urlopen", fake_urlopen)

    dest = tmp_path / "nested" / "yolov8n.onnx"
    result = yolo_detector.download_yolo_model(
        dest,
        progress_cb=lambda downloaded, total: progress.append((downloaded, total)),
    )

    assert result == dest
    assert dest.read_bytes() == payload
    assert calls == [primary, mirror]
    assert not dest.with_suffix(".onnx.tmp").exists()
    assert len(progress) > 1
    assert progress[-1] == (len(payload), len(payload))
    assert all(total == len(payload) for _downloaded, total in progress)
    assert progress[0][0] == 64 * 1024


def test_download_yolo_model_resets_detector_for_explicit_default_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    payload = b"\0" * 1_200_000
    mirror = "https://mirror.example.test/yolov8n.onnx"
    reset_calls: list[bool] = []

    class FakeDetector:
        def reset_load_state(self) -> None:
            reset_calls.append(True)

    monkeypatch.setattr(yolo_detector, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(
        yolo_detector.urllib.request,
        "urlopen",
        lambda url, timeout=None: _FakeDownloadResponse(payload),
    )
    monkeypatch.setattr(yolo_detector, "_DEFAULT_DETECTOR", FakeDetector())

    dest = models_dir / yolo_detector.YOLO_MODEL_FILENAME
    result = yolo_detector.download_yolo_model(dest, mirror)

    assert result == dest
    assert reset_calls == [True]


def test_filter_bar_yolo_model_button_states_and_signal(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHOTO_RECYCLE_MODEL_DIR", str(tmp_path / "models"))
    bar = FilterBar()
    qtbot.addWidget(bar)

    assert bar.btn_yolo_model.text() == "下载物体识别模型 (~12MB)"
    assert bar.btn_yolo_model.isEnabled()

    emitted: list[bool] = []
    bar.download_model_requested.connect(lambda: emitted.append(True))
    bar.btn_yolo_model.click()
    assert emitted == [True]

    bar.refresh_model_status(True, "CUDA GPU")
    assert bar.btn_yolo_model.text() == "YOLO 模型: 已就绪 (CUDA GPU)"
    assert not bar.btn_yolo_model.isEnabled()

    bar.refresh_model_status(True)
    assert bar.btn_yolo_model.text() == "YOLO 模型: 已就绪"

    bar.refresh_model_status(False, downloading=True, progress_pct=42)
    assert bar.btn_yolo_model.text() == "下载中… 42%"
    assert not bar.btn_yolo_model.isEnabled()

    bar.refresh_model_status(False, downloading=True)
    assert bar.btn_yolo_model.text() == "下载中…"

    bar.refresh_model_status(False)
    assert bar.btn_yolo_model.text() == "下载物体识别模型 (~12MB)"
    assert bar.btn_yolo_model.isEnabled()


def test_yolo_model_variants_urls_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHOTO_RECYCLE_HF_ENDPOINT", raising=False)
    assert get_yolo_model_filename("yolov8n") == "yolov8n.onnx"
    assert get_yolo_model_filename("yolo11s") == "yolo11s.onnx"
    assert get_yolo_model_filename("yolo11m") == "yolo11m.onnx"
    assert get_yolo_model_filename("unknown-variant") == "yolov8n.onnx"

    assert get_yolo_model_urls() == get_yolo_model_urls("yolov8n")
    assert get_yolo_model_urls("unknown-variant") == get_yolo_model_urls("yolov8n")
    assert get_yolo_model_urls("yolo11s") == [
        "https://huggingface.co/deepghs/yolos/resolve/main/yolo11s/model.onnx",
        "https://hf-mirror.com/deepghs/yolos/resolve/main/yolo11s/model.onnx",
    ]
    assert get_yolo_model_urls("yolo11m") == [
        "https://huggingface.co/deepghs/yolos/resolve/main/yolo11m/model.onnx",
        "https://hf-mirror.com/deepghs/yolos/resolve/main/yolo11m/model.onnx",
    ]

    monkeypatch.setenv("PHOTO_RECYCLE_HF_ENDPOINT", "https://mirror.example.test/")
    assert get_yolo_model_urls("yolo11s") == [
        "https://mirror.example.test/deepghs/yolos/resolve/main/yolo11s/model.onnx",
        "https://huggingface.co/deepghs/yolos/resolve/main/yolo11s/model.onnx",
        "https://hf-mirror.com/deepghs/yolos/resolve/main/yolo11s/model.onnx",
    ]
    assert get_yolo_model_urls("yolo11m")[0] == (
        "https://mirror.example.test/deepghs/yolos/resolve/main/yolo11m/model.onnx"
    )


def test_yolo_detector_falls_back_to_available_variant_when_selected_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    monkeypatch.setattr(yolo_detector, "get_models_dir", lambda: models_dir)

    v8_path = models_dir / "yolov8n.onnx"
    s_path = models_dir / "yolo11s.onnx"
    v8_path.write_bytes(b"v8")

    detector = yolo_detector.YoloObjectDetector(variant="yolo11m")
    assert detector.model_variant == "yolo11m"
    assert detector._resolve_path() == v8_path

    # Switching variant resets cached load state and resolves newly available higher variant.
    detector._load_attempted = True
    detector._session = object()
    detector._active_provider = "CPUExecutionProvider"
    s_path.write_bytes(b"11s")
    detector.set_model_variant("yolo11s")
    assert detector.model_variant == "yolo11s"
    assert detector._load_attempted is False
    assert detector._session is None
    assert detector._active_provider == ""
    assert detector._resolve_path() == s_path

    # Explicit path always takes precedence over variant fallback.
    explicit = tmp_path / "custom.onnx"
    explicit_detector = yolo_detector.YoloObjectDetector(model_path=explicit, variant="yolo11m")
    assert explicit_detector._resolve_path() == explicit

    # Invalid variant normalizes to yolov8n.
    detector.set_model_variant("not-a-variant")
    assert detector.model_variant == "yolov8n"


def test_filter_bar_yolo_variant_selector_updates_button_and_emits_signal(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "yolov8n.onnx").write_bytes(b"v8")
    (models_dir / "yolo11s.onnx").write_bytes(b"11s")
    monkeypatch.setenv("PHOTO_RECYCLE_MODEL_DIR", str(models_dir))

    bar = FilterBar()
    qtbot.addWidget(bar)
    assert bar.selected_yolo_variant() == "yolov8n"
    assert bar.btn_yolo_model.text() == "YOLO 模型: 已就绪"
    assert not bar.btn_yolo_model.isEnabled()

    emitted: list[str] = []
    bar.yolo_variant_changed.connect(emitted.append)

    idx_s = bar.combo_yolo_variant.findData("yolo11s")
    idx_m = bar.combo_yolo_variant.findData("yolo11m")
    idx_n = bar.combo_yolo_variant.findData("yolov8n")
    assert idx_s >= 0 and idx_m >= 0 and idx_n >= 0

    bar.combo_yolo_variant.setCurrentIndex(idx_s)
    assert bar.selected_yolo_variant() == "yolo11s"
    assert bar.btn_yolo_model.text() == "YOLO 模型: 已就绪"
    assert not bar.btn_yolo_model.isEnabled()

    bar.combo_yolo_variant.setCurrentIndex(idx_m)
    assert bar.selected_yolo_variant() == "yolo11m"
    assert bar.btn_yolo_model.text() == "下载 YOLO11m (~77MB)"
    assert bar.btn_yolo_model.isEnabled()

    bar.combo_yolo_variant.setCurrentIndex(idx_n)
    assert bar.selected_yolo_variant() == "yolov8n"
    assert bar.btn_yolo_model.text() == "YOLO 模型: 已就绪"
    assert not bar.btn_yolo_model.isEnabled()

    assert emitted == ["yolo11s", "yolo11m", "yolov8n"]
