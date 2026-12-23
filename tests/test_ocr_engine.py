"""OCR engine tests on synthetic strip images.

Synthetic PIL renders only — these prove the pipeline contract (raw lines
out, empty+status on failure, rotation fallback), not real-foil accuracy.
"""
import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from src.ocr import extract_text
from src.ocr.preprocess import MAX_IMAGE_BYTES, ImageValidationError, decode_image

BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _strip_png(brand="Zerodol-P", subline="Aceclofenac + Paracetamol Tablets",
               rotate=0):
    img = Image.new("RGB", (880, 340), (225, 228, 232))
    draw = ImageDraw.Draw(img)
    draw.text((55, 70), brand, fill=(18, 18, 120),
              font=ImageFont.truetype(BOLD, 76))
    draw.text((57, 185), subline, fill=(55, 55, 55),
              font=ImageFont.truetype(REGULAR, 34))
    draw.text((57, 252), "10 Tablets", fill=(55, 55, 55),
              font=ImageFont.truetype(REGULAR, 28))
    if rotate:
        img = img.rotate(rotate, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_clean_synthetic_strip_contains_brand():
    result = extract_text(_strip_png())
    assert result["status"] == "ok"
    assert result["engine"] == "rapidocr-onnxruntime"
    assert "zerodol" in result["full_text"].lower()
    assert result["lines"], "expected at least one OCR line"
    for line in result["lines"]:
        assert line["text"]
        assert 0.0 <= line["confidence"] <= 1.0
        assert len(line["box"]) == 4
    assert result["variants_tried"][0] == "original"
    assert result["elapsed_ms"] > 0


def test_corrupt_bytes_rejected_not_fabricated():
    for payload in (b"this is not an image", b"\x89PNG\r\n\x1a\n truncated", b""):
        result = extract_text(payload)
        assert result["status"] == "invalid_image"
        assert result["lines"] == []
        assert result["full_text"] == ""
        assert result["error_code"]


def test_oversized_bytes_rejected_before_decode():
    with pytest.raises(ImageValidationError) as excinfo:
        decode_image(b"\x00" * (MAX_IMAGE_BYTES + 1))
    assert excinfo.value.code == "image_too_large"


def test_blank_image_returns_empty_not_fabricated():
    img = Image.new("RGB", (880, 340), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    # Tight budget: blank-image fallback behaviour is covered by the
    # rotation test; here we only assert nothing is invented.
    result = extract_text(buf.getvalue(), time_budget_s=2.0)
    assert result["status"] == "no_text"
    assert result["lines"] == []
    assert result["full_text"] == ""


def test_sideways_strip_recovered_by_rotation_fallback():
    # rotate=-90 in PIL terms is clockwise: text runs top-to-bottom,
    # like a phone photo taken with the strip held sideways.
    result = extract_text(_strip_png(rotate=-90), time_budget_s=60.0)
    assert result["status"] == "ok"
    assert "zerodol" in result["full_text"].lower()
    # RapidOCR's detector sometimes reads sideways text natively; when it
    # does not, the engine's rotation fallback must have been exercised.
    # Either path is correct behaviour — brand recovery is the contract.
    assert result["rotations_tried"], "rotation bookkeeping must be reported"


def test_prewarm_loads_engine_and_reports_cost():
    from src.ocr.engine import is_warmed, prewarm

    out = prewarm()
    assert out["warmed"] is True
    assert out["engine"] == "rapidocr-onnxruntime"
    assert out["elapsed_ms"] > 0
    assert is_warmed() is True


def test_upside_down_strip_recovered_not_stopped_on_garbage():
    # rot180 strong-yield stop regression: upside-down garbage lines must
    # not stop the rotation fallback before the brand is recovered.
    result = extract_text(_strip_png(rotate=180), time_budget_s=60.0)
    assert result["status"] == "ok"
    assert "zerodol" in result["full_text"].lower()
