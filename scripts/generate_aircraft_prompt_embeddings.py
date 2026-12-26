"""Offline script to precompute 6KB CLIP ViT-B/32 prompt embeddings for YOLO-World-s (US-28).

Uses ONLY Python standard library + numpy + onnxruntime (zero torch/transformers/open_clip).
Downloads Xenova/clip-vit-base-patch32 text encoder ONNX, vocab.json, and merges.txt into a
temporary directory, runs exact OpenAI CLIP Byte-Level BPE tokenization, L2-normalizes the
(6, 512) text projection embeddings, stores them as float16 in:
    src/photo_recycle/core/ai/aircraft_prompts_clip_vitb32.npz
and executes semantic coherence self-checks before exiting.
"""

from __future__ import annotations

import html
import json
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import numpy as np
import onnxruntime as ort

PROMPTS: tuple[str, ...] = (
    "airplane cockpit",
    "airplane cockpit windows",
    "airplane nose",
    "airline logo text on airplane fuselage",
    "jet engine exhaust nozzle",
    "airplane vertical tail fin",
)

HF_REPO: str = "Xenova/clip-vit-base-patch32"
TEXT_MODEL_CANDIDATES: tuple[str, ...] = (
    "onnx/text_model_fp16.onnx",
    "onnx/text_model_int8.onnx",
)
SOT_TOKEN_ID: int = 49406
EOT_TOKEN_ID: int = 49407
MAX_TOKEN_LEN: int = 77
PAD_TOKEN_ID: int = 0
MERGE_LIMIT: int = 49152 - 256 - 2 + 1

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
OUTPUT_NPZ_PATH: Path = (
    REPO_ROOT / "src" / "photo_recycle" / "core" / "ai" / "aircraft_prompts_clip_vitb32.npz"
)

# Stdlib re has no \p{L}/\p{N}; ASCII English patterns match CLIP's splitting for English prompts.
_CLIP_TOKEN_PAT = re.compile(
    r"""<\|startoftext\|>|<\|endoftext\|>|'s|'t|'re|'ve|'m|'ll|'d|[a-zA-Z]+|[0-9]|[^\s\w]+""",
    re.IGNORECASE,
)
_WHITESPACE_PAT = re.compile(r"\s+")


def _candidate_endpoints() -> list[str]:
    endpoints: list[str] = []
    override = os.environ.get("PHOTO_RECYCLE_HF_ENDPOINT", "").strip()
    if override:
        endpoints.append(override.rstrip("/"))
    endpoints.extend(["https://huggingface.co", "https://hf-mirror.com"])
    seen: set[str] = set()
    ordered: list[str] = []
    for ep in endpoints:
        if ep and ep not in seen:
            seen.add(ep)
            ordered.append(ep)
    return ordered


def _download_file(rel_path: str, dest: Path, *, timeout: float = 60.0) -> str:
    last_error: Exception | None = None
    for endpoint in _candidate_endpoints():
        url = f"{endpoint}/{HF_REPO}/resolve/main/{rel_path}"
        try:
            print(f"Downloading {url} ...")
            req = urllib.request.Request(url, headers={"User-Agent": "PhotoRecycle-CLIP-Export/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if not data:
                raise RuntimeError(f"Empty response from {url}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            print(f"  -> saved {len(data):,} bytes to {dest.name}")
            return url
        except Exception as exc:  # noqa: BLE001 - fall back to mirror endpoint
            print(f"  ! failed: {exc}")
            last_error = exc
    raise RuntimeError(f"Failed to download {rel_path}: {last_error}") from last_error


def _bytes_to_unicode() -> dict[int, str]:
    bs = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {b: chr(c) for b, c in zip(bs, cs)}


def _get_pairs(word: tuple[str, ...]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    prev = word[0]
    for ch in word[1:]:
        pairs.add((prev, ch))
        prev = ch
    return pairs


def _clean_text(text: str) -> str:
    cleaned = html.unescape(html.unescape(text))
    cleaned = _WHITESPACE_PAT.sub(" ", cleaned).strip().lower()
    return cleaned


class SimpleClipTokenizer:
    """Minimal pure-Python OpenAI CLIP Byte-Level BPE tokenizer."""

    def __init__(self, vocab_path: Path, merges_path: Path) -> None:
        self._byte_encoder = _bytes_to_unicode()
        with vocab_path.open("r", encoding="utf-8") as fh:
            self._encoder: dict[str, int] = json.load(fh)
        merges_lines = merges_path.read_text(encoding="utf-8").split("\n")
        merges = [tuple(line.split()) for line in merges_lines[1:MERGE_LIMIT] if line.strip()]
        self._bpe_ranks: dict[tuple[str, str], int] = {
            (pair[0], pair[1]): idx for idx, pair in enumerate(merges) if len(pair) == 2
        }
        self._cache: dict[str, str] = {
            "<|startoftext|>": "<|startoftext|>",
            "<|endoftext|>": "<|endoftext|>",
        }

    def _bpe(self, token: str) -> str:
        cached = self._cache.get(token)
        if cached is not None:
            return cached
        word = tuple(token[:-1]) + (token[-1] + "</w>",)
        pairs = _get_pairs(word)
        if not pairs:
            return token + "</w>"

        while True:
            bigram = min(pairs, key=lambda pair: self._bpe_ranks.get(pair, float("inf")))
            if bigram not in self._bpe_ranks:
                break
            first, second = bigram
            new_word: list[str] = []
            i = 0
            while i < len(word):
                try:
                    j = word.index(first, i)
                except ValueError:
                    new_word.extend(word[i:])
                    break
                new_word.extend(word[i:j])
                i = j
                if i < len(word) - 1 and word[i + 1] == second:
                    new_word.append(first + second)
                    i += 2
                else:
                    new_word.append(word[i])
                    i += 1
            word = tuple(new_word)
            if len(word) == 1:
                break
            pairs = _get_pairs(word)

        merged = " ".join(word)
        self._cache[token] = merged
        return merged

    def encode(self, text: str) -> tuple[list[int], list[int]]:
        cleaned = _clean_text(text)
        bpe_tokens: list[int] = []
        for match in _CLIP_TOKEN_PAT.findall(cleaned):
            encoded = "".join(self._byte_encoder[b] for b in match.encode("utf-8"))
            for piece in self._bpe(encoded).split(" "):
                if piece in self._encoder:
                    bpe_tokens.append(self._encoder[piece])
                else:
                    raise KeyError(f"Token piece missing from CLIP vocab: {piece!r}")

        seq = [SOT_TOKEN_ID] + bpe_tokens[: MAX_TOKEN_LEN - 2] + [EOT_TOKEN_ID]
        attn = [1] * len(seq)
        pad_count = MAX_TOKEN_LEN - len(seq)
        if pad_count > 0:
            seq.extend([PAD_TOKEN_ID] * pad_count)
            attn.extend([0] * pad_count)
        return seq, attn


def _ort_int_dtype(type_str: str) -> np.dtype:
    return np.dtype(np.int32) if "int32" in type_str else np.dtype(np.int64)


def _encode_prompts(
    model_path: Path,
    tokenizer: SimpleClipTokenizer,
    prompts: tuple[str, ...],
) -> np.ndarray:
    input_ids_list: list[list[int]] = []
    attn_mask_list: list[list[int]] = []
    for prompt in prompts:
        ids, mask = tokenizer.encode(prompt)
        nonzero = [t for t in ids if t != PAD_TOKEN_ID]
        print(f"Tokenized {prompt!r} -> len={len(nonzero)} ids={nonzero[:12]}")
        input_ids_list.append(ids)
        attn_mask_list.append(mask)

    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    outputs_meta = session.get_outputs()
    print("ONNX inputs:", [(i.name, i.shape, i.type) for i in inputs])
    print("ONNX outputs:", [(o.name, o.shape, o.type) for o in outputs_meta])

    feed: dict[str, np.ndarray] = {}
    for inp in inputs:
        dtype = _ort_int_dtype(inp.type)
        if inp.name == "input_ids":
            feed[inp.name] = np.asarray(input_ids_list, dtype=dtype)
        elif inp.name == "attention_mask":
            feed[inp.name] = np.asarray(attn_mask_list, dtype=dtype)
    if "input_ids" not in feed and inputs:
        feed[inputs[0].name] = np.asarray(input_ids_list, dtype=_ort_int_dtype(inputs[0].type))

    results = session.run(None, feed)
    selected: np.ndarray | None = None
    for meta, arr in zip(outputs_meta, results):
        arr_f32 = np.asarray(arr, dtype=np.float32)
        print(f"  output {meta.name}: shape={arr_f32.shape}")
        if meta.name == "text_embeds" and arr_f32.shape == (len(prompts), 512):
            selected = arr_f32
            break
    if selected is None:
        for arr in results:
            arr_f32 = np.asarray(arr, dtype=np.float32)
            if arr_f32.shape == (len(prompts), 512):
                selected = arr_f32
                break
    if selected is None:
        raise RuntimeError(
            f"Could not locate 2D ({len(prompts)}, 512) text_embeds output among "
            f"{[np.asarray(r).shape for r in results]}"
        )

    norms = np.linalg.norm(selected, axis=-1, keepdims=True)
    if np.any(norms <= 1e-8) or not np.all(np.isfinite(selected)):
        raise RuntimeError("Invalid non-finite or zero text embeddings produced by ONNX model")
    normalized = selected / norms
    return normalized.astype(np.float16)


def _self_check(npz_path: Path) -> None:
    size_bytes = npz_path.stat().st_size
    with np.load(npz_path, allow_pickle=False) as data:
        assert "prompts" in data and "embeddings" in data, "Missing required keys in .npz"
        prompts = [str(p) for p in data["prompts"].tolist()]
        emb_f16 = data["embeddings"]
    assert prompts == list(PROMPTS), f"Prompts mismatch: {prompts}"
    assert emb_f16.dtype == np.float16, f"Expected float16, got {emb_f16.dtype}"
    assert emb_f16.shape == (6, 512), f"Expected shape (6, 512), got {emb_f16.shape}"

    emb = emb_f16.astype(np.float32)
    assert np.all(np.isfinite(emb)), "Embeddings contain NaN/Inf"
    norms = np.linalg.norm(emb, axis=-1)
    assert np.all((norms >= 0.98) & (norms <= 1.02)), f"Unexpected L2 norms: {norms}"

    cos_0_1 = float(np.dot(emb[0], emb[1]))
    cos_0_4 = float(np.dot(emb[0], emb[4]))
    assert cos_0_1 > 0.70, f"Expected cos(cockpit, cockpit windows) > 0.70, got {cos_0_1:.4f}"
    assert cos_0_4 < cos_0_1, (
        f"Expected cos(cockpit, nozzle)={cos_0_4:.4f} < cos(cockpit, cockpit windows)={cos_0_1:.4f}"
    )

    print("\n=== Self-check PASSED ===")
    print(f"Output file: {npz_path}")
    print(f"File size:   {size_bytes} bytes")
    print(f"Shape/dtype: {emb_f16.shape} {emb_f16.dtype}")
    print(f"L2 norms:    {[round(float(n), 5) for n in norms]}")
    print(f"dot(0, 1) [cockpit vs cockpit windows]:      {cos_0_1:.4f}")
    print(f"dot(0, 4) [cockpit vs engine exhaust nozzle]: {cos_0_4:.4f}")
    print("Pairwise cosine matrix:")
    sim = emb @ emb.T
    for i, row in enumerate(sim):
        vals = " ".join(f"{float(v):6.3f}" for v in row)
        print(f"  [{i}] {vals}  {PROMPTS[i]}")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="photo_recycle_clip_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        vocab_path = tmp_dir / "vocab.json"
        merges_path = tmp_dir / "merges.txt"
        _download_file("vocab.json", vocab_path)
        _download_file("merges.txt", merges_path)

        model_path: Path | None = None
        last_err: Exception | None = None
        for rel_model in TEXT_MODEL_CANDIDATES:
            candidate_path = tmp_dir / Path(rel_model).name
            try:
                _download_file(rel_model, candidate_path, timeout=120.0)
                model_path = candidate_path
                break
            except Exception as exc:  # noqa: BLE001 - try next precision variant
                last_err = exc
        if model_path is None:
            raise RuntimeError(f"Failed to download CLIP text encoder ONNX: {last_err}") from last_err

        tokenizer = SimpleClipTokenizer(vocab_path, merges_path)
        embeddings_f16 = _encode_prompts(model_path, tokenizer, PROMPTS)

        OUTPUT_NPZ_PATH.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            OUTPUT_NPZ_PATH,
            prompts=np.asarray(PROMPTS, dtype=str),
            embeddings=embeddings_f16,
        )

    _self_check(OUTPUT_NPZ_PATH)


if __name__ == "__main__":
    main()
