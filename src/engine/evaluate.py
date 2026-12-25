"""Delta-first, lab-gated regimen evaluation (Avishkaar v2, Manikanta).

evaluate_regimen(baseline, additions, labs, baseline_reviewed=True) -> dict

Semantics locked by EXECUTION.md + clinical audit:
- counts are computed from loaded data/rules, never hard-coded;
- intra-FDC intended pairs are excluded from static alerts;
- stable low/moderate baseline pairs collapse only when baseline_reviewed
  and labs are safe; Major / NTI / cumulative / lab-dependent / QT /
  serotonergic / hypoglycaemia pairs never auto-collapse;
- unknown salt, absent pair (no DDInter row AND no overlay), unknown-
  severity row, or classless salt => grouped UNASSESSED coverage gap,
  never "assessed, no signal" and never a NO_NEW status (audit-01 P0-1/6);
- provenance is typed by actual source: curated overlay rows are never
  labelled DDINTER_2_0; cited curated_pairs.json grade wins over the
  rules.py overlay grade for the same pair, with no double-counting
  as independent corroboration (audit-01 P0-2/3);
- baseline triads/duplications surface as baseline_visible cards;
  reviewed never means silenced (audit-01 P0-5);
- collapse requires supplied, safe labs (eGFR + potassium, INR on
  anticoagulant); no labs => no collapse, no "labs reviewed" claim (P0-7).
  No pair, severity, or statistic is fabricated.
"""
from __future__ import annotations

import itertools
import json
import math
import time
from pathlib import Path
from typing import Any

from src.normalization.fdc import load_brand_map, resolve_input, usan_name
from src.engine.rules import (
    DISCLAIMER, NEVER_COLLAPSE_CLASSES, OVERLAY_PAIRS, SEVERITY_FLOORS,
    SEVERITY_RANK, SYNDROME_TITLES, UNASSESSED_BANNER,
)

ENGINE_VERSION = "sameeksha-engine-v2.0"


def _load_ddinter_store(injected: Any) -> tuple[Any, dict]:
    if injected is not None:
        return injected, {"ddinter_available": True, "ddinter_source": "injected store"}
    try:
        from src.ddinter.store import DDInterStore
        store = DDInterStore()
        stats = {}
        try:
            stats = store.stats() or {}
        except Exception:
            stats = {}
        rows = stats.get("rows") or stats.get("unique_pairs") or 0
        if not rows:
            return None, {"ddinter_available": False,
                          "ddinter_source": "store present but empty/unbuilt"}
        return store, {"ddinter_available": True, "ddinter_source": "src.ddinter.store",
                       "ddinter_stats": {k: stats.get(k) for k in
                                         ("rows", "unique_pairs", "levels",
                                          "curated_overlay_pairs", "db_path",
                                          "db_present") if isinstance(stats, dict)}}
    except Exception as exc:  # store not built yet / DB absent
        return None, {"ddinter_available": False,
                      "ddinter_source": f"unavailable ({type(exc).__name__})"}


def _ddinter_lookup(store: Any, a: str, b: str) -> dict | None:
    """Try INN and USAN/DDInter name variants; return normalised row with
    mechanism/action/citation passed through (never dropped, audit P0-2)."""
    if store is None:
        return None
    variants = {(a, b), (usan_name(a), usan_name(b)), (a, usan_name(b)), (usan_name(a), b)}
    for x, y in variants:
        try:
            row = store.lookup(x, y)
        except Exception:
            row = None
        if row:
            level = str(row.get("level") or row.get("severity") or "unknown").lower()
            if level not in SEVERITY_RANK:
                level = "unknown"
            return {"level": level, "source": row.get("source") or "unknown_source",
                    "mechanism": row.get("mechanism"),
                    "action": row.get("action"),
                    "citation_url": row.get("citation_url"),
                    "raw": {k: row.get(k) for k in
                            ("drug_a", "drug_b", "level", "source",
                             "mechanism", "action", "citation_url")}}
    return None


def _store_provenance(dd: dict) -> dict:
    """Type a store row by its ACTUAL source. A curated-overlay row must
    never be labelled DDINTER_2_0 (audit-01 P0-2)."""
    source = str(dd.get("source") or "")
    if source == "ddinter" or source.lower().startswith("ddinter"):
        return {"type": "DDINTER_2_0", "level": dd["level"], "source": source,
                "citation_status": "ddinter_2_0_bulk_cc_by_nc_sa_4_0"}
    if "curated_overlay" in source:
        return {"type": "CURATED_OVERLAY_FILE", "level": dd["level"],
                "source": source,
                "citation_url": dd.get("citation_url"),
                "citation_status": "cited_curated_overlay_clinician_review_pending",
                "note": "curated overlay row from data/curated_pairs.json - NOT a DDInter record"}
    return {"type": "STORE_ROW_SOURCE_AS_RETURNED", "level": dd["level"],
            "source": source,
            "note": "source not recognised as DDInter; not labelled as DDInter"}


_OPENFDA_CACHE: dict[str, Any] = {}


def _openfda_provenance(leg_ids: list[str], data_dir: Any) -> dict | None:
    """Real pre-cached openFDA Omega legs from data/openfda_signals.json,
    values + provenance attached; None if file/legs absent (no badge is
    invented, audit P1-5). 2-drug+event legs only, never a 3-drug claim."""
    base = Path(data_dir) if data_dir else Path(__file__).resolve().parents[2] / "data"
    path = base / "openfda_signals.json"
    key = str(path)
    if key not in _OPENFDA_CACHE:
        try:
            _OPENFDA_CACHE[key] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _OPENFDA_CACHE[key] = None
    doc = _OPENFDA_CACHE[key]
    if not doc:
        return None
    legs = []
    for leg in doc.get("omega_legs") or []:
        if leg.get("id") in leg_ids:
            legs.append({
                "id": leg.get("id"), "event_pt": leg.get("event_pt"),
                "omega": leg.get("omega"), "omega_025": leg.get("omega_025"),
                "omega_signal": leg.get("omega_signal"),
                "class_proxy_involved": leg.get("class_proxy_involved"),
                "context": leg.get("context"),
            })
    if not legs:
        return None
    return {"type": "OPENFDA_OMEGA_LEGS", "legs": legs,
            "generated_at": doc.get("generated_at"),
            "source": doc.get("source"),
            "faers_total_reports": doc.get("faers_total_reports"),
            "note": ("Pairwise 2-drug+event Omega legs only (no 3-drug Omega "
                     "claim); class-proxy legs badged; negative omega_025 is "
                     "shown as non-signal. Reporting disproportionality, not "
                     "incidence, risk, or causality."),
            "disclaimer": doc.get("disclaimer")}


def _classes(salt: dict) -> set[str]:
    return set(salt.get("classes") or [])


def _never_collapse(alert: dict, salt_by_inn: dict[str, dict]) -> tuple[bool, str | None]:
    if alert["level"] == "major":
        return True, "Major-severity pair"
    # Antithrombotic combinations (DAPT, anticoagulant+antiplatelet):
    # eGFR/potassium say nothing about bleeding. Collapse would need a
    # bleeding-relevant review (indication/duration, Hb, platelets),
    # which this engine does not receive - so never collapse (P1-3).
    pair_classes = [_classes(salt_by_inn.get(inn, {})) for inn in alert["pair"]]
    antithrombotic = ("antiplatelet", "anticoagulant")
    if alert.get("syndrome") in ("bleed_antithrombotic", "gi_bleed",
                                 "triple_bleed") or all(
            c & set(antithrombotic) for c in pair_classes):
        return True, ("antithrombotic combination - bleeding-relevant "
                      "review required (indication/duration, haemoglobin, "
                      "platelets); eGFR/potassium do not clear bleeding risk")
    for inn in alert["pair"]:
        hit = _classes(salt_by_inn.get(inn, {})) & NEVER_COLLAPSE_CLASSES
        if hit:
            return True, f"{inn} is {sorted(hit)[0].replace('_', ' ')}"
    return False, None


def _card(syndrome: str, level: str, sub_alerts: list[dict], mechanism: str,
          alternative: str, lab: str, provenance: list[dict],
          delta_status: str) -> dict:
    return {
        "id": syndrome, "title": SYNDROME_TITLES.get(syndrome, syndrome),
        "syndrome": syndrome, "severity": level, "delta_status": delta_status,
        "mechanism_and_source": mechanism,
        "safer_alternative_or_cap": alternative,
        "lab_to_order": lab,
        "sub_alerts": sub_alerts, "provenance": provenance,
        "disclaimer": DISCLAIMER,
    }


def evaluate_regimen(baseline, additions=None, labs=None, baseline_reviewed=True,
                     *, ddinter_store=None, data_dir=None) -> dict:
    started = time.perf_counter()
    if isinstance(baseline, (str, bytes)) or isinstance(additions, (str, bytes)):
        raise ValueError("baseline/additions must be lists of drugs, not strings")
    baseline = list(baseline or [])
    additions = list(additions or [])
    labs = dict(labs or {})
    egfr = labs.get("egfr", labs.get("egfr_ml_min_1_73"))
    inr = labs.get("inr")
    potassium = labs.get("potassium", labs.get("potassium_mmol_l"))
    age = labs.get("age", labs.get("age_years"))
    weight = labs.get("weight_kg")
    lab_age_days = labs.get("lab_age_days")
    # Finite + plausible-range validation (reaudit-01 P1-4): NaN/inf or
    # impossible values are rejected outright - they must never reach
    # the collapse gate (NaN comparisons are all False, which previously
    # let NaN eGFR collapse baseline alerts).
    _ranges = {"egfr": (0, 200), "inr": (0.5, 20), "potassium": (1.0, 10.0),
               "age": (0, 120), "weight_kg": (2, 500),
               "lab_age_days": (0, 3650)}
    for _name, _val in (("egfr", egfr), ("inr", inr), ("potassium", potassium),
                        ("age", age), ("weight_kg", weight),
                        ("lab_age_days", lab_age_days)):
        if _val is None:
            continue
        if isinstance(_val, bool) or not isinstance(_val, (int, float)):
            raise ValueError(f"labs.{_name} must be numeric, got {_val!r}")
        if not math.isfinite(_val):
            raise ValueError(
                f"labs.{_name} must be finite, got {_val!r}; "
                "non-finite labs are rejected, never collapsed on")
        _lo, _hi = _ranges[_name]
        if not (_lo <= _val <= _hi):
            raise ValueError(
                f"labs.{_name}={_val!r} is outside the plausible range "
                f"[{_lo}, {_hi}]; confirm the result/unit before assessing")
    brand_map, map_source = load_brand_map(data_dir)
    store, ddinter_prov = _load_ddinter_store(ddinter_store)

    resolved_baseline = [resolve_input(x, brand_map) for x in baseline]
    resolved_additions = [resolve_input(x, brand_map) for x in additions]
    resolved = resolved_baseline + resolved_additions

    unassessed: list[dict] = []
    for r in resolved:
        if r["mapping_status"] == "UNMAPPED":
            unassessed.append({
                "type": "unknown_drug", "input": r["input"],
                "banner": UNASSESSED_BANNER,
                "detail": f"'{r['input']}' could not be resolved to a known brand or salt offline; no safety conclusion is drawn.",
            })
        elif r["mapping_status"] == "AYUSH_NOT_ASSESSED":
            unassessed.append({
                "type": "ayush_not_assessed", "input": r["input"],
                "banner": UNASSESSED_BANNER,
                "detail": (f"'{r['input']}' is an AYUSH/herbal input. It is "
                           "labelled NOT ASSESSED: no curated AYUSH "
                           "interaction map with provenance is loaded and "
                           "no AYUSH checking is claimed. Clinician/"
                           "pharmacist review required; absence of an "
                           "alert here is not evidence of safety."),
            })

    # Unsupported patient context (reaudit-01 P1-7): pregnancy,
    # breastfeeding, dialysis, hepatic failure, paediatric/extreme age,
    # and any unmodelled context/lab key are flagged UNASSESSED -
    # never silently accepted and dropped.
    _recognised_labs = {"egfr", "egfr_ml_min_1_73", "inr", "potassium",
                        "potassium_mmol_l", "age", "age_years", "weight_kg",
                        "lab_age_days"}
    _unsupported_keys = {
        "pregnant", "pregnancy", "trimester", "breastfeeding",
        "lactating", "lactation", "dialysis", "haemodialysis",
        "hemodialysis", "hepatic_impairment", "liver_failure",
        "hepatic_failure", "child_pugh",
    }
    _context_flags = []
    for _k, _v in labs.items():
        if _k in _unsupported_keys and _v not in (None, False, "", 0):
            _context_flags.append(f"{_k}={_v!r}")
        elif _k not in _recognised_labs and _k not in _unsupported_keys \
                and _v not in (None, False, ""):
            _context_flags.append(f"unmodelled context/lab key {_k}={_v!r}")
    if age is not None and age < 18:
        _context_flags.append(f"age={age} (paediatric dosing/context)")
    if age is not None and age > 100:
        _context_flags.append(f"age={age} (extreme age context)")
    if _context_flags:
        unassessed.append({
            "type": "unsupported_context", "context": _context_flags,
            "banner": UNASSESSED_BANNER,
            "detail": ("Patient context not assessed by this engine: "
                       + "; ".join(_context_flags)
                       + ". Pregnancy/breastfeeding/paediatric/dialysis/"
                         "hepatic and other unmodelled contexts can "
                         "change drug safety (e.g. teratogenicity) and "
                         "require specialist clinician review. Results "
                         "below do not cover this context."),
        })

    # Aggregate salts with cumulative daily dose per source.
    salt_by_inn: dict[str, dict] = {}
    for phase, group in (("baseline", resolved_baseline), ("addition", resolved_additions)):
        for r in group:
            for s in r["salts"]:
                inn = s["inn"]
                entry = salt_by_inn.setdefault(inn, {
                    "inn": inn, "usan": s["usan"], "atc": s["atc"],
                    "classes": sorted(_classes(s)), "sources": [],
                    "in_baseline": False, "in_additions": False,
                })
                entry["classes"] = sorted(set(entry["classes"]) | _classes(s))
                daily = (s["dose_mg"] * r["frequency_per_day"]
                         if s.get("dose_mg") is not None else None)
                entry["sources"].append({
                    "brand": s.get("source_brand"), "input": r["input"],
                    "phase": phase, "dose_mg": s.get("dose_mg"),
                    "frequency_per_day": r["frequency_per_day"],
                    "frequency_is_assumption": r["frequency_is_assumption"],
                    "daily_dose_mg": daily,
                })
                entry["in_baseline"] |= phase == "baseline"
                entry["in_additions"] |= phase == "addition"
    for entry in salt_by_inn.values():
        dailies = [x["daily_dose_mg"] for x in entry["sources"]
                   if x["daily_dose_mg"] is not None]
        entry["total_daily_dose_mg"] = sum(dailies) if dailies else None
        entry["dose_complete"] = len(dailies) == len(entry["sources"])

    salts = sorted(salt_by_inn.values(), key=lambda x: x["inn"])
    baseline_inns = {i for i, e in salt_by_inn.items() if e["in_baseline"]}
    addition_inns = {i for i, e in salt_by_inn.items() if e["in_additions"]}

    # Classless resolved salts: class rules cannot be assessed for them.
    classless = [e["inn"] for e in salts if not e["classes"]]
    for e in salts:
        e["classes_assessed"] = bool(e["classes"])
    if classless:
        unassessed.append({
            "type": "class_unassessed", "salts": classless,
            "banner": UNASSESSED_BANNER,
            "detail": ("These salts resolved without class tags, so triad / "
                       "never-collapse / lab class rules could not be assessed "
                       "for them. Absence of a class-rule alert is not safety."),
        })
    if not salts and not unassessed:
        unassessed.append({
            "type": "empty_regimen", "banner": UNASSESSED_BANNER,
            "detail": "No resolved salts supplied; no safety conclusion is drawn.",
        })

    # Intra-FDC intended pairs: salts arriving in the same brand tablet.
    intra_fdc_pairs: set[tuple[str, str]] = set()
    for r in resolved:
        inns = [s["inn"] for s in r["salts"]]
        for a, b in itertools.combinations(sorted(set(inns)), 2):
            intra_fdc_pairs.add((a, b))

    # ---- static pairwise alerts (computed) ----
    static_alerts: list[dict] = []
    unknown_severity_pairs: list[dict] = []
    assessed_pairs = 0          # pairs with an actual row (graded or unknown-sev)
    unassessed_pairs: list[list[str]] = []   # absent everywhere = coverage gap
    all_inns = sorted(salt_by_inn)
    for a, b in itertools.combinations(all_inns, 2):
        if (a, b) in intra_fdc_pairs:
            continue
        overlay = OVERLAY_PAIRS.get((a, b))          # rules.py syndrome overlay
        dd = _ddinter_lookup(store, a, b)            # DDInter row OR curated file row
        if overlay is None and dd is None:
            # Absent everywhere: UNASSESSED coverage gap, never
            # "assessed, no signal" (audit-01 P0-1 / audit-02 P0-1).
            unassessed_pairs.append([a, b])
            continue
        assessed_pairs += 1
        dd_is_curated_file = bool(dd and "curated_overlay" in str(dd.get("source") or ""))
        dd_is_ddinter = bool(dd and not dd_is_curated_file
                             and (str(dd.get("source")) == "ddinter"
                                  or str(dd.get("source") or "").lower().startswith("ddinter")))
        # Single grade source (P0-3): cited curated file > DDInter graded >
        # rules overlay > DDInter unknown. Never max-merge overlay grades.
        if dd_is_curated_file:
            level, grade_source = dd["level"], "curated_pairs_json_cited"
        elif dd_is_ddinter and dd["level"] != "unknown":
            level, grade_source = dd["level"], "ddinter_2_0"
        elif overlay is not None:
            level, grade_source = overlay["level"], "curated_overlay_rules"
        elif dd is not None:
            level, grade_source = dd["level"], "store_row"
        else:
            level, grade_source = "unknown", "none"
        # Cited severity floor (reaudit-01 P1-6): upward only, labelled
        # as curated overlay superseding a lower inherited grade.
        floor = SEVERITY_FLOORS.get((a, b))
        floor_applied = bool(
            floor and level != "unknown"
            and SEVERITY_RANK[level] < SEVERITY_RANK[floor["level"]])
        superseded_level = level if floor_applied else None
        if floor_applied:
            level, grade_source = floor["level"], "curated_overlay_severity_floor"
        provenance = []
        if dd:
            provenance.append(_store_provenance(dd))
        if overlay and not dd_is_curated_file:
            provenance.append({
                "type": overlay["source"], "level": overlay["level"],
                "citation_url": overlay.get("citation_url"),
                "citation_status": overlay.get("citation_status"),
                "note": ("mechanism/syndrome overlay, clinician-review-pending"
                         + ("; pair grade from DDInter row, overlay grade not "
                            "counted as independent corroboration"
                            if grade_source == "ddinter_2_0" else "")),
            })
        elif overlay and dd_is_curated_file:
            # One claim, one provenance entry: cited file grades the pair,
            # rules.py only groups it into a syndrome (P0-3).
            provenance[0]["syndrome_grouping"] = (overlay or {}).get("syndrome")
            provenance[0]["note"] += ("; rules.py syndrome grouping only - "
                                      "not independent corroboration")
            if overlay["level"] != dd["level"]:
                provenance[0]["superseded_rules_level"] = overlay["level"]
                provenance[0]["grade_reconciliation"] = (
                    "cited curated_pairs.json grade wins over rules.py grade; "
                    "grouped syndrome-card severity is a separate mechanistic claim")
        if floor_applied:
            provenance.append({
                "type": "CURATED_OVERLAY_SEVERITY_FLOOR",
                "level": floor["level"],
                "superseded_level": superseded_level,
                "citation_url": floor["citation_url"],
                "citation_status": "cited_curated_overlay_clinician_review_pending",
                "basis": floor["basis"],
                "note": (f"Inherited grade '{superseded_level}' raised to "
                         f"'{floor['level']}' by cited curated floor; "
                         "this is an overlay claim, not a DDInter record."),
            })
        baseline_pair = a in baseline_inns and b in baseline_inns
        is_delta = bool({a, b} & addition_inns) and not baseline_pair
        if level == "unknown":
            unknown_severity_pairs.append({
                "pair": [a, b], "level": "unknown",
                "provenance": provenance, "grade_source": grade_source,
                "is_delta": is_delta, "is_baseline_pair": baseline_pair,
                "detail": "Interaction row present with Unknown severity; clinician review required, not counted as a graded static alert and not evidence of safety.",
            })
            continue
        # Mechanism/action: cited file first, then rules overlay, then honest boilerplate.
        mechanism = (dd or {}).get("mechanism") or (overlay or {}).get("mechanism") or (
            "DDInter 2.0 severity row; bulk data carries no mechanism text - "
            "clinician to review pair in full database/monograph.")
        alternative = (dd or {}).get("action") or (overlay or {}).get(
            "safer_alternative",
            "Clinician to review necessity, dose and monitoring for this pair.")
        lab = (overlay or {}).get(
            "lab_to_order", "Clinician to consider relevant monitoring labs.")
        static_alerts.append({
            "pair": [a, b], "level": level, "grade_source": grade_source,
            "syndrome": (overlay or {}).get("syndrome", "ddinter_pair"),
            "mechanism": mechanism,
            "safer_alternative": alternative,
            "lab_to_order": lab,
            "citation_url": (dd or {}).get("citation_url")
                            or (overlay or {}).get("citation_url"),
            "provenance": provenance,
            "is_delta": is_delta,
            "is_baseline_pair": baseline_pair,
        })
    static_alerts.sort(key=lambda x: (-SEVERITY_RANK[x["level"]], x["pair"]))

    if unassessed_pairs:
        unassessed.append({
            "type": "pair_coverage_gap", "pairs": unassessed_pairs,
            "pair_count": len(unassessed_pairs),
            "banner": UNASSESSED_BANNER,
            "detail": ("No DDInter 2.0 row and no curated overlay row for "
                       "these pairs (searched, no row"
                       + ("" if store is not None else "; DDInter store unavailable")
                       + "). Absence of a record is not evidence of no "
                         "interaction; clinician judgment required."),
        })
    if unknown_severity_pairs:
        unassessed.append({
            "type": "unknown_severity_pairs",
            "pairs": [u["pair"] for u in unknown_severity_pairs],
            "pair_count": len(unknown_severity_pairs),
            "banner": UNASSESSED_BANNER,
            "detail": ("Interaction rows present in the database with Unknown "
                       "severity. Severity is unassessed - these pairs are "
                       "neither graded alerts nor evidence of safety."),
        })

    # ---- lab safety gate for collapse (P0-7: actual labs required) ----
    labs_safe = True
    lab_gate_reasons = []
    missing_labs = []
    if egfr is None:
        missing_labs.append("egfr")
    if potassium is None:
        missing_labs.append("potassium")
    if any("anticoagulant" in _classes(e) for e in salt_by_inn.values()) and inr is None:
        missing_labs.append("inr (anticoagulant in regimen)")
    if missing_labs:
        labs_safe = False
        lab_gate_reasons.append(
            "labs missing/stale: " + ", ".join(missing_labs)
            + " not supplied - collapse not applied")
    if egfr is not None and egfr < 45:
        labs_safe = False; lab_gate_reasons.append(f"eGFR {egfr} <45")
    if potassium is not None and not (3.5 <= potassium <= 5.0):
        labs_safe = False; lab_gate_reasons.append(f"potassium {potassium} outside 3.5-5.0")
    if inr is not None and inr > 3.0 and any(
            "anticoagulant" in _classes(e) for e in salt_by_inn.values()):
        labs_safe = False; lab_gate_reasons.append(f"INR {inr} >3 on anticoagulant")

    # ---- lab freshness (WP1, clinician-review-pending) ----
    # Stale labs (>30 days) suspend baseline safety clearance ONLY for
    # pairs involving a narrow-therapeutic-index / renal-sensitive salt
    # in the baseline; pairs not involving one may still collapse.
    # Peak audit fix P1-4 (freshness honesty, semantics):
    #  * lab_age_days with NO actual lab values (eGFR/potassium/INR all
    #    absent) is LAB_AGE_SUPPLIED_NO_LABS, never LAB_FRESH - an age
    #    for nonexistent labs claims nothing. This takes precedence
    #    over fresh/stale; stale-sensitive salts, if any, are still
    #    listed in the affected_* fields and named in the message.
    #  * A sensitive salt in ADDITIONS (not only baseline) with stale
    #    labs is LAB_STALE_RECHECK: the delta was assessed against
    #    stale labs. Collapse logic is unchanged - additions never
    #    collapse, and only baseline pairs involving a baseline
    #    sensitive salt are blocked from collapsing (_stale_affected
    #    stays baseline-only); affected_salts is the union, split into
    #    affected_baseline_salts / affected_addition_salts.
    #  * Stale with no sensitive salt anywhere keeps
    #    LAB_STALE_NO_AFFECTED_BASELINE_SALT, and the summary carries
    #    an explicit stale-labs caveat (see summary construction) so
    #    it never reads as a clean "labs supplied" clearance.
    _STALE_SENSITIVE = {"metformin", "digoxin", "lithium",
                        "acenocoumarol", "warfarin", "methotrexate"}
    _stale = lab_age_days is not None and lab_age_days > 30
    _stale_affected = sorted(_STALE_SENSITIVE & baseline_inns) \
        if _stale else []
    _stale_addition_affected = sorted(_STALE_SENSITIVE & addition_inns) \
        if _stale else []
    _no_lab_values = egfr is None and potassium is None and inr is None
    if lab_age_days is None:
        lab_freshness = {
            "status": "LAB_AGE_NOT_SUPPLIED", "lab_age_days": None,
            "threshold_days": 30, "affected_salts": [],
            "affected_baseline_salts": [], "affected_addition_salts": [],
            "message": ("Lab age not supplied; freshness not assessed "
                        "and no freshness clearance is claimed."),
            "provenance": "lab_freshness_rule_clinician_review_pending"}
    elif _no_lab_values:
        _sensitive_any = sorted(set(_stale_affected)
                                | set(_stale_addition_affected))
        lab_freshness = {
            "status": "LAB_AGE_SUPPLIED_NO_LABS",
            "lab_age_days": lab_age_days, "threshold_days": 30,
            "affected_salts": _sensitive_any,
            "affected_baseline_salts": _stale_affected,
            "affected_addition_salts": _stale_addition_affected,
            "message": (f"Lab age ({lab_age_days} days) supplied but no "
                        "actual lab values (eGFR, potassium, INR) were "
                        "supplied; there are no labs whose freshness "
                        "could be claimed - clinician to supply/review "
                        "actual results."
                        + (f" The stated age is also >30 days (stale) "
                           f"with {', '.join(_sensitive_any)} in the "
                           "regimen; fresh labs are required before any "
                           "clearance." if _sensitive_any else "")),
            "provenance": "lab_freshness_rule_clinician_review_pending"}
    elif lab_age_days <= 30:
        lab_freshness = {
            "status": "LAB_FRESH", "lab_age_days": lab_age_days,
            "threshold_days": 30, "affected_salts": [],
            "affected_baseline_salts": [], "affected_addition_salts": [],
            "message": "Labs are <=30 days old.",
            "provenance": "lab_freshness_rule_clinician_review_pending"}
    elif _stale_affected or _stale_addition_affected:
        if _stale_addition_affected and _stale_affected:
            _stale_message = (
                "Labs are >30 days old; baseline safety clearance "
                "suspended until fresh labs are reviewed, and the "
                "addition(s) involving "
                f"{', '.join(_stale_addition_affected)} were assessed "
                "against stale labs - recheck with fresh labs.")
        elif _stale_addition_affected:
            _stale_message = (
                "Labs are >30 days old; the addition(s) involving "
                f"{', '.join(_stale_addition_affected)} were assessed "
                "against stale labs - recheck with fresh labs before "
                "relying on this delta assessment.")
        else:
            _stale_message = (
                "Labs are >30 days old; baseline safety clearance "
                "suspended until fresh labs are reviewed.")
        lab_freshness = {
            "status": "LAB_STALE_RECHECK", "lab_age_days": lab_age_days,
            "threshold_days": 30,
            "affected_salts": sorted(set(_stale_affected)
                                     | set(_stale_addition_affected)),
            "affected_baseline_salts": _stale_affected,
            "affected_addition_salts": _stale_addition_affected,
            "message": _stale_message,
            "provenance": "lab_freshness_rule_clinician_review_pending"}
    else:
        lab_freshness = {
            "status": "LAB_STALE_NO_AFFECTED_BASELINE_SALT",
            "lab_age_days": lab_age_days, "threshold_days": 30,
            "affected_salts": [],
            "affected_baseline_salts": [], "affected_addition_salts": [],
            "message": ("Labs are >30 days old (stale), but no narrow-"
                        "therapeutic-index / renal-sensitive salt "
                        "(metformin, digoxin, lithium, acenocoumarol, "
                        "warfarin, methotrexate) is in the baseline or "
                        "additions; no clearance is suspended by this "
                        "rule and freshness is not claimed - clinician "
                        "to verify lab recency."),
            "provenance": "lab_freshness_rule_clinician_review_pending"}
    _stale_recheck = lab_freshness["status"] == "LAB_STALE_RECHECK"

    collapsed_baseline: list[dict] = []
    baseline_not_collapsed: list[dict] = []
    for alert in static_alerts:
        if not alert["is_baseline_pair"] or alert["is_delta"]:
            continue
        never, reason = _never_collapse(alert, salt_by_inn)
        _stale_pair = sorted(set(alert["pair"]) & set(_stale_affected))
        if _stale_pair:
            baseline_not_collapsed.append({**alert, "never_collapse_reason":
                f"LAB_STALE_RECHECK: labs {lab_age_days} days old (>30); "
                f"baseline collapse blocked for pair involving "
                f"{', '.join(_stale_pair)} until fresh labs are reviewed"
                + (f"; also never auto-collapses: {reason}" if never else ""),
                "visibility": "visible, expandable, audit-logged"})
        elif never:
            baseline_not_collapsed.append({**alert, "never_collapse_reason": reason,
                                           "visibility": "visible, expandable, audit-logged"})
        elif baseline_reviewed and labs_safe:
            collapsed_baseline.append({
                **alert, "collapse_status": "collapsed_baseline_reviewed",
                "collapse_rationale": ("Stable low/moderate baseline pair, baseline "
                                       "previously reviewed with supplied safe labs "
                                       f"(eGFR {egfr}, potassium {potassium}"
                                       + (f", INR {inr}" if inr is not None else "")
                                       + "); collapsed "
                                       "is not deleted - expandable and audit-logged, "
                                       "re-alerts on any drug/dose/lab change."),
                "audit_log": {"baseline_reviewed": True, "labs": labs,
                              "expires_on": "any regimen or lab change"},
            })
        else:
            baseline_not_collapsed.append({
                **alert, "never_collapse_reason":
                "baseline not reviewed" if not baseline_reviewed
                else f"collapse gate not met ({'; '.join(lab_gate_reasons)})",
                "visibility": "visible, expandable, audit-logged"})

    # ---- duplication (hidden salts / cumulative dose) ----
    duplication_alerts: list[dict] = []
    for entry in salts:
        if len(entry["sources"]) < 2:
            continue
        total = entry["total_daily_dose_mg"]
        dose_complete = entry["dose_complete"]
        freq_assumed = any(x["frequency_is_assumption"] for x in entry["sources"])
        # Headline must carry the assumptions, not bury them (audit P1-6).
        dose_note = ""
        if not dose_complete:
            dose_note = (f" Total incomplete: at least {total:g}mg/day from known "
                         "strengths; source(s) with unverified strength not "
                         "included - verify strip strength."
                         if total is not None else
                         " Total unknown: strength unverified for source(s) - "
                         "verify strip strength before any dose conclusion.")
        if freq_assumed:
            dose_note += " Frequency assumed (default per strip) - verify actual frequency."
        common = {
            "total_daily_dose_mg": total,
            "total_is_lower_bound": not dose_complete and total is not None,
            "dose_complete": dose_complete,
            "frequency_assumed": freq_assumed,
            "sources": entry["sources"], "is_delta": entry["in_additions"],
        }
        if entry["inn"] == "paracetamol":
            cap_consider = 2000 if (weight is not None and weight < 50) else 3000
            if total is not None and total > 4000:
                level, headline = "major", "computed total exceeds 4g/day absolute ceiling"
            elif total is not None and (total > 3500 or total > cap_consider * 1.25):
                level, headline = "major", (
                    f"computed total {total:g}mg/day approaches the 4g/day ceiling "
                    f"and exceeds the {cap_consider}mg/day consideration cap")
            elif total is not None and total > cap_consider:
                level, headline = "moderate", f"computed total exceeds {cap_consider}mg/day consideration cap for this patient"
            else:
                level, headline = "moderate", "hidden duplication - verify total daily paracetamol from all sources"
            duplication_alerts.append({
                "salt": entry["inn"], "level": level, "syndrome": "duplication",
                "headline": headline + "." + dose_note,
                "cap_consider_mg": cap_consider,
                "cap_basis": ("weight <50kg" if cap_consider == 2000
                              else "default older-adult consideration cap; "
                                   "patient-specific cap needs weight/frailty/liver review"),
                **common,
                "mechanism": ("Paracetamol is hidden inside combination strips; "
                              "hazard is cumulative daily dose across all sources, "
                              "not a single co-dose."),
                "safer_alternative": (
                    "Clinician/pharmacist to consider capping total paracetamol at "
                    "2-3g/day in an older/low-weight patient; absolute max 4g/day "
                    "from all sources. Verify actual frequency of each strip."),
                "lab_to_order": "Consider LFTs if supratherapeutic ingestion is suspected.",
                "provenance": [{"type": "MECHANISTIC_CLASS_RULE",
                                "citation_status": "no_pair_citation_class_rule_clinician_review_pending",
                                "note": "cumulative-dose calculation; frequency assumptions flagged per source and in headline"}],
            })
        else:
            duplication_alerts.append({
                "salt": entry["inn"], "level": "moderate", "syndrome": "duplication",
                "headline": (f"{entry['inn']} arrives from multiple brands - "
                             "duplicate therapy." + dose_note),
                **common,
                "mechanism": "Same active salt in more than one brand/strip; total exposure may exceed intended dose.",
                "safer_alternative": "Clinician/pharmacist to reconcile brands and consider a single source at the intended dose.",
                "lab_to_order": "Clinician to consider monitoring relevant to this salt.",
                "provenance": [{"type": "MECHANISTIC_CLASS_RULE",
                                "citation_status": "no_pair_citation_class_rule_clinician_review_pending"}],
            })
    # Same-class NSAID duplication (different salts, same class).
    nsaids = [e for e in salts if "nsaid" in _classes(e)]
    if len(nsaids) > 1:
        duplication_alerts.append({
            "salt": None, "level": "major", "syndrome": "duplication",
            "headline": "multiple oral NSAIDs - duplicate class therapy",
            "total_daily_dose_mg": None, "total_is_lower_bound": False,
            "dose_complete": False, "frequency_assumed": False,
            "sources": [{"inn": e["inn"], "sources": e["sources"]} for e in nsaids],
            "mechanism": "Two oral NSAIDs add GI/renal/CV risk without added analgesic benefit.",
            "safer_alternative": "Clinician to consider a single NSAID at lowest dose/shortest duration, or non-NSAID analgesia.",
            "lab_to_order": "Consider creatinine, potassium, BP and haemoglobin review.",
            "provenance": [{"type": "MECHANISTIC_CLASS_RULE",
                            "citation_status": "no_pair_citation_class_rule_clinician_review_pending"}],
            "is_delta": any(e["in_additions"] for e in nsaids),
        })

    # ---- lab-drift alerts ----
    lab_alerts: list[dict] = []
    notes: list[str] = []

    def lab_alert(level, title, mechanism, alternative, lab, salts_involved,
                  code=None):
        lab_alerts.append({
            "level": level, "syndrome": "lab_drift", "title": title,
            "code": code,
            "mechanism": mechanism, "safer_alternative": alternative,
            "lab_to_order": lab, "salts": salts_involved,
            "provenance": [{"type": "LAB_RULE", "labs": labs,
                            "citation_status":
                                "lab_rule_clinician_review_pending"}],
        })

    has = lambda inn: inn in salt_by_inn  # noqa: E731
    by_class = lambda cls: [e["inn"] for e in salts if cls in _classes(e)]  # noqa: E731

    if egfr is not None:
        if has("metformin") and egfr < 30:
            fdc_note = ""
            brands = {s["brand"] for s in salt_by_inn["metformin"]["sources"]}
            if any(b and "glycomet" in b.lower() for b in brands):
                fdc_note = (" Glycomet-GP is a fixed-dose combination: stopping it "
                            "also withdraws glimepiride (the tablet cannot be "
                            "half-stopped), and glimepiride itself carries higher "
                            "hypoglycaemia risk at this eGFR - replacement glycaemic "
                            "therapy must be planned, not assumed to continue.")
            lab_alert("major",
                      "Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
                      f"eGFR {egfr} mL/min/1.73m2 is below the label threshold of 30; "
                      "metformin accumulation raises lactic-acidosis risk." + fdc_note,
                      "Clinician to discontinue metformin-containing therapy and "
                      "consider a renal-safer alternative (e.g. linagliptin as a "
                      "clinician-considered option, subject to cost/history), with "
                      "glucose monitoring during transition.",
                      "Consider repeat creatinine/eGFR, electrolytes, bicarbonate/lactate if unwell, and glucose review.",
                      ["metformin"] + (["glimepiride"] if has("glimepiride") else []),
                      code="METFORMIN_EGFR_RED")
        elif has("metformin") and egfr < 45:
            lab_alert("moderate",
                      "Metformin caution at eGFR 30-44 (amber zone)",
                      f"eGFR {egfr} mL/min/1.73m2: initiation not recommended in this "
                      "range; benefit/risk reassessment and closer monitoring advised.",
                      "Clinician to consider dose review, sick-day guidance, and more frequent renal monitoring.",
                      "Consider creatinine/eGFR trend and B12.",
                      ["metformin"], code="METFORMIN_EGFR_AMBER")
        if egfr < 30 and by_class("thiazide_diuretic"):
            lab_alert("moderate",
                      "Thiazide efficacy likely reduced at eGFR <30 - review diuretic choice",
                      f"eGFR {egfr}: hydrochlorothiazide efficacy is likely reduced "
                      "(CLICK showed chlorthalidone, not HCTZ, retaining effect in "
                      "stage 4 CKD - do not claim HCTZ 'stops working').",
                      "Clinician to review diuretic choice, electrolytes and BP; assess cause of eGFR fall (AKI vs CKD progression).",
                      "Consider electrolytes, creatinine trend and BP review.",
                      by_class("thiazide_diuretic"), code="THIAZIDE_EGFR_AMBER")
        if egfr < 30 and (by_class("arb") or by_class("ace_inhibitor")):
            lab_alert("moderate",
                      "ARB/ACE inhibitor review at eGFR <30",
                      f"eGFR {egfr}: review telmisartan/ARB (or ACE inhibitor) for "
                      "hyperkalaemia, hypotension and AKI contribution; assess cause of the fall.",
                      "Clinician to review continuation/dose with nephrology input where available; sick-day rules counselling.",
                      "Consider potassium, creatinine trend and BP.",
                      by_class("arb") + by_class("ace_inhibitor"),
                      code="RAAS_EGFR_AMBER")
        if egfr < 45 and by_class("nsaid"):
            lab_alert("major",
                      "Oral NSAID with eGFR <45 - renal risk",
                      f"eGFR {egfr} with an oral NSAID in the regimen: AKI and fluid/BP risks are amplified.",
                      "Clinician to consider avoiding oral NSAID; consider paracetamol within cap or topical therapy for localised pain.",
                      "Consider creatinine, potassium and BP within ~3-7 days.",
                      by_class("nsaid"), code="NSAID_EGFR_RED")
        if egfr < 45 and has("digoxin"):
            lab_alert("moderate", "Digoxin caution at reduced eGFR",
                      f"eGFR {egfr}: digoxin clearance falls; toxicity risk rises.",
                      "Clinician to consider dose/level review.",
                      "Consider digoxin level, potassium and ECG.", ["digoxin"],
                      code="DIGOXIN_EGFR_AMBER")
        if egfr < 30 and by_class("sulfonylurea") and not (
                has("metformin") and has("glimepiride")):
            # else glimepiride hypoglycaemia already inside metformin FDC card (P1-3)
            lab_alert("moderate",
                      "Sulfonylurea hypoglycaemia risk at eGFR <30",
                      f"eGFR {egfr}: reduced metabolite elimination raises sulfonylurea hypoglycaemia risk.",
                      "Clinician to review sulfonylurea choice/dose and hypoglycaemia counselling.",
                      "Consider glucose monitoring review.", by_class("sulfonylurea"),
                      code="SULFONYLUREA_EGFR_AMBER")

    if potassium is not None:
        # Context-aware potassium (reaudit-01 P1-5): abnormal K+ is
        # always flagged; amplification wording only when the relevant
        # drug context is actually present. K+ <=3.0 is major in its
        # own right; hypokalaemia is never silent.
        raas_context = (by_class("arb") + by_class("ace_inhibitor")
                        + by_class("potassium_sparing_diuretic")
                        + (["trimethoprim"] if has("trimethoprim") else []))
        hypo_context = ((["digoxin"] if has("digoxin") else [])
                        + by_class("qt_prolonging") + by_class("diuretic")
                        + by_class("arb") + by_class("ace_inhibitor"))
        if potassium >= 5.5:
            lab_alert("major", "Hyperkalaemia - urgent clinician review",
                      f"Potassium {potassium} mmol/L requires urgent review in "
                      "its own right"
                      + ("; regimen includes RAAS/potassium-raising therapy "
                         f"({', '.join(sorted(set(raas_context)))}) that may contribute."
                         if raas_context else
                         "; no RAAS/potassium-raising drug in this regimen "
                         "explains it - confirm result and cause."),
                      "Clinician to assess urgently per local hyperkalaemia protocol; review culprit drugs.",
                      "Consider repeat potassium, ECG, creatinine/eGFR.",
                      sorted(set(raas_context)),
                      code="HYPERKALEMIA_DRIFT_RED")
        elif potassium > 5.0:
            lab_alert("moderate",
                      "Potassium above 5.0 on RAAS-active therapy"
                      if raas_context else
                      "Potassium above 5.0 - lab flag, confirm result/cause",
                      f"Potassium {potassium} mmol/L: "
                      + ("review ARB/ACE/diuretic/trimethoprim contribution."
                         if raas_context else
                         "no RAAS/potassium-raising drug in this regimen; "
                         "flagged as an abnormal result, no drug "
                         "amplification is claimed."),
                      "Clinician to consider dose review and dietary/supplement review.",
                      "Consider repeat potassium and creatinine.",
                      sorted(set(raas_context)),
                      code="HYPERKALEMIA_DRIFT_AMBER")
        if potassium < 3.0:
            lab_alert("major", "Hypokalaemia - urgent clinician review",
                      f"Potassium {potassium} mmol/L is severely low and "
                      "urgent in its own right (arrhythmia, muscle weakness)"
                      + ("; regimen context amplifies risk: "
                         + ", ".join(sorted(set(hypo_context)))
                         + " (digoxin toxicity / QT arrhythmia / diuretic loss)."
                         if hypo_context else
                         "; no digoxin/QT/diuretic/RAAS drug in this "
                         "regimen - confirm result and cause."),
                      "Clinician to assess urgently per local hypokalaemia protocol; consider potassium correction and culprit review.",
                      "Consider repeat electrolytes, magnesium and ECG.",
                      sorted(set(hypo_context)), code="HYPOKALEMIA_RED")
        elif potassium < 3.5:
            lab_alert("moderate",
                      "Hypokalaemia amplifies digoxin/QT risk"
                      if (has("digoxin") or by_class("qt_prolonging")) else
                      "Hypokalaemia - lab flag, confirm result/cause",
                      f"Potassium {potassium} mmol/L: "
                      + ("low potassium increases digoxin toxicity and QT "
                         "arrhythmia risk with the drugs in this regimen."
                         if (has("digoxin") or by_class("qt_prolonging"))
                         else "abnormal result flagged in its own right; "
                              "no digoxin/QT drug in this regimen, so no "
                              "amplification is claimed."
                              + (" Diuretic/RAAS therapy may contribute."
                                 if hypo_context else "")),
                      "Clinician to consider potassium correction and culprit review.",
                      "Consider repeat electrolytes, magnesium and ECG.",
                      sorted(set(hypo_context)), code="HYPOKALEMIA_AMBER")

    anticoagulants = by_class("anticoagulant")
    # INR compounding (WP1, clinician-review-pending). DEVIATION from
    # the blueprint's INN list (peak audit fix P1-6a): scope is now
    # class-based - ANY resolved salt carrying the systemic "nsaid"
    # class or the "antiplatelet" class compounds, plus the blueprint
    # antiplatelet INNs checked defensively via inn+usan (aspirin is
    # the canonical INN; acetylsalicylic acid resolves to aspirin).
    # This intentionally produces MORE compounding warnings than the
    # blueprint list (e.g. ketorolac, etoricoxib, mefenamic acid,
    # cilostazol, dipyridamole now compound) - clinician-review-
    # pending. Topical diclofenac still does NOT trigger: topical
    # forms ("diclofenac gel", "Volini Gel") never resolve to a
    # systemic salt in this engine (UNMAPPED/unknown_drug; the OCR
    # layer labels them TOPICAL_NOT_SYSTEMIC and never engine-
    # evaluates them as oral medicines), so no regimen salt carries
    # the nsaid class from a topical product.
    _COMPOUNDING_INNS = {"aspirin", "acetylsalicylic acid", "clopidogrel",
                         "prasugrel", "ticagrelor", "aceclofenac",
                         "ibuprofen", "diclofenac", "naproxen"}
    _compounding_present = any(
        _classes(e) & {"nsaid", "antiplatelet"}
        or e["inn"] in _COMPOUNDING_INNS
        or str(e.get("usan") or "").lower() in _COMPOUNDING_INNS
        for e in salts)
    _inr_compound_note = (
        " Compounded by concurrent antiplatelet/NSAID therapy."
        if inr is not None and inr > 3.5 and _compounding_present else "")
    # Dual vitamin-K-antagonist therapy (audit #2): two distinct
    # coumarin salts (acenocoumarol + warfarin) are duplicate
    # anticoagulation, not two independent therapies. Same INR > 3.5
    # trigger as the antiplatelet/NSAID compounding note above, for
    # consistency: at INR 3.0-3.5 the amber card fires without this
    # note, and at INR <= 3.0 no INR card fires at all. No broad
    # same-class duplication card is added (scope); this compounding
    # note on the INR card is the disclosure.
    _vka_salts = sorted({e["inn"] for e in salts
                         if e["inn"] in ("acenocoumarol", "warfarin")})
    _dual_vka_note = (
        " Compounded by dual Vitamin K antagonist therapy ("
        + " + ".join(_vka_salts)
        + ") - duplicate anticoagulation."
        if inr is not None and inr > 3.5 and len(_vka_salts) > 1
        else "")
    _inr_compound_note += _dual_vka_note
    if inr is not None and not anticoagulants:
        notes.append("INR supplied but no anticoagulant in regimen: no INR effect modelled (not applicable).")
    elif inr is not None and anticoagulants:
        if inr > 4.0:
            lab_alert("major", "INR above 4 on coumarin anticoagulant - bleeding risk",
                      f"INR {inr} on {', '.join(anticoagulants)}: supratherapeutic for most indications; indication-specific target must be confirmed."
                      + _inr_compound_note,
                      "Clinician to review per local anticoagulation protocol; assess bleeding, interacting drugs, diet and adherence.",
                      "Consider repeat INR and haemoglobin.", anticoagulants,
                      code="INR_DRIFT_RED")
        elif inr > 3.0:
            lab_alert("moderate", "INR above 3 on coumarin anticoagulant - review target",
                      f"INR {inr}: above range for many indications (some valve targets differ - confirm indication)."
                      + _inr_compound_note,
                      "Clinician to review dose, interactions and bleeding symptoms.",
                      "Consider repeat INR.", anticoagulants,
                      code="INR_DRIFT_AMBER")

    # ---- mechanistic triads / class combinations ----
    # Baseline syndromes surface as baseline_visible cards: reviewed
    # never means silenced (audit-01 P0-5).
    triad_cards: list[dict] = []

    def triad_status(inns: list[str]) -> str:
        if any(i in addition_inns and i not in baseline_inns for i in inns) \
                or not baseline_reviewed:
            return "new_delta"
        return "baseline_visible"

    arb_ace = by_class("arb") + by_class("ace_inhibitor")
    diuretics = by_class("diuretic")
    nsaids_inns = by_class("nsaid")
    antiplatelets = by_class("antiplatelet")

    triple_bleed = bool(anticoagulants and antiplatelets and nsaids_inns)
    if arb_ace and diuretics and nsaids_inns:
        inns = arb_ace + diuretics + nsaids_inns
        age_note = " Age 65+ adds renal/GI risk." if (age or 0) >= 65 else ""
        prov = [{"type": "MECHANISTIC_CLASS_RULE", "salts": inns,
                 "citation_status": "no_pair_citation_class_rule_clinician_review_pending"}]
        ofda = _openfda_provenance(
            ["triple_whammy_arb_leg", "triple_whammy_diuretic_leg",
             "telmisartan_ibuprofen_aki", "hydrochlorothiazide_ibuprofen_aki"],
            data_dir)
        if ofda:
            prov.append(ofda)
        triad_cards.append(_card(
            "triple_whammy_aki", "major",
            [a for a in static_alerts if a["syndrome"] == "renal_bp_blunting"],
            "ARB/ACE inhibitor + diuretic + NSAID ('triple whammy') increases "
            "acute kidney injury risk, highest in the first weeks and with "
            "dehydration/illness/older age/CKD; NSAID also blunts BP control."
            + age_note + " One baseline tablet may already supply two legs.",
            "Clinician to consider avoiding/holding oral NSAID pending review; "
            "consider paracetamol within a stated total daily cap (2-3g/day "
            "consideration in older/low-weight patients, 4g absolute max) or "
            "topical diclofenac for localised knee pain (not with oral NSAID). "
            "Counsel on sick-day rules.",
            "Consider creatinine, potassium and BP within ~3-7 days if NSAID "
            "was taken (sooner if unwell/dehydrated).",
            prov, triad_status(nsaids_inns)))
    if triple_bleed:
        prov = [{"type": "MECHANISTIC_CLASS_RULE",
                 "salts": anticoagulants + antiplatelets + nsaids_inns,
                 "citation_status": "no_pair_citation_class_rule_clinician_review_pending"}]
        ofda = _openfda_provenance(["warfarin_nsaid_gi_haemorrhage"], data_dir)
        if ofda:
            prov.append(ofda)
        triad_cards.append(_card(
            "triple_bleed", "major",
            [a for a in static_alerts if a["syndrome"] in ("gi_bleed", "bleed_antithrombotic")],
            "Anticoagulant + antiplatelet + NSAID stacks three bleeding mechanisms.",
            "Clinician to consider avoiding oral NSAID; review antithrombotic indications/durations and gastroprotection with the treating team.",
            "Consider INR (if coumarin), haemoglobin and bleeding review.",
            prov, triad_status(nsaids_inns + anticoagulants + antiplatelets)))
    serotonergic = by_class("serotonergic")
    if len(serotonergic) >= 2:
        constituents = [a for a in static_alerts
                        if set(a["pair"]) <= set(serotonergic)]
        maoi = bool(by_class("maoi_activity"))
        level = "major" if (maoi or len(serotonergic) >= 3) else max(
            [a["level"] for a in constituents] + ["moderate"],
            key=lambda lv: SEVERITY_RANK[lv])
        triad_cards.append(_card(
            "serotonin_syndrome", level, constituents,
            f"Multiple serotonergic agents ({', '.join(serotonergic)}) increase serotonin syndrome risk, especially with MAOI activity, dose increases, or overdose.",
            "Clinician to review necessity/combination, counsel on agitation, clonus, hyperthermia and diarrhoea, and seek specialist advice before combining.",
            "Consider clinical review; no single lab confirms serotonin syndrome.",
            [{"type": "MECHANISTIC_CLASS_RULE", "salts": serotonergic,
              "citation_status": "no_pair_citation_class_rule_clinician_review_pending"}],
            triad_status(serotonergic)))
    qt = by_class("qt_prolonging")
    if len(qt) >= 2:
        constituents = [a for a in static_alerts if set(a["pair"]) <= set(qt)]
        escalated = len(qt) >= 3 or (potassium is not None and potassium < 3.5)
        level = "major" if escalated else max(
            [a["level"] for a in constituents] + ["moderate"],
            key=lambda lv: SEVERITY_RANK[lv])
        triad_cards.append(_card(
            "dual_qt", level, constituents,
            f"Multiple QT-prolonging agents ({', '.join(qt)}) additively prolong QT; risk rises with hypokalaemia/hypomagnesaemia, bradycardia and congenital long QT."
            + (" Escalated to major: >=3 QT agents or potassium <3.5."
               if escalated else
               " Severity moderate for 2 agents without dose/QTc/electrolyte "
               "context; escalates to major with >=3 agents, K+ <3.5, or known long QT."),
            "Clinician to consider alternatives, ECG and electrolyte correction before combining.",
            "Consider ECG (QTc), potassium and magnesium.",
            [{"type": "MECHANISTIC_CLASS_RULE", "salts": qt,
              "citation_status": "no_pair_citation_class_rule_clinician_review_pending"}],
            triad_status(qt)))

    # ---- grouped cards ----
    grouped: list[dict] = list(triad_cards)
    covered_syndromes = {c["syndrome"] for c in triad_cards}
    if "triple_whammy_aki" in covered_syndromes:
        covered_syndromes.add("renal_bp_blunting")
    if "triple_bleed" in covered_syndromes:
        covered_syndromes.update({"gi_bleed", "bleed_antithrombotic"})
    # Constituent pairs absorbed by serotonin/QT triads (audit P1-4 dedup).
    absorbed_pairs = set()
    for c in triad_cards:
        if c["syndrome"] in ("serotonin_syndrome", "dual_qt"):
            for a in c["sub_alerts"]:
                absorbed_pairs.add(tuple(a["pair"]))

    # Syndrome-grouped delta pairs; boilerplate ddinter_pair and NSAID
    # additional flags fold into syndrome cards when present (P1-2).
    delta_alerts = [a for a in static_alerts if a["is_delta"]
                    and SEVERITY_RANK[a["level"]] >= SEVERITY_RANK["moderate"]
                    and tuple(a["pair"]) not in absorbed_pairs]
    foldable = {"ddinter_pair", "hypoglycaemia", "glycaemic_interference"}
    by_syndrome: dict[str, list[dict]] = {}
    folded: list[dict] = []
    for a in delta_alerts:
        if a["syndrome"] in covered_syndromes:
            continue
        if a["syndrome"] in foldable and a["level"] != "major" and triad_cards:
            folded.append(a)
            continue
        by_syndrome.setdefault(a["syndrome"], []).append(a)
    syndrome_cards: list[dict] = []
    # Syndrome-card severity is a mechanistic claim separate from pair
    # grade (P0-3): aspirin+oral NSAID GI-bleed card stays Major even
    # though aceclofenac+aspirin pair grade is cited Moderate.
    # Only GI-bleed (aspirin+NSAID syndrome claim) and lithium toxicity
    # carry a card-level floor; DAPT / digoxin-spironolactone /
    # warfarin-methotrexate cards take their (floored) pair grade, so a
    # Moderate pair is never headlined Major (reaudit-01 P1-3/P1-6).
    _syndrome_floor = {"gi_bleed": "major", "lithium_toxicity": "major"}
    for syndrome, alerts in sorted(by_syndrome.items()):
        level = max([a["level"] for a in alerts]
                    + ([_syndrome_floor[syndrome]] if syndrome in _syndrome_floor else []),
                    key=lambda lv: SEVERITY_RANK[lv])
        first = alerts[0]
        prov = [p for a in alerts for p in a["provenance"]]
        if syndrome == "gi_bleed":
            ofda = _openfda_provenance(
                ["aspirin_nsaid_gi_haemorrhage",
                 "aspirin_ibuprofen_gi_haemorrhage"], data_dir)
            if ofda:
                prov.append(ofda)
        if syndrome == "digoxin_toxicity":
            ofda = _openfda_provenance(
                ["digoxin_amiodarone_bradycardia",
                 "digoxin_amiodarone_drug_interaction"], data_dir)
            if ofda:
                prov.append(ofda)
        syndrome_cards.append(_card(
            syndrome, level, alerts,
            " ".join(a["mechanism"] for a in alerts)
            + (" Syndrome-card severity (mechanistic rule) may exceed the "
               "cited pair grade shown in sub-alerts; pair grade and card "
               "severity are separate claims."
               if syndrome in _syndrome_floor else ""),
            first["safer_alternative"], first["lab_to_order"],
            prov, "new_delta"))
    grouped.extend(syndrome_cards)
    if folded:
        # Attach to triple-whammy card if present, else first syndrome/triad
        # card; provenance + mechanism retained as additional pair flags.
        target = next((c for c in grouped if c["syndrome"] == "triple_whammy_aki"),
                      grouped[0] if grouped else None)
        if target is not None:
            target["additional_pair_flags"] = folded
            target["sub_alerts"] = list(target["sub_alerts"]) + folded
            target["provenance"] = list(target["provenance"]) + [
                p for a in folded for p in a["provenance"]]
            target["mechanism_and_source"] += (
                " Additional moderate pair flags grouped here (not separate "
                "cards): " + "; ".join(
                    f"{'+'.join(a['pair'])} ({a['level']}): {a['mechanism']}"
                    for a in folded))

    for d in duplication_alerts:
        status = "new_delta" if (d["is_delta"] or not baseline_reviewed) \
            else "baseline_visible"
        card = _card(
            "duplication", d["level"], [d],
            d["mechanism"] + f" Headline: {d['headline']}",
            d["safer_alternative"], d["lab_to_order"],
            d["provenance"], status)
        card["id"] = "duplication:" + str(d.get("salt") or d["headline"])
        card["title"] = SYNDROME_TITLES["duplication"] + f" - {d['headline']}"
        grouped.append(card)
    if lab_alerts:
        # One grouped lab-drift card, sub-findings retained (audit P1-3).
        level = max((a["level"] for a in lab_alerts),
                    key=lambda lv: SEVERITY_RANK[lv])
        headline = max(lab_alerts, key=lambda a: SEVERITY_RANK[a["level"]])
        card = _card(
            "lab_drift", level, lab_alerts,
            " ".join(f"{a['title']}: {a['mechanism']}" for a in lab_alerts),
            headline["safer_alternative"], headline["lab_to_order"],
            [p for a in lab_alerts for p in a["provenance"]], "lab_drift")
        card["title"] = headline["title"] + (
            f" (+{len(lab_alerts) - 1} related lab finding(s))"
            if len(lab_alerts) > 1 else "")
        card["id"] = "lab_drift:grouped"
        grouped.append(card)
    # Never-collapse baseline pairs surface as cards even when reviewed:
    # Major, NTI/anticoagulant, QT/serotonergic moderate+ (audit P0-5).
    for a in baseline_not_collapsed:
        salt_classes = set()
        for inn in a["pair"]:
            salt_classes |= _classes(salt_by_inn.get(inn, {}))
        surface = a["level"] == "major" or bool(
            salt_classes & {"nti_high_alert", "anticoagulant",
                            "qt_prolonging", "serotonergic"}) or a["syndrome"] in {
            "gi_bleed", "bleed_antithrombotic", "lithium_toxicity",
            "digoxin_toxicity", "mtx_toxicity"}
        if not surface or a["syndrome"] in covered_syndromes:
            continue
        if tuple(a["pair"]) in absorbed_pairs:
            continue
        if any(tuple(x["pair"]) == tuple(a["pair"])
               for c in grouped for x in c["sub_alerts"] if "pair" in x):
            continue
        _floor = {"gi_bleed": "major", "lithium_toxicity": "major"}
        grouped.append(_card(
            a["syndrome"],
            max([a["level"]] + ([_floor[a["syndrome"]]]
                                if a["syndrome"] in _floor else []),
                key=lambda lv: SEVERITY_RANK[lv]),
            [a], a["mechanism"],
            a["safer_alternative"], a["lab_to_order"], a["provenance"],
            "baseline_never_collapsed" if a["level"] == "major"
            else "baseline_visible"))

    # Dedupe cards by (syndrome, delta_status), keep highest severity.
    dedup: dict[tuple[str, str], dict] = {}
    for c in grouped:
        # Lab/duplication cards are per-finding, not per-syndrome.
        k = (c["id"] if c["syndrome"] in ("lab_drift", "duplication")
             else c["syndrome"], c["delta_status"])
        if k not in dedup or SEVERITY_RANK[c["severity"]] > SEVERITY_RANK[dedup[k]["severity"]]:
            dedup[k] = c
    grouped_cards = sorted(dedup.values(),
                           key=lambda c: (-SEVERITY_RANK[c["severity"]], c["syndrome"]))

    new_cards = [c for c in grouped_cards if c["delta_status"] in ("new_delta", "lab_drift")]
    baseline_visible_cards = [c for c in grouped_cards
                              if c["delta_status"] in ("baseline_visible",
                                                       "baseline_never_collapsed")]
    visible_major = sum(1 for a in baseline_not_collapsed if a["level"] == "major")
    # Status can never be NO_NEW when cards, visible baseline alerts,
    # unknown-severity pairs, or coverage gaps are present (P0-1/4/6).
    if unassessed:
        # Gaps/unknown-severity/unknown inputs dominate status even when
        # cards fire; cards remain in grouped_cards and summary counts them.
        overall = "UNASSESSED_PRESENT"
    elif grouped_cards or baseline_not_collapsed or _stale_recheck:
        overall = "ACTION_REQUIRED"
    else:
        overall = "NO_NEW_ALERTS_ASSESSED"
    labs_phrase = (
        f"labs supplied (eGFR {egfr}, potassium {potassium}"
        + (f", INR {inr}" if inr is not None else "")
        + ("; INR missing on anticoagulant - collapse blocked"
           if inr is None and anticoagulants else "") + ")"
        if egfr is not None and potassium is not None
        else "labs NOT supplied in full - collapse not applied, no labs-reviewed claim")
    summary = (
        f"{len(new_cards)} new delta/lab card(s); "
        f"{len(baseline_visible_cards)} baseline visible card(s); "
        f"{len(baseline_not_collapsed)} baseline alert(s) remain visible "
        f"({visible_major} major); "
        f"{len(collapsed_baseline)} collapsed (expandable, audit-logged); "
        f"{len(unknown_severity_pairs)} unknown-severity pair(s); "
        f"{len(unassessed_pairs)} pair coverage gap(s) UNASSESSED; "
        f"{sum(1 for u in unassessed if u['type'] == 'unknown_drug')} "
        f"unassessed input(s); {labs_phrase}."
        # Freshness caveat always rides in the summary (P1-4): a stale
        # or lab-less evaluation must never read as a clean clearance.
        + (f" LAB_STALE_RECHECK: labs {lab_age_days} days old (>30)"
           + (f" with {', '.join(_stale_affected)} in baseline - "
              "baseline safety clearance suspended until fresh labs "
              "are reviewed" if _stale_affected else "")
           + (f"; addition(s) involving "
              f"{', '.join(_stale_addition_affected)} assessed against "
              "stale labs - recheck with fresh labs"
              if _stale_addition_affected else "")
           + "."
           if _stale_recheck else "")
        + (f" LAB_STALE_NO_AFFECTED_BASELINE_SALT: labs {lab_age_days} "
           "days old (>30) - stale labs; no narrow-therapeutic-index / "
           "renal-sensitive salt in baseline or additions, so no "
           "clearance is suspended by this rule, but lab freshness is "
           "NOT claimed; clinician to verify lab recency."
           if lab_freshness["status"]
           == "LAB_STALE_NO_AFFECTED_BASELINE_SALT" else "")
        + (f" LAB_AGE_SUPPLIED_NO_LABS: lab age {lab_age_days} days "
           "supplied but no lab values (eGFR, potassium, INR) supplied; "
           "no freshness claim is made."
           if lab_freshness["status"] == "LAB_AGE_SUPPLIED_NO_LABS"
           else ""))
    # "0 new" prefix only with a real reviewed baseline (P1-3): an
    # empty/unreviewed baseline was never reviewed, so the claim must
    # not fire for additions-only or unreviewed evaluations.
    if overall == "NO_NEW_ALERTS_ASSESSED" and baseline_inns \
            and baseline_reviewed:
        summary = "0 new alerts — baseline reviewed; " + summary
    elif overall == "NO_NEW_ALERTS_ASSESSED" and not baseline_inns:
        summary = ("No baseline regimen supplied - delta framing not "
                   "applicable; " + summary)

    return {
        "engine_version": ENGINE_VERSION,
        "overall_status": overall,
        "salts": salts,
        "resolved_inputs": resolved,
        "static_alerts": static_alerts,
        "static_alert_count": len(static_alerts),
        "static_alert_counts_by_level": {
            lv: sum(1 for a in static_alerts if a["level"] == lv)
            for lv in ("major", "moderate", "minor")},
        "unknown_severity_pairs": unknown_severity_pairs,
        "unknown_severity_pair_count": len(unknown_severity_pairs),
        "static_alert_counts_by_grade_source": {
            src: sum(1 for a in static_alerts if a["grade_source"] == src)
            for src in sorted({a["grade_source"] for a in static_alerts})},
        "static_alert_threshold": "graded Major/Moderate/Minor rows only, grade source per alert (cited curated file > DDInter > rules overlay, never max-merged); intra-FDC intended pairs excluded; Unknown-severity rows and absent pairs are UNASSESSED coverage gaps, never counted as alerts or as safety",
        "grouped_cards": grouped_cards,
        "new_alert_card_count": len(new_cards),
        "baseline_visible_card_count": len(baseline_visible_cards),
        "visible_card_count": len(grouped_cards),
        "has_unassessed_gaps": bool(unassessed),
        "baseline_summary": summary,
        "summary": summary,
        "collapsed_baseline": collapsed_baseline,
        "baseline_alerts_not_collapsed": baseline_not_collapsed,
        "duplication_alerts": duplication_alerts,
        "lab_alerts": lab_alerts,
        "lab_freshness": lab_freshness,
        "unassessed": unassessed,
        "coverage": {
            "salts_resolved": len(salts),
            "pairs_total_cross_brand": assessed_pairs + len(unassessed_pairs),
            "pairs_assessed": assessed_pairs,
            "pairs_graded": len(static_alerts),
            "pairs_unknown_severity": len(unknown_severity_pairs),
            "pairs_unassessed": len(unassessed_pairs),
            "pairs_coverage_gap": len(unassessed_pairs),
            "class_unassessed_salts": classless,
            "intra_fdc_pairs_excluded": sorted(list(p) for p in intra_fdc_pairs),
            "ddinter_available": ddinter_prov["ddinter_available"],
        },
        "disclaimer": DISCLAIMER,
        "provenance": {
            "brand_map_source": map_source,
            **ddinter_prov,
            "overlay": "mechanism/action overlay, clinician-review-pending; DDInter bulk carries severity only",
            "labs_supplied": labs, "notes": notes,
            "baseline_reviewed": baseline_reviewed,
            "labs_safe_for_collapse": labs_safe,
            "lab_freshness": lab_freshness,
            "lab_gate_reasons": lab_gate_reasons,
            "missing_labs_for_collapse": missing_labs,
        },
        "counts_are_computed": True,
        "evaluated_in_ms": round((time.perf_counter() - started) * 1000, 2),
    }
