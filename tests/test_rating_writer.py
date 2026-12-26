"""Unit tests for cross-software compatible star rating writer (US-21)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
import pytest

from photo_recycle.config import QualityThresholds
from photo_recycle.core import rating_writer
from photo_recycle.core.decoder import extract_star_rating
from photo_recycle.core.rating_writer import (
    stars_to_microsoft_percent,
    upsert_xmp_rating_packet,
    write_jpeg_embedded_xmp_rating,
    write_star_rating,
    write_xmp_sidecar_rating,
)
from photo_recycle.core.scanner import PhotoScanner
from photo_recycle.models.types import FilterCriteria
from photo_recycle.storage.database import PhotoDatabase
from photo_recycle.storage.thumb_cache import ThumbCache
from tests.conftest import make_sharp_rgb, save_rgb_as_jpg


def _extract_jpeg_app1_segments(jpeg_bytes: bytes) -> list[bytes]:
    """Return raw payloads of all APP1 (0xFF 0xE1) segments before SOS."""
    assert jpeg_bytes[:2] == b"\xff\xd8"
    payloads: list[bytes] = []
    pos = 2
    n = len(jpeg_bytes)
    while pos < n:
        assert jpeg_bytes[pos] == 0xFF
        while pos < n and jpeg_bytes[pos] == 0xFF:
            pos += 1
        marker = jpeg_bytes[pos]
        pos += 1
        if marker in (0xDA, 0xD9):
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:
            continue
        seg_len = int.from_bytes(jpeg_bytes[pos : pos + 2], "big")
        payload = jpeg_bytes[pos + 2 : pos + seg_len]
        if marker == 0xE1:
            payloads.append(payload)
        pos += seg_len
    return payloads


def _save_jpeg_with_exif(path: Path, seed: int = 42) -> Path:
    rgb = make_sharp_rgb(seed=seed)
    exif = Image.Exif()
    exif[271] = "TestCam"
    exif[272] = "Model-X"
    exif[306] = "2026:05:01 12:34:56"
    with Image.fromarray(rgb, mode="RGB") as img:
        img.save(path, format="JPEG", quality=92, exif=exif.tobytes())
    return path


def test_stars_to_microsoft_percent_mapping_and_clamp() -> None:
    assert stars_to_microsoft_percent(-3) == 0
    assert stars_to_microsoft_percent(0) == 0
    assert stars_to_microsoft_percent(1) == 1
    assert stars_to_microsoft_percent(2) == 25
    assert stars_to_microsoft_percent(3) == 50
    assert stars_to_microsoft_percent(4) == 75
    assert stars_to_microsoft_percent(5) == 99
    assert stars_to_microsoft_percent(9) == 99


def test_raw_sidecar_creation_and_roundtrip_without_touching_raw(tmp_path: Path) -> None:
    raw_bytes = b"FAKE_CR3_BINARY_PAYLOAD_" * 64
    raw_path = tmp_path / "IMG_1001.cr3"
    raw_path.write_bytes(raw_bytes)

    res = write_star_rating(raw_path, 4)
    assert res.rating == 4
    assert res.new_file_size is None
    assert res.new_mtime_ns is None

    xmp_path = tmp_path / "IMG_1001.xmp"
    assert xmp_path.is_file()
    assert len(res.created_sidecars) == 1
    assert Path(res.created_sidecars[0]).name == "IMG_1001.xmp"
    assert raw_path.read_bytes() == raw_bytes

    content = xmp_path.read_text(encoding="utf-8")
    ET.fromstring(content.lstrip("\ufeff"))
    assert 'xmlns:x="adobe:ns:meta/"' in content
    assert 'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"' in content
    assert 'xmlns:xmp="http://ns.adobe.com/xap/1.0/"' in content
    assert 'xmlns:MicrosoftPhoto="http://ns.microsoft.com/photo/1.0/"' in content
    assert 'xmp:Rating="4"' in content
    assert 'MicrosoftPhoto:Rating="75"' in content
    assert extract_star_rating(raw_path, sidecars=[str(xmp_path)]) == 4

    res_clear = write_star_rating(raw_path, 0, sidecars=[str(xmp_path)])
    assert res_clear.rating == 0
    assert res_clear.created_sidecars == []
    assert raw_path.read_bytes() == raw_bytes
    assert extract_star_rating(raw_path, sidecars=[str(xmp_path)]) == 0
    cleared = xmp_path.read_text(encoding="utf-8")
    ET.fromstring(cleared.lstrip("\ufeff"))
    assert 'xmp:Rating="0"' in cleared
    assert 'MicrosoftPhoto:Rating="0"' in cleared


def test_existing_lightroom_xmp_preserved_and_no_duplicate_attrs(tmp_path: Path) -> None:
    lightroom_xmp = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '    xmlns:xap="http://ns.adobe.com/xap/1.0/"\n'
        '    crs:Exposure2012="+0.50"\n'
        '    xap:Rating="2">\n'
        '   <dc:subject><rdf:Bag><rdf:li>landscape</rdf:li></rdf:Bag></dc:subject>\n'
        '  </rdf:Description>\n'
        ' </rdf:RDF>\n'
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>\n'
    ).encode("utf-8")

    xmp_path = tmp_path / "IMG_2002.xmp"
    xmp_path.write_bytes(lightroom_xmp)

    created = write_xmp_sidecar_rating(xmp_path, 5)
    assert created is False
    updated = xmp_path.read_text(encoding="utf-8")
    ET.fromstring(updated.lstrip("\ufeff"))
    assert 'crs:Exposure2012="+0.50"' in updated
    assert "<rdf:li>landscape</rdf:li>" in updated
    assert 'xap:Rating="5"' in updated
    assert 'MicrosoftPhoto:Rating="99"' in updated
    # No duplicate xmp/xap Rating attributes injected
    assert len(re.findall(r'\b(?:xmp|xap):Rating\s*=', updated, flags=re.IGNORECASE)) == 1
    assert len(re.findall(r'\bMicrosoftPhoto:Rating\s*=', updated, flags=re.IGNORECASE)) == 1

    # Element form (<xmp:Rating>3</xmp:Rating>) must also update in place without adding an attribute
    elem_xml = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/">'
        '<xmp:Rating>3</xmp:Rating>'
        '</rdf:Description>'
        '</rdf:RDF></x:xmpmeta>'
    ).encode("utf-8")
    out_elem = upsert_xmp_rating_packet(elem_xml, 0).decode("utf-8")
    ET.fromstring(out_elem.lstrip("\ufeff"))
    assert "<xmp:Rating>0</xmp:Rating>" in out_elem
    assert 'MicrosoftPhoto:Rating="0"' in out_elem
    assert len(re.findall(r'\bxmp:Rating\s*=', out_elem, flags=re.IGNORECASE)) == 0


def test_jpeg_lossless_embedded_xmp_preserves_pixels_and_exif(tmp_path: Path) -> None:
    jpg = _save_jpeg_with_exif(tmp_path / "PORTRAIT.jpg", seed=77)
    with Image.open(jpg) as img:
        pixels_before = np.asarray(img.convert("RGB"), dtype=np.uint8).copy()
    exif_before = [
        p for p in _extract_jpeg_app1_segments(jpg.read_bytes()) if p.startswith(b"Exif\x00\x00")
    ]
    assert len(exif_before) == 1

    res = write_star_rating(jpg, 5)
    assert res.rating == 5
    assert res.new_file_size == os.path.getsize(jpg)
    assert res.new_mtime_ns == os.stat(jpg).st_mtime_ns
    assert not (tmp_path / "PORTRAIT.xmp").exists()

    with Image.open(jpg) as img:
        pixels_after = np.asarray(img.convert("RGB"), dtype=np.uint8).copy()
    assert np.array_equal(pixels_before, pixels_after)

    app1_after = _extract_jpeg_app1_segments(jpg.read_bytes())
    exif_after = [p for p in app1_after if p.startswith(b"Exif\x00\x00")]
    xmp_after = [p for p in app1_after if p.startswith(b"http://ns.adobe.com/xap/1.0/\x00")]
    assert exif_after == exif_before
    assert len(xmp_after) == 1
    ET.fromstring(xmp_after[0].split(b"\x00", 1)[1].decode("utf-8").lstrip("\ufeff"))
    assert b'xmp:Rating="5"' in xmp_after[0]
    assert b'MicrosoftPhoto:Rating="99"' in xmp_after[0]
    assert extract_star_rating(jpg) == 5

    # Update again to 0 without creating duplicate APP1 XMP segments
    write_jpeg_embedded_xmp_rating(jpg, 0)
    with Image.open(jpg) as img:
        pixels_zero = np.asarray(img.convert("RGB"), dtype=np.uint8).copy()
    assert np.array_equal(pixels_before, pixels_zero)
    xmp_zero = [
        p
        for p in _extract_jpeg_app1_segments(jpg.read_bytes())
        if p.startswith(b"http://ns.adobe.com/xap/1.0/\x00")
    ]
    assert len(xmp_zero) == 1
    ET.fromstring(xmp_zero[0].split(b"\x00", 1)[1].decode("utf-8").lstrip("\ufeff"))
    assert b'xmp:Rating="0"' in xmp_zero[0]
    assert b'MicrosoftPhoto:Rating="0"' in xmp_zero[0]
    assert extract_star_rating(jpg) == 0


def test_raw_with_paired_jpeg_sync(tmp_path: Path) -> None:
    raw = tmp_path / "DSC_0001.nef"
    raw.write_bytes(b"FAKE_NEF_DATA")
    jpg = _save_jpeg_with_exif(tmp_path / "DSC_0001.jpg", seed=12)

    res = write_star_rating(raw, 3, paired_path=str(jpg))
    assert res.rating == 3
    xmp = tmp_path / "DSC_0001.xmp"
    assert xmp.is_file()
    assert len(res.created_sidecars) == 1
    assert len(res.modified_files) == 2
    assert raw.read_bytes() == b"FAKE_NEF_DATA"
    assert extract_star_rating(raw, sidecars=[str(xmp)]) == 3
    assert extract_star_rating(jpg) == 3


def test_database_update_photo_rating_metadata(
    db_and_cache: tuple[PhotoDatabase, ThumbCache],
    tmp_path: Path,
) -> None:
    db, cache = db_and_cache
    lib = tmp_path / "db_lib"
    lib.mkdir()
    jpg = save_rgb_as_jpg(make_sharp_rgb(seed=5), lib / "META.jpg")

    scanner = PhotoScanner(db, cache, QualityThresholds())
    prog = scanner.scan_directory(lib, workers_override=1)
    assert prog.phase == "done"

    rows = db.query_photos(FilterCriteria())
    assert len(rows) == 1
    rec = rows[0]

    new_sidecar = str(lib / "META.xmp")
    db.update_photo_rating_metadata(
        rec.id,
        4,
        sidecars=[new_sidecar],
        file_size=12345,
        mtime_ns=987654321,
    )
    updated = db.get_photos_by_ids([rec.id])[0]
    assert updated.rating == 4
    assert updated.sidecars == [new_sidecar]
    assert updated.file_size == 12345
    assert updated.mtime_ns == 987654321


def test_xmp_edge_cases_valid_xml() -> None:
    # 1. Multi-<rdf:Description> where xmlns:xmp is only on the 2nd node + lowercase xmlns:microsoftphoto
    multi_desc = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' xmlns:microsoftphoto="http://example.com/wrong-case/" dc:title="First"/>'
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreatorTool="Cam"/>'
        '</rdf:RDF></x:xmpmeta>'
    ).encode("utf-8")
    out_multi = upsert_xmp_rating_packet(multi_desc, 4).decode("utf-8")
    root_multi = ET.fromstring(out_multi)
    descs = root_multi.findall(".//{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description")
    assert descs[0].get("{http://ns.adobe.com/xap/1.0/}Rating") == "4"
    assert descs[0].get("{http://ns.microsoft.com/photo/1.0/}Rating") == "75"
    assert descs[1].get("{http://ns.adobe.com/xap/1.0/}CreatorTool") == "Cam"

    # 2. Literal '>' inside quoted attribute + XML comment containing fake <rdf:Description/>
    quoted_gt_and_comment = (
        '<!-- <rdf:Description xmlns:fake="1" xmp:Rating="1"/> -->\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' dc:description="ISO > 3200"/>'
        '</rdf:RDF></x:xmpmeta>'
    ).encode("utf-8")
    out_gt = upsert_xmp_rating_packet(quoted_gt_and_comment, 5).decode("utf-8")
    assert '<!-- <rdf:Description xmlns:fake="1" xmp:Rating="1"/> -->' in out_gt
    root_gt = ET.fromstring(out_gt)
    desc_gt = root_gt.find(".//{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description")
    assert desc_gt is not None
    assert desc_gt.get("{http://purl.org/dc/elements/1.1/}description") == "ISO > 3200"
    assert desc_gt.get("{http://ns.adobe.com/xap/1.0/}Rating") == "5"
    assert desc_gt.get("{http://ns.microsoft.com/photo/1.0/}Rating") == "99"

    # 3. Empty/whitespace attribute values and self-closing element must update in place (no duplicate attr)
    for snippet in (
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating=""/>',
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating=" 3 "/>',
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/"><xmp:Rating/></rdf:Description>',
    ):
        xml_in = (
            f'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'{snippet}</rdf:RDF></x:xmpmeta>'
        ).encode("utf-8")
        xml_out = upsert_xmp_rating_packet(xml_in, 2).decode("utf-8")
        ET.fromstring(xml_out)
        assert len(re.findall(r'(?<![\w:-])xmp:Rating\s*=', xml_out)) <= 1


def test_standalone_jpeg_updates_existing_sidecar_only_when_present(tmp_path: Path) -> None:
    jpg = _save_jpeg_with_exif(tmp_path / "SOLO_WITH_XMP.jpg", seed=88)
    xmp = tmp_path / "SOLO_WITH_XMP.xmp"
    xmp.write_text(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="1"/>'
        '</rdf:RDF></x:xmpmeta>',
        encoding="utf-8",
    )

    res = write_star_rating(jpg, 4, sidecars=[str(xmp)])
    assert res.created_sidecars == []
    assert len(res.modified_files) == 2
    assert extract_star_rating(jpg) == 4
    sidecar_text = xmp.read_text(encoding="utf-8")
    ET.fromstring(sidecar_text)
    assert 'xmp:Rating="4"' in sidecar_text
    assert 'MicrosoftPhoto:Rating="75"' in sidecar_text


@pytest.mark.parametrize(
    "corrupt_bytes",
    [
        b"INVALID_HEADER_BYTES",
        b"\xff\xd8NOTAJPEG",
        b"\xff\xd8\xff",
        b"\xff\xd8\xff\x00\x01\x02",
        b"\xff\xd8\xff\xe0\x00\x04\x00\x00",  # valid APP0 segment but missing SOS/EOI
    ],
)
def test_corrupt_or_truncated_jpeg_raises_without_modifying_file(
    tmp_path: Path,
    corrupt_bytes: bytes,
) -> None:
    bad_jpg = tmp_path / "CORRUPT.jpg"
    bad_jpg.write_bytes(corrupt_bytes)
    with pytest.raises(ValueError):
        write_jpeg_embedded_xmp_rating(bad_jpg, 5)
    assert bad_jpg.read_bytes() == corrupt_bytes
    assert not list(tmp_path.glob("*.tmp"))


def test_write_errors_propagate_and_leave_no_temp_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(src: Path | str, dst: Path | str, **kwargs: object) -> None:
        raise OSError("Simulated write failure")

    monkeypatch.setattr(rating_writer, "atomic_replace_safe", _boom)
    target_xmp = tmp_path / "FAIL.xmp"
    with pytest.raises(OSError, match="Simulated write failure"):
        write_xmp_sidecar_rating(target_xmp, 4)
    assert not target_xmp.exists()
    assert not list(tmp_path.glob("*.tmp"))
