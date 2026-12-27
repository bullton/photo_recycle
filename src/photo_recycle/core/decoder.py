"""Fast image & camera RAW decoding with embedded preview extraction and EXIF parsing."""

from __future__ import annotations

import io
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import exifread
import numpy as np
import rawpy
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from photo_recycle.config import ANALYSIS_MAX_DIM
from photo_recycle.core.formats import is_raw_file
from photo_recycle.core.win_fs import to_fs_path
from photo_recycle.models.types import ExifInfo

# Enable HEIC / HEIF / AVIF decoding in Pillow
register_heif_opener()

_ORIENTATION_TAGS = ("Image Orientation", "EXIF Orientation")
_XMP_RATING_RE = re.compile(
    rb'(?:xmp|xap):Rating\s*=\s*["\'](-?\d+)["\']|<(?:\w+:)?Rating>\s*(-?\d+)\s*</(?:\w+:)?Rating>',
    re.IGNORECASE,
)


def _parse_xmp_rating_bytes(data: bytes) -> int | None:
    """Extract star rating (0..5) from XMP bytes; clamp negative reject ratings to 0."""
    m = _XMP_RATING_RE.search(data)
    if not m:
        return None
    raw_val = m.group(1) if m.group(1) is not None else m.group(2)
    try:
        val = int(raw_val)
    except (TypeError, ValueError):
        return None
    return max(0, min(5, val))


def _percent_to_stars(pct: int) -> int:
    """Convert Windows/EXIF RatingPercent (0..100) into 0..5 star rating."""
    if pct >= 90:
        return 5
    if pct >= 70:
        return 4
    if pct >= 45:
        return 3
    if pct >= 20:
        return 2
    if pct >= 1:
        return 1
    return 0


def _int_from_exif_tag(tag_val: object) -> int | None:
    if tag_val is None:
        return None
    values = getattr(tag_val, "values", None)
    if values:
        try:
            return int(values[0])
        except Exception:
            pass
    try:
        return int(str(tag_val).strip())
    except Exception:
        return None


def extract_star_rating(
    path: Path,
    sidecars: list[str] | None = None,
    exif_tags: dict | None = None,
) -> int:
    """
    Extract 0..5 star rating from XMP sidecars, EXIF Rating/RatingPercent, or embedded XMP.
    Uses bounded header/tail reads for SMB efficiency.
    """
    # 1. Authoritative sidecar .xmp files (Lightroom / Bridge / Capture One)
    for sc in sidecars or ():
        try:
            with open(to_fs_path(sc), "rb") as f:
                data = f.read(262_144)
            rating = _parse_xmp_rating_bytes(data)
            if rating is not None:
                return rating
        except OSError:
            continue

    # 2. EXIF Rating / RatingPercent tags
    if exif_tags:
        for key in ("Image Rating", "EXIF Rating"):
            val = _int_from_exif_tag(exif_tags.get(key))
            if val is not None and val > 0:
                return max(0, min(5, val))
        for key in ("Image RatingPercent", "EXIF RatingPercent"):
            pct = _int_from_exif_tag(exif_tags.get(key))
            if pct is not None and pct > 0:
                return _percent_to_stars(pct)

    # 3. Embedded XMP packet inside image header or tail (e.g., JPEG APP1 or CR3 uuid box)
    try:
        fs_path = to_fs_path(path)
        file_size = os.path.getsize(fs_path)
        with open(fs_path, "rb") as f:
            head = f.read(262_144)
            rating = _parse_xmp_rating_bytes(head)
            if rating is not None:
                return rating
            if file_size > 262_144:
                tail_offset = max(262_144, file_size - 131_072)
                f.seek(tail_offset)
                tail = f.read(131_072)
                rating = _parse_xmp_rating_bytes(tail)
                if rating is not None:
                    return rating
    except OSError:
        pass

    return 0


def _parse_exif_datetime(val: str) -> float | None:
    text = val.strip()
    if not text:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S%z"):
        try:
            return datetime.strptime(text[:19], fmt[: len(fmt)]).timestamp()
        except ValueError:
            continue
    return None


def _ratio_to_float(tag_val: object) -> float | None:
    values = getattr(tag_val, "values", None)
    if not values:
        return None
    v = values[0]
    try:
        num = float(v.num)
        den = float(v.den)
        if den == 0:
            return None
        return num / den
    except Exception:
        try:
            return float(v)
        except Exception:
            return None


def _format_exposure(tag_val: object) -> str:
    values = getattr(tag_val, "values", None)
    if not values:
        return str(tag_val)
    v = values[0]
    try:
        num = float(v.num)
        den = float(v.den)
        if den == 0:
            return ""
        sec = num / den
        if sec >= 1.0:
            return f"{sec:.1f}s"
        if sec > 0:
            return f"1/{round(1.0 / sec)}s"
    except Exception:
        pass
    return str(tag_val)


def extract_exif_metadata(
    path: Path,
    mtime_fallback: float,
    sidecars: list[str] | None = None,
) -> ExifInfo:
    """Read EXIF capture timestamp, shooting parameters, and star rating efficiently."""
    capture_ts = mtime_fallback
    camera_model = ""
    lens_model = ""
    f_number = ""
    exposure_time = ""
    iso = ""
    focal_length = ""
    orientation = 1
    iso_int: int | None = None
    focal_length_mm: float | None = None
    exposure_time_sec: float | None = None

    try:
        with open(to_fs_path(path), "rb") as f:
            tags = exifread.process_file(f, details=False, strict=False)
    except OSError:
        tags = {}

    if tags:
        for dt_key in ("EXIF DateTimeOriginal", "EXIF DateTimeDigitized", "Image DateTime"):
            if dt_key in tags:
                parsed = _parse_exif_datetime(str(tags[dt_key]))
                if parsed is not None:
                    capture_ts = parsed
                    break

        make = str(tags.get("Image Make", "")).strip()
        model = str(tags.get("Image Model", "")).strip()
        if model and make and not model.lower().startswith(make.lower()):
            camera_model = f"{make} {model}".strip()
        else:
            camera_model = model or make

        lens_model = str(tags.get("EXIF LensModel", "")).strip()

        fn = _ratio_to_float(tags.get("EXIF FNumber"))
        if fn:
            f_number = f"f/{fn:.1f}" if fn < 10 else f"f/{fn:.0f}"

        if "EXIF ExposureTime" in tags:
            exposure_time = _format_exposure(tags["EXIF ExposureTime"])
            et_sec = _ratio_to_float(tags["EXIF ExposureTime"])
            if et_sec and et_sec > 0:
                exposure_time_sec = et_sec

        iso_tag = tags.get("EXIF ISOSpeedRatings") or tags.get("EXIF PhotographicSensitivity")
        if iso_tag is not None:
            iso = f"ISO {str(iso_tag).strip()}"
            iso_int = _int_from_exif_tag(iso_tag)

        fl = _ratio_to_float(tags.get("EXIF FocalLength"))
        if fl and fl > 0:
            focal_length = f"{fl:.0f}mm"
            focal_length_mm = fl

        orient_tag = tags.get("Image Orientation") or tags.get("EXIF Orientation")
        if orient_tag is not None and getattr(orient_tag, "values", None):
            try:
                orientation = int(orient_tag.values[0])
            except Exception:
                orientation = 1

    rating = extract_star_rating(path, sidecars=sidecars, exif_tags=tags)

    return ExifInfo(
        capture_ts=capture_ts,
        camera_model=camera_model,
        lens_model=lens_model,
        f_number=f_number,
        exposure_time=exposure_time,
        iso=iso,
        focal_length=focal_length,
        orientation=orientation,
        rating=rating,
        iso_int=iso_int,
        focal_length_mm=focal_length_mm,
        exposure_time_sec=exposure_time_sec,
    )


def _apply_orientation(rgb: np.ndarray, orientation: int) -> np.ndarray:
    """Apply EXIF orientation tag to an RGB numpy array when needed."""
    if orientation == 3:
        return np.rot90(rgb, 2)
    if orientation == 6:
        return np.rot90(rgb, 3)
    if orientation == 8:
        return np.rot90(rgb, 1)
    if orientation == 2:
        return np.fliplr(rgb)
    if orientation == 4:
        return np.flipud(rgb)
    if orientation == 5:
        return np.transpose(rgb, (1, 0, 2))
    if orientation == 7:
        return np.rot90(np.fliplr(rgb), 1)
    return rgb


def _pil_to_rgb_resized(img: Image.Image, max_dim: int | None) -> tuple[np.ndarray, int, int]:
    """Normalize Pillow image with EXIF transpose and optional downscale."""
    orig_w, orig_h = img.size
    img = ImageOps.exif_transpose(img)
    orig_w, orig_h = img.size
    if max_dim is not None and max(orig_w, orig_h) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
    if img.mode != "RGB":
        img = img.convert("RGB")
    arr = np.asarray(img, dtype=np.uint8)
    return arr, orig_w, orig_h


def _decode_raw_opened(
    raw,
    max_dim: int | None,
    full_res: bool,
    exif: ExifInfo | None = None,
    *,
    path: Path | None = None,
) -> tuple[np.ndarray, int, int]:
    raw_sizes = getattr(raw, "sizes", None)
    full_w = int(getattr(raw_sizes, "width", 0) or 0)
    full_h = int(getattr(raw_sizes, "height", 0) or 0)

    try:
        thumb = raw.extract_thumb()
    except Exception:
        thumb = None

    min_acceptable_preview = 2400 if full_res else 640
    if thumb is not None:
        if thumb.format == rawpy.ThumbFormat.JPEG:
            try:
                with Image.open(io.BytesIO(thumb.data)) as img:
                    tw, th = img.size
                    if max(tw, th) >= min_acceptable_preview:
                        arr, ew, eh = _pil_to_rgb_resized(img, max_dim)
                        return arr, (full_w or ew), (full_h or eh)
            except Exception:
                pass
        elif thumb.format == rawpy.ThumbFormat.BITMAP:
            bmp = np.asarray(thumb.data, dtype=np.uint8)
            if bmp.ndim == 3 and max(bmp.shape[0], bmp.shape[1]) >= min_acceptable_preview:
                if exif is not None:
                    orientation = exif.orientation
                elif path is not None:
                    orientation = extract_exif_metadata(path, 0.0).orientation
                else:
                    orientation = 1
                bmp = _apply_orientation(bmp, orientation)
                if max_dim is not None and max(bmp.shape[0], bmp.shape[1]) > max_dim:
                    with Image.fromarray(bmp, mode="RGB") as img:
                        img.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
                        bmp = np.asarray(img, dtype=np.uint8)
                return bmp, (full_w or bmp.shape[1]), (full_h or bmp.shape[0])

    # Fallback to LibRaw postprocess
    rgb = raw.postprocess(
        half_size=not full_res,
        use_camera_wb=True,
        no_auto_bright=not full_res,
        output_bps=8,
    )
    h, w = rgb.shape[:2]
    if max_dim is not None and max(h, w) > max_dim:
        with Image.fromarray(rgb, mode="RGB") as img:
            img.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
            rgb = np.asarray(img, dtype=np.uint8)
    return rgb, (full_w or w), (full_h or h)


def _decode_raw(
    path: Path,
    max_dim: int | None,
    full_res: bool,
    exif: ExifInfo | None = None,
) -> tuple[np.ndarray, int, int]:
    """Decode RAW using embedded preview first (20-50x faster), safe for Unicode/long paths on Windows."""
    path_str = str(path)
    fs_path = to_fs_path(path)
    if sys.platform == "win32" and (not path_str.isascii() or len(path_str) >= 240):
        with open(fs_path, "rb") as fp:
            with rawpy.imread(fp) as raw:
                return _decode_raw_opened(raw, max_dim=max_dim, full_res=full_res, exif=exif, path=path)
    try:
        with rawpy.imread(fs_path) as raw:
            return _decode_raw_opened(raw, max_dim=max_dim, full_res=full_res, exif=exif, path=path)
    except Exception:
        if sys.platform == "win32":
            with open(fs_path, "rb") as fp:
                with rawpy.imread(fp) as raw:
                    return _decode_raw_opened(raw, max_dim=max_dim, full_res=full_res, exif=exif, path=path)
        raise


def decode_for_analysis(
    path: Path,
    mtime_fallback: float,
    max_dim: int = ANALYSIS_MAX_DIM,
    sidecars: list[str] | None = None,
) -> tuple[np.ndarray, int, int, ExifInfo]:
    """Decode an image (raster, HEIC/AVIF, or camera RAW) into RGB uint8 array for analysis."""
    exif = extract_exif_metadata(path, mtime_fallback, sidecars=sidecars)

    if is_raw_file(path):
        rgb, orig_w, orig_h = _decode_raw(path, max_dim=max_dim, full_res=False, exif=exif)
        return rgb, orig_w, orig_h, exif

    with Image.open(to_fs_path(path)) as img:
        if img.format == "JPEG":
            try:
                img.draft("RGB", (max_dim * 2, max_dim * 2))
            except Exception:
                pass
        # If exifread missed timestamp/camera (e.g., HEIC/WebP), inspect Pillow EXIF
        if not exif.camera_model:
            try:
                pil_exif = img.getexif()
                if pil_exif:
                    model = str(pil_exif.get(272, "") or "").strip()
                    make = str(pil_exif.get(271, "") or "").strip()
                    if model or make:
                        exif.camera_model = f"{make} {model}".strip() if make and not model.lower().startswith(make.lower()) else (model or make)
                    dt_str = str(pil_exif.get(36867) or pil_exif.get(306) or "")
                    parsed = _parse_exif_datetime(dt_str)
                    if parsed is not None:
                        exif.capture_ts = parsed
            except Exception:
                pass
        rgb, orig_w, orig_h = _pil_to_rgb_resized(img, max_dim=max_dim)
        return rgb, orig_w, orig_h, exif


def decode_full_resolution(path: Path) -> np.ndarray:
    """Decode high/full resolution RGB array on demand for 100% focus inspection."""
    if is_raw_file(path):
        rgb, _, _ = _decode_raw(path, max_dim=None, full_res=True, exif=None)
        return rgb

    with Image.open(to_fs_path(path)) as img:
        rgb, _, _ = _pil_to_rgb_resized(img, max_dim=None)
        return rgb
