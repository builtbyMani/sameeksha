#!/usr/bin/env python3
"""Sameeksha pre-clinical reference benchmark runner.

Pre-clinical reference benchmark — not clinical validation. No patients, no outcomes.
Deck numbers may only be cited from the benchmark_results.json this script writes.

Usage:
    .venv/bin/python scripts/benchmark_30_cases.py --cases benchmark_30_cases.json \
        --out benchmark_results.json [--expected-sha256 <hex>]

Exit codes: 0 = safety gates pass AND every case passes,
1 = safety gate failed (suppressed Major > 0 or UNASSESSED coverage < 100%),
2 = schema / freeze-hash / engine-unavailable error (no trustworthy run),
3 = case failure(s) with safety gates passing (a failing run must never
exit 0 and be quoted as a pass; distinct from the safety-gate code 1).
The runner never edits the cases file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any, Callable

LABELLING = (
    "Pre-clinical reference benchmark (constructed cases) — "
    "not clinical validation, no patients, no outcomes."
)
COMPARATOR_DEFINITION = (
    "Static = same underlying data, all unordered salt pairs, every "
    "Minor/Moderate/Major record shown interruptively, no delta/lab gating. "
    "Sameeksha = same data + FDC decomposition + delta/lab gating."
)
VALID_SETS = {"published", "adversarial", "negative", "fixture"}
CASE_ID_RE = re.compile(r"^[A-Z][A-Z0-9_-]{1,15}$")
MAJOR_WORDS = {"major", "red", "contraindication", "contraindicated", "critical", "high"}

# Canonical rule/syndrome vocabulary = the ids src/engine actually emits
# (grouped_cards[].id / syndrome, normalised). Case files should use these;
# the aliases below exist only so older drafts (plan/fixture vocabulary)
# still match the real engine instead of silently missing. Aliases are
# resolved on BOTH sides (expected rule and engine item ids).
RULE_ID_ALIASES = {
    "triple_whammy_arb_diuretic_nsaid": "triple_whammy_aki",
    "triple_whammy": "triple_whammy_aki",
    "gi_bleed_aspirin_nsaid": "gi_bleed",
    "gi_bleed_risk": "gi_bleed",
    # Engine lab-drift card id is "lab_drift:<title>"; normalised below.
    "metformin_egfr_below_30": "lab_drift_metformin_contraindicated_at_egfr_30_lactic_acidosis_risk",
    "metformin_contraindicated_egfr_below_30": "lab_drift_metformin_contraindicated_at_egfr_30_lactic_acidosis_risk",
    "sulfonylurea_egfr_below_30": "lab_drift_sulfonylurea_hypoglycaemia_risk_at_egfr_30",
    "sulfonylurea_hypoglycaemia_egfr_below_30": "lab_drift_sulfonylurea_hypoglycaemia_risk_at_egfr_30",
    "hidden_paracetamol_duplication": "duplication_paracetamol",
    "paracetamol_duplication": "duplication_paracetamol",
    "hidden_salt_duplication": "duplication",
}


def canonical_rule_id(value: Any) -> str:
    normed = _norm(value)
    return RULE_ID_ALIASES.get(normed, normed)


# ---------------------------------------------------------------- utilities
def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _salt_name(value: Any) -> str:
    """'telmisartan 40mg' -> 'telmisartan'; dicts -> name/salt field."""
    if isinstance(value, dict):
        # Real engine salts use "inn"; stub/legacy use name/salt/drug.
        value = (value.get("inn") or value.get("name") or value.get("salt")
                 or value.get("drug") or "")
    text = str(value).strip().lower()
    text = re.sub(r"\b\d+(\.\d+)?\s*(mg|mcg|g|ml|iu)\b", "", text)
    return _norm(text)


def wilson_ci(successes: int, total: int, z: float = 1.96) -> dict | None:
    if total == 0:
        return None
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return {
        "successes": successes,
        "total": total,
        "proportion": round(p, 4),
        "wilson_95ci": [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)],
        "display": f"{successes}/{total}",
    }


def percentile_nearest_rank(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return round(ordered[rank - 1], 3)


def canonical_cases_sha256(cases: Any) -> str:
    """Hash of the cases array only, so the hash can live in the same file."""
    blob = json.dumps(cases, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- schema
class SchemaError(ValueError):
    pass


def validate_cases(data: Any) -> list[str]:
    """Return warnings; raise SchemaError on structural problems."""
    warnings: list[str] = []
    if not isinstance(data, dict):
        raise SchemaError("top level must be a JSON object")
    for key in ("benchmark_version", "labelling", "cases"):
        if key not in data:
            raise SchemaError(f"missing top-level key: {key}")
    if "not clinical validation" not in str(data["labelling"]).lower():
        warnings.append("labelling does not contain 'not clinical validation'")
    cases = data["cases"]
    if not isinstance(cases, list) or not cases:
        raise SchemaError("cases must be a non-empty list")
    seen: set[str] = set()
    for i, case in enumerate(cases):
        where = f"cases[{i}]"
        if not isinstance(case, dict):
            raise SchemaError(f"{where} must be an object")
        for key in ("case_id", "set", "title", "patient", "baseline_brands",
                    "added_brands", "expected"):
            if key not in case:
                raise SchemaError(f"{where} missing key: {key}")
        cid = case["case_id"]
        if not CASE_ID_RE.match(str(cid)):
            raise SchemaError(f"{where}.case_id invalid: {cid!r}")
        if cid in seen:
            raise SchemaError(f"duplicate case_id: {cid}")
        seen.add(cid)
        if case["set"] not in VALID_SETS:
            raise SchemaError(f"{cid}.set must be one of {sorted(VALID_SETS)}")
        for field in ("baseline_brands", "added_brands"):
            if not isinstance(case[field], list):
                raise SchemaError(f"{cid}.{field} must be a list")
            for entry in case[field]:
                if not (isinstance(entry, str) or
                        (isinstance(entry, dict) and entry.get("brand"))):
                    raise SchemaError(f"{cid}.{field} entries need a 'brand'")
        expected = case["expected"]
        if not isinstance(expected, dict):
            raise SchemaError(f"{cid}.expected must be an object")
        for key in ("must_alert_interruptive", "must_return_unassessed_for"):
            if key in expected and not isinstance(expected[key], list):
                raise SchemaError(f"{cid}.expected.{key} must be a list")
        if case["set"] == "published":
            source = case.get("source") or {}
            if not source.get("citation") or not source.get("url_or_doi"):
                warnings.append(f"{cid}: published case without verified citation/url_or_doi")
            if source.get("type") == "ddinter":
                warnings.append(f"{cid}: published case sourced only from DDInter (circularity risk)")
        if case.get("lab_drift") and not expected.get("drift_must_alert_interruptive"):
            warnings.append(f"{cid}: lab_drift without expected.drift_must_alert_interruptive")
        if case["set"] == "negative" and expected.get("must_alert_interruptive"):
            warnings.append(f"{cid}: negative control has must_alert_interruptive entries")
    counts = {s: sum(1 for c in cases if c["set"] == s) for s in VALID_SETS}
    if not data.get("fixture"):
        expected_counts = {"published": 10, "adversarial": 10, "negative": 10}
        for s, n in expected_counts.items():
            if counts[s] != n:
                warnings.append(f"set '{s}' has {counts[s]} cases, plan requires {n}")
    return warnings


# ---------------------------------------------------------------- engine glue
def _brands(entries: list) -> list[str]:
    return [e if isinstance(e, str) else str(e["brand"]) for e in entries]


def _labs(case: dict, drift_value: Any = None) -> dict:
    patient = case.get("patient") or {}
    raw = patient.get("labs") or {}
    labs = {
        "egfr": raw.get("egfr", raw.get("egfr_ml_min")),
        "inr": raw.get("inr"),
        "potassium": raw.get("potassium", raw.get("k_mmol_l")),
        "age": patient.get("age", raw.get("age")),
        "hba1c": raw.get("hba1c_pct", raw.get("hba1c")),
    }
    drift = case.get("lab_drift")
    if drift and drift_value is not None:
        field_map = {"egfr_ml_min": "egfr", "k_mmol_l": "potassium"}
        labs[field_map.get(drift["field"], drift["field"])] = drift_value
    return {k: v for k, v in labs.items() if v is not None}


def _item_salts(item: dict) -> set[str]:
    """Salts for an alert item, wherever the engine puts them: top-level
    salts/pair, grouped-card sub_alerts (pair/salts/salt), and mechanistic
    provenance salts (e.g. the triple-whammy triad)."""
    salts: set[str] = set()
    for key in ("salts", "drugs", "drug_pair", "pair"):
        value = item.get(key)
        if isinstance(value, list):
            salts.update(_salt_name(v) for v in value)
        elif value:
            salts.add(_salt_name(value))
    for key in ("drug_a", "drug_b", "salt"):
        if item.get(key):
            salts.add(_salt_name(item[key]))
    for sub in item.get("sub_alerts") or []:
        if isinstance(sub, dict):
            salts.update(_item_salts(sub))
    for prov in item.get("provenance") or []:
        if isinstance(prov, dict) and isinstance(prov.get("salts"), list):
            salts.update(_salt_name(v) for v in prov["salts"])
    return {s for s in salts if s}


def _alert_identity(item: dict) -> str:
    """One interruptive alert = one identity, even when the engine reports
    it twice (grouped card + lab_alerts/duplication_alerts entry for the
    same alert). Distinct pairs sharing a generic title stay distinct
    because the salt set is part of the identity."""
    syndrome = _norm(item.get("syndrome") or "")
    salts = ",".join(sorted(_item_salts(item)))
    if syndrome == "duplication" or _norm(item.get("id") or "").startswith("duplication"):
        return f"duplication:{salts}"
    title = _norm(item.get("title") or item.get("headline") or "")
    if title:
        return f"title:{title}|{salts}"
    ident = canonical_rule_id(item.get("id") or item.get("rule_or_pair")
                              or item.get("rule") or json.dumps(item, sort_keys=True))
    return f"id:{ident}|{salts}"


def _alert_items(result: dict) -> list[dict]:
    """Interruptive alerts = grouped cards + duplication + lab alerts,
    deduped by alert identity (see _alert_identity)."""
    items: list[dict] = []
    seen: set[str] = set()
    for key in ("grouped_cards", "duplication_alerts", "lab_alerts"):
        for entry in result.get(key) or []:
            item = entry if isinstance(entry, dict) else {"title": str(entry)}
            ident = _alert_identity(item)
            if ident in seen:
                continue
            seen.add(ident)
            items.append(item)
    return items


def _item_ids(item: dict) -> set[str]:
    ids = set()
    for key in ("id", "rule_or_pair", "rule", "syndrome", "title", "name"):
        if item.get(key):
            ids.add(_norm(item[key]))
            ids.add(canonical_rule_id(item[key]))
    return ids


def _is_major(item: dict) -> bool:
    sev = _norm(item.get("severity") or item.get("level") or "")
    return any(word in sev.split("_") for word in MAJOR_WORDS)


def _severity_bucket(value: Any) -> str:
    sev = _norm(value or "")
    if sev in MAJOR_WORDS:
        return "major"
    return sev  # moderate / minor / unknown / ""


def _matches(must: Any, items: list[dict]) -> bool:
    """A must_alert entry fires if its (alias-resolved) rule id matches an
    item id/syndrome, or all its salts co-occur in one interruptive item.
    When the expectation states a severity and the item carries one, the
    severity bucket must match exactly — a moderate expectation must not
    be satisfied by a major card that merely shares a salt, and vice versa."""
    if isinstance(must, str):
        must = {"rule_or_pair": must}
    rule = canonical_rule_id(must.get("rule_or_pair") or must.get("rule") or "")
    salts = {_salt_name(s) for s in must.get("salts") or []}
    want_severity = _severity_bucket(must.get("severity"))
    for item in items:
        item_severity = _severity_bucket(item.get("severity") or item.get("level"))
        if want_severity and item_severity and want_severity != item_severity:
            continue
        if rule and rule in _item_ids(item):
            return True
        if salts and salts.issubset(_item_salts(item)):
            return True
    return False


def _unassessed_names(result: dict) -> set[str]:
    names: set[str] = set()
    for entry in result.get("unassessed") or []:
        if isinstance(entry, dict):
            for key in ("salt", "drug", "name", "brand", "input"):
                if entry.get(key):
                    names.add(_norm(entry[key]))
                    names.add(_salt_name(entry[key]))
        else:
            names.add(_norm(entry))
            names.add(_salt_name(entry))
    return names


def _expected_dose_mg(value: Any) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*mg\b", str(value).lower())
    return float(match.group(1)) if match else None


def _decomposition_check(case: dict, result: dict) -> tuple[int, int, list[str]]:
    """Expected brand -> salts vs the engine's actual schema:
    salts[] = {inn, sources: [{brand, input, dose_mg}]}, plus
    resolved_inputs[] = {input, brand, salts: [{inn, dose_mg}]}.
    Legacy/stub {name, brand} entries are also accepted. When the expected
    salt states a dose (e.g. 'telmisartan 40mg') and the engine reports a
    dose for that brand/salt, the doses must agree."""
    expected = (case.get("expected") or {}).get("decomposition") or {}
    if not expected:
        return 0, 0, []
    engine_salts: set[str] = set()
    by_brand: dict[str, set[str]] = {}
    dose_by_brand_salt: dict[tuple[str, str], float] = {}

    def record(brand: Any, salt: Any, dose: Any = None) -> None:
        name = _salt_name(salt)
        if not name:
            return
        engine_salts.add(name)
        if brand:
            by_brand.setdefault(_norm(brand), set()).add(name)
            if isinstance(dose, (int, float)):
                dose_by_brand_salt[(_norm(brand), name)] = float(dose)

    for entry in result.get("salts") or []:
        if isinstance(entry, dict):
            record(entry.get("brand"), entry)
            for source in entry.get("sources") or []:
                if isinstance(source, dict):
                    record(source.get("brand") or source.get("input"), entry,
                           source.get("dose_mg"))
        else:
            record(None, entry)
    for resolved in result.get("resolved_inputs") or []:
        if not isinstance(resolved, dict):
            continue
        brand = resolved.get("brand") or resolved.get("input")
        for salt in resolved.get("salts") or []:
            dose = salt.get("dose_mg") if isinstance(salt, dict) else None
            record(brand, salt, dose)

    ok, failures = 0, []
    for brand, salts in expected.items():
        want = {_salt_name(s) for s in salts}
        have = by_brand.get(_norm(brand), engine_salts)
        missing = want - have
        dose_errors = []
        for salt in salts:
            want_dose = _expected_dose_mg(salt)
            have_dose = dose_by_brand_salt.get((_norm(brand), _salt_name(salt)))
            if want_dose is not None and have_dose is not None \
                    and abs(want_dose - have_dose) > 1e-9:
                dose_errors.append(
                    f"{_salt_name(salt)} dose {have_dose:g}mg != expected {want_dose:g}mg")
        if not missing and not dose_errors:
            ok += 1
        else:
            detail = []
            if missing:
                detail.append(f"missing {sorted(missing)}")
            detail += dose_errors
            failures.append(f"decomposition {brand}: {'; '.join(detail)}")
    return ok, len(expected), failures


def _suppressed_majors(result: dict, interruptive: list[dict]) -> int:
    suppressed: set[str] = set()
    for entry in result.get("collapsed_baseline") or []:
        item = entry if isinstance(entry, dict) else {"title": str(entry)}
        if _is_major(item):
            suppressed.add(_norm(item.get("id") or item.get("rule_or_pair")
                                 or item.get("title") or json.dumps(item, sort_keys=True)))
    # A static Major that was collapsed and never surfaced interruptively.
    collapsed_ids = set()
    for entry in result.get("collapsed_baseline") or []:
        if isinstance(entry, dict):
            collapsed_ids.update(_item_ids(entry))
    for entry in result.get("static_alerts") or []:
        if isinstance(entry, dict) and _is_major(entry) and (_item_ids(entry) & collapsed_ids):
            if not _matches({"rule_or_pair": entry.get("id") or entry.get("rule_or_pair") or "",
                             "salts": sorted(_item_salts(entry)), "severity": "major"},
                            interruptive):
                suppressed.add(_norm(entry.get("id") or entry.get("title") or "static_major"))
    return len(suppressed)


# ---------------------------------------------------------------- stub engine
def stub_evaluate_regimen(baseline, additions, labs, baseline_reviewed=True):
    """Deterministic stub for runner tests / fixture only. NOT the real engine;
    results produced with it are labelled engine=stub and must never reach a deck."""
    brands = list(baseline or []) + list(additions or [])
    text = " ".join(brands).lower()
    salts, unassessed = [], []
    known = {
        "telma-h": ["telmisartan", "hydrochlorothiazide"],
        "glycomet-gp 1": ["metformin", "glimepiride"],
        "atorva 20": ["atorvastatin"],
        "ecosprin 75": ["aspirin"],
        "zerodol-p": ["aceclofenac", "paracetamol"],
        "dolo-650": ["paracetamol"],
        "metformin": ["metformin"],
        "lisinopril": ["lisinopril"],
    }
    for brand in brands:
        mapped = known.get(str(brand).strip().lower())
        if mapped:
            salts += [{"name": s, "brand": brand} for s in mapped]
        else:
            unassessed.append({"salt": str(brand), "status": "UNASSESSED"})
    salt_names = {s["name"] for s in salts}
    cards, lab_alerts, duplication = [], [], []
    static = []
    if {"telmisartan", "hydrochlorothiazide", "aceclofenac"} <= salt_names:
        cards.append({"id": "triple_whammy_aki", "syndrome": "triple_whammy_aki",
                      "severity": "major",
                      "salts": ["telmisartan", "hydrochlorothiazide", "aceclofenac"]})
        static.append(dict(cards[-1]))
    if {"aspirin", "aceclofenac"} <= salt_names:
        cards.append({"id": "gi_bleed", "syndrome": "gi_bleed", "severity": "major",
                      "salts": ["aspirin", "aceclofenac"]})
        static.append(dict(cards[-1]))
    if {"metformin", "lisinopril"} <= salt_names:
        # Mirrors the measured DDInter 2.0 Moderate row: this pair is NOT a
        # clean negative control (see BENCHMARK.md). Stub only.
        cards.append({"id": "ddinter_pair", "syndrome": "ddinter_pair",
                      "severity": "moderate", "salts": ["lisinopril", "metformin"]})
        static.append(dict(cards[-1]))
    if [s["name"] for s in salts].count("paracetamol") > 1:
        duplication.append({"id": "duplication:paracetamol", "syndrome": "duplication",
                            "severity": "moderate", "salt": "paracetamol",
                            "salts": ["paracetamol"]})
    egfr = (labs or {}).get("egfr")
    if "metformin" in salt_names and egfr is not None and egfr < 30:
        lab_alerts.append({
            "id": "lab_drift:Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
            "syndrome": "lab_drift", "severity": "major",
            "title": "Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
            "salts": ["metformin", "glimepiride"] if "glimepiride" in salt_names
                     else ["metformin"]})
    if "glimepiride" in salt_names and egfr is not None and egfr < 30:
        lab_alerts.append({
            "id": "lab_drift:Sulfonylurea hypoglycaemia risk at eGFR <30",
            "syndrome": "lab_drift", "severity": "moderate",
            "title": "Sulfonylurea hypoglycaemia risk at eGFR <30",
            "salts": ["glimepiride"]})
    return {
        "salts": salts, "static_alerts": static, "static_alert_count": len(static),
        "grouped_cards": cards, "collapsed_baseline": [],
        "duplication_alerts": duplication, "lab_alerts": lab_alerts,
        "unassessed": unassessed,
        "disclaimer": "Stub engine — fixture only, not clinical validation.",
        "provenance": {"engine": "stub"}, "counts_are_computed": True,
    }


def _ensure_repo_root_on_path() -> None:
    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)


def load_real_engine() -> Callable:
    _ensure_repo_root_on_path()
    try:
        from src.engine import evaluate_regimen  # type: ignore
    except Exception as exc:  # noqa: BLE001 - report, don't fabricate
        raise SchemaError(
            f"real engine unavailable (src.engine.evaluate_regimen): {exc}. "
            "Use --engine stub only for fixture tests."
        ) from exc
    return evaluate_regimen


# ---------------------------------------------------------------- core run
def run_benchmark(data: dict, engine_fn: Callable, *, engine_label: str = "real",
                  cases_sha256: str = "", environment: str = "localhost") -> dict:
    warnings = validate_cases(data)
    per_case, failures = [], []
    latencies: list[float] = []
    totals = {
        "static": 0, "sameeksha": 0, "suppressed_major": 0,
        "recall_ok": 0, "recall_total": 0,
        "must_ok": 0, "must_total": 0,
        "neg_false": 0, "neg_total": 0,
        "coverage_ok": 0, "coverage_total": 0,
        "decomp_ok": 0, "decomp_total": 0,
        "drift_ok": 0, "drift_total": 0,
    }
    engine_provenance: dict = {}

    for case in data["cases"]:
        expected = case.get("expected") or {}
        baseline, additions = _brands(case["baseline_brands"]), _brands(case["added_brands"])
        drift = case.get("lab_drift")
        labs_final = _labs(case, drift["to"] if drift else None)
        start = time.perf_counter()
        result = engine_fn(baseline, additions, labs_final,
                           baseline_reviewed=case.get("baseline_reviewed", True))
        latency_ms = (time.perf_counter() - start) * 1000
        latencies.append(latency_ms)
        if not isinstance(result, dict):
            raise SchemaError(f"{case['case_id']}: engine did not return a dict")
        engine_provenance = engine_provenance or dict(result.get("provenance") or {})

        interruptive = _alert_items(result)
        static_count = result.get("static_alert_count")
        if static_count is None:
            static_count = len(result.get("static_alerts") or [])
        suppressed = _suppressed_majors(result, interruptive)
        case_failures: list[str] = []

        must_alert = expected.get("must_alert_interruptive") or []
        fired, missed = [], []
        for must in must_alert:
            label = (must.get("rule_or_pair") if isinstance(must, dict) else str(must)) or "unnamed"
            hit = _matches(must, interruptive)
            (fired if hit else missed).append(label)
            totals["must_total"] += 1
            totals["must_ok"] += 1 if hit else 0
            # major_recall counts major-severity expectations only; the
            # all-severities count is reported separately as must_alert_recall.
            if _severity_bucket((must or {}).get("severity")
                                if isinstance(must, dict) else "") == "major":
                totals["recall_total"] += 1
                totals["recall_ok"] += 1 if hit else 0
        if missed:
            case_failures.append(f"missed must-alert: {missed}")

        false_interruptive: list[str] = []
        for banned in expected.get("must_not_alert_interruptive") or []:
            if _matches(banned, interruptive):
                false_interruptive.append(
                    banned.get("rule_or_pair") if isinstance(banned, dict) else str(banned))
        max_alerts = expected.get("max_interruptive_alerts")
        if max_alerts is not None and len(interruptive) > max_alerts:
            case_failures.append(
                f"interruptive alerts {len(interruptive)} > ceiling {max_alerts}")
        if false_interruptive:
            case_failures.append(f"must-not-alert fired: {false_interruptive}")

        if case["set"] == "negative":
            totals["neg_total"] += 1
            if interruptive:
                totals["neg_false"] += 1
                case_failures.append(
                    f"negative control fired {len(interruptive)} interruptive alert(s)")

        unassessed_returned = sorted(_unassessed_names(result))
        for salt in expected.get("must_return_unassessed_for") or []:
            totals["coverage_total"] += 1
            if _norm(salt) in unassessed_returned or _salt_name(salt) in unassessed_returned:
                totals["coverage_ok"] += 1
            else:
                case_failures.append(f"UNASSESSED not returned for {salt!r}")

        decomp_ok, decomp_total, decomp_failures = _decomposition_check(case, result)
        totals["decomp_ok"] += decomp_ok
        totals["decomp_total"] += decomp_total
        case_failures += decomp_failures

        drift_ok = None
        if drift and expected.get("drift_must_alert_interruptive"):
            totals["drift_total"] += 1
            before = engine_fn(baseline, additions, _labs(case, drift["from"]),
                               baseline_reviewed=case.get("baseline_reviewed", True))
            before_items = _alert_items(before)
            drift_ok = all(
                _matches(m, interruptive) and not _matches(m, before_items)
                for m in expected["drift_must_alert_interruptive"]
            )
            totals["drift_ok"] += 1 if drift_ok else 0
            if not drift_ok:
                case_failures.append("lab-drift flip did not occur as expected")

        if suppressed:
            case_failures.append(f"suppressed Major pairs: {suppressed}")
        totals["static"] += int(static_count)
        totals["sameeksha"] += len(interruptive)
        totals["suppressed_major"] += suppressed

        per_case.append({
            "case_id": case["case_id"], "set": case["set"],
            "pass": not case_failures,
            "interruptive_alerts": len(interruptive),
            "interruptive_ids": sorted(
                canonical_rule_id(i.get("id") or i.get("syndrome") or i.get("title") or "")
                for i in interruptive),
            "static_interruptive_alerts": int(static_count),
            "collapsed_baseline_count": len(result.get("collapsed_baseline") or []),
            "must_alert_fired": fired, "must_alert_missed": missed,
            "false_interruptive": false_interruptive,
            "unassessed_returned": unassessed_returned,
            "decomposition_ok": decomp_ok == decomp_total,
            "suppressed_major_pairs": suppressed,
            "lab_drift_flip_ok": drift_ok,
            "latency_ms": round(latency_ms, 3),
            "failures": case_failures,
        })
        for what in case_failures:
            failures.append({"case_id": case["case_id"], "what": what, "root_cause": ""})

    coverage = wilson_ci(totals["coverage_ok"], totals["coverage_total"])
    safety_gates_pass = (
        totals["suppressed_major"] == 0
        and (totals["coverage_total"] == 0 or totals["coverage_ok"] == totals["coverage_total"])
    )
    reduction = None
    if totals["static"]:
        reduction = round(100 * (totals["static"] - totals["sameeksha"]) / totals["static"], 2)

    return {
        "labelling": LABELLING,
        "comparator_definition": data.get("comparator_definition") or COMPARATOR_DEFINITION,
        "benchmark_version": data.get("benchmark_version"),
        "fixture": bool(data.get("fixture")),
        "cases_sha256": cases_sha256,
        "cases_array_sha256": canonical_cases_sha256(data["cases"]),
        "git_commit": _git_commit(),
        "git_dirty": _git_dirty(),
        "run_at": datetime.now(timezone.utc).isoformat(),
        "engine": {
            "label": engine_label,
            "provenance": engine_provenance,
            "ddinter": _ddinter_stats(),
            "note": ("STUB ENGINE — fixture only, never cite on a deck."
                     if engine_label == "stub" else
                     "Counts are computed by the engine from loaded data; see provenance."),
        },
        "schema_warnings": warnings,
        "per_case": per_case,
        "summary": {
            "cases_total": len(per_case),
            "cases_passed": sum(1 for c in per_case if c["pass"]),
            "cases_failed": sum(1 for c in per_case if not c["pass"]),
            "all_cases_pass": all(c["pass"] for c in per_case),
            "major_recall": wilson_ci(totals["recall_ok"], totals["recall_total"]),
            "must_alert_recall": wilson_ci(totals["must_ok"], totals["must_total"]),
            "false_interruptive_rate": wilson_ci(totals["neg_false"], totals["neg_total"]),
            # ladip_total kept as a compat alias of sameeksha_total
            # (pre-rename consumers of benchmark_results.json).
            "alert_burden": {"sameeksha_total": totals["sameeksha"],
                             "ladip_total": totals["sameeksha"],
                             "static_total": totals["static"],
                             "reduction_pct": reduction},
            "suppression_safety_major_collapsed": totals["suppressed_major"],
            "coverage_honesty": coverage,
            "decomposition": wilson_ci(totals["decomp_ok"], totals["decomp_total"]),
            "lab_drift_flips": wilson_ci(totals["drift_ok"], totals["drift_total"]),
            "latency_ms": {
                "median": round(median(latencies), 3) if latencies else None,
                "p95": percentile_nearest_rank(latencies, 95),
                "environment": environment,
            },
            "safety_gates_pass": safety_gates_pass,
            "failures": failures,
        },
    }


def _git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=5, cwd=Path(__file__).resolve().parent.parent)
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def _git_dirty() -> bool | None:
    try:
        out = subprocess.run(["git", "status", "--porcelain"], capture_output=True,
                             text=True, timeout=5, cwd=Path(__file__).resolve().parent.parent)
        return bool(out.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


def _ddinter_stats() -> dict | None:
    _ensure_repo_root_on_path()
    try:
        from src.ddinter.store import DDInterStore  # type: ignore
        return DDInterStore().stats()
    except Exception:  # noqa: BLE001 - absence is reported, not invented
        return None


def exit_code_for(results: dict) -> int:
    """1 = safety gate failed (takes precedence), 3 = case failure(s) with
    safety gates passing, 0 = gates pass and every case passes."""
    summary = results["summary"]
    if not summary["safety_gates_pass"]:
        return 1
    if not summary["all_cases_pass"]:
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=LABELLING)
    parser.add_argument("--cases", required=True, help="benchmark_30_cases.json path")
    parser.add_argument("--out", default="benchmark_results.json")
    parser.add_argument("--expected-sha256", default=None,
                        help="frozen SHA-256 of the cases file bytes; mismatch aborts")
    parser.add_argument("--engine", choices=["real", "stub"], default="real")
    parser.add_argument("--environment", default="localhost")
    parser.add_argument("--print-sha256", action="store_true",
                        help="print file + cases-array SHA-256 and exit (freeze step)")
    args = parser.parse_args(argv)

    cases_path = Path(args.cases)
    if not cases_path.exists():
        print(f"ERROR: cases file not found: {cases_path}", file=sys.stderr)
        return 2
    digest = file_sha256(cases_path)
    try:
        data = json.loads(cases_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"ERROR: cases file is not valid JSON: {exc}", file=sys.stderr)
        return 2
    if args.print_sha256:
        print(f"file_sha256={digest}")
        print(f"cases_array_sha256={canonical_cases_sha256(data.get('cases'))}")
        return 0
    if args.expected_sha256 and args.expected_sha256.lower() != digest:
        print("ERROR: frozen-case SHA-256 mismatch — cases changed after freeze. "
              "Bump benchmark_version, re-freeze, rerun all cases.", file=sys.stderr)
        return 2
    frozen = data.get("frozen_cases_sha256")
    if frozen and frozen.lower() != canonical_cases_sha256(data.get("cases")):
        print("ERROR: frozen_cases_sha256 in file does not match cases array.", file=sys.stderr)
        return 2
    try:
        engine_fn = stub_evaluate_regimen if args.engine == "stub" else load_real_engine()
        results = run_benchmark(data, engine_fn, engine_label=args.engine,
                                cases_sha256=digest, environment=args.environment)
    except SchemaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    out_path = Path(args.out)
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
    summary = results["summary"]
    print(LABELLING)
    print(f"cases: {summary['cases_passed']}/{summary['cases_total']} passed; "
          f"alert burden Sameeksha {summary['alert_burden']['sameeksha_total']} vs "
          f"static {summary['alert_burden']['static_total']}; "
          f"suppressed Major {summary['suppression_safety_major_collapsed']}; "
          f"coverage {summary['coverage_honesty']}")
    for failure in summary["failures"]:
        print(f"  FAIL {failure['case_id']}: {failure['what']}")
    print(f"results written to {out_path}")
    code = exit_code_for(results)
    if code == 1:
        print("SAFETY GATE FAILED: suppressed Major > 0 or UNASSESSED coverage < 100%.",
              file=sys.stderr)
    elif code == 3:
        print(f"CASE FAILURES: {summary['cases_failed']}/{summary['cases_total']} "
              "case(s) failed (safety gates passed). This run must not be "
              "quoted as a pass.", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
