"""Source-checked mechanism explanation overlay (Lane 2, 2026-12-25).

data/mechanism_overlay.json explains pairs that DDInter 2.0 already
grades (bulk DDInter carries severity only, no mechanism text). The
overlay NEVER grades or re-grades a pair - entries carry no
level/severity field - and is never badged as a DDInter record.
Pairs absent from DDInter belong in data/curated_pairs.json.

An entry is loaded only if it is source-checked: at least one source
with url + accessed date, a mechanism, a plain-language patient_line,
and clinician consider/review action wording. Anything else is
dropped, and the engine falls back to the honest severity-only
boilerplate ("mechanism not in bulk data") rather than inventing one.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

BADGE = "clinician-review-pending"
OVERLAY_TYPE = "mechanism_overlay_not_ddinter"

# Words that must never reach the patient layer (traffic-light UI).
PATIENT_LINE_BANNED = (
    "ddinter", "severity", "mechanism", "provenance", "unassessed",
    "moderate", "major", "minor", "syndrome", "contraindicated",
)

_CACHE: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}


def _valid(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if "level" in entry or "severity" in entry:
        return False  # overlay must never carry a grade
    if not (entry.get("drug_a") and entry.get("drug_b")
            and entry.get("mechanism") and entry.get("patient_line")
            and entry.get("clinician_action")):
        return False
    sources = entry.get("sources") or []
    if not sources or not all(
            isinstance(s, dict) and s.get("url") and s.get("accessed")
            for s in sources):
        return False
    line = str(entry["patient_line"]).lower()
    return not any(word in line for word in PATIENT_LINE_BANNED)


def load_mechanism_overlay(
        data_dir: Any = None) -> dict[tuple[str, str], dict[str, Any]]:
    base = (Path(data_dir) if data_dir
            else Path(__file__).resolve().parents[2] / "data")
    path = base / "mechanism_overlay.json"
    key = str(path)
    if key in _CACHE:
        return _CACHE[key]
    out: dict[tuple[str, str], dict[str, Any]] = {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        doc = {}
    for entry in (doc.get("pairs") or []) if isinstance(doc, dict) else []:
        if not _valid(entry):
            continue
        pair = tuple(sorted((str(entry["drug_a"]).strip().lower(),
                             str(entry["drug_b"]).strip().lower())))
        out[pair] = {
            "overlay_type": OVERLAY_TYPE,
            "badge": BADGE,
            "mechanism": entry["mechanism"],
            "evidence_strength": entry.get("evidence_strength"),
            "caveat": entry.get("caveat"),
            "clinician_action": entry["clinician_action"],
            "patient_line": entry["patient_line"],
            "patient_priority": entry.get("patient_priority") or 0,
            "sources": entry["sources"],
            "note": ("Explanation overlay only, clinician-review-pending; "
                     "pair grade is unchanged from its original source "
                     "and this overlay is not a DDInter record."),
        }
    _CACHE[key] = out
    return out


def generic_patient_line(delta_status: str) -> str:
    """Plain-language fallback when no source-checked line exists.

    Names no drug effect that has not been verified; ask-for-review
    wording only, no stop/start command, no technical words.
    """
    if delta_status in ("new_delta", "lab_drift"):
        return ("A new medicine together with your regular medicines "
                "needs a doctor or pharmacist check. Please ask them "
                "to review this before regular use.")
    return ("Two of your regular medicines need a doctor or pharmacist "
            "check together. Please ask them to review this at your "
            "next visit, or sooner if you feel unwell.")
