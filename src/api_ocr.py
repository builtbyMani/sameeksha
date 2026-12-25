"""Sameeksha Avishkaar v2 — strip-scan OCR API (Manikanta scope).

POST /api/v1/demo/scan-strip  (multipart)
    file          image of a medicine strip (<= 8 MB, magic-byte + dimension
                  validated). Upload handling honesty: Starlette spools
                  multipart parts to a transient temp file past ~1 MB;
                  that spool is deleted after the request and the image is
                  never stored under data/ or anywhere durable.
    baseline      optional JSON list of brand/salt strings (reviewed regimen)
    labs          optional JSON object of finite numbers {egfr, potassium...}
    confirm_brand optional confirmed candidate brand; comma/semicolon
                  separated (or JSON list) when several medicines are in
                  one photo — every detected mention must be confirmed.

GET  /api/v1/demo/scan-health
    Honest OCR/lexicon readiness: ready | warming | degraded | unavailable.
    Served from cached warmup state only (no per-call lexicon stats).

Pipeline: src.ocr.engine.extract_text -> src.ocr.matcher.match_medicines
-> src.engine.evaluate_regimen. The scan handler is a plain ``def`` so
FastAPI runs OCR/matching/evaluation in its threadpool; the event loop
(health/evaluate for other judges) is never blocked by a scan. Matcher
calls are additionally serialised behind a lock so concurrent cold scans
cannot each rebuild the 236k-entry index; startup warmup (background
thread, SAMEEKSHA_OCR_WARMUP=0 disables) preloads OCR models + matcher index
+ cached lexicon stats.

Safety / honesty rules:
- No durable persistence, no external calls, no PHI leaves the process.
- A scan is NEVER fabricated: pipeline missing/failed -> 503
  OCR_UNAVAILABLE, no candidates, no evaluation.
- Candidate salts (inn/salt_key + dose_mg) are passed through to the
  engine; a lexicon brand the engine seed map does not know evaluates
  via its salts. Status is EVALUATED only when the chosen medicine was
  actually checked — an unknown_drug result is UNASSESSED + banner.
- Multiple distinct medicine mentions in one photo are never silently
  dropped: all mentions are returned and evaluation waits until the
  confirmed set covers every mention.
- Salt-name candidates are labelled kind="salt" and cannot be confirmed
  as if they were the strip when a brand candidate exists.
- Verify-tier matches are not evaluated until a human confirms.
- OCR line confidences pass through to the matcher; a low-confidence
  (<0.70) read can never auto-accept through this API.
- Topical/non-systemic candidates (systemic=false /
  topical_non_systemic) are never engine-evaluated as oral medicines:
  topical-only scans return TOPICAL_NOT_SYSTEMIC with no cards, and
  topical mentions beside a systemic medicine are listed in
  topical_not_assessed while only the systemic medicine evaluates.
  A composition/salt line adjacent to a topical brand line inherits
  topical context here too (defence-in-depth behind the matcher):
  "Volini Gel" + "Diclofenac Diethylamine 1.16%" is topical-only,
  even if a matcher regression labels the salt systemic/auto.
- Error responses never echo submitted values.
- WP2 lab-slip (POST /api/v1/demo/scan-lab-slip) and WP3 discharge
  PDF (POST /api/v1/demo/parse-discharge-pdf) are SYNTHETIC DEMO
  ONLY: do not upload real patient documents/records to this
  zero-login surface; real documents require an authenticated
  deployment. Every WP2/WP3 response carries synthetic_only +
  synthetic_only_warning. Both endpoints are per-IP rate-limited
  (30/min, src/rate_limit.py) behind a shared concurrency cap
  (503 SERVER_BUSY when full).
"""
from __future__ import annotations

import importlib
import io
import json
import math
import os
import re
import threading
import time
from typing import Any, Optional

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from src.rate_limit import rate_limited

DISCLAIMER = (
    "Clinician/pharmacist decision support for a synthetic demo case only. "
    "Not a substitute for clinical judgment. Verify every alert against the "
    "patient's full record before acting. UNASSESSED means not in database "
    "— clinical judgment required, not evidence of safety."
)
# Pre-merge audit P1-4: WP2/WP3 accept clinical-document-shaped
# uploads on a zero-login demo surface. Every lab-slip / discharge-PDF
# response (success and error) carries this warning explicitly; real
# patient documents require an authenticated deployment first.
SYNTHETIC_ONLY_WARNING = (
    "SYNTHETIC DEMO ONLY — do not upload real patient documents or "
    "records. This zero-login demo surface accepts synthetic/demo "
    "documents only; real patient documents require an authenticated "
    "deployment."
)
PDF_DISCLAIMER = DISCLAIMER + " " + SYNTHETIC_ONLY_WARNING
UNASSESSED_BANNER = "UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)"
TOPICAL_BANNER = ("TOPICAL_NOT_SYSTEMIC — topical/non-systemic product; "
                  "not assessed for systemic interactions and never "
                  "evaluated as an oral medicine")
IMAGE_PERSISTENCE = ("transient multipart temp spool only, deleted after "
                     "request; never stored")

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MIN_IMAGE_DIMENSION = 16
MAX_BASELINE_ITEMS = 50
MAX_ITEM_CHARS = 200
MAX_LABS_KEYS = 20
MAX_OCR_LINES = 200          # response cap (dense image guard)
MAX_CANDIDATES_OUT = 12      # response cap
MAX_MENTIONS_OUT = 10
AUTO_SCORE_MIN = 92.0        # API-side defence-in-depth recheck
AUTO_MARGIN_MIN = 8.0

router = APIRouter(tags=["sameeksha-v2-ocr"])


# --------------------------------------------------------------------------
# Defensive imports of OCR modules (honest 503, never fake)
# --------------------------------------------------------------------------
def _load_callable(module_name: str, attr: str):
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:
        return None, f"{module_name} unavailable ({type(exc).__name__})"
    fn = getattr(module, attr, None)
    if not callable(fn):
        return None, f"{module_name} has no callable {attr}"
    return fn, f"{module_name}.{attr}"


class _OcrUnavailable(Exception):
    """OCR pipeline missing/failed — honest 503, never faked."""


# Serialise matcher calls: warm matching is ~25 ms, and this makes a
# cold concurrent burst queue behind one index build instead of racing
# into N parallel 236k-entry builds (audit-03 P0-1, API-side guard).
_match_lock = threading.Lock()

# Concurrency cap for the CPU-heavy WP2/WP3 upload endpoints
# (pre-merge audit P1-2), shared across both so lab-slip OCR and PDF
# parsing together cannot saturate the threadpool. Excess work is
# rejected immediately (503 SERVER_BUSY); a sync OCR/PDF thread
# cannot be safely killed by a wall-clock timeout, so nothing queues
# unboundedly behind it. Per-IP rate limits live in src/rate_limit.py
# (voice pattern: 60 s sliding window, 429).
_heavy_work_semaphore = threading.BoundedSemaphore(2)


def _demo_upload_guard(request: Request, bucket: str):
    """429/503 JSONResponse when rate/concurrency caps trip, else None.

    Caller must release _heavy_work_semaphore when this returns None.
    """
    if rate_limited(request, bucket):
        return JSONResponse(status_code=429, content={
            "status": "RATE_LIMITED",
            "detail": "too many requests from this address; retry "
                      "after a minute",
            "evaluation": None,
            "requires_confirmation": False,
            "requires_clinician_confirm": True,
            "synthetic_only": True,
            "synthetic_only_warning": SYNTHETIC_ONLY_WARNING,
            "disclaimer": PDF_DISCLAIMER,
        })
    if not _heavy_work_semaphore.acquire(blocking=False):
        return JSONResponse(status_code=503, content={
            "status": "SERVER_BUSY",
            "detail": "demo document processing is at its concurrency "
                      "cap; retry shortly",
            "evaluation": None,
            "requires_confirmation": False,
            "requires_clinician_confirm": True,
            "synthetic_only": True,
            "synthetic_only_warning": SYNTHETIC_ONLY_WARNING,
            "disclaimer": PDF_DISCLAIMER,
        })
    return None


def _extract_text(image_bytes: bytes) -> dict:
    fn, detail = _load_callable("src.ocr.engine", "extract_text")
    if fn is None:
        raise _OcrUnavailable(detail)
    result = fn(image_bytes)
    if not isinstance(result, dict):
        raise _OcrUnavailable("src.ocr.engine.extract_text did not return a dict")
    return result


def _match_medicines(lines: list) -> dict:
    fn, detail = _load_callable("src.ocr.matcher", "match_medicines")
    if fn is None:
        raise _OcrUnavailable(detail)
    # Pass line dicts WITH OCR confidences: the matcher's
    # low-confidence gate (<0.70 -> verify, never auto-accept) is
    # defeated if this seam strips them to bare text (reaudit-02 P0).
    payload = []
    for line in lines:
        if isinstance(line, dict):
            conf = line.get("confidence", line.get("score"))
            payload.append({
                "text": str(line.get("text") or ""),
                "confidence": (float(conf) if isinstance(conf, (int, float))
                               and not isinstance(conf, bool)
                               and math.isfinite(conf) else None),
            })
        else:
            payload.append({"text": str(line), "confidence": None})
    with _match_lock:
        result = fn(payload)
    if not isinstance(result, dict):
        raise _OcrUnavailable("src.ocr.matcher.match_medicines did not return a dict")
    return result


# --------------------------------------------------------------------------
# Lexicon info: computed once, cached (DB is read-only). Health/scan
# never run full-table stats per request (audit-03 P1-2).
# --------------------------------------------------------------------------
_lexicon_cache: dict[str, Any] = {}
_lexicon_cache_lock = threading.Lock()


def _lexicon_info_cached() -> dict:
    """Cached lexicon info; {} values until warmup/first compute."""
    with _lexicon_cache_lock:
        return dict(_lexicon_cache) if _lexicon_cache else {
            "loaded": False, "count": None, "source": None}


def _compute_lexicon_info() -> dict:
    info: dict[str, Any] = {"loaded": False, "count": None, "source": None}
    try:
        module = importlib.import_module("src.ocr.lexicon")
    except Exception:
        info["source"] = "src.ocr.lexicon unavailable"
    else:
        lexicon_cls = getattr(module, "Lexicon", None)
        db_path = getattr(module, "DEFAULT_DB", None)
        if lexicon_cls is not None and db_path is not None:
            try:
                from pathlib import Path
                if Path(db_path).exists():
                    with lexicon_cls(db_path) as lexicon:
                        stats = lexicon.stats()
                    count = stats.get("total_medicines")
                    if isinstance(count, int) and count >= 0:
                        info.update(
                            loaded=True, count=count,
                            source="src.ocr.lexicon Lexicon.stats() (cached)")
                    info["stats"] = {k: stats.get(k) for k in
                                     ("total_medicines", "unique_brand_bases",
                                      "unique_salts", "provenance")
                                     if k in stats}
                else:
                    info["source"] = "src.ocr.lexicon (db not built yet)"
            except Exception:
                info["source"] = "src.ocr.lexicon (stats unreadable)"
        else:
            info["source"] = "src.ocr.lexicon (no stats surface)"
    with _lexicon_cache_lock:
        _lexicon_cache.clear()
        _lexicon_cache.update(info)
    return info


# --------------------------------------------------------------------------
# Warmup: OCR models + matcher index + cached stats, background at
# startup; health reports warming/degraded honestly until done.
# --------------------------------------------------------------------------
_warm_state: dict[str, Any] = {
    "status": "not_started", "warmed": False, "matcher_provenance": None,
    "lexicon_size": None, "elapsed_ms": None, "detail": None,
}
_warm_lock = threading.Lock()
# Held for the whole warmup run: concurrent warmup_ocr() callers queue
# behind the one run and then return its terminal state, instead of
# each duplicating model/index loading (reaudit-02 P2-1).
_warmup_run_lock = threading.Lock()
_WARM_TERMINAL = ("ready", "degraded", "unavailable")


def warmup_ocr() -> dict:
    """Blocking warmup (call from a thread/startup). Idempotent and
    safe under concurrent calls: exactly one run does the work."""
    with _warmup_run_lock:
        with _warm_lock:
            if _warm_state["status"] in _WARM_TERMINAL:
                return dict(_warm_state)
            _warm_state["status"] = "warming"
            _warm_state["detail"] = None
        started = time.perf_counter()
        detail = None
        warmed = False
        provenance = None
        lexicon_size = None
        try:
            prewarm, _ = _load_callable("src.ocr.engine", "prewarm")
            if prewarm is not None:
                prewarm_result = prewarm()
                if isinstance(prewarm_result, dict):
                    warmed = bool(prewarm_result.get("warmed"))
                    if not warmed:
                        # Fail-soft prewarm must not green-light health
                        # (reaudit-02 P1-1): carry its error detail.
                        error = prewarm_result.get("error")
                        detail = ("prewarm failed"
                                  + (f": {str(error)[:120]}" if error
                                     else " (warmed=False)"))
                else:
                    detail = "prewarm failed (no result dict)"
            else:  # older engine: one tiny extract still loads models
                _extract_text(_tiny_png())
                warmed = True
            match = _match_medicines([{"text": "Zerodol-P"}])
            provenance = match.get("provenance")
            size = match.get("lexicon_size")
            lexicon_size = size if isinstance(size, int) else None
            _compute_lexicon_info()
        except Exception as exc:
            detail = f"warmup failed ({type(exc).__name__})"
        degraded = (provenance == "demo_seed_only"
                    or not _lexicon_info_cached()["loaded"])
        with _warm_lock:
            _warm_state.update(
                status=("unavailable" if detail else
                        "degraded" if degraded else "ready"),
                warmed=warmed and detail is None,
                matcher_provenance=provenance,
                lexicon_size=lexicon_size,
                elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
                detail=detail)
            return dict(_warm_state)


def _tiny_png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="PNG")
    return buf.getvalue()


def _warmup_disabled() -> bool:
    # SAMEEKSHA_OCR_WARMUP wins; legacy LADIP_OCR_WARMUP still honoured.
    value = os.environ.get("SAMEEKSHA_OCR_WARMUP")
    if value is None:
        value = os.environ.get("LADIP_OCR_WARMUP", "1")
    return value == "0"


def start_warmup_background() -> None:
    """Startup hook target: warm in a daemon thread, never block boot."""
    if _warmup_disabled():
        with _warm_lock:
            if _warm_state["status"] == "not_started":
                # Honest terminal-ish state, never "warming" forever
                # (reaudit-02 P2-2). First scan pays the cold cost.
                _warm_state.update(
                    status="disabled", warmed=False,
                    detail="warmup disabled by SAMEEKSHA_OCR_WARMUP=0; "
                           "first scan pays cold-start cost")
        return
    with _warm_lock:
        if _warm_state["status"] != "not_started":
            return
        _warm_state["status"] = "warming"
    threading.Thread(target=warmup_ocr, name="sameeksha-ocr-warmup",
                     daemon=True).start()


# --------------------------------------------------------------------------
# Input validation (no submitted value is ever echoed back)
# --------------------------------------------------------------------------
def _error(status_code: int, code: str, detail: str,
           **extra: Any) -> JSONResponse:
    body = {"status": code, "detail": detail, "evaluation": None,
            "requires_confirmation": False, "disclaimer": DISCLAIMER}
    body.update(extra)
    return JSONResponse(status_code=status_code, content=body)


_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
)


def _sniff_image(data: bytes) -> Optional[str]:
    for magic, fmt in _MAGIC:
        if data.startswith(magic):
            return fmt
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _validate_image(data: bytes) -> Optional[JSONResponse]:
    if not data:
        return _error(422, "INVALID_IMAGE", "uploaded file is empty")
    if _sniff_image(data) is None:
        return _error(422, "INVALID_IMAGE",
                      "uploaded file is not a PNG/JPEG/WebP/GIF/BMP image")
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
            img.verify()
    except Exception:
        return _error(422, "INVALID_IMAGE",
                      "uploaded image could not be decoded")
    if width < MIN_IMAGE_DIMENSION or height < MIN_IMAGE_DIMENSION:
        return _error(422, "INVALID_IMAGE",
                      "uploaded image is too small to be a medicine strip")
    if width * height > MAX_IMAGE_PIXELS:
        return _error(422, "INVALID_IMAGE",
                      "uploaded image dimensions exceed the safety limit")
    return None


def _parse_baseline(raw: Optional[str]):
    if raw is None or not str(raw).strip():
        return [], None
    try:
        parsed = json.loads(raw)
    except Exception:
        return None, _error(422, "INVALID_BASELINE",
                            "baseline must be a JSON list of strings")
    if (not isinstance(parsed, list) or len(parsed) > MAX_BASELINE_ITEMS
            or any(not isinstance(x, str) or not x.strip()
                   or len(x) > MAX_ITEM_CHARS for x in parsed)):
        return None, _error(422, "INVALID_BASELINE",
                            "baseline must be a JSON list of short strings")
    return [x.strip() for x in parsed], None


def _parse_labs(raw: Optional[str]):
    """Finite numbers only, validated BEFORE any OCR work is burned.
    json.loads accepts NaN/Infinity literals — reject non-finite and
    string/bool values here (audit-03 P2-1), engine re-checks ranges."""
    if raw is None or not str(raw).strip():
        return {}, None
    try:
        parsed = json.loads(raw)
    except Exception:
        return None, _error(422, "INVALID_LABS", "labs must be a JSON object")
    if not isinstance(parsed, dict) or len(parsed) > MAX_LABS_KEYS:
        return None, _error(422, "INVALID_LABS",
                            "labs must be a flat JSON object of numbers")
    labs: dict[str, float] = {}
    for key, value in parsed.items():
        if value is None:
            continue
        if (isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            return None, _error(
                422, "INVALID_LABS",
                "labs values must be finite numbers (check values/units)")
        labs[key] = value
    return labs, None


def _parse_confirm(raw: Optional[str]):
    """-> (list[str], error|None). One brand, comma/semicolon list, or
    JSON list — multi-medicine photos confirm the whole set."""
    if raw is None or not str(raw).strip():
        return [], None
    text = str(raw).strip()
    if len(text) > MAX_ITEM_CHARS * MAX_MENTIONS_OUT:
        return None, _error(422, "INVALID_CONFIRM_BRAND",
                            "confirm_brand is too long")
    names: list[str] = []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except Exception:
            return None, _error(422, "INVALID_CONFIRM_BRAND",
                                "confirm_brand JSON list is malformed")
        if not isinstance(parsed, list) or any(
                not isinstance(x, str) for x in parsed):
            return None, _error(422, "INVALID_CONFIRM_BRAND",
                                "confirm_brand must be a brand or list of brands")
        names = [x.strip() for x in parsed if x.strip()]
    else:
        names = [p.strip() for p in re.split(r"[,;]", text) if p.strip()]
    if len(names) > MAX_MENTIONS_OUT or any(
            len(n) > MAX_ITEM_CHARS for n in names):
        return None, _error(422, "INVALID_CONFIRM_BRAND",
                            "confirm_brand list is too long")
    return names, None


# --------------------------------------------------------------------------
# Contract normalisation
# --------------------------------------------------------------------------
def _normalise_lines(extract: dict) -> tuple[list[dict], str, bool]:
    raw_lines = extract.get("lines") or []
    lines: list[dict] = []
    if isinstance(raw_lines, list):
        for item in raw_lines:
            if isinstance(item, str):
                if item.strip():
                    lines.append({"text": item.strip(), "confidence": None})
            elif isinstance(item, dict):
                text = item.get("text") or item.get("line") or ""
                if isinstance(text, str) and text.strip():
                    conf = item.get("confidence", item.get("score"))
                    lines.append({
                        "text": text.strip()[:MAX_ITEM_CHARS * 2],
                        "confidence": (round(float(conf), 4)
                                       if isinstance(conf, (int, float))
                                       and not isinstance(conf, bool)
                                       and math.isfinite(conf) else None),
                    })
    truncated = len(lines) > MAX_OCR_LINES
    lines = lines[:MAX_OCR_LINES]
    full_text = extract.get("full_text") or extract.get("text") or ""
    if not isinstance(full_text, str) or not full_text.strip():
        full_text = "\n".join(line["text"] for line in lines)
    return lines, full_text[:MAX_OCR_LINES * 100], truncated


def _normalise_salts(raw: Any) -> list[dict]:
    """Matcher salts carry inn/salt_key/salt_name + dose_mg (audit-01
    P0-1: reading only salt/name dropped every salt). Preserve dose."""
    salts: list[dict] = []
    if not isinstance(raw, list):
        return salts
    for entry in raw[:10]:
        if isinstance(entry, str) and entry.strip():
            salts.append({"inn": entry.strip().lower(), "dose_mg": None})
        elif isinstance(entry, dict):
            inn = (entry.get("inn") or entry.get("salt_key")
                   or entry.get("salt_name") or entry.get("salt")
                   or entry.get("name"))
            if isinstance(inn, str) and inn.strip():
                dose = entry.get("dose_mg", entry.get("strength_mg"))
                salts.append({
                    "inn": inn.strip().lower(),
                    "dose_mg": (float(dose) if isinstance(dose, (int, float))
                                and not isinstance(dose, bool)
                                and math.isfinite(dose) and dose > 0
                                else None),
                })
    return salts


def _normalise_candidate(raw: Any) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    brand = raw.get("brand") or raw.get("name") or raw.get("matched_brand")
    if not isinstance(brand, str) or not brand.strip():
        return None
    salts = _normalise_salts(
        raw.get("salts") or raw.get("components") or raw.get("ingredients"))
    score = raw.get("score", raw.get("confidence", raw.get("match_score")))
    margin = raw.get("margin")
    tier = raw.get("tier") or raw.get("status") or raw.get("decision")
    source = raw.get("source")
    kind = raw.get("kind") or ("salt" if source == "salt_name" else "brand")
    candidate = {
        "brand": brand.strip(),
        "kind": "salt" if kind == "salt" else "brand",
        "salts": salts,
        "score": (round(float(score), 4)
                  if isinstance(score, (int, float))
                  and not isinstance(score, bool)
                  and math.isfinite(score) else None),
        "margin": (round(float(margin), 4)
                   if isinstance(margin, (int, float))
                   and not isinstance(margin, bool)
                   and math.isfinite(margin) else None),
        "tier": str(tier).strip().lower() if tier else None,
    }
    for key in ("brand_base", "composition", "manufacturer", "strength",
                "form", "source", "matched_text"):
        value = raw.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            candidate[key] = value
    flags = raw.get("flags")
    candidate["flags"] = ([str(f)[:60] for f in flags[:8]
                           if isinstance(f, str)]
                          if isinstance(flags, list) else [])
    # Topical gate input (reaudit-01 P1-NEW-1): systemic=false or the
    # topical_non_systemic flag means NEVER engine-evaluate as oral.
    candidate["systemic"] = not (
        raw.get("systemic") is False
        or "topical_non_systemic" in candidate["flags"])
    ocr_conf = raw.get("ocr_confidence")
    candidate["ocr_confidence"] = (
        round(float(ocr_conf), 4)
        if isinstance(ocr_conf, (int, float))
        and not isinstance(ocr_conf, bool) and math.isfinite(ocr_conf)
        else None)
    return candidate


_AUTO_TIERS = {"auto_accept", "auto", "accepted", "high", "exact"}
_VERIFY_TIERS = {"verify", "confirm", "needs_confirmation",
                 "requires_confirmation", "medium", "candidate"}


def _score_100(candidate: dict) -> Optional[float]:
    score = candidate.get("score")
    if score is None:
        return None
    return score * 100.0 if score <= 1.0 else score


def _candidate_tier(candidate: dict, match_status: Optional[str],
                    requires_confirmation: bool, is_top: bool) -> str:
    tier = candidate.get("tier")
    if tier in _AUTO_TIERS:
        resolved = "auto_accept"
    elif tier in _VERIFY_TIERS:
        resolved = "verify"
    elif tier in ("unassessed", "unknown", "reject", "rejected", "low"):
        resolved = "unassessed"
    elif is_top and not requires_confirmation and match_status in _AUTO_TIERS:
        resolved = "auto_accept"
    elif is_top and match_status in ("unassessed", "unknown", "no_match"):
        resolved = "unassessed"
    else:
        resolved = "verify"
    # Defence-in-depth: never auto-accept below score/margin floors or
    # with unresolved salts, whatever the matcher tier string says.
    if resolved == "auto_accept":
        score = _score_100(candidate)
        margin = candidate.get("margin")
        ocr_conf = candidate.get("ocr_confidence")
        if (score is None or score < AUTO_SCORE_MIN
                or (margin is not None and margin < AUTO_MARGIN_MIN)
                or not candidate["salts"]
                or "low_ocr_confidence" in candidate.get("flags", [])
                or (ocr_conf is not None and ocr_conf < 0.70)):
            resolved = "verify"
    return resolved


def _norm_brand(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


_ORAL_FORM_WORDS = {"tablet", "tablets", "capsule", "capsules",
                    "syrup", "suspension", "oral"}
_COMPOSITION_SKIP_WORDS = {
    "sodium", "potassium", "hydrochloride", "hcl", "diethylamine",
    "methyl", "salicylate", "w", "v", "ip", "bp", "usp", "mg", "ml",
    "g", "gm", "mcg", "iu", "percent", "contains", "composition",
    "each", "gel", "cream", "ointment", "spray", "lotion", "balm",
}


def _line_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text).lower())


def _candidate_line(candidate: dict, line_tokens: list[list[str]]):
    """First OCR line containing the candidate's matched text."""
    wanted = _line_tokens(str(candidate.get("matched_text")
                              or candidate["brand"]))
    if not wanted:
        return None
    for i, toks in enumerate(line_tokens):
        if all(t in toks for t in wanted):
            return i
    return None


def _inherit_topical_composition(candidates: list[dict],
                                 lines: list[dict]) -> None:
    """Flip systemic salt candidates that are the composition line of
    an adjacent topical brand to systemic=False / verify (fix-07).

    Mirrors the matcher rule as API defence-in-depth. Blocked by an
    explicit oral form on the salt line and by the salt belonging to
    an adjacent systemic brand's composition (oral FDC line), so
    Zerodol-P / Digene Gel oral paths are untouched."""
    topical_brands = [c for c in candidates if c["kind"] == "brand"
                      and not c.get("systemic", True)
                      and c["tier"] != "unassessed"]
    if not topical_brands:
        return
    line_tokens = [_line_tokens(line["text"]) for line in lines]
    systemic_brands = [c for c in candidates if c["kind"] == "brand"
                       and c.get("systemic", True)
                       and c["tier"] != "unassessed"]
    for cand in candidates:
        if cand["kind"] != "salt" or not cand.get("systemic", True) \
                or cand["tier"] == "unassessed":
            continue
        salt_line = _candidate_line(cand, line_tokens)
        if salt_line is None:
            continue
        toks = line_tokens[salt_line]
        if any(t in _ORAL_FORM_WORDS for t in toks):
            continue
        salt_inns = {s["inn"] for s in cand["salts"]}
        def _adjacent_subset(brand_cand, max_dist):
            brand_line = _candidate_line(brand_cand, line_tokens)
            if brand_line is None or abs(salt_line - brand_line) > max_dist:
                return False
            brand_inns = {s["inn"] for s in brand_cand["salts"]}
            return bool(salt_inns) and salt_inns <= brand_inns
        if any(_adjacent_subset(b, 2) for b in systemic_brands):
            continue  # oral brand's composition line
        matched = set(_line_tokens(str(cand.get("matched_text")
                                       or cand["brand"])))
        composition_like = all(
            t in matched or t in _COMPOSITION_SKIP_WORDS
            or t.isdigit() or len(t) == 1 for t in toks)
        inherited = any(
            _adjacent_subset(b, 2)
            or (composition_like and (
                (bl := _candidate_line(b, line_tokens)) is not None
                and abs(salt_line - bl) <= 1))
            for b in topical_brands)
        if not inherited:
            continue
        cand["systemic"] = False
        if cand["tier"] == "auto_accept":
            cand["tier"] = "verify"
        for flag in ("topical_form", "topical_non_systemic",
                     "topical_inherited_from_brand"):
            if flag not in cand["flags"]:
                cand["flags"].append(flag)


def _mentions(candidates: list[dict]) -> list[dict]:
    """Distinct medicine mentions: group usable candidates by matched
    text span (lookalike runner-ups share a span = one mention; two
    strips = two spans). Top candidate per span represents it."""
    groups: dict[str, list[dict]] = {}
    for candidate in candidates:
        if candidate["tier"] == "unassessed":
            continue
        # Actionable mentions only: auto-accept, or verify at score
        # >=85. Low-score verify noise (e.g. a dose token "1o0mg"
        # fuzzy-matching a brand at 83) stays visible in candidates
        # but must not block the real strip as a phantom second
        # medicine. Genuine second strips score auto/high-verify.
        if candidate["tier"] != "auto_accept" and \
                (_score_100(candidate) or 0) < 85.0:
            continue
        key = _norm_brand(str(candidate.get("matched_text")
                              or candidate["brand"]))
        groups.setdefault(key, []).append(candidate)
    if not groups:
        # Lone low-score verify candidate: still one confirmable
        # mention, never silently UNASSESSED.
        usable = [c for c in candidates if c["tier"] != "unassessed"]
        if usable:
            top = max(usable, key=lambda c: _score_100(c) or 0)
            key = _norm_brand(str(top.get("matched_text") or top["brand"]))
            groups[key] = [c for c in usable
                           if _norm_brand(str(c.get("matched_text")
                                              or c["brand"])) == key]
    mentions: list[dict] = []
    seen_brands: set[str] = set()
    for key, group in groups.items():
        group.sort(key=lambda c: -(_score_100(c) or 0))
        top = group[0]
        brand_key = _norm_brand(top["brand"])
        if brand_key in seen_brands:
            continue
        seen_brands.add(brand_key)
        mentions.append({
            "mention_key": key,
            "brand": top["brand"],
            "kind": top["kind"],
            "systemic": top.get("systemic", True),
            "tier": top["tier"],
            "score": top["score"],
            "matched_text": top.get("matched_text"),
            "alternatives": [c["brand"] for c in group[1:4]],
            "confirmed": False,
        })
    return mentions[:MAX_MENTIONS_OUT]


# --------------------------------------------------------------------------
# Evaluation: brand first (seed FDC decomposition), salts fallback per
# chosen medicine; unknown_drug after both => not EVALUATED.
# --------------------------------------------------------------------------
def _unknown_inputs(evaluation: dict) -> set[str]:
    return {_norm_brand(str(u.get("input", "")))
            for u in evaluation.get("unassessed", [])
            if isinstance(u, dict) and u.get("type") == "unknown_drug"}


def _evaluate(baseline: list, chosen: list[dict], labs: dict):
    """-> (evaluation, addition_mode, unchecked_brands)."""
    evaluate, detail = _load_callable("src.engine", "evaluate_regimen")
    if evaluate is None:
        raise _OcrUnavailable(detail)

    def additions(use_salts_for: set[int]) -> list:
        items: list = []
        for index, candidate in enumerate(chosen):
            if index in use_salts_for and candidate["salts"]:
                items.extend({"name": s["inn"], "dose_mg": s["dose_mg"]}
                             for s in candidate["salts"])
            elif candidate["kind"] == "salt" and candidate["salts"]:
                items.extend({"name": s["inn"], "dose_mg": s["dose_mg"]}
                             for s in candidate["salts"])
            else:
                items.append(candidate["brand"])
        return items

    result = evaluate(baseline, additions(set()), labs,
                      baseline_reviewed=True)
    if not isinstance(result, dict):
        raise _OcrUnavailable("src.engine.evaluate_regimen did not return a dict")
    unknown = _unknown_inputs(result)
    retry = {i for i, c in enumerate(chosen)
             if _norm_brand(c["brand"]) in unknown and c["salts"]}
    mode = "brand"
    if retry:
        salt_result = evaluate(baseline, additions(retry), labs,
                               baseline_reviewed=True)
        if isinstance(salt_result, dict):
            result = salt_result
            mode = "salts" if len(retry) == len(chosen) else "brand+salts"
            unknown = _unknown_inputs(result)
    unchecked = []
    for index, candidate in enumerate(chosen):
        salts_unknown = bool(candidate["salts"]) and all(
            _norm_brand(s["inn"]) in unknown for s in candidate["salts"])
        if (_norm_brand(candidate["brand"]) in unknown
                or (index in retry and salts_unknown)
                or (candidate["kind"] == "salt" and salts_unknown)):
            unchecked.append(candidate["brand"])
    return result, mode, unchecked


# --------------------------------------------------------------------------
# Endpoints. Plain ``def`` handlers run in FastAPI's threadpool, so a
# multi-second scan never blocks health/evaluate on the event loop.
# --------------------------------------------------------------------------
@router.get("/api/v1/demo/scan-health")
def scan_health() -> dict:
    extract_fn, extract_detail = _load_callable("src.ocr.engine", "extract_text")
    match_fn, match_detail = _load_callable("src.ocr.matcher", "match_medicines")
    lexicon = _lexicon_info_cached()
    with _warm_lock:
        warm = dict(_warm_state)
    ocr_available = extract_fn is not None and match_fn is not None
    warm_status = warm["status"]
    warm_detail = warm.get("detail")
    if warm_status == "not_started" and _warmup_disabled():
        warm_status = "disabled"
        warm_detail = warm_detail or (
            "warmup disabled by SAMEEKSHA_OCR_WARMUP=0; "
            "first scan pays cold-start cost")
    degraded = (warm["matcher_provenance"] == "demo_seed_only"
                or warm_status == "disabled"
                or (warm_status in ("ready", "degraded")
                    and not lexicon["loaded"]))
    if not ocr_available or warm_status == "unavailable":
        status = "unavailable"
    elif warm_status == "warming":
        status = "warming"
    elif warm_status in ("ready", "degraded", "disabled"):
        status = ("ready" if warm_status == "ready" and warm["warmed"]
                  and not degraded else "degraded")
    else:
        status = "warming"
    return {
        "status": status,
        "ocr_available": ocr_available,
        "warmed": bool(warm["warmed"]),
        "warmup_status": warm_status,
        "warmup_detail": warm_detail,
        "detail": warm_detail,
        "warmup_elapsed_ms": warm["elapsed_ms"],
        "degraded": bool(degraded),
        "matcher_provenance": warm["matcher_provenance"],
        "ocr_engine": extract_detail if extract_fn else None,
        "matcher": match_detail if match_fn else None,
        "lexicon_loaded": lexicon["loaded"],
        "lexicon_count": lexicon["count"],
        "lexicon_source": lexicon["source"],
        "lexicon_size": warm["lexicon_size"],
        "external_calls": "none",
        "image_persistence": IMAGE_PERSISTENCE,
        "disclaimer": DISCLAIMER,
    }


@router.post("/api/v1/demo/scan-strip")
def scan_strip(
    file: UploadFile = File(...),
    baseline: Optional[str] = Form(None),
    labs: Optional[str] = Form(None),
    confirm_brand: Optional[str] = Form(None),
):
    started = time.perf_counter()
    baseline_list, err = _parse_baseline(baseline)
    if err is not None:
        return err
    labs_dict, err = _parse_labs(labs)
    if err is not None:
        return err
    confirm_names, err = _parse_confirm(confirm_brand)
    if err is not None:
        return err
    data = file.file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        return _error(413, "IMAGE_TOO_LARGE",
                      f"uploaded image exceeds the {MAX_IMAGE_BYTES}-byte limit")
    invalid = _validate_image(data)
    if invalid is not None:
        return invalid

    try:
        extract = _extract_text(data)
        extract_status = str(extract.get("status") or "ok").lower()
        if extract_status == "engine_unavailable":
            raise _OcrUnavailable("src.ocr.engine reported engine_unavailable")
        if extract_status == "invalid_image":
            return _error(422, "INVALID_IMAGE",
                          "uploaded image could not be decoded by the OCR "
                          "preprocessor")
        lines, full_text, lines_truncated = _normalise_lines(extract)
        match = _match_medicines(lines)
    except _OcrUnavailable as exc:
        return _error(503, "OCR_UNAVAILABLE",
                      "OCR pipeline unavailable; no scan was performed and "
                      "no result is fabricated",
                      banner=UNASSESSED_BANNER,
                      provenance={"detail": str(exc),
                                  "external_calls": "none",
                                  "image_persisted": False,
                                  "image_persistence": IMAGE_PERSISTENCE})
    except Exception as exc:
        return _error(503, "OCR_UNAVAILABLE",
                      "OCR pipeline failed; no scan result is fabricated",
                      banner=UNASSESSED_BANNER,
                      provenance={"detail": f"pipeline error ({type(exc).__name__})",
                                  "external_calls": "none",
                                  "image_persisted": False,
                                  "image_persistence": IMAGE_PERSISTENCE})

    raw_candidates = match.get("candidates") or []
    candidates = [c for c in (_normalise_candidate(r) for r in raw_candidates
                              if isinstance(raw_candidates, list)) if c]
    match_status = match.get("status")
    match_status = (str(match_status).strip().lower()
                    if isinstance(match_status, str) else None)
    requires_confirmation = bool(match.get("requires_confirmation"))
    for index, candidate in enumerate(candidates):
        candidate["tier"] = _candidate_tier(
            candidate, match_status, requires_confirmation, index == 0)
    _inherit_topical_composition(candidates, lines)

    mentions = _mentions(candidates)
    brand_mentions = [m for m in mentions if m["kind"] == "brand"]
    salt_mentions = [m for m in mentions if m["kind"] == "salt"]
    matcher_provenance = match.get("provenance")
    degraded = matcher_provenance == "demo_seed_only"
    lexicon = _lexicon_info_cached()
    matcher_lexicon_size = match.get("lexicon_size")
    provenance = {
        "ocr_engine": extract.get("engine") or "src.ocr.engine.extract_text",
        "matcher": "src.ocr.matcher.match_medicines",
        "matcher_provenance": matcher_provenance,
        "degraded": degraded,
        "degraded_label": ("demo_seed_only — full Indian lexicon DB not "
                           "loaded; only demo brands + salt names searched"
                           if degraded else None),
        "lexicon_source": lexicon["source"],
        "lexicon_count": lexicon["count"],
        "lexicon_size": (matcher_lexicon_size
                         if isinstance(matcher_lexicon_size, int) else None),
        "baseline_reviewed_assumption": True,
        "external_calls": "none",
        "image_persisted": False,
        "image_persistence": IMAGE_PERSISTENCE,
        "image_bytes": len(data),
    }
    body: dict[str, Any] = {
        "ocr": {"lines": lines, "full_text": full_text,
                "line_count": len(lines), "lines_truncated": lines_truncated},
        "candidates": candidates[:MAX_CANDIDATES_OUT],
        "candidate_count": min(len(candidates), MAX_CANDIDATES_OUT),
        "candidates_truncated": len(candidates) > MAX_CANDIDATES_OUT,
        "mentions": mentions,
        "mention_count": len(mentions),
        "matched": None,
        "matched_all": [],
        "topical_not_assessed": [],
        "evaluation": None,
        "requires_confirmation": False,
        "disclaimer": DISCLAIMER,
        "provenance": provenance,
    }

    def finish(status: str, **updates: Any):
        body["status"] = status
        body.update(updates)
        provenance["elapsed_ms"] = round(
            (time.perf_counter() - started) * 1000, 2)
        evaluation = body.get("evaluation")
        body["counts_are_computed"] = bool(
            isinstance(evaluation, dict)
            and evaluation.get("counts_are_computed", True))
        return body

    usable = [c for c in candidates if c["tier"] != "unassessed"]
    chosen: list[dict] = []
    confirmed_by = None

    def mention_candidate(mention):
        return next(c for c in usable
                    if _norm_brand(c["brand"]) == _norm_brand(mention["brand"])
                    and _norm_brand(str(c.get("matched_text") or c["brand"]))
                    == mention["mention_key"])

    def topical_entry(candidate):
        return {"brand": candidate["brand"], "kind": candidate["kind"],
                "systemic": False, "salts": candidate["salts"],
                "score": candidate["score"], "tier": candidate["tier"],
                "matched_text": candidate.get("matched_text"),
                "reason": "topical/non-systemic — not assessed for "
                          "systemic interactions"}

    def finish_topical(confirmed_topical):
        # Identified topical product(s): honest status, no engine
        # evaluation, no cards — even after clinician confirmation.
        # List every topical mention (brand + inherited composition
        # salt), not just the confirmed one.
        merged: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for c in list(confirmed_topical) + topical_candidates:
            key = (_norm_brand(c["brand"]),
                   _norm_brand(str(c.get("matched_text") or "")))
            if key not in seen:
                seen.add(key)
                merged.append(c)
        return finish(
            "TOPICAL_NOT_SYSTEMIC", banner=TOPICAL_BANNER,
            detail="topical/non-systemic product identified; it was not "
                   "assessed for systemic interactions and was not "
                   "evaluated as an oral medicine",
            topical_not_assessed=[topical_entry(c) for c in merged])

    # Topical mentions never enter the engine and never block a
    # confirmed/auto systemic medicine; they are listed not-assessed.
    topical_mentions = [m for m in mentions if not m.get("systemic", True)]
    systemic_brand_mentions = [m for m in brand_mentions
                               if m.get("systemic", True)]
    systemic_salt_mentions = [m for m in salt_mentions
                              if m.get("systemic", True)]
    topical_candidates = [mention_candidate(m) for m in topical_mentions]
    body["topical_not_assessed"] = [topical_entry(c)
                                   for c in topical_candidates]

    if confirm_names:
        confirmed: list[dict] = []
        for name in confirm_names:
            wanted = _norm_brand(name)
            hit = next((c for c in usable
                        if _norm_brand(c["brand"]) == wanted), None)
            if hit is None:
                return finish(
                    "REQUIRES_CONFIRMATION", requires_confirmation=True,
                    banner=UNASSESSED_BANNER,
                    detail="confirm_brand did not match any scan candidate; "
                           "nothing was evaluated")
            if hit["kind"] == "salt" and systemic_brand_mentions:
                return finish(
                    "REQUIRES_CONFIRMATION", requires_confirmation=True,
                    banner=UNASSESSED_BANNER,
                    detail="a salt-name candidate cannot be confirmed as "
                           "the strip while a brand candidate exists; "
                           "confirm the brand instead — nothing evaluated")
            if hit not in confirmed:
                confirmed.append(hit)
        chosen_keys = {_norm_brand(str(c.get("matched_text") or c["brand"]))
                       for c in confirmed}
        for mention in mentions:
            mention["confirmed"] = mention["mention_key"] in chosen_keys
        # Every SYSTEMIC mention must be covered; an uncovered topical
        # mention is listed not-assessed, never silently evaluated
        # and never blocks the confirmed systemic medicine(s).
        relevant = (systemic_brand_mentions if systemic_brand_mentions
                    else systemic_salt_mentions)
        uncovered = [m for m in relevant
                     if m["mention_key"] not in chosen_keys]
        if uncovered:
            return finish(
                "REQUIRES_CONFIRMATION", requires_confirmation=True,
                banner=UNASSESSED_BANNER,
                detail="multiple medicines detected; confirm every "
                       "systemic mention (comma-separated confirm_brand) "
                       "— nothing was evaluated and none was dropped")
        chosen = [c for c in confirmed if c.get("systemic", True)]
        if not chosen:
            return finish_topical(
                [c for c in confirmed if not c.get("systemic", True)]
                or topical_candidates)
        confirmed_by = ("clinician_confirm_salt"
                        if not systemic_brand_mentions
                        else "clinician_confirm_brand")
    elif len(systemic_brand_mentions) > 1:
        return finish(
            "REQUIRES_CONFIRMATION", requires_confirmation=True,
            detail="multiple medicines detected in one photo; confirm "
                   "every systemic mention (comma-separated "
                   "confirm_brand) before any evaluation — none was "
                   "dropped; topical mentions are listed not-assessed")
    elif len(systemic_brand_mentions) == 1:
        top = mention_candidate(systemic_brand_mentions[0])
        # Salt-kind verify noise (composition line) does not block a
        # clean brand auto-accept; competing systemic brand verify does.
        competing_verify = any(
            c["kind"] == "brand" and c["tier"] == "verify"
            and c.get("systemic", True)
            and _norm_brand(str(c.get("matched_text") or c["brand"]))
            != systemic_brand_mentions[0]["mention_key"]
            for c in usable)
        if top["tier"] == "auto_accept" and not competing_verify:
            chosen = [top]
            confirmed_by = "auto_accept"
        else:
            return finish("REQUIRES_CONFIRMATION",
                          requires_confirmation=True,
                          detail="scan match needs human confirmation "
                                 "before any interaction evaluation")
    elif systemic_salt_mentions:
        tops = [mention_candidate(m) for m in systemic_salt_mentions]
        if all(c["tier"] == "auto_accept" for c in tops):
            # Composition-line salts with no brand: evaluate all of
            # them together, labelled as salt-kind, never just the top.
            chosen = tops
            confirmed_by = "auto_accept_salt"
        else:
            return finish("REQUIRES_CONFIRMATION",
                          requires_confirmation=True,
                          detail="only salt-name candidates matched; "
                                 "confirm the salt(s) explicitly or "
                                 "rescan the brand side of the strip")
    elif topical_mentions:
        if all(m["tier"] == "auto_accept" for m in topical_mentions):
            return finish_topical(topical_candidates)
        return finish(
            "REQUIRES_CONFIRMATION", requires_confirmation=True,
            banner=TOPICAL_BANNER,
            detail="topical/non-systemic candidate needs human "
                   "confirmation of identity; it will not be assessed "
                   "for systemic interactions or evaluated as oral")
    else:
        return finish("UNASSESSED", banner=UNASSESSED_BANNER,
                      detail="no medicine on this strip could be identified "
                             "in the offline lexicon; clinical judgment "
                             "required — this is not evidence of safety")

    if any(not c.get("systemic", True) for c in chosen):
        return finish_topical([c for c in chosen
                               if not c.get("systemic", True)])
    if any(not c["salts"] and c["kind"] == "salt" for c in chosen):
        return finish("UNASSESSED", banner=UNASSESSED_BANNER,
                      detail="matched candidate has unresolved salts; "
                             "not evaluated as if checked")
    try:
        evaluation, addition_mode, unchecked = _evaluate(
            baseline_list, chosen, labs_dict)
    except _OcrUnavailable as exc:
        return _error(503, "OCR_UNAVAILABLE",
                      "evaluation engine unavailable; scan identified a "
                      "candidate but no interaction result is fabricated",
                      candidates=body["candidates"], banner=UNASSESSED_BANNER,
                      provenance={**provenance, "detail": str(exc)})
    except ValueError:
        return _error(422, "INVALID_LABS",
                      "labs/baseline rejected by engine validation "
                      "(check values and units)",
                      candidates=body["candidates"])
    provenance["addition_mode"] = addition_mode
    matched_all = [{"brand": c["brand"], "kind": c["kind"],
                    "systemic": True,
                    "salts": c["salts"], "score": c["score"],
                    "tier": c["tier"], "confirmed_by": confirmed_by}
                   for c in chosen]
    if unchecked:
        # Identified but NOT actually checked by the engine: never
        # headline EVALUATED over an unknown_drug result.
        return finish(
            "UNASSESSED", banner=UNASSESSED_BANNER,
            detail="identified medicine could not be checked against "
                   "the interaction database (unknown drug); clinical "
                   "judgment required — not evidence of safety",
            matched=matched_all[0] if matched_all else None,
            matched_all=matched_all, evaluation=evaluation,
            unchecked=unchecked)
    return finish(
        "EVALUATED",
        detail=("systemic medicine(s) evaluated; topical mention(s) "
                "listed in topical_not_assessed were not assessed for "
                "systemic interactions"
                if body["topical_not_assessed"] else None),
        topical_banner=(TOPICAL_BANNER
                        if body["topical_not_assessed"] else None),
        matched=matched_all[0] if matched_all else None,
        matched_all=matched_all,
        evaluation=evaluation)


# --------------------------------------------------------------------------
# WP2: printed lab-slip OCR (POST /api/v1/demo/scan-lab-slip).
# Reuses the exact scan-strip input security (8 MiB cap, magic-byte +
# dimension validation via _validate_image) and the existing RapidOCR
# path via _extract_text — no second OCR model, no durable disk
# writes (transient multipart temp spool only, deleted after the
# request; see IMAGE_PERSISTENCE), no external calls, no LLM. Parsing is the pure deterministic
# src.ocr.lab_parser.parse_lab_lines (label-anchored regex +
# plausibility ranges). Zero-PHI: the full OCR text/lines are NEVER
# returned (a lab slip carries name/age/phone/UHID); only <=40-char
# label-anchored raw_snippets ride along. Extracted values are drafts
# behind requires_clinician_confirm=true — nothing is auto-applied or
# auto-evaluated here. Plain ``def`` handler: threadpool, like
# scan-strip, so OCR never blocks the event loop.
# --------------------------------------------------------------------------
LAB_DISCLAIMER = (
    DISCLAIMER + " " + SYNTHETIC_ONLY_WARNING
    + " Extracted lab values are OCR drafts only: a "
    "clinician/pharmacist must confirm every value against the printed "
    "report before use. A null lab means not extracted or rejected as "
    "implausible — not a normal result."
)
_LAB_KEYS = ("egfr", "creatinine", "potassium", "inr", "hba1c")


def _empty_extracted_labs() -> dict:
    return {key: None for key in _LAB_KEYS}


def _lab_provenance(data: bytes, started: float, **extra: Any) -> dict:
    provenance = {
        "parser": "src.ocr.lab_parser.parse_lab_lines "
                  "(deterministic regex + plausibility ranges, no LLM)",
        "external_calls": "none",
        "image_persisted": False,
        "image_persistence": IMAGE_PERSISTENCE,
        "image_bytes": len(data),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
    }
    provenance.update(extra)
    return provenance


@router.post("/api/v1/demo/scan-lab-slip")
def scan_lab_slip(request: Request, file: UploadFile = File(...)):
    guard = _demo_upload_guard(request, "scan-lab-slip")
    if guard is not None:
        return guard
    try:
        return _scan_lab_slip(file)
    finally:
        _heavy_work_semaphore.release()


def _scan_lab_slip(file: UploadFile):
    started = time.perf_counter()
    data = file.file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        return _error(413, "IMAGE_TOO_LARGE",
                      f"uploaded image exceeds the {MAX_IMAGE_BYTES}-byte limit",
                      synthetic_only=True,
                      synthetic_only_warning=SYNTHETIC_ONLY_WARNING,
                      disclaimer=LAB_DISCLAIMER)
    invalid = _validate_image(data)
    if invalid is not None:
        body = json.loads(invalid.body)
        body.update(synthetic_only=True,
                    synthetic_only_warning=SYNTHETIC_ONLY_WARNING,
                    disclaimer=LAB_DISCLAIMER)
        return JSONResponse(status_code=invalid.status_code,
                            content=body)

    def unavailable(detail: str, provenance_detail: str):
        # Honest 503 in scan-strip _error style; no fabricated labs.
        return _error(
            503, "OCR_UNAVAILABLE", detail,
            requires_confirmation=True,
            requires_clinician_confirm=True,
            synthetic_only=True,
            synthetic_only_warning=SYNTHETIC_ONLY_WARNING,
            extracted_labs=_empty_extracted_labs(),
            warnings=[],
            disclaimer=LAB_DISCLAIMER,
            provenance=_lab_provenance(data, started,
                                       detail=provenance_detail))

    try:
        extract = _extract_text(data)
        extract_status = str(extract.get("status") or "ok").lower()
        if extract_status == "engine_unavailable":
            raise _OcrUnavailable("src.ocr.engine reported engine_unavailable")
        if extract_status == "invalid_image":
            return _error(422, "INVALID_IMAGE",
                          "uploaded image could not be decoded by the OCR "
                          "preprocessor",
                          synthetic_only=True,
                          synthetic_only_warning=SYNTHETIC_ONLY_WARNING,
                          disclaimer=LAB_DISCLAIMER)
        # full_text is deliberately discarded: never returned (PHI).
        lines, _full_text, lines_truncated = _normalise_lines(extract)
        parse_lab_lines, parse_detail = _load_callable(
            "src.ocr.lab_parser", "parse_lab_lines")
        if parse_lab_lines is None:
            raise _OcrUnavailable(parse_detail)
        parsed = parse_lab_lines(lines)
        if not isinstance(parsed, dict):
            raise _OcrUnavailable(
                "src.ocr.lab_parser.parse_lab_lines did not return a dict")
    except _OcrUnavailable as exc:
        return unavailable(
            "OCR pipeline unavailable; no lab slip was read and no "
            "lab values are fabricated", str(exc))
    except Exception as exc:
        return unavailable(
            "OCR pipeline failed; no lab values are fabricated",
            f"pipeline error ({type(exc).__name__})")

    raw_labs = parsed.get("extracted_labs")
    extracted_labs = _empty_extracted_labs()
    if isinstance(raw_labs, dict):
        for key in _LAB_KEYS:
            entry = raw_labs.get(key)
            if isinstance(entry, dict) and isinstance(
                    entry.get("value"), (int, float)) \
                    and not isinstance(entry.get("value"), bool) \
                    and math.isfinite(entry["value"]):
                extracted_labs[key] = {
                    "value": float(entry["value"]),
                    "unit": entry.get("unit"),
                    "raw_snippet": str(entry.get("raw_snippet") or "")[:40],
                    "confidence": entry.get("confidence"),
                }
    warnings = [str(w)[:200] for w in parsed.get("warnings") or []
                if isinstance(w, str)]
    found = any(entry is not None for entry in extracted_labs.values())
    return {
        "status": ("EXTRACTED_REQUIRES_CONFIRMATION" if found
                   else "NO_LABS_FOUND"),
        "detail": ("lab values extracted by offline OCR; clinician "
                   "confirmation required before any use"
                   if found else
                   "no recognised lab values could be extracted from "
                   "this image; enter values manually — this is not "
                   "evidence of normal results"),
        "requires_clinician_confirm": True,
        "requires_confirmation": True,
        "synthetic_only": True,
        "synthetic_only_warning": SYNTHETIC_ONLY_WARNING,
        "extracted_labs": extracted_labs,
        "warnings": warnings,
        "evaluation": None,
        "disclaimer": LAB_DISCLAIMER,
        "provenance": _lab_provenance(
            data, started,
            ocr_engine=extract.get("engine")
            or "src.ocr.engine.extract_text",
            line_count=len(lines),
            lines_truncated=lines_truncated),
    }
# WP3: discharge-summary PDF drop. Printed-text PDFs only (no OCR of
# scanned pages, no LLM, no disk persistence, no external calls).
# Candidates go through the exact scan-strip matcher + normalisation +
# tiering, and NOTHING is evaluated or applied here: the clinician
# confirms the candidate set first (requires_clinician_confirm).
# Raw PDF text / demographics are never echoed in the response.
# --------------------------------------------------------------------------
MAX_PDF_BYTES = 8 * 1024 * 1024
PDF_PERSISTENCE = ("transient multipart temp spool only, deleted after "
                   "request; never stored")


def _pdf_safe_candidate(candidate: dict) -> dict:
    """Copy of a candidate safe to return from the PDF endpoint.

    Audit P0-1: a discharge line can carry an unlabelled patient name
    on the same line as a medicine ("Ramesh Rao Tab. Telma-H 40mg
    OD"); the matcher then fuzzy-matches name tokens to lookalike
    brands and the raw span rides out as matched_text, leaking the
    name. The PDF response therefore NEVER returns raw matched_text:
    it is replaced with the candidate's own brand (key kept for
    scan-strip shape parity; scan-strip behaviour is unchanged).
    Tier/brand/salts are untouched."""
    safe = dict(candidate)
    if "matched_text" in safe:
        safe["matched_text"] = safe["brand"]
    return safe


def _pdf_safe_mention(mention: dict) -> dict:
    """Mention copy with raw-span fields replaced by the brand.

    mention_key is derived from the raw matched span, so it leaks the
    same way matched_text does; both are re-derived from the brand."""
    safe = dict(mention)
    safe["matched_text"] = safe["brand"]
    safe["mention_key"] = _norm_brand(str(safe["brand"]))
    return safe


@router.post("/api/v1/demo/parse-discharge-pdf")
def parse_discharge_pdf(request: Request, file: UploadFile = File(...)):
    guard = _demo_upload_guard(request, "parse-discharge-pdf")
    if guard is not None:
        return guard
    try:
        return _parse_discharge_pdf(file)
    finally:
        _heavy_work_semaphore.release()


def _parse_discharge_pdf(file: UploadFile):
    started = time.perf_counter()

    def pdf_error(status_code: int, code: str, detail: str, **extra: Any):
        extra.setdefault("synthetic_only", True)
        extra.setdefault("synthetic_only_warning",
                         SYNTHETIC_ONLY_WARNING)
        extra.setdefault("disclaimer", PDF_DISCLAIMER)
        return _error(status_code, code, detail, candidates=[],
                      requires_clinician_confirm=True, **extra)

    data = file.file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        return pdf_error(413, "PDF_TOO_LARGE",
                         f"uploaded PDF exceeds the {MAX_PDF_BYTES}-byte limit")
    if not data.startswith(b"%PDF-"):
        return pdf_error(400, "INVALID_PDF",
                         "uploaded file is not a PDF (magic bytes mismatch)")

    # Lazy import: pdf_parser itself imports pypdf lazily, so a missing
    # pypdf degrades this endpoint to an honest 503 and never breaks
    # the rest of the OCR router at boot.
    from src.ocr.pdf_parser import (
        InvalidPdfError, PdfParserUnavailable, PdfTooLargeError,
        extract_pdf_lines, medication_candidate_lines_meta,
    )
    try:
        extracted = extract_pdf_lines(data)
    except PdfTooLargeError:
        # Size / page-count / decompressed-content cap, checked
        # before extraction allocated the text (audit P1-1).
        return pdf_error(
            413, "PDF_TOO_LARGE",
            "uploaded PDF exceeds the safety limit (file size, page "
            "count, or decompressed content); no parse was performed")
    except PdfParserUnavailable:
        return pdf_error(
            503, "PDF_PARSER_UNAVAILABLE",
            "PDF parser (pypdf) is not installed on this server; no "
            "parse was performed and no result is fabricated",
            provenance={"external_calls": "none", "file_persisted": False,
                        "file_persistence": PDF_PERSISTENCE})
    except InvalidPdfError:
        return pdf_error(400, "INVALID_PDF",
                         "uploaded PDF could not be parsed")

    provenance: dict[str, Any] = {
        "parser": "pypdf (in-memory, io.BytesIO)",
        "matcher": "src.ocr.matcher.match_medicines",
        "external_calls": "none",
        "file_persisted": False,
        "file_persistence": PDF_PERSISTENCE,
        "pdf_bytes": len(data),
        "page_count": extracted["page_count"],
        "pages_extracted": extracted["pages_extracted"],
        "extracted_line_count": len(extracted["lines"]),
        "extraction_truncated": extracted["truncated"],
        "candidates_may_be_truncated": False,
    }

    def truncation_detail(base: str, *, candidate_lines: int = 0,
                          mention_count: Optional[int] = None,
                          candidates_len: int = 0,
                          candidate_lines_capped: bool = False) -> str:
        """Append honest truncation disclosure (audit P1-3) to detail
        and set provenance candidates_may_be_truncated. Disclosure is
        required in the ok branch too, not only on failure paths."""
        notes = []
        page_count = extracted["page_count"]
        pages_read = extracted["pages_extracted"]
        if page_count is not None and pages_read < page_count:
            notes.append(
                f"only the first {pages_read} of {page_count} pages "
                "were read; medicines on later pages were not seen")
        if extracted.get("lines_truncated"):
            notes.append(
                "extracted text hit the safety line/character cap; "
                "later lines were not read")
        may_truncate = bool(notes) or candidate_lines_capped
        if candidate_lines_capped:
            notes.append(
                "medication-like lines hit the candidate-line cap; "
                "some lines were not matched")
        # Matcher/response candidate cap: at the cap, further
        # candidates may have been dropped by the matcher itself.
        if candidates_len >= MAX_CANDIDATES_OUT:
            may_truncate = True
            notes.append(
                f"candidate list is at the {MAX_CANDIDATES_OUT}-item "
                "cap; further candidates may have been dropped")
        if mention_count is not None and candidate_lines > mention_count:
            may_truncate = True
            notes.append(
                f"{candidate_lines} medication-like line(s) read but "
                f"{mention_count} mention(s) returned; some lines may "
                "not be represented - verify against the full "
                "discharge list")
        provenance["candidates_may_be_truncated"] = may_truncate
        if not notes:
            return base
        sep = " " if base.rstrip().endswith((".", "!", "?")) else ". "
        return base + sep + "Truncation disclosure: " + "; ".join(notes) + "."

    def finish(status: str, **updates: Any):
        provenance["elapsed_ms"] = round(
            (time.perf_counter() - started) * 1000, 2)
        body: dict[str, Any] = {
            "status": status,
            "candidates": [],
            "candidate_count": 0,
            "candidates_truncated": False,
            "mentions": [],
            "mention_count": 0,
            "topical_not_assessed": [],
            "evaluation": None,
            "requires_confirmation": True,
            "requires_clinician_confirm": True,
            "synthetic_only": True,
            "synthetic_only_warning": SYNTHETIC_ONLY_WARNING,
            "disclaimer": PDF_DISCLAIMER,
            "provenance": provenance,
        }
        body.update(updates)
        return body

    if extracted["status"] == "ENCRYPTED_PDF_UNSUPPORTED":
        return finish(
            "ENCRYPTED_PDF_UNSUPPORTED",
            detail="password-protected PDF cannot be parsed; upload an "
                   "unencrypted copy or use strip scan — nothing was "
                   "read from the file")

    total_chars = sum(len(line) for line in extracted["lines"])
    if total_chars < 20:
        return finish(
            "SCANNED_PDF_UNSUPPORTED_USE_STRIP_SCAN",
            detail=truncation_detail(
                "no printed text could be extracted (scanned/image-"
                "only PDF); use strip scan instead — nothing was "
                "evaluated"))

    candidate_meta = medication_candidate_lines_meta(extracted["lines"])
    candidate_texts = candidate_meta["lines"]
    provenance["candidate_line_count"] = len(candidate_texts)
    provenance["candidate_lines_total"] = \
        candidate_meta["total_candidate_lines"]
    if not candidate_texts:
        return finish(
            "UNASSESSED", banner=UNASSESSED_BANNER,
            detail=truncation_detail(
                "no medication-like lines were found in the first "
                f"{extracted['pages_extracted']} page(s); clinical "
                "judgment required — this is not evidence that the "
                "discharge list is empty or safe",
                candidate_lines=0, mention_count=0))

    # Printed text has no OCR confidence: confidence=None, exactly as
    # a bare-text line reaches the matcher from scan-strip. Same
    # normalisation, tiering and topical inheritance as scan-strip,
    # so safety tiers are identical across both entry points.
    lines = [{"text": text, "confidence": None} for text in candidate_texts]
    try:
        match = _match_medicines(lines)
    except _OcrUnavailable as exc:
        return pdf_error(
            503, "MATCHER_UNAVAILABLE",
            "medicine matcher unavailable; no parse result is fabricated",
            banner=UNASSESSED_BANNER,
            provenance={**provenance, "detail": str(exc)})
    except Exception as exc:
        return pdf_error(
            503, "MATCHER_UNAVAILABLE",
            "medicine matcher failed; no parse result is fabricated",
            banner=UNASSESSED_BANNER,
            provenance={**provenance,
                        "detail": f"matcher error ({type(exc).__name__})"})

    raw_candidates = match.get("candidates") or []
    candidates = [c for c in (_normalise_candidate(r) for r in raw_candidates
                              if isinstance(raw_candidates, list)) if c]
    match_status = match.get("status")
    match_status = (str(match_status).strip().lower()
                    if isinstance(match_status, str) else None)
    requires_confirmation = bool(match.get("requires_confirmation"))
    for index, candidate in enumerate(candidates):
        candidate["tier"] = _candidate_tier(
            candidate, match_status, requires_confirmation, index == 0)
    _inherit_topical_composition(candidates, lines)

    mentions = _mentions(candidates)
    usable = [c for c in candidates if c["tier"] != "unassessed"]
    topical_not_assessed = []
    for mention in mentions:
        if mention.get("systemic", True):
            continue
        hit = next((c for c in usable
                    if _norm_brand(c["brand"]) == _norm_brand(mention["brand"])
                    and _norm_brand(str(c.get("matched_text") or c["brand"]))
                    == mention["mention_key"]), None)
        if hit is not None:
            topical_not_assessed.append({
                "brand": hit["brand"], "kind": hit["kind"],
                "systemic": False, "status": "TOPICAL_NOT_SYSTEMIC",
                "salts": hit["salts"], "score": hit["score"],
                "tier": hit["tier"],
                # Never raw matched_text from a PDF (audit P0-1).
                "matched_text": hit["brand"],
                "reason": "topical/non-systemic — not assessed for "
                          "systemic interactions",
            })
    matcher_provenance = match.get("provenance")
    provenance["matcher_provenance"] = matcher_provenance
    provenance["degraded"] = matcher_provenance == "demo_seed_only"
    lexicon_size = match.get("lexicon_size")
    provenance["lexicon_size"] = (lexicon_size
                                  if isinstance(lexicon_size, int) else None)

    capped = candidate_meta["candidate_lines_truncated"]
    if not usable:
        return finish(
            "UNASSESSED", banner=UNASSESSED_BANNER,
            candidates=[_pdf_safe_candidate(c)
                        for c in candidates[:MAX_CANDIDATES_OUT]],
            candidate_count=min(len(candidates), MAX_CANDIDATES_OUT),
            candidates_truncated=len(candidates) >= MAX_CANDIDATES_OUT,
            detail=truncation_detail(
                "medication-like lines were found but none could be "
                "identified in the offline lexicon; clinical "
                "judgment required — not evidence of safety",
                candidate_lines=len(candidate_texts), mention_count=0,
                candidates_len=len(candidates),
                candidate_lines_capped=capped))
    return finish(
        "ok",
        detail=truncation_detail(
            "candidates only — nothing has been applied or "
            "evaluated; a clinician must confirm every candidate "
            "before it enters the regimen",
            candidate_lines=len(candidate_texts),
            mention_count=len(mentions),
            candidates_len=len(candidates),
            candidate_lines_capped=capped),
        candidates=[_pdf_safe_candidate(c)
                    for c in candidates[:MAX_CANDIDATES_OUT]],
        candidate_count=min(len(candidates), MAX_CANDIDATES_OUT),
        candidates_truncated=len(candidates) >= MAX_CANDIDATES_OUT,
        mentions=[_pdf_safe_mention(m) for m in mentions],
        mention_count=len(mentions),
        topical_not_assessed=topical_not_assessed,
        topical_banner=TOPICAL_BANNER if topical_not_assessed else None)
