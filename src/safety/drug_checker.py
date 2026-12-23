"""Legacy prospective drug checker (quarantined semantics, Avishkaar v2).

This checker only knows the small legacy FAERS signal table. It therefore
can flag a known signal, but it can NEVER declare a drug/combination safe:
an unmapped drug is ``UNASSESSED`` and a mapped drug with no legacy signal
is ``NO_SIGNAL_IN_LEGACY_DB`` (not assessed for drug interactions — use the
v2 DDInter/engine path). Recommendations are clinician-facing review
prompts, never patient directives.
"""
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Dict, List, Optional

from src.faers.bulk_loader import FAERSDatabase
from src.normalization.rxnorm import normalize_drug_name
from src.patient.models import PatientProfile

UNASSESSED_BANNER = "UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)"
DISCLAIMER = (
    "Decision support only. This legacy checker searches a small signal table; "
    "absence of a flag is not evidence of safety. A clinician/pharmacist must "
    "review the full regimen, labs, allergies and indication before prescribing."
)


@dataclass
class DrugSafetyAssessment:
    new_drug_raw: str
    new_drug_normalized: str
    rxcui: str
    # CRITICAL_CONTRAINDICATION | HIGH_RISK | MODERATE_RISK |
    # UNASSESSED | NO_SIGNAL_IN_LEGACY_DB  (never a "compatible/safe" state)
    overall_safety_status: str
    risk_color: str
    allergy_flags: List[str]
    vulnerability_flags: List[str]
    flagged_combinations: List[Dict[str, Any]]
    recommendation: str
    mapping_status: str = "UNMAPPED"
    disclaimer: str = DISCLAIMER


CROSS_REACTIVITY_RULES = {
    "nsaid": [
        "aspirin", "ibuprofen", "naproxen", "ketorolac", "meloxicam",
        "celecoxib", "diclofenac", "aceclofenac", "mefenamic acid",
    ],
    "penicillin": ["amoxicillin", "ampicillin", "piperacillin", "penicillin v"],
    "sulfonamide": [
        "trimethoprim-sulfamethoxazole", "sulfasalazine",
        "sulfamethoxazole", "bactrim", "furosemide",
    ],
    "statin": ["simvastatin", "atorvastatin", "rosuvastatin", "pravastatin"],
}

_NSAIDS = set(CROSS_REACTIVITY_RULES["nsaid"])
_BLEED_RISK = _NSAIDS | {
    "warfarin", "acenocoumarol", "clopidogrel", "apixaban", "rivaroxaban",
    "dabigatran", "heparin",
}


class DrugSafetyChecker:
    def __init__(self, db: Optional[FAERSDatabase] = None):
        self.db = db or FAERSDatabase()

    def assess_new_drug(
        self,
        profile: PatientProfile,
        new_drug_name: str,
        dose: float = 0.0,
        dose_unit: str = "mg",
    ) -> DrugSafetyAssessment:
        norm_info = normalize_drug_name(new_drug_name)
        norm_drug = norm_info["normalized"]
        rxcui = norm_info.get("rxcui", "")
        mapping_status = norm_info.get("mapping_status", "UNMAPPED")

        allergy_flags: List[str] = []
        vulnerability_flags: List[str] = []
        flagged_combos: List[Dict[str, Any]] = []

        for allergy in profile.allergies:
            norm_allergy = normalize_drug_name(allergy)["normalized"]
            if norm_drug and norm_allergy and (
                norm_drug == norm_allergy
                or norm_drug in norm_allergy
                or norm_allergy in norm_drug
            ):
                allergy_flags.append(
                    f"DIRECT ALLERGY: patient record lists allergy to '{allergy}'."
                )
            for cls_name, drug_list in CROSS_REACTIVITY_RULES.items():
                if norm_drug in drug_list and (
                    norm_allergy in drug_list or cls_name in norm_allergy
                ):
                    allergy_flags.append(
                        f"CROSS-REACTIVITY WARNING: {new_drug_name} is in the "
                        f"'{cls_name}' class, matching recorded allergy '{allergy}'."
                    )

        if profile.age is not None and profile.age >= 65:
            vulnerability_flags.append(
                f"Older adult (age {profile.age}): consider renal function, "
                "frailty, polypharmacy and fall/bleed risk in clinician review."
            )

        for cond in profile.conditions:
            cond_lower = cond.lower()
            if ("renal" in cond_lower or "kidney" in cond_lower) and (
                norm_drug in _NSAIDS or norm_drug == "methotrexate"
            ):
                vulnerability_flags.append(
                    f"Renal condition ({cond}): clinician review of nephrotoxic "
                    f"risk, current eGFR/creatinine and potassium before any "
                    f"decision on {norm_drug}."
                )
            if ("liver" in cond_lower or "hepat" in cond_lower) and norm_drug in (
                "acetaminophen", "paracetamol", "amiodarone", "methotrexate",
            ):
                vulnerability_flags.append(
                    f"Hepatic condition ({cond}): clinician review of dose cap "
                    "and cumulative exposure from all sources."
                )
            if ("bleeding" in cond_lower or "ulcer" in cond_lower) and (
                norm_drug in _BLEED_RISK
            ):
                vulnerability_flags.append(
                    f"GI bleeding/ulcer history ({cond}): clinician review of "
                    "bleeding risk and gastroprotection before any decision."
                )

        active_meds = profile.get_active_medications()
        active_norms = [
            m.normalized_name or normalize_drug_name(m.drug_name)["normalized"]
            for m in active_meds
        ]

        if mapping_status == "MAPPED":
            for current_d in active_norms:
                pair = sorted([norm_drug, current_d])
                for sig in self.db.query_signals(pair):
                    flagged_combos.append({
                        "combo": " + ".join(pair),
                        "combo_size": 2,
                        "reaction": sig["adverse_event"],
                        "prr": sig["prr"],
                        "chi2": sig["chi_squared"],
                        "tier": sig["severity_tier"],
                        "cases": sig["case_count"],
                        "source": "Legacy FAERS signal table (secondary signal only)",
                    })
            if len(active_norms) >= 2:
                for existing_pair in combinations(active_norms, 2):
                    triple = sorted([norm_drug] + list(existing_pair))
                    for sig in self.db.query_signals(triple):
                        flagged_combos.append({
                            "combo": " + ".join(triple),
                            "combo_size": 3,
                            "reaction": sig["adverse_event"],
                            "prr": sig["prr"],
                            "chi2": sig["chi_squared"],
                            "tier": sig["severity_tier"],
                            "cases": sig["case_count"],
                            "source": "Legacy FAERS signal table (secondary signal only)",
                        })

        has_critical = any(c["tier"] == "CRITICAL" for c in flagged_combos)
        has_high = any(c["tier"] == "HIGH" for c in flagged_combos)

        if allergy_flags or has_critical:
            status, color = "CRITICAL_CONTRAINDICATION", "#DC2626"
            rec = (
                "Clinician review required: critical signal and/or documented "
                "allergy flagged. Consider a safer alternative and document the "
                "decision; do not rely on this legacy check alone."
            )
        elif mapping_status != "MAPPED":
            status, color = "UNASSESSED", "#6B6B6B"
            rec = (
                f"{UNASSESSED_BANNER}. '{new_drug_name}' could not be mapped to a "
                "known ingredient offline, so no interaction assessment was made."
            )
        elif has_high or len(flagged_combos) >= 3:
            status, color = "HIGH_RISK", "#E8C840"
            rec = (
                "Clinician review required: high-tier legacy signal(s) flagged. "
                "Consider alternatives, dose review and a monitoring/lab plan."
            )
        elif flagged_combos:
            status, color = "MODERATE_RISK", "#D4A5E5"
            rec = (
                "Clinician review advised: legacy signal(s) flagged. Review "
                "indication, dose, labs and monitoring before deciding."
            )
        else:
            status, color = "NO_SIGNAL_IN_LEGACY_DB", "#6B6B6B"
            rec = (
                "No signal in the small legacy table. This is NOT an assessment "
                "of safety and NOT a finding of compatibility — assess the full "
                "regimen in the v2 engine / current references."
            )

        return DrugSafetyAssessment(
            new_drug_raw=new_drug_name,
            new_drug_normalized=norm_drug,
            rxcui=rxcui,
            overall_safety_status=status,
            risk_color=color,
            allergy_flags=allergy_flags,
            vulnerability_flags=vulnerability_flags,
            flagged_combinations=flagged_combos,
            recommendation=rec,
            mapping_status=mapping_status,
        )
