"""Provenance-logged openFDA (FAERS) disproportionality signals for Sameeksha v2.

Scope / honesty contract (docs/avishkaar-v2/EXECUTION.md, audit 02):
- Totals-only openFDA queries (``limit=1``, read ``meta.results.total``;
  HTTP 404 means zero matches). No report-level data is fetched.
- Pairwise PRR/ROR/chi2-Yates/Evans from a 2x2 table derived from marginals.
- Omega shrinkage is a **2-drug + 1-event** measure (Noren et al. 2008,
  doi:10.1002/sim.3247). There is no 3-drug Omega claim anywhere in this
  module: a triad (e.g. Triple Whammy) is corroborated by its pairwise
  Omega *legs* plus a mechanistic class-triad rule owned elsewhere.
- Every stored signal carries its query URLs (API key never stored),
  ``fetched_at`` timestamps, the raw counts (a/b/c/d or the 8 cells) and
  the FAERS total N, so any number can be re-derived by hand.
- Reporting disproportionality is not risk, incidence, or causality.
  FAERS is voluntary, lags >=3 months, and multi-drug/multi-reaction
  reports do not establish which drug caused which reaction.
- Nothing here invents a signal: network/API failure raises, and the
  builder script records ``status: unavailable`` instead of numbers.

Math references:
- PRR = [a/(a+b)] / [c/(c+d)]; ROR = (a*d)/(b*c); log-scale 95% CIs.
- Chi-squared with Yates continuity correction, df=1.
- Evans criteria: a >= 3, PRR >= 2, chi2 >= 4.
- Omega: g11 from the additive-baseline odds formula (eq. 16 of Noren
  et al. 2008, as implemented by PVomega):
      o_ij = f_ij / (1 - f_ij)
      g11  = 1 - 1 / (max(o00, o10) + max(o00, o01) - o00 + 1)
      E111 = g11 * n11.
      Omega = log2((n111 + 0.5) / (E111 + 0.5))
  Omega_025 / Omega_975 are log2 quantiles of
  Gamma(shape=n111+0.5, rate=E111+0.5) (eq. 20). Signal if Omega_025 > 0.
"""
from __future__ import annotations

import hashlib
import math
import os
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

OPENFDA_EVENT_URL = "https://api.fda.gov/drug/event.json"
GENERIC_FIELD = "patient.drug.openfda.generic_name.exact"
MEDICINAL_FIELD = "patient.drug.medicinalproduct.exact"
REACTION_FIELD = "patient.reaction.reactionmeddrapt.exact"

DISCLAIMER = (
    "openFDA/FAERS reporting disproportionality only: voluntary reports, "
    "not incidence, risk, or causality. Do not rely on openFDA to make "
    "decisions regarding medical care (FDA disclaimer). Clinician "
    "judgment required."
)

# ---------------------------------------------------------------------------
# Exposure definitions. generic_name.exact is the harmonized openFDA field,
# but salt forms split counts (measured 2026-12-23: AMIODARONE generic = 0
# while AMIODARONE HYDROCHLORIDE = 11,370; DICLOFENAC / DICLOFENAC SODIUM /
# DICLOFENAC POTASSIUM are separate). Each exposure therefore lists every
# generic_name variant OR-ed into its clause. Variants are recorded in the
# output so the definition is auditable, never hidden.
# ---------------------------------------------------------------------------
EXPOSURES: Dict[str, Dict[str, Any]] = {
    "telmisartan": {
        "label": "Telmisartan",
        "generic_names": ["TELMISARTAN"],
        "kind": "exact_molecule",
    },
    "hydrochlorothiazide": {
        "label": "Hydrochlorothiazide",
        "generic_names": ["HYDROCHLOROTHIAZIDE"],
        "kind": "exact_molecule",
    },
    "nsaid_class_proxy": {
        "label": "NSAID class proxy (ibuprofen/diclofenac/naproxen, US-marketed)",
        "generic_names": [
            "IBUPROFEN",
            "DICLOFENAC",
            "DICLOFENAC SODIUM",
            "DICLOFENAC POTASSIUM",
            "NAPROXEN",
            "NAPROXEN SODIUM",
        ],
        "kind": "class_proxy",
        "note": (
            "Class-level corroboration only. Aceclofenac is not FDA-approved/"
            "marketed in the US, so exact-molecule FAERS cannot corroborate "
            "the Zerodol-P leg; this proxy must be badged as class-level."
        ),
    },
    "ibuprofen": {
        "label": "Ibuprofen",
        "generic_names": ["IBUPROFEN"],
        "kind": "exact_molecule",
    },
    "aspirin": {
        "label": "Aspirin (acetylsalicylic acid)",
        "generic_names": ["ASPIRIN"],
        "kind": "exact_molecule",
        "note": (
            "openFDA generic_name uses the USAN 'ASPIRIN'; "
            "'ACETYLSALICYLIC ACID' (the DDInter name) is measured in "
            "presence_measurements and must not be queried as a generic_name."
        ),
    },
    "digoxin": {
        "label": "Digoxin",
        "generic_names": ["DIGOXIN"],
        "kind": "exact_molecule",
    },
    "amiodarone": {
        "label": "Amiodarone",
        "generic_names": ["AMIODARONE", "AMIODARONE HYDROCHLORIDE"],
        "kind": "exact_molecule",
    },
    "warfarin": {
        "label": "Warfarin",
        "generic_names": ["WARFARIN", "WARFARIN SODIUM"],
        "kind": "exact_molecule",
    },
}

# Pairwise Omega legs: (id, drug1 exposure, drug2 exposure, MedDRA PT, why)
DEFAULT_LEGS: List[Dict[str, str]] = [
    {
        "id": "triple_whammy_arb_leg",
        "drug1": "telmisartan",
        "drug2": "nsaid_class_proxy",
        "event_pt": "Acute kidney injury",
        "context": "Triple Whammy corroboration leg (ARB + NSAID); triad itself is a mechanistic rule, not an Omega claim.",
    },
    {
        "id": "triple_whammy_diuretic_leg",
        "drug1": "hydrochlorothiazide",
        "drug2": "nsaid_class_proxy",
        "event_pt": "Acute kidney injury",
        "context": "Triple Whammy corroboration leg (diuretic + NSAID); triad itself is a mechanistic rule, not an Omega claim.",
    },
    {
        "id": "telmisartan_ibuprofen_aki",
        "drug1": "telmisartan",
        "drug2": "ibuprofen",
        "event_pt": "Acute kidney injury",
        "context": "Exact US-molecule version of the ARB leg (Combiflam ingredient).",
    },
    {
        "id": "hydrochlorothiazide_ibuprofen_aki",
        "drug1": "hydrochlorothiazide",
        "drug2": "ibuprofen",
        "event_pt": "Acute kidney injury",
        "context": "Exact US-molecule version of the diuretic leg (Combiflam ingredient).",
    },
    {
        "id": "aspirin_nsaid_gi_haemorrhage",
        "drug1": "aspirin",
        "drug2": "nsaid_class_proxy",
        "event_pt": "Gastrointestinal haemorrhage",
        "context": "Ecosprin + NSAID GI-bleed leg, class-level NSAID corroboration.",
    },
    {
        "id": "aspirin_ibuprofen_gi_haemorrhage",
        "drug1": "aspirin",
        "drug2": "ibuprofen",
        "event_pt": "Gastrointestinal haemorrhage",
        "context": "Exact-molecule aspirin + ibuprofen GI-bleed leg.",
    },
    {
        "id": "digoxin_amiodarone_bradycardia",
        "drug1": "digoxin",
        "drug2": "amiodarone",
        "event_pt": "Bradycardia",
        "context": "Sandbox pair candidate; named PT, not a generic interaction claim.",
    },
    {
        "id": "digoxin_amiodarone_drug_interaction",
        "drug1": "digoxin",
        "drug2": "amiodarone",
        "event_pt": "Drug interaction",
        "context": "Sandbox pair candidate against the MedDRA 'Drug interaction' PT.",
    },
    {
        "id": "warfarin_aspirin_gi_haemorrhage",
        "drug1": "warfarin",
        "drug2": "aspirin",
        "event_pt": "Gastrointestinal haemorrhage",
        "context": "Measured sandbox candidate: warfarin + acetylsalicylic acid (aspirin in openFDA).",
    },
    {
        "id": "warfarin_nsaid_gi_haemorrhage",
        "drug1": "warfarin",
        "drug2": "nsaid_class_proxy",
        "event_pt": "Gastrointestinal haemorrhage",
        "context": "Triple-bleed corroboration leg (VKA class proxy is warfarin; acenocoumarol is non-US).",
    },
]

# Presence measurements: report actual counts, never claim zero unmeasured.
PRESENCE_PROBES: List[Dict[str, str]] = [
    {"id": "aceclofenac_generic", "field": GENERIC_FIELD, "term": "ACECLOFENAC",
     "context": "Aceclofenac (Zerodol-P) harmonized generic_name presence in FAERS."},
    {"id": "aceclofenac_medicinalproduct", "field": MEDICINAL_FIELD, "term": "ACECLOFENAC",
     "context": "Aceclofenac as-reported medicinalproduct presence (foreign reports)."},
    {"id": "acenocoumarol_generic", "field": GENERIC_FIELD, "term": "ACENOCOUMAROL",
     "context": "Acenocoumarol (Acitrom) harmonized generic_name presence in FAERS."},
    {"id": "acenocoumarol_medicinalproduct", "field": MEDICINAL_FIELD, "term": "ACENOCOUMAROL",
     "context": "Acenocoumarol as-reported medicinalproduct presence (foreign reports)."},
    {"id": "acetylsalicylic_acid_generic", "field": GENERIC_FIELD, "term": "ACETYLSALICYLIC ACID",
     "context": "DDInter name for aspirin queried as openFDA generic_name (expected sparse/zero; measured, not assumed)."},
    {"id": "aspirin_generic", "field": GENERIC_FIELD, "term": "ASPIRIN",
     "context": "USAN name actually used for aspirin queries."},
    {"id": "paracetamol_generic", "field": GENERIC_FIELD, "term": "PARACETAMOL",
     "context": "INN paracetamol queried as openFDA generic_name (INN/USAN gap)."},
    {"id": "acetaminophen_generic", "field": GENERIC_FIELD, "term": "ACETAMINOPHEN",
     "context": "USAN acetaminophen actually used in openFDA."},
]


class OpenFDAError(RuntimeError):
    """openFDA query failed in a way that must not be turned into a number."""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Query construction
# ---------------------------------------------------------------------------

def _quote(term: str) -> str:
    return '"' + term.replace('"', "") + '"'


def drug_clause(exposure_key: str) -> str:
    """Parenthesized OR clause over the exposure's generic_name variants."""
    names = EXPOSURES[exposure_key]["generic_names"]
    parts = [f"{GENERIC_FIELD}:{_quote(n)}" for n in names]
    if len(parts) == 1:
        return parts[0]
    return "(" + " OR ".join(parts) + ")"


def event_clause(event_pt: str) -> str:
    return f"{REACTION_FIELD}:{_quote(event_pt)}"


def field_clause(field_name: str, term: str) -> str:
    return f"{field_name}:{_quote(term)}"


def and_clause(*clauses: str) -> str:
    return " AND ".join(clauses)


def canonical_url(search: Optional[str]) -> str:
    """Public query URL with limit=1 and NO api_key (safe to store/log)."""
    params: Dict[str, str] = {}
    if search:
        params["search"] = search
    params["limit"] = "1"
    return OPENFDA_EVENT_URL + "?" + urllib.parse.urlencode(params)


# ---------------------------------------------------------------------------
# Totals-only client with cache, throttling, 404=0, 429 backoff
# ---------------------------------------------------------------------------

@dataclass
class QueryResult:
    search: Optional[str]
    total: int
    url: str
    fetched_at: str
    last_updated: Optional[str]
    status_code: int
    cached: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "search": self.search,
            "total": self.total,
            "url": self.url,
            "fetched_at": self.fetched_at,
            "faers_last_updated": self.last_updated,
            "status_code": self.status_code,
            "cached": self.cached,
        }


class OpenFDATotalsClient:
    """Fetches only ``meta.results.total`` (limit=1) from openFDA.

    - API key from the ``OPENFDA_API_KEY`` environment variable only
      (or an explicit constructor argument in tests); it is sent as a
      request parameter and never stored in cache/output/URLs.
    - 404 => total 0 (openFDA semantics), recorded with status_code 404.
    - 429 / 5xx => exponential backoff honouring Retry-After, then raise.
    - Any other failure raises OpenFDAError; callers must not fabricate.
    - ``cache`` maps search-string (or "" for the grand total) to a
      QueryResult dict from a previous run; freshness is the caller's
      decision (builder script enforces a max age).
    """

    def __init__(
        self,
        session: Any = None,
        api_key: Optional[str] = None,
        min_interval: float = 0.35,
        timeout: float = 20.0,
        max_retries: int = 3,
        cache: Optional[Dict[str, Dict[str, Any]]] = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self.api_key = api_key if api_key is not None else os.environ.get("OPENFDA_API_KEY") or None
        self.min_interval = min_interval
        self.timeout = timeout
        self.max_retries = max_retries
        self.cache: Dict[str, Dict[str, Any]] = dict(cache or {})
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: Optional[float] = None
        self.queries_made = 0
        self.queries_from_cache = 0

    # -- transport ------------------------------------------------------
    def _get(self, params: Dict[str, str]) -> Any:
        if self._session is not None:
            return self._session.get(OPENFDA_EVENT_URL, params=params, timeout=self.timeout)
        import requests  # local import: module stays importable offline

        return requests.get(OPENFDA_EVENT_URL, params=params, timeout=self.timeout)

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self.min_interval - (self._clock() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    # -- main entry -----------------------------------------------------
    def total(self, search: Optional[str] = None) -> QueryResult:
        key = search or ""
        if key in self.cache:
            entry = self.cache[key]
            self.queries_from_cache += 1
            return QueryResult(
                search=search,
                total=int(entry["total"]),
                url=entry["url"],
                fetched_at=entry["fetched_at"],
                last_updated=entry.get("faers_last_updated"),
                status_code=int(entry.get("status_code", 200)),
                cached=True,
            )

        params: Dict[str, str] = {}
        if self.api_key:
            params["api_key"] = self.api_key
        if search:
            params["search"] = search
        params["limit"] = "1"

        last_error: Optional[str] = None
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                resp = self._get(params)
            except Exception as exc:  # network failure: retry, then raise
                last_error = f"network error: {exc!r}"
                if attempt < self.max_retries:
                    self._sleep(min(2.0 ** attempt, 30.0))
                    continue
                raise OpenFDAError(f"openFDA query failed ({last_error}) for search={search!r}") from exc

            status = int(resp.status_code)
            if status == 404:
                result = QueryResult(
                    search=search, total=0, url=canonical_url(search),
                    fetched_at=_utcnow_iso(), last_updated=None, status_code=404,
                )
                self._store(key, result)
                return result
            if status == 429 or status >= 500:
                last_error = f"HTTP {status}"
                if attempt < self.max_retries:
                    retry_after = None
                    try:
                        retry_after = float(resp.headers.get("Retry-After"))  # type: ignore[union-attr]
                    except Exception:
                        retry_after = None
                    self._sleep(retry_after if retry_after else min(2.0 ** attempt * 2.0, 60.0))
                    continue
                raise OpenFDAError(
                    f"openFDA query failed ({last_error} after {self.max_retries} retries) "
                    f"for search={search!r}; refusing to invent a count"
                )
            if status != 200:
                raise OpenFDAError(f"openFDA HTTP {status} for search={search!r}")

            try:
                payload = resp.json()
                total = payload["meta"]["results"]["total"]
                last_updated = payload["meta"].get("last_updated")
            except Exception as exc:
                raise OpenFDAError(f"malformed openFDA response for search={search!r}: {exc!r}") from exc
            if not isinstance(total, int) or total < 0:
                raise OpenFDAError(f"openFDA returned non-count total {total!r} for search={search!r}")

            result = QueryResult(
                search=search, total=total, url=canonical_url(search),
                fetched_at=_utcnow_iso(), last_updated=last_updated, status_code=200,
            )
            self._store(key, result)
            return result

        raise OpenFDAError(f"openFDA query failed ({last_error}) for search={search!r}")

    def _store(self, key: str, result: QueryResult) -> None:
        self.queries_made += 1
        self.cache[key] = result.to_dict()


def cache_from_document(doc: Dict[str, Any], max_age_days: float) -> Dict[str, Dict[str, Any]]:
    """Extract still-fresh cached query totals from a previous signals file."""
    out: Dict[str, Dict[str, Any]] = {}
    now = datetime.now(timezone.utc)
    for entry in (doc.get("queries") or {}).values():
        try:
            fetched = datetime.fromisoformat(entry["fetched_at"])
        except Exception:
            continue
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if (now - fetched).total_seconds() <= max_age_days * 86400:
            out[entry.get("search") or ""] = entry
    return out


# ---------------------------------------------------------------------------
# 2x2 disproportionality (PRR / ROR / chi2-Yates / Evans)
# ---------------------------------------------------------------------------

def contingency_from_marginals(n_total: int, n_drug: int, n_event: int, n_drug_event: int) -> Dict[str, int]:
    a = n_drug_event
    b = n_drug - a
    c = n_event - a
    d = n_total - a - b - c
    cells = {"a": a, "b": b, "c": c, "d": d, "n": n_total}
    if min(a, b, c, d) < 0:
        raise ValueError(f"inconsistent marginals produce negative cell: {cells} "
                         f"(N={n_total}, n_drug={n_drug}, n_event={n_event}, n_drug_event={n_drug_event})")
    return cells


def prr_ror(a: int, b: int, c: int, d: int) -> Dict[str, Any]:
    """PRR/ROR with 95% CIs, Yates chi2, Evans criteria.

    Zero-cell handling (the a=0 absurd-ROR fix): when any cell is zero a
    Haldane-Anscombe +0.5 continuity correction is applied to all four
    cells for PRR/ROR/CI and flagged via ``continuity_correction``.
    When a == 0 (no co-reported cases) there is no signal to interpret:
    ``prr`` is 0.0, ``ror`` is None, and the corrected value is exposed
    only as ``ror_haldane_corrected`` with ``interpretable=False`` --
    it must never be displayed as a reporting odds ratio.
    """
    if min(a, b, c, d) < 0:
        raise ValueError(f"negative contingency cell: a={a} b={b} c={c} d={d}")
    n = a + b + c + d
    correction = 0 in (a, b, c, d)
    ac, bc, cc, dc = (a + 0.5, b + 0.5, c + 0.5, d + 0.5) if correction else (float(a), float(b), float(c), float(d))

    # Yates chi-squared on the raw table.
    denom = float((a + b) * (c + d) * (a + c) * (b + d))
    if denom > 0 and n > 0:
        chi2 = n * (max(0.0, abs(a * d - b * c) - n / 2.0) ** 2) / denom
    else:
        chi2 = 0.0
    p_value = math.erfc(math.sqrt(chi2 / 2.0)) if chi2 > 0 else 1.0  # df=1 survival

    ror_corrected = (ac * dc) / (bc * cc)
    se_ror = math.sqrt(1.0 / ac + 1.0 / bc + 1.0 / cc + 1.0 / dc)

    if a == 0:
        return {
            "a": a, "b": b, "c": c, "d": d, "n": n,
            "prr": 0.0, "prr_ci_lower": None, "prr_ci_upper": None,
            "ror": None, "ror_ci_lower": None, "ror_ci_upper": None,
            "ror_haldane_corrected": ror_corrected,
            "chi2_yates": chi2, "p_value": p_value,
            "evans_signal": False,
            "continuity_correction": True,
            "interpretable": False,
            "note": "a=0: no co-reported cases; no PRR/ROR signal is interpretable.",
        }

    prr = (ac / (ac + bc)) / (cc / (cc + dc))
    var_ln_prr = 1.0 / ac - 1.0 / (ac + bc) + 1.0 / cc - 1.0 / (cc + dc)
    se_prr = math.sqrt(max(var_ln_prr, 0.0))
    ror = ror_corrected
    return {
        "a": a, "b": b, "c": c, "d": d, "n": n,
        "prr": prr,
        "prr_ci_lower": math.exp(math.log(prr) - 1.96 * se_prr),
        "prr_ci_upper": math.exp(math.log(prr) + 1.96 * se_prr),
        "ror": ror,
        "ror_ci_lower": math.exp(math.log(ror) - 1.96 * se_ror),
        "ror_ci_upper": math.exp(math.log(ror) + 1.96 * se_ror),
        "ror_haldane_corrected": ror_corrected if correction else None,
        "chi2_yates": chi2, "p_value": p_value,
        "evans_signal": bool(a >= 3 and prr >= 2.0 and chi2 >= 4.0),
        "continuity_correction": correction,
        "interpretable": True,
        "note": ("Haldane-Anscombe +0.5 correction applied (zero cell); "
                 "treat ratio as shrunk/unstable." if correction else None),
    }


# ---------------------------------------------------------------------------
# Omega shrinkage (2 drugs + 1 event), Noren et al. 2008
# ---------------------------------------------------------------------------

def _gammainc_lower_reg(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x); series / continued fraction."""
    if x < 0 or a <= 0:
        raise ValueError("gammainc domain error")
    if x == 0:
        return 0.0
    gln = math.lgamma(a)
    if x < a + 1.0:
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(1000):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return total * math.exp(-x + a * math.log(x) - gln)
    # Continued fraction for Q(a, x), then P = 1 - Q.
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    q = math.exp(-x + a * math.log(x) - gln) * h
    return 1.0 - q


def gamma_ppf(p: float, shape: float, rate: float) -> float:
    """Gamma quantile via bisection on the regularized incomplete gamma."""
    if not (0.0 < p < 1.0) or shape <= 0 or rate <= 0:
        raise ValueError("gamma_ppf domain error")
    lo, hi = 0.0, max(shape / rate, 1.0)
    while _gammainc_lower_reg(shape, hi * rate) < p:
        hi *= 2.0
        if hi > 1e18:
            raise ValueError("gamma_ppf bracket overflow")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if _gammainc_lower_reg(shape, mid * rate) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def cells_from_marginals(
    n_total: int, n1: int, n2: int, n_event: int,
    n12: int, n1_event: int, n2_event: int, n12_event: int,
) -> Dict[str, int]:
    """Derive the 8 cells of the 2x2x2 table from marginal totals.

    Cell naming: n<D1><D2><event>, e.g. n111 = both drugs + event,
    n101 = D1 only + event, n000 = neither drug, no event.
    """
    n111 = n12_event
    n110 = n12 - n111
    n101 = n1_event - n111
    n011 = n2_event - n111
    n100 = n1 - n110 - n101 - n111
    n010 = n2 - n110 - n011 - n111
    n001 = n_event - n101 - n011 - n111
    n000 = n_total - (n111 + n110 + n101 + n011 + n100 + n010 + n001)
    cells = {
        "n111": n111, "n110": n110, "n101": n101, "n100": n100,
        "n011": n011, "n010": n010, "n001": n001, "n000": n000,
    }
    if min(cells.values()) < 0:
        raise ValueError(f"inconsistent marginals produce negative cell: {cells}")
    return cells


def omega_from_cells(cells: Dict[str, int]) -> Dict[str, Any]:
    """Omega shrinkage from the 8 cells. Undefined strata => explicit None."""
    n111, n110 = cells["n111"], cells["n110"]
    n101, n100 = cells["n101"], cells["n100"]
    n011, n010 = cells["n011"], cells["n010"]
    n001, n000 = cells["n001"], cells["n000"]
    if min(cells.values()) < 0:
        raise ValueError(f"negative cell in {cells}")
    strata = {
        "n11_": n111 + n110, "n10_": n101 + n100,
        "n01_": n011 + n010, "n00_": n001 + n000,
    }
    n_total = sum(strata.values())

    def rate(num: int, den: int) -> Optional[float]:
        return (num / den) if den > 0 else None

    f11 = rate(n111, strata["n11_"])
    f10 = rate(n101, strata["n10_"])
    f01 = rate(n011, strata["n01_"])
    f00 = rate(n001, strata["n00_"])
    base: Dict[str, Any] = {
        "cells": dict(cells), "strata": strata, "n_total": n_total,
        "f11": f11, "f10": f10, "f01": f01, "f00": f00,
        "g11": None, "expected_n111": None,
        "omega": None, "omega_025": None, "omega_975": None,
        "omega_signal": None, "undefined_reason": None,
    }
    if any(v == 0 for v in strata.values()):
        base["undefined_reason"] = "empty exposure stratum (a drug is never reported without the other, or no background reports)"
        return base
    assert f00 is not None and f10 is not None and f01 is not None
    if f00 >= 1.0 or f10 >= 1.0 or f01 >= 1.0:
        base["undefined_reason"] = "baseline reporting rate = 1 (odds infinite)"
        return base

    def odds(f: float) -> float:
        return f / (1.0 - f)

    o00, o10, o01 = odds(f00), odds(f10), odds(f01)
    # Eq. 16, Noren et al. 2008 (additive-baseline odds, max() guards
    # against a protective single-drug rate dragging g11 below background).
    g11 = 1.0 - 1.0 / (max(o00, o10) + max(o00, o01) - o00 + 1.0)
    expected = g11 * strata["n11_"]
    omega = math.log2((n111 + 0.5) / (expected + 0.5))
    shape, rate_param = n111 + 0.5, expected + 0.5
    omega_025 = math.log2(gamma_ppf(0.025, shape, rate_param))
    omega_975 = math.log2(gamma_ppf(0.975, shape, rate_param))
    base.update({
        "g11": g11, "expected_n111": expected,
        "omega": omega, "omega_025": omega_025, "omega_975": omega_975,
        "omega_signal": bool(omega_025 > 0),
    })
    return base


def omega_from_marginals(
    n_total: int, n1: int, n2: int, n_event: int,
    n12: int, n1_event: int, n2_event: int, n12_event: int,
) -> Dict[str, Any]:
    cells = cells_from_marginals(n_total, n1, n2, n_event, n12, n1_event, n2_event, n12_event)
    result = omega_from_cells(cells)
    result["marginals"] = {
        "n_total": n_total, "n_drug1": n1, "n_drug2": n2, "n_event": n_event,
        "n_drug1_drug2": n12, "n_drug1_event": n1_event,
        "n_drug2_event": n2_event, "n_drug1_drug2_event": n12_event,
    }
    return result


# ---------------------------------------------------------------------------
# Document builder
# ---------------------------------------------------------------------------

def _exposure_meta(key: str) -> Dict[str, Any]:
    meta = EXPOSURES[key]
    return {
        "key": key, "label": meta["label"], "kind": meta["kind"],
        "generic_names": list(meta["generic_names"]),
        "clause": drug_clause(key),
        "note": meta.get("note"),
    }


def build_signals(
    client: OpenFDATotalsClient,
    legs: Sequence[Dict[str, str]] = DEFAULT_LEGS,
    presence_probes: Sequence[Dict[str, str]] = PRESENCE_PROBES,
) -> Dict[str, Any]:
    """Fetch (or reuse cached) totals and compute every leg + pairwise signal.

    Raises OpenFDAError / ValueError on any failure; never fabricates.
    """
    grand = client.total(None)
    n_total = grand.total
    faers_last_updated = grand.last_updated

    omega_legs: List[Dict[str, Any]] = []
    pairwise: List[Dict[str, Any]] = []
    seen_pairwise = set()

    def add_pairwise(exposure_label: str, exposure_clause: str, kind: str,
                     event_pt: str, n_exposure: int, n_event: int, n_both: int,
                     query_searches: List[Optional[str]]) -> None:
        dedupe = (exposure_clause, event_pt)
        if dedupe in seen_pairwise:
            return
        seen_pairwise.add(dedupe)
        cells = contingency_from_marginals(n_total, n_exposure, n_event, n_both)
        stats = prr_ror(cells["a"], cells["b"], cells["c"], cells["d"])
        pairwise.append({
            "exposure": exposure_label, "exposure_kind": kind,
            "exposure_clause": exposure_clause, "event_pt": event_pt,
            "counts": cells, "n_total": n_total,
            "marginals": {"n_exposure": n_exposure, "n_event": n_event,
                          "n_exposure_event": n_both},
            **stats,
            "query_urls": [canonical_url(s) for s in query_searches],
            "disclaimer": DISCLAIMER,
        })

    for leg in legs:
        d1, d2, event_pt = leg["drug1"], leg["drug2"], leg["event_pt"]
        c1, c2, ce = drug_clause(d1), drug_clause(d2), event_clause(event_pt)
        searches: Dict[str, Optional[str]] = {
            "n_total": None,
            "n_drug1": c1,
            "n_drug2": c2,
            "n_event": ce,
            "n_drug1_drug2": and_clause(c1, c2),
            "n_drug1_event": and_clause(c1, ce),
            "n_drug2_event": and_clause(c2, ce),
            "n_drug1_drug2_event": and_clause(c1, c2, ce),
        }
        totals = {name: client.total(search).total for name, search in searches.items()}
        if totals["n_total"] != n_total:
            # FAERS refreshed mid-build: counts would mix two snapshots.
            raise OpenFDAError(
                f"FAERS total changed mid-build ({n_total} -> {totals['n_total']}); "
                "re-run so every count comes from one snapshot"
            )
        omega = omega_from_marginals(
            totals["n_total"], totals["n_drug1"], totals["n_drug2"], totals["n_event"],
            totals["n_drug1_drug2"], totals["n_drug1_event"], totals["n_drug2_event"],
            totals["n_drug1_drug2_event"],
        )
        omega_legs.append({
            "id": leg["id"], "context": leg["context"],
            "drug1": _exposure_meta(d1), "drug2": _exposure_meta(d2),
            "event_pt": event_pt,
            "class_proxy_involved": "class_proxy" in (EXPOSURES[d1]["kind"], EXPOSURES[d2]["kind"]),
            **omega,
            "query_urls": [canonical_url(s) for s in searches.values()],
            "fetched_at": _utcnow_iso(),
            "disclaimer": DISCLAIMER,
        })

        # Pairwise PRR/ROR: each single exposure, and the combined exposure.
        add_pairwise(EXPOSURES[d1]["label"], c1, EXPOSURES[d1]["kind"], event_pt,
                     totals["n_drug1"], totals["n_event"], totals["n_drug1_event"],
                     [None, c1, ce, and_clause(c1, ce)])
        add_pairwise(EXPOSURES[d2]["label"], c2, EXPOSURES[d2]["kind"], event_pt,
                     totals["n_drug2"], totals["n_event"], totals["n_drug2_event"],
                     [None, c2, ce, and_clause(c2, ce)])
        combined_label = f"{EXPOSURES[d1]['label']} + {EXPOSURES[d2]['label']} (combined exposure)"
        add_pairwise(combined_label, and_clause(c1, c2), "combined_exposure", event_pt,
                     totals["n_drug1_drug2"], totals["n_event"], totals["n_drug1_drug2_event"],
                     [None, and_clause(c1, c2), ce, and_clause(c1, c2, ce)])

    presence: List[Dict[str, Any]] = []
    for probe in presence_probes:
        search = field_clause(probe["field"], probe["term"])
        result = client.total(search)
        presence.append({
            "id": probe["id"], "field": probe["field"], "term": probe["term"],
            "context": probe["context"], "total": result.total,
            "status_code": result.status_code,
            "query_url": result.url, "fetched_at": result.fetched_at,
            "faers_last_updated": result.last_updated,
        })
        if faers_last_updated is None:
            faers_last_updated = result.last_updated

    queries = {
        hashlib.sha256((entry.get("search") or "").encode("utf-8")).hexdigest()[:16]: entry
        for entry in client.cache.values()
    }
    return {
        "status": "ok",
        "generated_at": _utcnow_iso(),
        "source": "openFDA drug/event totals-only queries (limit=1)",
        "faers_total_reports": n_total,
        "faers_last_updated": faers_last_updated,
        "queries_made_this_run": client.queries_made,
        "queries_from_cache": client.queries_from_cache,
        "disclaimer": DISCLAIMER,
        "method": {
            "prr_ror": "2x2 from marginals; Haldane-Anscombe +0.5 flagged on zero cells; a=0 => ror null, not interpretable",
            "omega": "Noren et al. 2008 eq.16 additive-baseline odds; Omega=log2((n111+0.5)/(E111+0.5)); Omega_025 from Gamma(n111+0.5, E111+0.5); 2-drug+event only, no 3-drug Omega",
            "drug_field": GENERIC_FIELD + " with salt-variant OR clauses recorded per exposure",
            "event_field": REACTION_FIELD,
            "http_404_means": "zero matches (openFDA semantics), recorded as total=0 with status_code=404",
        },
        "omega_legs": omega_legs,
        "pairwise_signals": pairwise,
        "presence_measurements": presence,
        "queries": queries,
    }


def unavailable_document(error: str, client: Optional[OpenFDATotalsClient] = None) -> Dict[str, Any]:
    """Honest failure document: no signals, only what was actually measured."""
    queries: Dict[str, Any] = {}
    if client is not None:
        queries = {
            hashlib.sha256((entry.get("search") or "").encode("utf-8")).hexdigest()[:16]: entry
            for entry in client.cache.values()
        }
    return {
        "status": "unavailable",
        "generated_at": _utcnow_iso(),
        "source": "openFDA drug/event totals-only queries (limit=1)",
        "error": error,
        "disclaimer": DISCLAIMER,
        "omega_legs": [],
        "pairwise_signals": [],
        "presence_measurements": [],
        "queries": queries,
        "note": "No signal numbers are present because the openFDA build did not complete. Do not quote Omega/PRR/ROR from this file.",
    }
