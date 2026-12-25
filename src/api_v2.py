"""Sameeksha Avishkaar v2 demo API (Manikanta scope).

Public, synthetic-only, zero-login, offline-capable evaluation endpoint plus
honest health reporting.

Safety / honesty rules enforced here (docs/avishkaar-v2/EXECUTION.md):
- No PHI, no external LLM, no live RxNorm/openFDA lookup on the v2 path.
- Unknown salt/combo => UNASSESSED, never a silent "compatible/safe" result.
- No fabricated PRR/ROR/case counts in any fallback.
- Static alert counts are computed by the engine from loaded data; this
  module never hardcodes a count. When the real engine/DDInter store is not
  available, a clearly-badged deterministic fallback implements only
  mechanistic triad + lab-drift + duplication + UNASSESSED rules and says
  so in ``source``/``provenance``.
"""
from __future__ import annotations

import importlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (BaseModel, ConfigDict, Field, StrictInt,
                      field_validator, model_validator)

from src.escalation import contains_directive, contains_identifier
from src.rate_limit import rate_limited

try:  # config additions are in src/config.py (owned by this builder)
    from src.config import DDINTER_DB_PATH, ENGINE_VERSION
except Exception:  # pragma: no cover - config drift guard
    DDINTER_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "ddinter.db"
    ENGINE_VERSION = "2.0.0-avishkaar"

DISCLAIMER = (
    "Clinician/pharmacist decision support for a synthetic demo case only. "
    "Not a substitute for clinical judgment. Verify every alert against the "
    "patient's full record before acting. UNASSESSED means not in database "
    "— clinical judgment required, not evidence of safety."
)
UNASSESSED_BANNER = "UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)"
FALLBACK_VERSION = "fallback-rules-1"

router = APIRouter(tags=["sameeksha-v2-demo"])
logger = logging.getLogger(__name__)

# Body-size caps (reaudit-02 P1-3). Enforced in ASGI middleware BEFORE
# FastAPI/pydantic parse anything: declared content-length is checked
# first, then the stream is counted chunk-by-chunk and aborted past the
# cap (chunked/lying clients cannot stream unbounded into memory; the
# buffered replay is at most cap bytes).
MAX_DEMO_BODY_BYTES = 16_384
MAX_LOGIN_BODY_BYTES = 4_096
MAX_SIMULATE_BODY_BYTES = 16_384
MAX_UPLOAD_BODY_BYTES = 8_000_000   # multipart file + form overhead
MAX_SCAN_BODY_BYTES = 8_388_608 + 262_144  # 8 MB strip image + form fields
MAX_BASE64_BODY_BYTES = 8_000_000   # ~5 MB decoded image, base64-inflated
MAX_DEFAULT_BODY_BYTES = 1_000_000

_BODY_CAPS = (
    (("/api/v1/demo/evaluate", "/api/demo/evaluate",
      "/api/v1/demo/escalation-draft"), MAX_DEMO_BODY_BYTES),
    (("/api/v1/auth/login", "/api/auth/login"), MAX_LOGIN_BODY_BYTES),
    (("/api/v1/simulate", "/api/simulate"), MAX_SIMULATE_BODY_BYTES),
    (("/api/v1/demo/scan-strip", "/api/v1/demo/scan-lab-slip",
      "/api/v1/demo/parse-discharge-pdf"), MAX_SCAN_BODY_BYTES),
    (("/api/v1/demo/voice-stt",), 2 * 1024 * 1024 + 262_144),
    (("/api/v1/demo/voice-query", "/api/v1/demo/voice-tts"), MAX_DEMO_BODY_BYTES),
    (("/extract-timeline", "/scan-report"), MAX_UPLOAD_BODY_BYTES),
    (("/scan-base64", "/scan"), MAX_BASE64_BODY_BYTES),
)


def _body_cap_for(path: str) -> int:
    for suffixes, cap in _BODY_CAPS:
        if any(path == s or path.endswith(s) for s in suffixes):
            return cap
    return MAX_DEFAULT_BODY_BYTES


class BodySizeLimitMiddleware:
    """Pure-ASGI request-body cap; 413 before the app ever sees the body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        cap = _body_cap_for(scope.get("path", ""))
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}
        declared = headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > cap:
                    await self._reject(send, cap)
                    return
            except ValueError:
                await self._reject(send, cap)
                return
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"") or b""
            total += len(chunk)
            if total > cap:
                await self._reject(send, cap)
                return
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(send, cap: int) -> None:
        payload = json.dumps({
            "detail": f"request body too large (max {cap} bytes)",
            "status": "UNASSESSED",
            "disclaimer": DISCLAIMER,
        }).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(payload)).encode())]})
        await send({"type": "http.response.body", "body": payload})


def install_validation_handler(app) -> None:
    """422s must never echo submitted values (audit-02 P1-6) + body caps.

    FastAPI's default handler reflects rejected input (PHI-shaped fields
    included) into the response body, logs and proxies. Strip ``input``
    and ``url``; keep only loc/type/msg. Also installs the ASGI
    body-size middleware once (reaudit-02 P1-3) so both the main app
    and a bare-router app get the caps.
    """
    if not any(m.cls is BodySizeLimitMiddleware
               for m in getattr(app, "user_middleware", [])):
        app.add_middleware(BodySizeLimitMiddleware)

    @app.exception_handler(RequestValidationError)
    async def _sanitized_validation_handler(request: Request,
                                            exc: RequestValidationError):
        detail = [
            {"loc": [str(part) for part in err.get("loc", [])],
             "type": err.get("type", "validation_error"),
             "msg": err.get("msg", "invalid request")}
            for err in exc.errors()
        ]
        return JSONResponse(status_code=422, content={
            "detail": detail, "status": "UNASSESSED",
            "disclaimer": DISCLAIMER,
        })


# --------------------------------------------------------------------------
# Request contract
# --------------------------------------------------------------------------
class Labs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    egfr: Optional[float] = Field(default=None, ge=0, le=200)
    inr: Optional[float] = Field(default=None, ge=0, le=20)
    potassium: Optional[float] = Field(default=None, ge=0, le=10)
    age: Optional[float] = Field(default=None, ge=0, le=120)
    # StrictInt (peak audit fix P1-5): plain Optional[int] coerced
    # true->1 (read as LAB_FRESH!), "45"->45 and 45.0->45. Lab age
    # must arrive as a JSON integer; bool/string/float are 422.
    lab_age_days: Optional[StrictInt] = Field(default=None, ge=0, le=3650)

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            aliases = {
                "egfr_ml_min_1_73": "egfr",
                "egfr_ml_min": "egfr",
                "potassium_mmol_l": "potassium",
                "k": "potassium",
                "age_years": "age",
            }
            for src, dst in aliases.items():
                if src in data and dst not in data:
                    data[dst] = data.pop(src)
                elif src in data:
                    data.pop(src)
        return data


class DemoEvaluateRequest(BaseModel):
    """Synthetic demo regimen. Extra fields are rejected so patient
    identifiers cannot be smuggled into this public endpoint."""

    model_config = ConfigDict(extra="forbid")

    # Synthetic IDs only (audit-02 P1-6): no MRN/phone/free-text echo.
    case_id: Optional[str] = Field(
        default=None, max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
    baseline: list[str] = Field(default_factory=list, max_length=20)
    additions: list[str] = Field(default_factory=list, max_length=20)
    # Sandbox convenience: a flat drug list, assessed as an unreviewed regimen.
    drugs: list[str] = Field(default_factory=list, max_length=20)
    labs: Labs = Field(default_factory=Labs)
    baseline_reviewed: bool = True

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            for src, dst in (
                ("baseline_brands", "baseline"),
                ("added_brands", "additions"),
                ("added", "additions"),
            ):
                if src in data and dst not in data:
                    data[dst] = data.pop(src)
                elif src in data:
                    data.pop(src)
        return data

    @field_validator("baseline", "additions", "drugs")
    @classmethod
    def _clean_names(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            if not isinstance(value, str):
                raise ValueError("drug names must be strings")
            name = " ".join(value.strip().split())
            if not name:
                raise ValueError("drug names must not be empty")
            if len(name) > 80:
                raise ValueError("drug name too long")
            cleaned.append(name)
        return cleaned

    @field_validator("case_id")
    @classmethod
    def _synthetic_case_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        lowered = value.lower()
        if lowered.startswith(("mrn", "uhid", "phone", "mobile")):
            raise ValueError("case_id must be a synthetic demo id")
        if value.isdigit() and len(value) >= 7:
            raise ValueError("case_id must be a synthetic demo id")
        return value

    @model_validator(mode="after")
    def _require_something(self) -> "DemoEvaluateRequest":
        if not (self.baseline or self.additions or self.drugs):
            raise ValueError("provide baseline, additions, or drugs")
        # Total cap, not just per-list (reaudit-02 P1-3): 20+20+20 names
        # was 60 salts of pairwise work from one public request.
        if len(self.baseline) + len(self.additions) + len(self.drugs) > 24:
            raise ValueError("too many drug names (max 24 total)")
        return self


# --------------------------------------------------------------------------
# Component status (honest: missing components say so)
# --------------------------------------------------------------------------
def _engine_status() -> dict[str, Any]:
    try:
        module = importlib.import_module("src.engine")
        fn = getattr(module, "evaluate_regimen", None)
        if fn is None:
            return {"loaded": False, "version": None, "detail": "src.engine has no evaluate_regimen"}
        version = getattr(module, "ENGINE_VERSION", None) or getattr(module, "__version__", None)
        return {"loaded": True, "version": version or ENGINE_VERSION, "detail": "contract evaluate_regimen importable"}
    except Exception as exc:  # engine builder lands in parallel
        return {"loaded": False, "version": None, "detail": f"engine unavailable ({type(exc).__name__})"}


_STORE_SINGLETON: dict[str, Any] = {}


def _ddinter_status() -> dict[str, Any]:
    """Public health view: counts + licence only.

    No absolute paths, no full provenance rows (URLs/SHA-256/notes stay
    in the repo/DB, audit-02 P2). Store instance is cached so health
    does not re-open/re-scan per call.
    """
    path = Path(DDINTER_DB_PATH)
    status: dict[str, Any] = {
        "loaded": False, "rows": None, "unique_pairs": None,
        "levels": None, "licence": None, "provenance_files": None,
        "detail": "ddinter.db not present; run scripts/build_ddinter_db.py",
    }
    try:
        store_mod = importlib.import_module("src.ddinter.store")
        key = str(path)
        store = _STORE_SINGLETON.get(key)
        if store is None:
            store = store_mod.DDInterStore(db_path=path)
            _STORE_SINGLETON[key] = store
        stats = store.stats() or {}
        rows = stats.get("rows") or None
        prov = stats.get("provenance") or []
        licences = sorted({p.get("licence") for p in prov if p.get("licence")})
        status.update(
            loaded=bool(rows), rows=rows,
            unique_pairs=stats.get("unique_pairs") or None,
            levels=stats.get("levels") or None,
            licence=", ".join(licences) if licences else None,
            provenance_files=len(prov) if prov else None,
            detail=("DDInterStore.stats() (cached)" if rows
                    else "DDInterStore present but empty/unbuilt"),
        )
        if stats.get("db_error"):
            status["detail"] = "ddinter.db unreadable; rebuild required"
        return status
    except Exception as exc:
        status["detail"] = f"ddinter unavailable ({type(exc).__name__})"
        return status


@router.get("/health")
@router.get("/api/v1/health")
@router.get("/api/health")
def health_v2() -> dict[str, Any]:
    engine = _engine_status()
    ddinter = _ddinter_status()
    ready = bool(engine["loaded"] and ddinter["loaded"])
    return {
        # Monitors key on status: degraded evidence layer must read
        # degraded, not healthy (audit-02 P1-7).
        "status": "healthy" if ready else "degraded",
        "readiness": "ready" if ready else "degraded",
        "service": "Sameeksha Pharmacovigilance API",
        "engine_version": engine["version"] or ENGINE_VERSION,
        "components": {
            "engine": engine,
            "ddinter": ddinter,
            "demo_fallback": {
                "loaded": True,
                "version": FALLBACK_VERSION,
                "detail": "deterministic triad/lab/UNASSESSED rules; no fabricated statistics",
            },
            "openfda_signals": _openfda_status(),
        },
        # Legacy field kept for contract compatibility; the old 16-row FAERS
        # table is quarantined and its stats are not presented as evidence.
        "faers_database": {
            "status": "legacy_quarantined",
            "detail": "v2 demo path does not read the legacy FAERS table",
        },
        "demo_endpoint": "/api/v1/demo/evaluate",
        "disclaimer": DISCLAIMER,
    }


# --------------------------------------------------------------------------
# Deterministic fallback (triad / lab / duplication / UNASSESSED only)
# Demo-seed brands from the plan only; Manasa's indian_fdc_map.json and the
# real engine replace this. No pairwise DDInter claim is made here.
# --------------------------------------------------------------------------
# brand/salt -> [(salt, dose_mg_or_None, class_tag)]
_SEED: dict[str, list[tuple[str, Optional[float], str]]] = {
    "telma-h": [("telmisartan", 40, "ARB"), ("hydrochlorothiazide", 12.5, "thiazide_diuretic")],
    "telma h": [("telmisartan", 40, "ARB"), ("hydrochlorothiazide", 12.5, "thiazide_diuretic")],
    "glycomet-gp 1": [("metformin", 500, "biguanide"), ("glimepiride", 1, "sulfonylurea")],
    "glycomet-gp": [("metformin", 500, "biguanide"), ("glimepiride", 1, "sulfonylurea")],
    "atorva 20": [("atorvastatin", 20, "statin")],
    "atorva": [("atorvastatin", None, "statin")],
    "ecosprin 75": [("aspirin", 75, "antiplatelet")],
    "ecosprin": [("aspirin", None, "antiplatelet")],
    "zerodol-p": [("aceclofenac", 100, "NSAID"), ("paracetamol", 325, "analgesic_antipyretic")],
    "zerodol p": [("aceclofenac", 100, "NSAID"), ("paracetamol", 325, "analgesic_antipyretic")],
    "combiflam": [("ibuprofen", 400, "NSAID"), ("paracetamol", 325, "analgesic_antipyretic")],
    "dolo-650": [("paracetamol", 650, "analgesic_antipyretic")],
    "dolo 650": [("paracetamol", 650, "analgesic_antipyretic")],
    "meftal-spas": [("mefenamic acid", None, "NSAID"), ("dicyclomine", None, "anticholinergic")],
    "acitrom": [("acenocoumarol", None, "coumarin_VKA")],
    "voveran": [("diclofenac", None, "NSAID")],
}
_SALTS: dict[str, tuple[str, str]] = {
    "telmisartan": ("telmisartan", "ARB"),
    "hydrochlorothiazide": ("hydrochlorothiazide", "thiazide_diuretic"),
    "hctz": ("hydrochlorothiazide", "thiazide_diuretic"),
    "metformin": ("metformin", "biguanide"),
    "glimepiride": ("glimepiride", "sulfonylurea"),
    "atorvastatin": ("atorvastatin", "statin"),
    "aspirin": ("aspirin", "antiplatelet"),
    "acetylsalicylic acid": ("aspirin", "antiplatelet"),
    "aceclofenac": ("aceclofenac", "NSAID"),
    "paracetamol": ("paracetamol", "analgesic_antipyretic"),
    "acetaminophen": ("paracetamol", "analgesic_antipyretic"),
    "ibuprofen": ("ibuprofen", "NSAID"),
    "diclofenac": ("diclofenac", "NSAID"),
    "mefenamic acid": ("mefenamic acid", "NSAID"),
    "dicyclomine": ("dicyclomine", "anticholinergic"),
    "lisinopril": ("lisinopril", "ACE_inhibitor"),
    "digoxin": ("digoxin", "cardiac_glycoside"),
    "amiodarone": ("amiodarone", "antiarrhythmic"),
    "acenocoumarol": ("acenocoumarol", "coumarin_VKA"),
    "warfarin": ("warfarin", "coumarin_VKA"),
}
_NSAIDS = {"aceclofenac", "ibuprofen", "diclofenac", "mefenamic acid"}
_RAAS = {"telmisartan", "lisinopril"}


def _resolve(names: list[str], origin: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    salts: list[dict[str, Any]] = []
    unassessed: list[dict[str, Any]] = []
    for name in names:
        key = name.strip().lower()
        if key in _SEED:
            for salt, dose, cls in _SEED[key]:
                salts.append({"name": salt, "inn": salt, "dose_mg": dose,
                              "class": cls, "source_brand": name, "origin": origin})
        elif key in _SALTS:
            salt, cls = _SALTS[key]
            salts.append({"name": salt, "inn": salt, "dose_mg": None,
                          "class": cls, "source_brand": name, "origin": origin})
        else:
            unassessed.append({"input": name, "origin": origin, "status": "UNASSESSED",
                               "banner": UNASSESSED_BANNER})
    return salts, unassessed


def _card(card_id: str, title: str, severity: str, mechanism: str,
          action: str, lab: Optional[str]) -> dict[str, Any]:
    return {
        "id": card_id, "title": title, "severity": severity,
        "mechanism": mechanism,
        "action": action,  # clinician-facing "consider/review" register
        "safer_alternative_or_cap": action,
        "lab_to_order": lab,
        "provenance": [{"type": "MECHANISTIC_CLASS_RULE",
                        "detail": "deterministic fallback rule; DDInter pairwise severity not assessed here"}],
    }


def _fallback_lab_freshness(labs: dict[str, Any]) -> dict[str, Any]:
    """Honest lab_freshness for the degraded fallback (peak audit fix
    P1-2): the key is ALWAYS present so consumers never silently skip
    freshness. The fallback does not resolve salts reliably enough to
    judge stale-sensitive membership from input strings, so when a
    lab age was supplied it says freshness was NOT assessed rather
    than guessing fresh/stale."""
    lab_age_days = labs.get("lab_age_days")
    if lab_age_days is None:
        return {
            "status": "LAB_AGE_NOT_SUPPLIED", "lab_age_days": None,
            "threshold_days": 30, "affected_salts": [],
            "affected_baseline_salts": [], "affected_addition_salts": [],
            "message": ("Lab age not supplied; freshness not assessed "
                        "and no freshness clearance is claimed."),
            "provenance": "fallback_lab_freshness_not_assessed",
        }
    return {
        "status": "LAB_FRESHNESS_NOT_ASSESSED_FALLBACK",
        "lab_age_days": lab_age_days,
        "threshold_days": 30, "affected_salts": [],
        "affected_baseline_salts": [], "affected_addition_salts": [],
        "message": ("Lab freshness not assessed in degraded fallback; "
                    "clinician to verify lab recency."),
        "provenance": "fallback_lab_freshness_not_assessed",
    }


def _fallback_evaluate(baseline: list[str], additions: list[str],
                       labs: dict[str, Any], baseline_reviewed: bool,
                       reason: str) -> dict[str, Any]:
    base_salts, unassessed = _resolve(baseline, "baseline")
    add_salts, add_unassessed = _resolve(additions, "addition")
    unassessed += add_unassessed
    all_salts = base_salts + add_salts
    names = {s["name"] for s in all_salts}
    # A rule fires as "new" if its trigger is in additions, or the regimen
    # was not a reviewed baseline (sandbox). Reviewed baseline pairs are
    # never silently claimed assessed by this fallback.
    trigger_names = {s["name"] for s in add_salts} if baseline_reviewed else names

    grouped: list[dict[str, Any]] = []
    lab_alerts: list[dict[str, Any]] = []
    duplication: list[dict[str, Any]] = []

    nsaid_new = sorted(trigger_names & _NSAIDS)
    if nsaid_new and (names & _RAAS) and "hydrochlorothiazide" in names:
        grouped.append(_card(
            "triple_whammy_aki", "Triple Whammy — acute kidney injury risk", "major",
            "RAAS blocker + thiazide diuretic + NSAID reduces renal perfusion "
            "from three directions.",
            "For clinician review: consider avoiding the oral NSAID; consider "
            "paracetamol within a patient-specific cap or topical therapy for "
            "localised pain.",
            "Consider serum creatinine and potassium in ~3-7 days if exposure continues."))
    if nsaid_new and "aspirin" in names:
        extra = (" Ibuprofen can also interfere with aspirin's antiplatelet "
                 "effect; timing separation is unreliable with enteric-coated aspirin."
                 if "ibuprofen" in nsaid_new else "")
        grouped.append(_card(
            "gi_bleed_aspirin_nsaid", "GI bleed risk — aspirin + NSAID", "major",
            "Antiplatelet aspirin plus an NSAID increases gastrointestinal "
            "bleeding risk." + extra,
            "For clinician review: consider avoiding the oral NSAID; if a "
            "clinician judges it unavoidable, consider gastroprotection and "
            "bleeding-risk review.",
            "Consider haemoglobin review if bleeding symptoms or high GI risk."))

    para = [s for s in all_salts if s["name"] == "paracetamol"]
    if len({s["source_brand"].lower() for s in para}) > 1:
        per_dose = sum(s["dose_mg"] or 0 for s in para)
        duplication.append({
            "id": "paracetamol_duplication", "salt": "paracetamol",
            "severity": "major",
            "sources": [{"brand": s["source_brand"], "dose_mg": s["dose_mg"]} for s in para],
            "total_mg_per_administration_if_taken_together": per_dose or None,
            "detail": "Hidden paracetamol duplication across brands. Daily total "
                      "depends on dosing frequency, which was not supplied; "
                      "apply a patient-specific daily cap across all sources.",
            "provenance": [{"type": "MECHANISTIC_CLASS_RULE",
                            "detail": "cumulative-salt duplication detector (fallback)"}],
        })

    egfr = labs.get("egfr")
    if egfr is not None and "metformin" in names:
        if egfr < 30:
            lab_alerts.append(_card(
                "metformin_egfr_red", "Metformin — eGFR below 30", "major",
                "Metformin accumulation and lactic-acidosis risk rise sharply "
                "below eGFR 30 mL/min/1.73m2. If supplied as Glycomet-GP, the "
                "FDC cannot be half-stopped: glimepiride is withdrawn too and "
                "itself carries hypoglycaemia risk at low eGFR.",
                "For clinician review: consider holding metformin-containing "
                "therapy and a renal-safer diabetes plan (e.g. clinician-"
                "considered linagliptin) with glucose monitoring.",
                "Consider repeat eGFR, bicarbonate/lactate if unwell, and glucose review."))
        elif egfr < 45:
            lab_alerts.append(_card(
                "metformin_egfr_amber", "Metformin — eGFR 30-44", "moderate",
                "Metformin needs dose review and closer monitoring at eGFR 30-44.",
                "For clinician review: consider dose review and sick-day guidance.",
                "Consider more frequent eGFR monitoring."))
    if egfr is not None and egfr < 30 and "hydrochlorothiazide" in names:
        lab_alerts.append(_card(
            "hctz_low_egfr", "Hydrochlorothiazide — low eGFR", "moderate",
            "Thiazide diuretic efficacy is likely reduced below eGFR 30.",
            "For clinician review: review diuretic choice, BP, potassium and creatinine.",
            "Consider BP, potassium and creatinine review."))
    potassium = labs.get("potassium")
    if potassium is not None and potassium >= 5.5 and (names & _RAAS):
        lab_alerts.append(_card(
            "hyperkalaemia_raas", "Potassium high with RAAS blocker", "major",
            "RAAS blockade can raise potassium; a value >=5.5 mmol/L needs review.",
            "For clinician review: confirm the result and review RAAS/diuretic therapy.",
            "Consider repeat potassium, creatinine and ECG per local protocol."))
    inr = labs.get("inr")
    anticoagulant = bool(names & {"acenocoumarol", "warfarin"})
    if inr is not None and anticoagulant and inr > 4.0:
        lab_alerts.append(_card(
            "inr_high", "INR above 4 on coumarin anticoagulant", "major",
            "Supratherapeutic INR increases bleeding risk.",
            "For clinician review: assess bleeding and review anticoagulant dosing.",
            "Consider repeat INR and haemoglobin if bleeding is suspected."))

    # Pairwise DDInter severity is NOT assessed by the fallback: say so
    # instead of returning a silent zero / false-clean baseline.
    unassessed.append({
        "input": "pairwise DDInter severity", "origin": "coverage",
        "status": "UNASSESSED", "banner": UNASSESSED_BANNER,
        "detail": "Real engine/DDInter store unavailable; only triad, lab and "
                  "duplication rules were assessed.",
    })

    return {
        "salts": all_salts,
        "static_alerts": [],
        # Pairwise severity was not assessed: no numeric zero to render.
        "static_alert_count": None,
        "grouped_cards": grouped,
        "collapsed_baseline": [],
        "duplication_alerts": duplication,
        "lab_alerts": lab_alerts,
        "lab_freshness": _fallback_lab_freshness(labs),
        "unassessed": unassessed,
        "disclaimer": DISCLAIMER,
        "provenance": {
            "source": "backend_fallback",
            "fallback_reason": reason,
            "fallback_version": FALLBACK_VERSION,
            "static_pairwise": "not_assessed_in_fallback",
            "baseline_reviewed": baseline_reviewed,
            "inr_applicable": anticoagulant if inr is not None else None,
            "external_calls": "none",
        },
        "counts_are_computed": False,
    }


# --------------------------------------------------------------------------
# openFDA provenance wiring (audit-02 P1-3)
# Pre-cached pairwise Omega legs from data/openfda_signals.json, attached
# to grouped cards honestly: negative Omega_025 = non-signal, stated as
# such, never an Omega claim and never evidence of safety.
# --------------------------------------------------------------------------
_OPENFDA_CACHE: dict[str, Any] = {}


def _openfda_document() -> Optional[dict[str, Any]]:
    path = Path(__file__).resolve().parent.parent / "data" / "openfda_signals.json"
    try:
        version = (path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return None
    if _OPENFDA_CACHE.get("version") == version:
        return _OPENFDA_CACHE.get("doc")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _OPENFDA_CACHE.update(version=version, doc=doc)
    return doc


def _openfda_status() -> dict[str, Any]:
    doc = _openfda_document()
    if not doc:
        return {"loaded": False, "detail": "openfda_signals.json not present"}
    legs = doc.get("omega_legs") or []
    return {
        "loaded": True,
        "generated_at": doc.get("generated_at"),
        "omega_legs": len(legs),
        "omega_signal_legs": sum(1 for leg in legs if leg.get("omega_signal")),
        "detail": "pre-cached openFDA pairwise Omega legs; reporting "
                  "disproportionality only, not incidence or causality",
    }


# Card id/syndrome -> omega leg ids. Exact-molecule ibuprofen/warfarin
# legs are added only when that salt is actually in the regimen.
_CARD_OMEGA_LEGS = {
    "triple_whammy_aki": ["triple_whammy_arb_leg", "triple_whammy_diuretic_leg"],
    "gi_bleed": ["aspirin_nsaid_gi_haemorrhage"],
    "gi_bleed_aspirin_nsaid": ["aspirin_nsaid_gi_haemorrhage"],
    "triple_bleed": ["aspirin_nsaid_gi_haemorrhage",
                     "warfarin_nsaid_gi_haemorrhage"],
    "bleed_antithrombotic": ["warfarin_aspirin_gi_haemorrhage"],
    "digoxin_toxicity": ["digoxin_amiodarone_bradycardia",
                         "digoxin_amiodarone_drug_interaction"],
}


def _attach_openfda(result: dict[str, Any]) -> None:
    doc = _openfda_document()
    if not doc:
        if isinstance(result.get("provenance"), dict):
            result["provenance"]["openfda"] = {
                "loaded": False,
                "detail": "openfda_signals.json not present; no Omega claim made",
            }
        return
    legs_by_id = {leg.get("id"): leg for leg in doc.get("omega_legs") or []}
    salt_names = {
        str(salt.get("name") or salt.get("inn") or "").lower()
        for salt in result.get("salts") or [] if isinstance(salt, dict)
    }
    attached: list[str] = []
    for card in result.get("grouped_cards") or []:
        if not isinstance(card, dict):
            continue
        leg_ids = list(_CARD_OMEGA_LEGS.get(
            str(card.get("id") or card.get("syndrome") or ""), []))
        card_key = str(card.get("id") or card.get("syndrome") or "")
        if card_key == "triple_whammy_aki" and "ibuprofen" in salt_names:
            leg_ids += ["telmisartan_ibuprofen_aki",
                        "hydrochlorothiazide_ibuprofen_aki"]
        if card_key in ("gi_bleed", "gi_bleed_aspirin_nsaid", "triple_bleed") \
                and "ibuprofen" in salt_names:
            leg_ids.append("aspirin_ibuprofen_gi_haemorrhage")
        if card_key == "triple_bleed" and "warfarin" not in salt_names:
            leg_ids = [i for i in leg_ids
                       if i != "warfarin_nsaid_gi_haemorrhage"]
        provenance = card.setdefault("provenance", [])
        if not isinstance(provenance, list):
            continue
        for leg_id in leg_ids:
            leg = legs_by_id.get(leg_id)
            if not leg or any(
                    isinstance(p, dict) and p.get("leg_id") == leg_id
                    for p in provenance):
                continue
            signal = bool(leg.get("omega_signal"))
            provenance.append({
                "type": "OPENFDA_OMEGA_LEG",
                "leg_id": leg_id,
                "event_pt": leg.get("event_pt"),
                "omega": leg.get("omega"),
                "omega_025": leg.get("omega_025"),
                "omega_signal": signal,
                "class_proxy_involved": bool(leg.get("class_proxy_involved")),
                "interpretation": (
                    "Omega_025 > 0: FAERS reporting-disproportionality "
                    "corroboration only (2-drug+event leg); not incidence, "
                    "risk, or causality. Triad severity itself is a "
                    "mechanistic/DDInter claim, not an Omega claim."
                    if signal else
                    "Omega_025 <= 0: NO Omega signal in FAERS reporting for "
                    "this leg. No Omega claim is made; this does not negate "
                    "DDInter/mechanistic severity and is not evidence of "
                    "safety."),
                "context": leg.get("context"),
                "disclaimer": leg.get("disclaimer") or doc.get("disclaimer"),
            })
            attached.append(leg_id)
    if isinstance(result.get("provenance"), dict):
        result["provenance"]["openfda"] = {
            "loaded": True,
            "source": doc.get("source"),
            "generated_at": doc.get("generated_at"),
            "faers_total_reports": doc.get("faers_total_reports"),
            "legs_attached": attached,
            "detail": "pairwise 2-drug+event Omega legs only; negative "
                      "Omega_025 legs are badged non-signal on their cards",
            "disclaimer": doc.get("disclaimer"),
        }


# --------------------------------------------------------------------------
# Evaluate endpoint
# --------------------------------------------------------------------------
@router.post("/api/v1/demo/evaluate")
@router.post("/api/demo/evaluate")
def demo_evaluate(req: DemoEvaluateRequest) -> dict[str, Any]:
    started = time.perf_counter()
    baseline = list(req.baseline)
    additions = list(req.additions)
    baseline_reviewed = req.baseline_reviewed
    if req.drugs:  # sandbox flat list: unreviewed regimen, nothing collapsed
        baseline = baseline + req.drugs
        baseline_reviewed = False
    labs = {
        "egfr": req.labs.egfr, "inr": req.labs.inr,
        "potassium": req.labs.potassium, "age": req.labs.age,
        "lab_age_days": req.labs.lab_age_days,
    }

    result: Optional[dict[str, Any]] = None
    source = "backend_engine"
    try:
        module = importlib.import_module("src.engine")
        evaluate = getattr(module, "evaluate_regimen")
        raw = evaluate(baseline, additions, labs, baseline_reviewed=baseline_reviewed)
        if not isinstance(raw, dict):
            raise TypeError("evaluate_regimen did not return a dict")
        result = dict(raw)
    except Exception as exc:
        source = "backend_fallback"
        result = _fallback_evaluate(
            baseline, additions, labs, baseline_reviewed,
            reason=f"engine unavailable ({type(exc).__name__})")

    # Normalise contract keys without inventing clinical content.
    result.setdefault("salts", [])
    result.setdefault("static_alerts", [])
    if "static_alert_count" not in result:
        result["static_alert_count"] = len(result["static_alerts"])
    for key in ("grouped_cards", "collapsed_baseline", "duplication_alerts",
                "lab_alerts", "unassessed"):
        result.setdefault(key, [])
    # lab_freshness key always present, every path (P1-2): engine
    # supplies it; fallback supplies the not-assessed form; this
    # setdefault covers any path that somehow lacks it.
    result.setdefault("lab_freshness", _fallback_lab_freshness(labs))
    result.setdefault("provenance", {})
    if isinstance(result["provenance"], dict):
        result["provenance"].setdefault("external_calls", "none")
    # Fallback pairwise counts are NOT computed (null count); only the
    # real engine earns counts_are_computed=True.
    if source == "backend_fallback":
        result["counts_are_computed"] = False
        result["static_alert_count"] = None
    else:
        result.setdefault("counts_are_computed", True)
    _attach_openfda(result)
    result["disclaimer"] = result.get("disclaimer") or DISCLAIMER
    result["source"] = source
    result["engine_version"] = ENGINE_VERSION
    result["case_id"] = req.case_id
    result["synthetic_only"] = True

    # Degraded evidence layer must be prominent, not buried in
    # provenance (reaudit-02 P1-5c): top-level degraded flag +
    # evidence_status + warning whenever DDInter was unavailable or the
    # deterministic fallback ran. Counts from overlay/rules in that
    # state are labelled degraded, never presented as full DDInter.
    provenance = result.get("provenance") if isinstance(
        result.get("provenance"), dict) else {}
    coverage = result.get("coverage") if isinstance(
        result.get("coverage"), dict) else {}
    ddinter_available = provenance.get(
        "ddinter_available", coverage.get("ddinter_available"))
    degraded = source == "backend_fallback" or ddinter_available is False
    result["degraded"] = degraded
    result["evidence_status"] = (
        "DEGRADED_DDINTER_UNAVAILABLE" if degraded else "FULL")
    if degraded:
        result["degraded_warning"] = (
            "DEGRADED: DDInter evidence layer unavailable — results come "
            "from curated overlay/mechanistic rules only and pairwise "
            "coverage is incomplete. Do not present counts as full "
            "DDInter assessment.")
        if isinstance(result.get("provenance"), dict):
            result["provenance"]["degraded"] = True
            result["provenance"]["ddinter_available"] = False

    # Status must never mask a graded alert (reaudit-02 P1-2). Honour
    # the engine's overall_status and count unreviewed static alerts
    # (delta pairs, never-collapsed baseline, sandbox/unreviewed pairs,
    # or static alerts not accounted for by collapsed_baseline) as
    # action-required — metformin+lisinopril Moderate in the sandbox
    # previously read NO_NEW_ALERTS_ASSESSED over a graded pair.
    static_alerts = [a for a in result["static_alerts"] if isinstance(a, dict)]
    collapsed_pairs = {
        tuple(sorted(str(x) for x in (c.get("pair") or [])))
        for c in result["collapsed_baseline"] if isinstance(c, dict)
    }
    unreviewed_static = [
        a for a in static_alerts
        if a.get("is_delta")
        or tuple(sorted(str(x) for x in (a.get("pair") or [])))
        not in collapsed_pairs
    ]
    result.setdefault("baseline_alerts_not_collapsed", [])
    action_required = bool(
        result["grouped_cards"] or result["lab_alerts"]
        or result["duplication_alerts"]
        or result["baseline_alerts_not_collapsed"]
        or unreviewed_static
        or result.get("overall_status") == "ACTION_REQUIRED"
    )
    if action_required:
        # Action cards/alerts must not be masked by coverage gaps;
        # unassessed entries remain listed alongside.
        result["status"] = "ACTION_REQUIRED"
    elif result["unassessed"] or result.get("overall_status") in (
            "UNASSESSED_PRESENT", "UNASSESSED"):
        result["status"] = "UNASSESSED"
    else:
        # Assessed, every static alert collapsed as reviewed baseline,
        # nothing new fired. Deliberately never "safe/compatible".
        result["status"] = "NO_NEW_ALERTS_ASSESSED"
    result["evaluated_in_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return result


# --------------------------------------------------------------------------
# Escalation draft endpoint (WP4): ward-hierarchy sign-off note.
# Blueprint allowed this endpoint OR an include_signoff_draft flag on
# /evaluate; endpoint only, so the evaluate contract is untouched.
# --------------------------------------------------------------------------
_SCANNED_TIERS = {
    "auto_accept", "verify", "unassessed",
    "TOPICAL_NOT_SYSTEMIC", "UNASSESSED",
}


class ScannedCandidate(BaseModel):
    """One pharmacist-scanned outside strip. Extra fields (patient
    identifiers included) are rejected, exactly like /evaluate."""

    model_config = ConfigDict(extra="forbid")

    brand: str = Field(min_length=1, max_length=80)
    tier: str = Field(min_length=1, max_length=32)

    @field_validator("brand")
    @classmethod
    def _clean_brand(cls, value: str) -> str:
        brand = " ".join(value.strip().split())
        if not brand:
            raise ValueError("brand must not be empty")
        # Audit P0-2 (escalation endpoint only), extended audit #2,
        # pre-merge audit P1-3: a scanned brand is echoed into the
        # sign-off draft, so identifiers (labelled name, DOB, PAN,
        # Aadhaar, phone-like digit runs, email tokens, labelled
        # hospital IDs) and directive phrases (including
        # halt/cease/avoid and spaced-letter forms) are rejected,
        # never recorded. Single source of truth:
        # src/escalation.py contains_identifier/contains_directive,
        # shared with the draft redactor. Word boundaries keep
        # legitimate brands ("Stopain", "Starten", "Pan 40") valid.
        # The error message never echoes the submitted value.
        if contains_identifier(brand):
            raise ValueError(
                "brand must be a medicine name only; identifiers "
                "must not be entered")
        if contains_directive(brand):
            raise ValueError(
                "brand must be a medicine name only; directives "
                "must not be entered")
        return brand

    @field_validator("tier")
    @classmethod
    def _known_tier(cls, value: str) -> str:
        tier = value.strip()
        if tier not in _SCANNED_TIERS:
            raise ValueError("unknown scanned-candidate tier")
        return tier


class EscalationDraftRequest(DemoEvaluateRequest):
    """Same synthetic regimen contract as /evaluate (extra=forbid PHI
    rejection inherited) plus the optional scanned-strip intake record.
    Scanned candidates are recorded in the draft, not re-evaluated;
    confirmed additions belong in ``additions``.

    Pre-merge audit P1-3: free-text baseline/additions/drugs are
    echoed into the printable draft, so they get exactly the
    scanned-brand identifier/directive screening (422, never echoed)
    instead of the length-only check /evaluate uses. The draft
    redactor in src/escalation.py is the second layer for direct
    library use."""

    scanned_candidates: Optional[list[ScannedCandidate]] = Field(
        default=None, max_length=20)

    @field_validator("baseline", "additions", "drugs")
    @classmethod
    def _screen_free_text(cls, values: list[str]) -> list[str]:
        for value in values:
            if contains_identifier(value):
                raise ValueError(
                    "medicine names only; identifiers must not be "
                    "entered")
            if contains_directive(value):
                raise ValueError(
                    "medicine names only; directives must not be "
                    "entered")
        return values


# Concurrency cap (pre-merge audit P1-2): evaluation + draft render
# is cheap, but the endpoint is unauthenticated; excess concurrent
# work is rejected immediately rather than queued in the threadpool.
_escalation_semaphore = threading.BoundedSemaphore(4)


@router.post("/api/v1/demo/escalation-draft")
def demo_escalation_draft(req: EscalationDraftRequest, request: Request):
    from src.escalation import build_escalation_draft

    if rate_limited(request, "escalation-draft"):
        return JSONResponse(status_code=429, content={
            "status": "RATE_LIMITED",
            "detail": "too many escalation-draft requests from this "
                      "address; retry after a minute",
            "disclaimer": DISCLAIMER,
            "synthetic_only": True,
        })
    if not _escalation_semaphore.acquire(blocking=False):
        return JSONResponse(status_code=503, content={
            "status": "SERVER_BUSY",
            "detail": "escalation-draft is at its concurrency cap; "
                      "retry shortly",
            "disclaimer": DISCLAIMER,
            "synthetic_only": True,
        })
    try:
        evaluation = demo_evaluate(DemoEvaluateRequest(
            case_id=req.case_id, baseline=req.baseline,
            additions=req.additions, drugs=req.drugs, labs=req.labs,
            baseline_reviewed=req.baseline_reviewed))
        draft = build_escalation_draft(
            evaluation,
            baseline=list(req.baseline) + list(req.drugs),
            additions=list(req.additions),
            scanned=([c.model_dump() for c in req.scanned_candidates]
                     if req.scanned_candidates is not None else None))
    finally:
        _escalation_semaphore.release()
    return {
        "draft": draft,
        "evaluation_status": evaluation.get("status"),
        "disclaimer": draft["disclaimer"],
        "synthetic_only": True,
    }


# openFDA FAERS signal lookup (Level 1, signal-only). Deliberately a
# SEPARATE endpoint: evaluate never blocks on a live external call, so
# the demo golden path stays fast and offline-safe. The signal never
# changes the DDInter grade; failure returns status "unavailable".
@router.get("/api/v1/demo/faers-signal")
@router.get("/api/demo/faers-signal")
def demo_faers_signal(drug_a: str, drug_b: str, request: Request):
    if rate_limited(request, "faers-signal"):
        return JSONResponse(status_code=429, content={
            "status": "RATE_LIMITED",
            "detail": "too many faers-signal requests from this "
                      "address; retry after a minute",
            "disclaimer": DISCLAIMER,
            "synthetic_only": True,
        })
    from src.faers.api_lookup import faers_signal

    return {
        "faers_signal": faers_signal(drug_a, drug_b),
        "disclaimer": DISCLAIMER,
        "synthetic_only": True,
    }


# Strip-scan OCR endpoints (src/api_ocr.py): POST /api/v1/demo/scan-strip,
# GET /api/v1/demo/scan-health. Mounted defensively — if the OCR module
# cannot import, the evaluate/health surface must keep working and the
# scan routes simply do not exist (never a fabricated scan).
try:
    from src.api_ocr import router as _ocr_router
    from src.api_ocr import start_warmup_background as _ocr_warmup

    router.include_router(_ocr_router)

    @router.on_event("startup")
    def _start_ocr_warmup() -> None:
        # Preload OCR models + matcher index + cached lexicon stats in a
        # background thread so the first judge scan is warm and
        # scan-health can honestly report warming/ready/degraded.
        # SAMEEKSHA_OCR_WARMUP=0 disables (tests).
        _ocr_warmup()
except Exception:  # pragma: no cover - OCR surface is optional at import
    # Never swallow this silently: a missing dependency otherwise looks
    # like mysterious 404s in the hall instead of a startup error.
    logger.exception("OCR router failed to mount; /demo/scan-* unavailable")

# Hybrid voice endpoints (src/api_voice.py). Defensive mount like OCR.
try:
    from src.api_voice import router as _voice_router

    router.include_router(_voice_router)
except Exception:  # pragma: no cover - voice surface optional at import
    logger.exception("Voice router failed to mount; /demo/voice-* unavailable")
