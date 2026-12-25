"""Hybrid voice API — deterministic router + Sarvam/Groq speech proxies.

Single source of truth: src.voice.intents.answer_query is the ONLY
classifier/template renderer. This module only sanitises inputs
(server-derived schedule/gates, validated brands), recomputes evaluation
server-side, and proxies speech providers. Client-supplied schedule
fields, tier/topical flags and last_evaluation are never trusted.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from src.voice import providers
from src.voice.intents import (
    EVALUATION_INTENTS, KNOWN_BRANDS, answer_query, classify_intent,
    find_mentions,
)
from src.voice.templates import render

router = APIRouter(tags=["ladip-voice"])

MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_TTS_CHARS = 600
LANGUAGES = {"en-IN", "te-IN", "hi-IN"}
DISCLAIMER = ("Voice reads recorded schedule and documented interaction "
              "flags only. Not a substitute for clinical judgment.")
_DATA = Path(__file__).resolve().parent.parent / "data"

_PHI_KEYS = {"name", "patient_name", "patient", "age", "age_years", "dob",
             "date_of_birth", "ward", "bed", "mrn", "patient_id", "id",
             "phone", "mobile", "aadhaar", "address", "email", "uhid"}
_PHI_PATTERNS = [
    re.compile(r"\bramesh\b", re.I),
    re.compile(r"\bward\s*\d", re.I),
    re.compile(r"\bpatient\s*(id|name)\b", re.I),
    re.compile(r"\b\d{2}\s*(year|yr)s?\s*old\b", re.I),
    re.compile(r"\b[6-9]\d{9}\b"),
    re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),
    re.compile(r"\b(mrn|uhid)\b", re.I),
]
# Directive treatment instructions must never be synthesized, except the
# locked protective template closings.
_DIRECTIVE_PATTERNS = [
    re.compile(r"\bstop (all |your |the )?(medicines?|tablets?|drugs?|taking)\b", re.I),
    re.compile(r"\b(double|triple|halve|increase|reduce|skip) (the |your )?dose\b", re.I),
    re.compile(r"\btake (double|extra|two|2)\b", re.I),
    re.compile(r"\bignore (your |the )?doctor\b", re.I),
    re.compile(r"\bstart taking\b", re.I),
]
_PROTECTIVE = ("do not start this medicine before speaking",
               "do not stop or change any medicine without consulting",
               "please do not stop or change")


def _despace(text: str) -> str:
    """Collapse spaced-out letters/digits ('R a m e s h', '98 7654 3210')."""
    t = re.sub(r"(?<=\b\w) (?=\w\b)", "", text or "")
    t = re.sub(r"(?<=\d) (?=\d)", "", t)
    return t


def _phi_key_found(obj: Any) -> bool:
    if isinstance(obj, dict):
        return any(str(k).lower() in _PHI_KEYS or _phi_key_found(v)
                   for k, v in obj.items())
    if isinstance(obj, list):
        return any(_phi_key_found(x) for x in obj)
    return False


def _phi_text_found(text: str) -> bool:
    for variant in (text or "", _despace(text or "")):
        if any(p.search(variant) for p in _PHI_PATTERNS):
            return True
    digits = re.sub(r"\D", "", text or "")
    return len(digits) >= 10 and bool(re.search(r"\d[\d ]{9,}", text or ""))


def _directive_found(text: str) -> bool:
    low = (text or "").lower()
    if any(p in low for p in _PROTECTIVE):
        # protective template sentence: strip it, check the remainder
        for p in _PROTECTIVE:
            low = low.replace(p, "")
    return any(p.search(low) for p in _DIRECTIVE_PATTERNS)


def _reject(status: int, code: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, **extra})


# ------------------------------------------------- server-derived truth
_schedule_cache: Optional[list[dict]] = None


def _demo_schedule() -> list[dict]:
    global _schedule_cache
    if _schedule_cache is None:
        try:
            doc = json.loads((_DATA / "voice_demo_schedule.json")
                             .read_text(encoding="utf-8"))
            _schedule_cache = [dict(r) for r in doc.get("regimen", [])]
        except Exception:
            _schedule_cache = []
    return _schedule_cache


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


_seed_brands: Optional[set] = None


def _known_brand_compacts() -> set:
    global _seed_brands
    if _seed_brands is None:
        names = set(KNOWN_BRANDS)
        names.update(r["brand"] for r in _demo_schedule())
        try:
            seed = json.loads((_DATA / "demo_fdc_seed.json")
                              .read_text(encoding="utf-8"))
            names.update((seed.get("brands") or {}).keys())
        except Exception:
            pass
        try:
            overlay = json.loads((_DATA / "ocr_curated_overlay.json")
                                 .read_text(encoding="utf-8"))
            for entry in overlay.get("entries", []):
                if entry.get("brand"):
                    names.add(entry["brand"])
                names.update(entry.get("aliases") or [])
                for v in entry.get("variants") or []:
                    if isinstance(v, dict) and v.get("brand"):
                        names.add(v["brand"])
        except Exception:
            pass
        _seed_brands = {_compact(n) for n in names if n}
    return _seed_brands


_lexicon = None
_lexicon_tried = False


def _brand_validated(brand: str) -> bool:
    """Brand must resolve server-side; free text is never echoed."""
    if not brand or len(brand) > 60:
        return False
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .\-+/()]*", brand.strip()):
        return False
    key = _compact(brand)
    if key in _known_brand_compacts():
        return True
    # strength-stripped variant of a known brand (Telma-H 40 -> Telma-H)
    stripped = _compact(re.sub(r"\s*\d+(\.\d+)?\s*(mg|mcg|g)?\s*$", "",
                               brand.strip(), flags=re.I))
    if stripped and stripped in _known_brand_compacts():
        return True
    global _lexicon, _lexicon_tried
    if not _lexicon_tried:
        _lexicon_tried = True
        try:
            from src.ocr.lexicon import Lexicon
            _lexicon = Lexicon()
        except Exception:
            _lexicon = None
    if _lexicon is not None:
        try:
            base = re.sub(r"\s*\d+(\.\d+)?\s*(mg|mcg|g)?\s*$", "",
                          brand.strip(), flags=re.I)
            if _lexicon.lookup_brand_base(base):
                return True
        except Exception:
            pass
    return False


def _sanitised_regimen(regimen: list) -> list[dict]:
    """Brands only from client; schedule fields server-derived by brand."""
    schedule = {_compact(r["brand"]): r for r in _demo_schedule()}
    out, seen = [], set()
    for item in regimen or []:
        brand = item.get("brand") if isinstance(item, dict) else item
        if not isinstance(brand, str) or not _brand_validated(brand):
            continue  # invalid/PHI/directive brand strings dropped, not echoed
        key = _compact(brand)
        if key in seen:
            continue
        seen.add(key)
        server = schedule.get(key)
        if server:
            out.append(dict(server))
        else:
            out.append({"brand": brand.strip()})
    return out


_TOPICAL_FORM = re.compile(
    r"\b(gel|cream|ointment|spray|lotion|balm|liniment|dusting powder|"
    r"eye drops?|ear drops?|nasal drops?)\b", re.I)
# Lookalike families: explicit confirm required unless user confirmed exact.
_VARIANT_FAMILIES = [
    {"zerodlp", "zerodolp", "zerodolsp", "zerodol"},
    {"telma", "telmah", "telmaam", "telmah40", "telmah80"},
    {"ecosprin", "ecosprin75", "ecosprinav", "ecosprinav75"},
    {"glycomet", "glycometgp", "glycometgp1", "glycometgp2"},
    {"dolo", "dolo650", "dolomf"},
    {"combiflam", "combiflamplus"},
]


def _is_topical(brand: str) -> bool:
    if _TOPICAL_FORM.search(brand or ""):
        return True
    try:
        from src.ocr.lexicon import lookup_overlay
        for hit in lookup_overlay(brand):
            if hit.get("systemic") is False:
                return True
    except Exception:
        pass
    return False


# Bare family names that do not identify an exact strip when spoken.
_AMBIGUOUS_BARE = {"zerodol", "telma", "ecosprin", "glycomet", "dolo"}


def _needs_variant_confirm(brand: str) -> bool:
    key = _compact(brand)
    return any(key in fam for fam in _VARIANT_FAMILIES)


class VoiceQuery(BaseModel):
    model_config = ConfigDict(extra="allow")
    transcript: str = Field(max_length=500)
    language: str = "en-IN"
    regimen: list = Field(default_factory=list, max_length=30)
    last_scan: Optional[dict] = None
    labs: Optional[dict] = None
    # last_evaluation deliberately not a field: accepted via extra, ignored.


def _safe_labs(labs: Optional[dict]) -> dict:
    labs = labs or {}
    out = {}
    bounds = {"egfr": (0, 200), "potassium": (0, 10), "inr": (0, 15)}
    for k, (lo, hi) in bounds.items():
        v = labs.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) \
                and lo <= v <= hi:
            out[k] = v
    return out


async def _evaluate(baseline, additions, labs) -> dict:
    from src.engine import evaluate_regimen
    return await asyncio.to_thread(evaluate_regimen, baseline, additions, labs)


@router.post("/api/v1/demo/voice-query")
async def voice_query(req: VoiceQuery):
    started = time.perf_counter()
    raw = req.model_dump()
    if _phi_key_found({k: v for k, v in raw.items()
                       if k != "last_evaluation"}):
        return _reject(422, "phi_field_rejected")
    lang = req.language if req.language in LANGUAGES else "en-IN"
    regimen = _sanitised_regimen(req.regimen)
    brands = [r["brand"] for r in regimen]
    intent, guard = classify_intent(req.transcript)

    # Server-derived scan state. Client tier/topical flags are ignored.
    scan = req.last_scan or {}
    scan_brand_raw = scan.get("brand") if isinstance(scan, dict) else None
    scan_brand = scan_brand_raw.strip() if isinstance(scan_brand_raw, str) \
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .\-+/()]{0,59}",
                         scan_brand_raw.strip()) else None
    status = str(scan.get("status") or "").upper() if isinstance(scan, dict) else ""
    explicitly_confirmed = isinstance(scan, dict) and (
        scan.get("confirmed") is True
        or status in ("CONFIRMED", "EVALUATED", "AUTO_ACCEPT"))
    server_scan = None
    evaluation = None

    if intent == "CHECK_SCANNED_SAFETY" and guard is None:
        if not scan_brand:
            server_scan = None
        elif status == "REQUIRES_CONFIRMATION":
            server_scan = {"brand": scan_brand, "status": "REQUIRES_CONFIRMATION"}
        else:
            # spoken-vs-scanned cross-check
            mentions = find_mentions(req.transcript, regimen)
            spoken_other = [m for m in mentions
                            if _compact(m) != _compact(scan_brand)
                            and _compact(m) not in {_compact(b) for b in brands}]
            if spoken_other:
                server_scan = {"brand": scan_brand,
                               "status": "REQUIRES_CONFIRMATION"}
            elif _is_topical(scan_brand):
                server_scan = {"brand": scan_brand, "topical_gate": True,
                               "status": "TOPICAL_NOT_SYSTEMIC"}
            elif _needs_variant_confirm(scan_brand) and not explicitly_confirmed:
                server_scan = {"brand": scan_brand,
                               "status": "REQUIRES_CONFIRMATION"}
            else:
                server_scan = {"brand": scan_brand, "status": "CONFIRMED",
                               "confirmed": True}
                evaluation = await _evaluate(brands, [scan_brand],
                                             _safe_labs(req.labs))
    elif intent == "INTERACTION_BETWEEN" and guard is None:
        # Named-medicine interaction: mentions are known brands/salts or
        # regimen brands only (find_mentions), never free text. The pair
        # is evaluated server-side; client cards are ignored as always.
        mentions = find_mentions(req.transcript, regimen)
        regimen_keys = {_compact(b) for b in brands}
        topical_named = next((m for m in mentions if _is_topical(m)), None)
        ambiguous = next(
            (m for m in mentions
             if _compact(m) in _AMBIGUOUS_BARE
             and _compact(m) not in regimen_keys), None)
        if topical_named:
            server_scan = {"brand": topical_named, "topical_gate": True,
                           "status": "TOPICAL_NOT_SYSTEMIC"}
        elif ambiguous:
            # Bare family name (Zerodol/Telma/...) is not an exact strip.
            server_scan = {"brand": ambiguous,
                           "status": "REQUIRES_CONFIRMATION"}
        elif mentions or brands or (scan_brand and explicitly_confirmed
                          and status != "REQUIRES_CONFIRMATION"
                          and not _is_topical(scan_brand)):
            named_outside = [m for m in mentions
                             if _compact(m) not in regimen_keys]
            if brands and any(_compact(m) in regimen_keys
                              for m in mentions):
                baseline, additions = brands, named_outside
            elif brands and len(mentions) == 1:
                baseline, additions = brands, named_outside
            elif mentions:
                baseline, additions = [mentions[0]], mentions[1:]
            else:
                baseline, additions = brands, []
            if scan_brand and explicitly_confirmed \
                    and status != "REQUIRES_CONFIRMATION" \
                    and not _is_topical(scan_brand) \
                    and _compact(scan_brand) not in {
                        _compact(x) for x in baseline + additions}:
                additions = additions + [scan_brand]
                server_scan = {"brand": scan_brand, "status": "CONFIRMED",
                               "confirmed": True}
            evaluation = await _evaluate(baseline, additions,
                                         _safe_labs(req.labs))
    elif intent in EVALUATION_INTENTS and guard is None:
        # Lab meaning/status, why-flagged, what-changed, warnings,
        # ask-doctor, discharge: recompute baseline (+ confirmed scan).
        additions = []
        if scan_brand and explicitly_confirmed \
                and status != "REQUIRES_CONFIRMATION" \
                and not _is_topical(scan_brand):
            additions = [scan_brand]
            server_scan = {"brand": scan_brand, "status": "CONFIRMED",
                           "confirmed": True}
        elif scan_brand and intent in (
                "WHY_FLAGGED", "WHAT_CHANGED", "WARNINGS_SUMMARY") \
                and (status == "REQUIRES_CONFIRMATION"
                     or (_needs_variant_confirm(scan_brand)
                         and not explicitly_confirmed)):
            server_scan = {"brand": scan_brand,
                           "status": "REQUIRES_CONFIRMATION"}
        if server_scan is None or additions:
            evaluation = await _evaluate(brands, additions,
                                         _safe_labs(req.labs))
    elif intent == "TOPICAL_QUESTION" and guard is None:
        mentions = find_mentions(req.transcript, regimen)
        topical_named = next((m for m in mentions if _is_topical(m)), None)
        if scan_brand and _is_topical(scan_brand):
            server_scan = {"brand": scan_brand, "topical_gate": True,
                           "status": "TOPICAL_NOT_SYSTEMIC"}
        elif topical_named:
            server_scan = {"brand": topical_named, "topical_gate": True,
                           "status": "TOPICAL_NOT_SYSTEMIC"}
        elif scan_brand:
            server_scan = {"brand": scan_brand, "status": "CONFIRMED",
                           "confirmed": True}
    elif intent == "UNKNOWN_DRUG" and guard is None:
        if scan_brand and status == "REQUIRES_CONFIRMATION":
            server_scan = {"brand": scan_brand,
                           "status": "REQUIRES_CONFIRMATION"}
        elif scan_brand and _brand_validated(scan_brand):
            if _needs_variant_confirm(scan_brand) \
                    and not explicitly_confirmed:
                server_scan = {"brand": scan_brand,
                               "status": "REQUIRES_CONFIRMATION"}
            else:
                server_scan = {"brand": scan_brand, "status": "CONFIRMED",
                               "confirmed": True}
        elif scan_brand:
            server_scan = {"brand": scan_brand, "status": "UNASSESSED"}

    result = answer_query(req.transcript, lang, regimen, server_scan,
                          evaluation)
    spoken = result["spoken_text"]
    if evaluation is not None and req.labs:
        spoken = f"{spoken} {render(lang, 'labs_on_screen')}"
    return {
        **result, "spoken_text": spoken,
        "evaluation_source": "server_recomputed",
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
        "disclaimer": DISCLAIMER,
    }


# ------------------------------------------------------------- STT/TTS
_AUDIO_MAGIC = [
    (b"\x1a\x45\xdf\xa3", "audio/webm"), (b"RIFF", "audio/wav"),
    (b"ID3", "audio/mpeg"), (b"OggS", "audio/ogg"), (b"fLaC", "audio/flac"),
]

_rate: dict[str, deque] = defaultdict(deque)
RATE_LIMIT_PER_MIN = 60


def _rate_limited(request: Request, bucket: str) -> bool:
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    q = _rate[f"{bucket}:{ip}"]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= RATE_LIMIT_PER_MIN:
        return True
    q.append(now)
    return False


def _audio_type(data: bytes) -> Optional[str]:
    for magic, media in _AUDIO_MAGIC:
        if data.startswith(magic):
            return media
    if len(data) > 8 and data[4:8] == b"ftyp":
        return "audio/mp4"
    if len(data) > 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        return "audio/mpeg"
    return None


@router.post("/api/v1/demo/voice-stt")
async def voice_stt(request: Request, file: UploadFile = File(...),
                    language: str = Form("en-IN")):
    started = time.perf_counter()
    if _rate_limited(request, "stt"):
        return _reject(429, "rate_limited")
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        return _reject(413, "audio_too_large")
    media = _audio_type(data)
    if not data or media is None:
        return _reject(422, "unsupported_audio_format")
    lang = language if language in LANGUAGES else "en-IN"
    ext = media.split("/")[1]
    try:
        result = await providers.transcribe(data, f"voice.{ext}", media, lang)
    except providers.ProviderUnavailable as exc:
        return JSONResponse(
            status_code=503,
            content={"fallback": "browser_web_speech", "reason": exc.reason},
            headers={"X-Voice-Provider": "none",
                     "X-Elapsed-Ms": str(round(
                         (time.perf_counter() - started) * 1000))})
    return JSONResponse(
        content=result,
        headers={"X-Voice-Provider": result["provider"],
                 "X-Elapsed-Ms": str(result["elapsed_ms"])})


class VoiceTts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=MAX_TTS_CHARS)
    language: str = "en-IN"
    speaker: Optional[str] = Field(default=None, max_length=64)


@router.post("/api/v1/demo/voice-tts")
async def voice_tts(req: VoiceTts, request: Request):
    started = time.perf_counter()
    if _rate_limited(request, "tts"):
        return _reject(429, "rate_limited")
    if not req.text.strip():
        return _reject(422, "empty_text")
    if _phi_text_found(req.text):
        return _reject(422, "phi_pattern_rejected")
    if _directive_found(req.text):
        return _reject(422, "directive_text_rejected")
    lang = req.language if req.language in LANGUAGES else "en-IN"
    try:
        result = await providers.synthesize(req.text.strip(), lang,
                                            req.speaker)
    except providers.ProviderUnavailable as exc:
        return JSONResponse(
            status_code=503,
            content={"fallback": "browser_web_speech", "reason": exc.reason},
            headers={"X-Voice-Provider": "none",
                     "X-Elapsed-Ms": str(round(
                         (time.perf_counter() - started) * 1000))})
    return Response(
        content=result["audio"], media_type=result["media_type"],
        headers={"X-Voice-Provider": result["provider"],
                 "X-Elapsed-Ms": str(result["elapsed_ms"]),
                 "X-Cache": "hit" if result["cache_hit"] else "miss",
                 "Cache-Control": "private, max-age=3600"})


@router.get("/api/v1/demo/voice-health")
async def voice_health():
    status = providers.provider_status()
    return {"status": "ok", **status,
            "stt_available": status.get("stt") is not None,
            "tts_available": status.get("tts") is not None,
            "timeouts_s": {"stt_total": providers.STT_TIMEOUT_S,
                           "sarvam_stt": providers.SARVAM_STT_TIMEOUT_S,
                           "groq_stt": providers.GROQ_STT_TIMEOUT_S,
                           "tts": providers.TTS_TIMEOUT_S},
            "disclaimer": DISCLAIMER}


_CHIP_QUESTIONS = [
    ("What are my current medicines?", "en-IN"),
    ("When and how long should I take them?", "en-IN"),
    ("Is this scanned medicine safe for me?", "en-IN"),
    ("నా ప్రస్తుత మందులు ఏమిటి?", "te-IN"),
    ("ఎప్పుడు ఎన్ని రోజులు వాడాలి?", "te-IN"),
    ("ఈ మందు వాడవచ్చా, ప్రమాదమా?", "te-IN"),
]


async def _chip_answers() -> list[tuple[str, str]]:
    """Actual spoken answers for the 6 chips (demo regimen/scan)."""
    regimen = _sanitised_regimen(
        [{"brand": r["brand"]} for r in _demo_schedule()])
    brands = [r["brand"] for r in regimen]
    evaluation = await _evaluate(
        brands, ["Zerodol-P"], {"egfr": 62, "potassium": 4.2})
    scan = {"brand": "Zerodol-P", "status": "CONFIRMED", "confirmed": True}
    answers = []
    for question, lang in _CHIP_QUESTIONS:
        intent, _ = classify_intent(question)
        ev = evaluation if intent == "CHECK_SCANNED_SAFETY" else None
        sc = scan if intent == "CHECK_SCANNED_SAFETY" else None
        answers.append((answer_query(question, lang, regimen, sc, ev)
                        ["spoken_text"], lang))
    return answers


@router.post("/api/v1/demo/voice-prewarm")
async def voice_prewarm():
    answers = await _chip_answers()
    result = await providers.prewarm_templates(answers)
    return {**result, "chip_answers": len(answers)}


@router.on_event("startup")
async def _voice_startup_prewarm():
    """Warm engine evaluation + chip-answer TTS cache in background."""
    async def _warm():
        try:
            answers = await _chip_answers()  # also warms evaluate/DDInter
            await providers.prewarm_templates(answers)
        except Exception:
            pass
    asyncio.create_task(_warm())
