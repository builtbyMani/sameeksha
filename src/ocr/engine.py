"""RapidOCR (ONNX) text extraction for medicine strip/box photos.

Contract:
    extract_text(image_bytes) -> {
        "status": "ok" | "no_text" | "invalid_image" | "engine_unavailable",
        "lines": [{"text": str, "confidence": float, "box": [[x, y], ...]}],
        "full_text": str,
        "engine": "rapidocr-onnxruntime",
        "elapsed_ms": float,
        "variants_tried": [str, ...],
        "rotations_tried": [int, ...],
        ...
    }

Honesty rules:
- On any failure the result has EMPTY lines and a status explaining why.
  Text is never fabricated, completed, or "corrected" here; downstream
  brand matching decides what the raw OCR means.
- Boxes are pixel coordinates in the OCR working image (after EXIF
  correction, working-size resize, and the chosen rotation), not in the
  original upload. ``chosen_variant``/``chosen_rotation`` say which.
- The angle classifier (use_cls) is disabled: it only flips 180-degree
  crops, costs ~half the latency budget on this hardware, and we handle
  orientation explicitly with whole-image rotation fallbacks.
"""
from __future__ import annotations

import threading
import time

from .preprocess import ImageValidationError, decode_image, make_variants, rotate_array

ENGINE_NAME = "rapidocr-onnxruntime"

# A result is "good enough" to stop trying fallbacks only on STRONG yield.
# Benchmark finding (23 Dec synthetic rotated180): upside-down garbage like
# "uuids"/"A00WA00W" returns confidence 0.72-0.83, so a single confident
# short line must NOT stop the rotation fallback. Strong yield means either
# plenty of text with a confident line, or one near-certain brand-like line
# (tight crop showing only the brand).
_GOOD_MIN_CONFIDENCE = 0.80
_GOOD_MIN_TOTAL_ALNUM = 24
_GOOD_SINGLE_LINE_CONFIDENCE = 0.93
_GOOD_SINGLE_LINE_ALPHA = 5

# Default soft budget for *starting* fallback attempts. A clean upright
# photo finishes in one attempt (the <5s demo target); sideways/low-yield
# photos may use the budget on enhanced/rotated attempts rather than
# returning garbage quickly. Callers (API) can pass a tighter budget.
DEFAULT_TIME_BUDGET_S = 25.0

_engine = None
_engine_lock = threading.Lock()
# RapidOCR/ONNX session thread-safety is not documented; serialise calls.
# Demo concurrency is a handful of judges' phones, and a corrupted result
# is worse than a queued one (same lesson as the DDInter query lock).
_inference_lock = threading.Lock()


def _get_engine():
    """Lazily build the RapidOCR singleton (model load is ~1s, once)."""
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                from rapidocr_onnxruntime import RapidOCR

                _engine = RapidOCR()
    return _engine


_warmed = False


def is_warmed() -> bool:
    """True after prewarm() completed a real inference in this process."""
    return _warmed


def prewarm() -> dict:
    """Load models + run one tiny inference so the first judge scan is warm.

    Call at server startup / pre-demo. Returns measured warmup cost;
    never raises — failure is reported honestly as warmed=False.
    """
    global _warmed
    started = time.perf_counter()
    try:
        import numpy as np

        engine = _get_engine()
        _run_ocr(engine, np.full((96, 384, 3), 255, dtype=np.uint8))
        _warmed = True
        return {
            "warmed": True,
            "engine": ENGINE_NAME,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        }
    except Exception as exc:
        return {
            "warmed": False,
            "engine": ENGINE_NAME,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "error": str(exc),
        }


def _score(lines: list[dict]) -> tuple:
    """Rank attempts: confident character yield first, then line count."""
    weighted_chars = sum(len(l["text"]) * l["confidence"] for l in lines)
    mean_conf = (
        sum(l["confidence"] for l in lines) / len(lines) if lines else 0.0
    )
    return (weighted_chars, len(lines), mean_conf)


def _is_good(lines: list[dict]) -> bool:
    if not lines:
        return False
    total_alnum = sum(c.isalnum() for l in lines for c in l["text"])
    if total_alnum >= _GOOD_MIN_TOTAL_ALNUM and any(
        l["confidence"] >= _GOOD_MIN_CONFIDENCE for l in lines
    ):
        return True
    return any(
        l["confidence"] >= _GOOD_SINGLE_LINE_CONFIDENCE
        and sum(c.isalpha() for c in l["text"]) >= _GOOD_SINGLE_LINE_ALPHA
        for l in lines
    )


def _run_ocr(engine, array) -> list[dict]:
    with _inference_lock:
        result, _elapse = engine(array, use_cls=False)
    lines: list[dict] = []
    for item in result or []:
        box, text, confidence = item[0], str(item[1]).strip(), float(item[2])
        if not text:
            continue
        lines.append(
            {
                "text": text,
                "confidence": round(max(0.0, min(1.0, confidence)), 4),
                "box": [[round(float(x), 1), round(float(y), 1)] for x, y in box],
            }
        )
    return lines


def _result(status, lines, started, variants_tried, rotations_tried, **extra):
    out = {
        "status": status,
        "lines": lines,
        "full_text": "\n".join(l["text"] for l in lines),
        "engine": ENGINE_NAME,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "variants_tried": variants_tried,
        "rotations_tried": rotations_tried,
    }
    out.update(extra)
    return out


def extract_text(
    image_bytes: bytes, *, time_budget_s: float = DEFAULT_TIME_BUDGET_S
) -> dict:
    """Extract raw text lines from a strip/box photo. See module contract."""
    started = time.perf_counter()
    try:
        img = decode_image(image_bytes)
    except ImageValidationError as exc:
        return _result(
            "invalid_image", [], started, [], [],
            error_code=exc.code, error=str(exc),
        )

    try:
        engine = _get_engine()
    except Exception as exc:  # model files missing / onnxruntime broken
        return _result(
            "engine_unavailable", [], started, [], [],
            error=f"OCR engine failed to initialise: {exc}",
        )

    variants = dict(make_variants(img))
    variants_tried: list[str] = []
    rotations_tried: list[int] = []
    best_lines: list[dict] = []
    best_variant = None
    best_rotation = 0

    def attempt(variant_name: str, rotation: int) -> list[dict]:
        nonlocal best_lines, best_variant, best_rotation
        array = variants[variant_name]
        if rotation:
            array = rotate_array(array, rotation)
        label = variant_name if rotation == 0 else f"{variant_name}_rot{rotation}"
        variants_tried.append(label)
        if rotation not in rotations_tried:
            rotations_tried.append(rotation)
        lines = _run_ocr(engine, array)
        if _score(lines) > _score(best_lines):
            best_lines, best_variant, best_rotation = lines, variant_name, rotation
        return lines

    def budget_left() -> bool:
        return (time.perf_counter() - started) < time_budget_s

    # 1) Original first: most faithful, and the only attempt a clean
    #    upright demo photo should need.
    lines = attempt("original", 0)
    if not _is_good(lines):
        # 2) Contrast variants fix foil glare / white-on-dark print, but
        #    cannot fix a sideways photo. If the original yielded almost
        #    nothing, skip straight to rotations to save the budget.
        if lines and budget_left():
            lines = attempt("enhanced", 0)
        if not _is_good(best_lines) and lines and budget_left():
            lines = attempt("inverted", 0)
        # 3) Whole-image rotations for sideways/upside-down photos.
        for rotation in (90, 180, 270):
            if _is_good(best_lines) or not budget_left():
                break
            attempt("original", rotation)
        # 4) Last resort: enhanced at the best rotation found, if the
        #    winner was rotated but still weak.
        if (
            not _is_good(best_lines)
            and best_rotation != 0
            and "enhanced" not in variants_tried
            and budget_left()
        ):
            attempt("enhanced", best_rotation)

    status = "ok" if best_lines else "no_text"
    return _result(
        status,
        best_lines,
        started,
        variants_tried,
        rotations_tried,
        chosen_variant=best_variant,
        chosen_rotation=best_rotation,
        image_width=img.width,
        image_height=img.height,
    )
