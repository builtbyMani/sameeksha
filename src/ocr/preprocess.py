"""Image decoding/validation and OCR preprocessing variants.

Safety rules (Avishkaar v2 OCR):
- Reject corrupt / oversized inputs before any OCR runs. Never guess text.
- Honour EXIF orientation (phone photos of strips are often sideways).
- Variants are tried cheapest-first by the engine: original, then
  contrast-enhanced grayscale, then inverted (white-on-dark foil print).
  Rotations are the engine's last resort, not a preprocessing default.
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, UnidentifiedImageError

# Caps: a phone photo of a strip is well inside these; anything beyond is
# either not a strip photo or a decompression-bomb risk.
MAX_IMAGE_BYTES = 10 * 1024 * 1024          # 10 MiB upload cap
MAX_DIMENSION_PX = 8000                     # per side, from the header
MAX_PIXELS = 40_000_000                     # 40 MP decoded cap
MIN_DIMENSION_PX = 16                       # smaller cannot hold readable text

# OCR working size: RapidOCR's detector resizes internally, but feeding it a
# huge photo still costs decode/resize time and memory. Downscale very large
# images; upscale small ones so glyphs reach a detectable size.
WORKING_MAX_SIDE = 1600
WORKING_MIN_SIDE = 900

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF", "MPO"}


class ImageValidationError(ValueError):
    """Input bytes are not an acceptable image. ``code`` is machine-readable."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def decode_image(image_bytes: bytes) -> Image.Image:
    """Validate + decode image bytes to an EXIF-corrected RGB PIL image.

    Raises ImageValidationError (never returns a partial/guessed image) for
    empty, oversized, corrupt, truncated, or absurd-dimension inputs.
    """
    if not image_bytes:
        raise ImageValidationError("empty_image", "no image bytes supplied")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageValidationError(
            "image_too_large",
            f"image is {len(image_bytes)} bytes; cap is {MAX_IMAGE_BYTES}",
        )
    try:
        with Image.open(io.BytesIO(image_bytes)) as probe:
            fmt = probe.format
            width, height = probe.size
            # Header-level checks run BEFORE decoding pixel data, so a
            # crafted header cannot force a giant allocation.
            if fmt not in ALLOWED_FORMATS:
                raise ImageValidationError(
                    "unsupported_format", f"unsupported image format: {fmt!r}"
                )
            if width > MAX_DIMENSION_PX or height > MAX_DIMENSION_PX:
                raise ImageValidationError(
                    "dimensions_too_large",
                    f"image dimensions {width}x{height} exceed {MAX_DIMENSION_PX}px per side",
                )
            if width * height > MAX_PIXELS:
                raise ImageValidationError(
                    "dimensions_too_large",
                    f"image has {width * height} pixels; cap is {MAX_PIXELS}",
                )
            if width < MIN_DIMENSION_PX or height < MIN_DIMENSION_PX:
                raise ImageValidationError(
                    "image_too_small",
                    f"image dimensions {width}x{height} are too small to read",
                )
            probe.verify()  # structural integrity; invalidates the handle
        # Re-open after verify() (verify leaves the image unusable).
        img = Image.open(io.BytesIO(image_bytes))
        img.load()  # force full decode now so truncation fails here, not later
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ImageValidationError(
            "corrupt_image", f"image could not be decoded: {exc}"
        ) from exc

    # Phone EXIF orientation, then normalise mode (palette/alpha/CMYK -> RGB
    # composited on white so transparent PNG text stays visible).
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(background, rgba).convert("RGB")
    elif img.mode != "RGB":
        img = img.convert("RGB")
    return img


def _resize_to_working(img: Image.Image) -> Image.Image:
    """Downscale huge photos / upscale tiny ones to the OCR working range."""
    longest = max(img.size)
    if longest > WORKING_MAX_SIDE:
        scale = WORKING_MAX_SIDE / longest
    elif longest < WORKING_MIN_SIDE:
        scale = WORKING_MIN_SIDE / longest
    else:
        return img
    new_size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    return img.resize(new_size, Image.LANCZOS)


def _to_bgr_array(img: Image.Image) -> np.ndarray:
    """PIL RGB -> contiguous BGR uint8 array (OpenCV/RapidOCR convention)."""
    return np.ascontiguousarray(np.asarray(img, dtype=np.uint8)[:, :, ::-1])


def enhanced_variant(img: Image.Image) -> Image.Image:
    """Grayscale + autocontrast + mild sharpening.

    Helps low-contrast foil print (grey text on silver) and soft phone
    photos. Returned as RGB so every variant has the same shape contract.
    """
    gray = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)
    gray = ImageEnhance.Contrast(gray).enhance(1.25)
    gray = gray.filter(ImageFilter.UnsharpMask(radius=2, percent=120, threshold=2))
    return gray.convert("RGB")


def inverted_variant(img: Image.Image) -> Image.Image:
    """Contrast-enhanced then inverted, for white text on dark foil/boxes."""
    return ImageOps.invert(enhanced_variant(img))


def make_variants(img: Image.Image) -> list[tuple[str, np.ndarray]]:
    """Ordered (name, BGR array) variants, cheapest/most faithful first."""
    working = _resize_to_working(img)
    return [
        ("original", _to_bgr_array(working)),
        ("enhanced", _to_bgr_array(enhanced_variant(working))),
        ("inverted", _to_bgr_array(inverted_variant(working))),
    ]


def rotate_array(array: np.ndarray, degrees: int) -> np.ndarray:
    """Rotate a BGR array by 90/180/270 degrees clockwise."""
    if degrees == 90:
        return np.ascontiguousarray(np.rot90(array, k=-1))
    if degrees == 180:
        return np.ascontiguousarray(np.rot90(array, k=2))
    if degrees == 270:
        return np.ascontiguousarray(np.rot90(array, k=1))
    raise ValueError(f"unsupported rotation: {degrees}")
