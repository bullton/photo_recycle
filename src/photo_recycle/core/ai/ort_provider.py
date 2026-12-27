"""Cross-platform ONNX Runtime provider routing with Windows-safe model loading."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence

PREFERRED_ORDER: tuple[str, ...] = (
    "CUDAExecutionProvider",
    "DmlExecutionProvider",
    "CoreMLExecutionProvider",
    "CPUExecutionProvider",
)

_CPU_PROVIDER: str = "CPUExecutionProvider"

_ENV_ALIASES: dict[str, str] = {
    "cuda": "CUDAExecutionProvider",
    "dml": "DmlExecutionProvider",
    "directml": "DmlExecutionProvider",
    "coreml": "CoreMLExecutionProvider",
    "cpu": "CPUExecutionProvider",
}


def _is_windows() -> bool:
    return sys.platform == "win32"


def select_ort_providers(
    available: Sequence[str] | None = None,
    *,
    force_cpu: bool = False,
    excluded_providers: Sequence[str] = (),
) -> list[str]:
    """
    Return ordered ONNX Runtime providers supported on this machine.
    Honors env `PHOTO_RECYCLE_ORT_PROVIDER` (e.g. 'cpu', 'dml', 'cuda', 'coreml').
    Ignores non-preferred providers (e.g. 'AzureExecutionProvider').
    Providers listed in `excluded_providers` are never selected, for models that fail at
    runtime on a given execution provider (e.g. YOLO-World on macOS CoreML).
    Always includes 'CPUExecutionProvider' as final fallback.
    """
    if force_cpu:
        return [_CPU_PROVIDER]

    excluded = {str(provider) for provider in excluded_providers}

    env_value = os.environ.get("PHOTO_RECYCLE_ORT_PROVIDER", "").strip().lower()
    if env_value == "cpu":
        return [_CPU_PROVIDER]

    if available is None:
        import onnxruntime as ort

        available = ort.get_available_providers()
    available_set = {str(provider) for provider in available}

    if env_value:
        requested = _ENV_ALIASES.get(env_value)
        if requested is not None and requested in available_set and requested not in excluded:
            if requested == _CPU_PROVIDER:
                return [_CPU_PROVIDER]
            return [requested, _CPU_PROVIDER]
        # Unknown, unavailable, or excluded explicit request: fall back to CPU only.
        if requested is not None:
            return [_CPU_PROVIDER]

    selected = [
        provider
        for provider in PREFERRED_ORDER
        if provider in available_set and provider not in excluded
    ]
    if _CPU_PROVIDER not in selected:
        selected.append(_CPU_PROVIDER)
    return selected


def describe_active_provider(providers: Sequence[str]) -> str:
    """Return concise UI badge: 'CUDA GPU', 'DirectML GPU', 'CoreML', or 'CPU'."""
    for provider in providers:
        if provider == "CUDAExecutionProvider":
            return "CUDA GPU"
        if provider == "DmlExecutionProvider":
            return "DirectML GPU"
        if provider == "CoreMLExecutionProvider":
            return "CoreML"
    return "CPU"


def _model_argument(model_path: Path) -> str | bytes:
    """
    Return the value passed as InferenceSession's first argument.
    On Windows, non-ASCII or long paths (len >= 240) are read into bytes in Python so the
    native C++ loader never receives an unencodable path string.
    """
    path_str = str(model_path)
    if _is_windows() and (not path_str.isascii() or len(path_str) >= 240):
        from photo_recycle.core.win_fs import to_fs_path

        return Path(to_fs_path(model_path)).read_bytes()
    return path_str


def create_ort_session(
    model_path: Path,
    *,
    intra_threads: int = 2,
    inter_threads: int = 1,
    force_cpu: bool = False,
    excluded_providers: Sequence[str] = (),
):
    """
    Create onnxruntime.InferenceSession safely:
    1. On Windows with non-ASCII or long path (len >= 240), read model bytes in Python via
       `Path(to_fs_path(model_path)).read_bytes()` and pass `bytes` to `ort.InferenceSession(model_bytes, ...)`.
    2. Try preferred GPU providers first; if session init raises, automatically retry with
       `["CPUExecutionProvider"]`.
    3. `excluded_providers` skips providers that are known to fail at runtime for this model.
    Returns `(session, active_provider_name)`.
    """
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, int(intra_threads))
    opts.inter_op_num_threads = max(1, int(inter_threads))

    providers = select_ort_providers(force_cpu=force_cpu, excluded_providers=excluded_providers)
    model_arg = _model_argument(model_path)

    try:
        session = ort.InferenceSession(model_arg, sess_options=opts, providers=providers)
        return session, providers[0]
    except Exception:
        if providers == [_CPU_PROVIDER]:
            raise
        session = ort.InferenceSession(model_arg, sess_options=opts, providers=[_CPU_PROVIDER])
        return session, _CPU_PROVIDER
