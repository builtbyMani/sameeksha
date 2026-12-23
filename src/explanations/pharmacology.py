"""Deterministic, clinician-facing mechanism overlay (Avishkaar v2).

No external LLM is called from this module and no patient data leaves the
process. Curated rules below are a small, badged overlay pending clinician
review — they are not a substitute for DDInter/current references, and an
unlisted combination returns an explicit UNASSESSED mechanism rather than
an invented explanation. Wording is review/consider/monitor language for
clinicians, never a directive to a patient.
"""
import logging
from typing import Dict, List, Optional

from src.normalization.rxnorm import normalize_drug_name

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Decision support only — clinician/pharmacist review required. "
    "Mechanism overlay pending clinician review; verify against current references."
)

PHARMACOLOGICAL_RULES: Dict[str, Dict[str, str]] = {
    "aspirin|ibuprofen|warfarin": {
        "mechanism": (
            "Additive bleeding risk: warfarin reduces vitamin-K-dependent "
            "clotting factors, aspirin irreversibly inhibits platelet COX-1, "
            "and ibuprofen adds reversible COX inhibition and gastric mucosal injury."
        ),
        "severity": "CRITICAL",
        "recommendation": (
            "Clinician review: consider whether the NSAID is needed, consider "
            "non-NSAID/topical options where appropriate, review INR and "
            "bleeding signs, and document the plan."
        ),
    },
    "amiodarone|amlodipine|simvastatin": {
        "mechanism": (
            "Amiodarone and amlodipine can increase simvastatin exposure "
            "(CYP3A4/P-gp effects), increasing muscle-toxicity risk."
        ),
        "severity": "HIGH",
        "recommendation": (
            "Clinician review: check current simvastatin dose limits with "
            "amiodarone/amlodipine in the product label, consider an "
            "alternative statin/dose, and review muscle symptoms/CK if indicated."
        ),
    },
    "methotrexate|naproxen|trimethoprim-sulfamethoxazole": {
        "mechanism": (
            "Trimethoprim adds antifolate effect and can reduce methotrexate "
            "clearance; NSAIDs can reduce renal prostaglandins/GFR. Combined "
            "use can increase methotrexate toxicity risk."
        ),
        "severity": "CRITICAL",
        "recommendation": (
            "Clinician review: consider alternative antimicrobial/analgesic "
            "choices, review CBC, creatinine and folate/rescue plans with "
            "the prescribing specialist."
        ),
    },
    "amiodarone|ciprofloxacin": {
        "mechanism": (
            "Additive QT prolongation (hERG/IKr effects) can increase "
            "torsades de pointes risk, especially with electrolyte disturbance."
        ),
        "severity": "HIGH",
        "recommendation": (
            "Clinician review: consider ECG/QTc and potassium/magnesium "
            "checks and whether an alternative antimicrobial is appropriate."
        ),
    },
    "clopidogrel|omeprazole": {
        "mechanism": (
            "Omeprazole inhibits CYP2C19, which can reduce clopidogrel "
            "bioactivation in some patients."
        ),
        "severity": "MODERATE",
        "recommendation": (
            "Clinician review: consider gastroprotection choice and timing "
            "against current cardiology/gastroenterology guidance."
        ),
    },
    "furosemide|lisinopril|naproxen": {
        "mechanism": (
            "ACE inhibitor + diuretic + NSAID ('triple whammy' class pattern) "
            "can reduce renal perfusion/filtration and increase acute kidney "
            "injury and hyperkalaemia risk."
        ),
        "severity": "HIGH",
        "recommendation": (
            "Clinician review: consider whether an oral NSAID is needed, "
            "review volume status/BP, and consider creatinine and potassium "
            "checks in ~3-7 days or sooner if clinically indicated."
        ),
    },
}


class PharmacologyExplainer:
    """Offline curated overlay. ``api_key`` accepted for legacy callers and ignored."""

    def __init__(self, api_key: Optional[str] = None):
        if api_key:
            logger.info(
                "PharmacologyExplainer: external LLM explanations are disabled "
                "in v2; using deterministic overlay only."
            )
        self.api_key = None

    def explain(
        self,
        drug_combo: List[str],
        adverse_event: str,
        prr: float,
        case_count: int,
    ) -> Dict[str, str]:
        norm_drugs = sorted(
            normalize_drug_name(d)["normalized"] for d in drug_combo
        )
        combo_key = "|".join(norm_drugs)
        drugs_display = " + ".join(d.title() for d in norm_drugs)
        signal_note = (
            f"Legacy signal table: {case_count} co-reports of "
            f"{adverse_event.title()} (PRR={prr:.2f}; a reporting statistic, "
            "not incidence or individual risk)."
        )

        rule = PHARMACOLOGICAL_RULES.get(combo_key)
        if rule:
            return {
                "mechanism": rule["mechanism"],
                "recommendation": rule["recommendation"],
                "full_narrative": (
                    f"{signal_note} Suspected mechanism (curated overlay, "
                    f"clinician-review pending): {rule['mechanism']} "
                    f"For clinician review: {rule['recommendation']} {DISCLAIMER}"
                ),
                "source": "Curated mechanism overlay (clinician-review pending)",
                "disclaimer": DISCLAIMER,
            }

        mechanism = (
            "UNASSESSED — mechanism not in curated overlay for "
            f"{drugs_display}. No mechanism has been inferred."
        )
        recommendation = (
            "Clinician/pharmacist review required against current interaction "
            "references before any prescribing decision."
        )
        return {
            "mechanism": mechanism,
            "recommendation": recommendation,
            "full_narrative": f"{signal_note} {mechanism} {recommendation} {DISCLAIMER}",
            "source": "UNASSESSED (no curated overlay entry)",
            "disclaimer": DISCLAIMER,
        }
