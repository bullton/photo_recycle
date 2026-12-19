"""Tests for ONNX Runtime provider routing and Windows-safe model loading."""

from __future__ import annotations

from pathlib import Path

import onnxruntime as ort

from photo_recycle.core.ai import ort_provider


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
