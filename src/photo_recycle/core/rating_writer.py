"""Cross-software compatible star rating writer (Adobe XMP sidecar & lossless JPEG APP1 XMP)."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import tempfile
from typing import Sequence

from photo_recycle.core.win_fs import (
    atomic_replace_safe,
    normalize_display_path,
    normalize_path_key,
    to_fs_path,
    unlink_safe,
)

_XMP_APP1_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
_EXIF_APP1_HEADER = b"Exif\x00\x00"
_MAX_APP1_PAYLOAD = 65533  # 65535 - 2 length bytes
_JPEG_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg"})

_XMP_NS = "http://ns.adobe.com/xap/1.0/"
_MS_PHOTO_NS = "http://ns.microsoft.com/photo/1.0/"

_MS_PERCENT_MAP: dict[int, int] = {
    0: 0,
    1: 1,
    2: 25,
    3: 50,
    4: 75,
    5: 99,
}

_XML_SKIP_RE = re.compile(r'(<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<!\[CDATA\[[\s\S]*?\]\]>)')
_QUOTED_VAL_RE = re.compile(r'"[^"]*"|\'[^\']*\'')

_XMP_RATING_ATTR_RE = re.compile(
    r'(?<![\w:-])((?:xmp|xap):Rating\s*=\s*)(["\'])([^"\']*)\2',
)
_XMP_RATING_ELEM_RE = re.compile(
    r'(<((?:xmp|xap):Rating)(?:\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*)?>)([^<]*)(</\2\s*>)',
)
_XMP_RATING_SELF_CLOSING_RE = re.compile(
    r'<((?:xmp|xap):Rating)(?:\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*)?/>',
)
_MS_RATING_ATTR_RE = re.compile(
    r'(?<![\w:-])(MicrosoftPhoto:Rating\s*=\s*)(["\'])([^"\']*)\2',
)
_MS_RATING_ELEM_RE = re.compile(
    r'(<(MicrosoftPhoto:Rating)(?:\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*)?>)([^<]*)(</\2\s*>)',
)
_MS_RATING_SELF_CLOSING_RE = re.compile(
    r'<(MicrosoftPhoto:Rating)(?:\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*)?/>',
)
_XMLNS_XMP_RE = re.compile(r'(?<![\w:-])xmlns:xmp\s*=')
_XMLNS_MS_RE = re.compile(r'(?<![\w:-])xmlns:MicrosoftPhoto\s*=')


@dataclass(slots=True)
class RatingWriteResult:
    """Outcome of writing a 0..5 star rating to standard XMP sidecar and/or lossless JPEG APP1 XMP."""

    rating: int
    modified_files: list[str]
    created_sidecars: list[str]
    new_file_size: int | None
    new_mtime_ns: int | None


def _clamp_rating(rating: int) -> int:
    return max(0, min(5, int(rating)))


def stars_to_microsoft_percent(rating: int) -> int:
    """Map 0..5 star rating to MicrosoftPhoto:Rating / Windows RatingPercent (0, 1, 25, 50, 75, 99)."""
    return _MS_PERCENT_MAP[_clamp_rating(rating)]


def _build_fresh_xmp_packet(rating: int) -> bytes:
    r = _clamp_rating(rating)
    pct = stars_to_microsoft_percent(r)
    packet = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="PhotoRecycle">\n'
        '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '    <rdf:Description rdf:about=""\n'
        f'      xmlns:xmp="{_XMP_NS}"\n'
        f'      xmlns:MicrosoftPhoto="{_MS_PHOTO_NS}"\n'
        f'      xmp:Rating="{r}"\n'
        f'      MicrosoftPhoto:Rating="{pct}"/>\n'
        '  </rdf:RDF>\n'
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>\n'
    )
    return packet.encode("utf-8")


def _scan_xml_open_tag_end(text: str, start: int) -> int:
    """Return index right after closing '>' of XML tag starting at `start`, respecting quotes."""
    n = len(text)
    i = start + 1
    quote: str | None = None
    while i < n:
        ch = text[i]
        if quote is not None:
            if ch == quote:
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch == ">":
                return i + 1
        i += 1
    return -1


def _find_first_rdf_description(
    text: str,
) -> tuple[int, int, bool, str, list[str]] | None:
    """
    Locate the first real <rdf:Description> opening tag while skipping comments,
    processing instructions, CDATA sections, and literal '>' inside quoted attributes.
    Returns (start, end, is_self_closing, raw_tag, ancestor_open_tags).
    """
    n = len(text)
    pos = 0
    stack: list[tuple[str, str]] = []

    while pos < n:
        lt = text.find("<", pos)
        if lt < 0:
            return None

        if text.startswith("<!--", lt):
            end = text.find("-->", lt + 4)
            if end < 0:
                return None
            pos = end + 3
            continue

        if text.startswith("<?", lt):
            end = text.find("?>", lt + 2)
            if end < 0:
                return None
            pos = end + 2
            continue

        if text.startswith("<![CDATA[", lt):
            end = text.find("]]>", lt + 9)
            if end < 0:
                return None
            pos = end + 3
            continue

        if text.startswith("<!", lt):
            end = _scan_xml_open_tag_end(text, lt)
            if end < 0:
                return None
            pos = end
            continue

        if text.startswith("</", lt):
            end = text.find(">", lt + 2)
            if end < 0:
                return None
            close_name = text[lt + 2 : end].strip()
            for idx in range(len(stack) - 1, -1, -1):
                if stack[idx][0] == close_name:
                    del stack[idx:]
                    break
            pos = end + 1
            continue

        end = _scan_xml_open_tag_end(text, lt)
        if end < 0:
            return None
        raw_tag = text[lt:end]
        inner = raw_tag[1:-1].rstrip()
        is_self_closing = inner.endswith("/")
        if is_self_closing:
            inner = inner[:-1].rstrip()
        name_part = inner.split(None, 1)[0] if inner else ""
        if name_part == "rdf:Description":
            return lt, end, is_self_closing, raw_tag, [t for _, t in stack]
        if name_part and not is_self_closing:
            stack.append((name_part, raw_tag))
        pos = end

    return None


def upsert_xmp_rating_packet(xmp_bytes: bytes | None, rating: int) -> bytes:
    """
    Create or non-destructively update an Adobe XMP XML packet with:
      - xmp:Rating="{rating}" (preserving existing xap:Rating if present or updating xmp:Rating)
      - MicrosoftPhoto:Rating="{percent}" (for Windows File Explorer compatibility)
    Preserves all existing develop settings (e.g. crs:*), keywords, IPTC, and namespaces.
    """
    r = _clamp_rating(rating)
    pct = stars_to_microsoft_percent(r)

    if not xmp_bytes or not xmp_bytes.strip():
        return _build_fresh_xmp_packet(r)

    text = xmp_bytes.decode("utf-8", errors="replace")
    if _find_first_rdf_description(text) is None:
        return _build_fresh_xmp_packet(r)

    has_xmp_rating = False
    has_ms_rating = False

    def _replace_xmp_attr(m: re.Match[str]) -> str:
        nonlocal has_xmp_rating
        has_xmp_rating = True
        return f"{m.group(1)}{m.group(2)}{r}{m.group(2)}"

    def _replace_xmp_elem(m: re.Match[str]) -> str:
        nonlocal has_xmp_rating
        has_xmp_rating = True
        return f"{m.group(1)}{r}{m.group(4)}"

    def _replace_xmp_self_closing(m: re.Match[str]) -> str:
        nonlocal has_xmp_rating
        has_xmp_rating = True
        tag = m.group(1)
        return f"<{tag}>{r}</{tag}>"

    def _replace_ms_attr(m: re.Match[str]) -> str:
        nonlocal has_ms_rating
        has_ms_rating = True
        return f"{m.group(1)}{m.group(2)}{pct}{m.group(2)}"

    def _replace_ms_elem(m: re.Match[str]) -> str:
        nonlocal has_ms_rating
        has_ms_rating = True
        return f"{m.group(1)}{pct}{m.group(4)}"

    def _replace_ms_self_closing(m: re.Match[str]) -> str:
        nonlocal has_ms_rating
        has_ms_rating = True
        tag = m.group(1)
        return f"<{tag}>{pct}</{tag}>"

    # Replace only inside real XML markup (skip comments, processing instructions, CDATA).
    parts = _XML_SKIP_RE.split(text)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        seg = _XMP_RATING_ATTR_RE.sub(_replace_xmp_attr, seg)
        seg = _XMP_RATING_ELEM_RE.sub(_replace_xmp_elem, seg)
        seg = _XMP_RATING_SELF_CLOSING_RE.sub(_replace_xmp_self_closing, seg)
        seg = _MS_RATING_ATTR_RE.sub(_replace_ms_attr, seg)
        seg = _MS_RATING_ELEM_RE.sub(_replace_ms_elem, seg)
        seg = _MS_RATING_SELF_CLOSING_RE.sub(_replace_ms_self_closing, seg)
        parts[idx] = seg
    text = "".join(parts)

    insert_parts: list[str] = []
    if not has_xmp_rating or not has_ms_rating:
        found = _find_first_rdf_description(text)
        if found is None:
            return _build_fresh_xmp_packet(r)
        _start, end, is_self_closing, raw_tag, ancestors = found
        # Check namespace declarations strictly within target + ancestor opening tags (case-sensitive).
        scope_unquoted = "\n".join(_QUOTED_VAL_RE.sub('""', tag) for tag in (*ancestors, raw_tag))

        if not has_xmp_rating:
            if not _XMLNS_XMP_RE.search(scope_unquoted):
                insert_parts.append(f'xmlns:xmp="{_XMP_NS}"')
            insert_parts.append(f'xmp:Rating="{r}"')
        if not has_ms_rating:
            if not _XMLNS_MS_RE.search(scope_unquoted):
                insert_parts.append(f'xmlns:MicrosoftPhoto="{_MS_PHOTO_NS}"')
            insert_parts.append(f'MicrosoftPhoto:Rating="{pct}"')

        if insert_parts:
            close_token = "/>" if is_self_closing else ">"
            insert_pos = end - len(close_token)
            injection = " " + " ".join(insert_parts)
            text = text[:insert_pos] + injection + text[insert_pos:]

    return text.encode("utf-8")


def _write_bytes_atomic(target_path: Path, payload: bytes) -> None:
    parent_fs = to_fs_path(target_path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".photo_recycle_", suffix=".tmp", dir=parent_fs)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(payload)
            fp.flush()
        atomic_replace_safe(tmp_name, target_path)
    except BaseException:
        try:
            unlink_safe(tmp_name)
        except OSError:
            pass
        raise


def write_xmp_sidecar_rating(xmp_path: Path, rating: int) -> bool:
    """
    Atomically create or update an .xmp sidecar file with the given 0..5 rating.
    Returns True if a new sidecar file was created, False if an existing sidecar was updated.
    Raises OSError on write/permission failure without leaving partial temp files.
    """
    fs_path = to_fs_path(xmp_path)
    existed = os.path.isfile(fs_path)
    existing_bytes: bytes | None = None
    if existed:
        with open(fs_path, "rb") as fp:
            existing_bytes = fp.read()

    updated = upsert_xmp_rating_packet(existing_bytes, rating)
    _write_bytes_atomic(xmp_path, updated)
    return not existed


def write_jpeg_embedded_xmp_rating(jpeg_path: Path, rating: int) -> tuple[int, int]:
    """
    Losslessly update or insert the APP1 XMP segment in a JPEG file without re-encoding image data
    or modifying existing EXIF/ICC segments. Writes atomically via temp file + atomic_replace_safe.
    Returns (new_file_size, new_mtime_ns).
    Raises ValueError if file is not a valid JPEG (missing SOI 0xFFD8), or OSError on I/O failure.
    """
    fs_path = to_fs_path(jpeg_path)
    with open(fs_path, "rb") as fp:
        data = fp.read()

    n = len(data)
    if n < 2 or data[:2] != b"\xff\xd8":
        raise ValueError(f"Not a valid JPEG file (missing SOI marker): {jpeg_path}")

    segments: list[tuple[bytes, bool, bool]] = []
    existing_xmp: bytes | None = None
    found_sos_or_eoi = False
    pos = 2

    while pos < n:
        if data[pos] != 0xFF:
            raise ValueError(f"Corrupt JPEG marker stream in {jpeg_path}")
        marker_start = pos
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            raise ValueError(f"Truncated JPEG marker in {jpeg_path}")
        marker = data[pos]
        pos += 1

        if marker == 0x00:
            raise ValueError(f"Invalid JPEG marker 0xFF00 before SOS in {jpeg_path}")
        if marker in (0xDA, 0xD9):  # SOS or EOI: stop parsing header segments
            found_sos_or_eoi = True
            pos = marker_start
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:  # Standalone markers without length
            segments.append((data[marker_start:pos], False, False))
            continue

        if pos + 2 > n:
            raise ValueError(f"Truncated JPEG segment header in {jpeg_path}")
        seg_len = int.from_bytes(data[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > n:
            raise ValueError(f"Invalid JPEG segment length in {jpeg_path}")

        payload = data[pos + 2 : pos + seg_len]
        seg_end = pos + seg_len
        is_xmp = marker == 0xE1 and payload.startswith(_XMP_APP1_HEADER)
        is_app0_or_exif = marker == 0xE0 or (
            marker == 0xE1 and payload.startswith(_EXIF_APP1_HEADER)
        )
        if is_xmp and existing_xmp is None:
            existing_xmp = payload[len(_XMP_APP1_HEADER) :]
        segments.append((data[marker_start:seg_end], is_xmp, is_app0_or_exif))
        pos = seg_end

    if not found_sos_or_eoi:
        raise ValueError(f"Truncated JPEG file (missing SOS/EOI marker) in {jpeg_path}")

    tail = data[pos:]
    new_xmp = upsert_xmp_rating_packet(existing_xmp, rating)
    app1_payload = _XMP_APP1_HEADER + new_xmp
    if len(app1_payload) > _MAX_APP1_PAYLOAD:
        raise ValueError(
            f"XMP APP1 payload ({len(app1_payload)} bytes) exceeds JPEG limit ({_MAX_APP1_PAYLOAD} bytes)"
        )
    new_app1_segment = b"\xff\xe1" + (len(app1_payload) + 2).to_bytes(2, "big") + app1_payload

    chunks: list[bytes] = [b"\xff\xd8"]
    if existing_xmp is not None:
        replaced = False
        for raw_seg, is_xmp, _ in segments:
            if is_xmp:
                if not replaced:
                    chunks.append(new_app1_segment)
                    replaced = True
                # Drop any duplicate XMP APP1 segments to avoid conflicting ratings.
            else:
                chunks.append(raw_seg)
    else:
        insert_idx = 0
        while insert_idx < len(segments) and segments[insert_idx][2]:
            insert_idx += 1
        for raw_seg, _, _ in segments[:insert_idx]:
            chunks.append(raw_seg)
        chunks.append(new_app1_segment)
        for raw_seg, _, _ in segments[insert_idx:]:
            chunks.append(raw_seg)
    chunks.append(tail)

    _write_bytes_atomic(jpeg_path, b"".join(chunks))
    st = os.stat(fs_path)
    return st.st_size, st.st_mtime_ns


def _existing_xmp_paths(candidates: Sequence[Path | str]) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for item in candidates:
        p = Path(item)
        if p.suffix.lower() != ".xmp":
            continue
        key = normalize_path_key(p)
        if key in seen:
            continue
        if os.path.isfile(to_fs_path(p)):
            seen.add(key)
            out.append(p)
    return out


def write_star_rating(
    photo_path: Path,
    rating: int,
    *,
    sidecars: Sequence[str] = (),
    paired_path: str = "",
) -> RatingWriteResult:
    """
    Write 0..5 star rating using mainstream photo software standards:
    - Standalone JPEG (.jpg/.jpeg): lossless embedded APP1 XMP (+ update any existing sidecar .xmp).
    - RAW & other formats: atomic sidecar <stem>.xmp (or existing sidecar); if paired_path is an
      existing JPEG, also losslessly sync its embedded APP1 XMP.
    """
    clamped = _clamp_rating(rating)
    modified_files: list[str] = []
    created_sidecars: list[str] = []
    new_file_size: int | None = None
    new_mtime_ns: int | None = None

    if photo_path.suffix.lower() in _JPEG_EXTENSIONS:
        new_file_size, new_mtime_ns = write_jpeg_embedded_xmp_rating(photo_path, clamped)
        modified_files.append(normalize_display_path(photo_path))

        default_xmp = photo_path.with_suffix(".xmp")
        for xmp_path in _existing_xmp_paths([*sidecars, default_xmp]):
            write_xmp_sidecar_rating(xmp_path, clamped)
            modified_files.append(normalize_display_path(xmp_path))
    else:
        existing_xmps = _existing_xmp_paths(sidecars)
        target_xmp = existing_xmps[0] if existing_xmps else photo_path.with_suffix(".xmp")
        created = write_xmp_sidecar_rating(target_xmp, clamped)
        norm_xmp = normalize_display_path(target_xmp)
        modified_files.append(norm_xmp)
        if created:
            created_sidecars.append(norm_xmp)

        if paired_path:
            paired = Path(paired_path)
            if paired.suffix.lower() in _JPEG_EXTENSIONS and os.path.isfile(to_fs_path(paired)):
                write_jpeg_embedded_xmp_rating(paired, clamped)
                modified_files.append(normalize_display_path(paired))

    return RatingWriteResult(
        rating=clamped,
        modified_files=modified_files,
        created_sidecars=created_sidecars,
        new_file_size=new_file_size,
        new_mtime_ns=new_mtime_ns,
    )
