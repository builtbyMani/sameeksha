"""Legacy signal matcher (Avishkaar v2 quarantine semantics).

Removed: blind stable-duration suppression and the 0-100 priority score.
An alert may only be *collapsed* (expandable, audit-logged in the reason,
re-alerting on any regimen/lab/symptom change) when it fails Evans'
criteria, has no matching symptom, is LOW/MODERATE tier, and contains no
narrow-therapeutic-index / high-alert drug. Major-tier and NTI alerts are
never collapsed. Sorting is by severity tier, symptom match, then case
count — no composite score is exposed.
"""
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from typing import Any, Dict, List, Optional

from src.config import MIN_CASE_COUNT, MIN_CHI2_THRESHOLD, MIN_PRR_THRESHOLD
from src.faers.bulk_loader import FAERSDatabase
from src.normalization.rxnorm import normalize_drug_name
from src.patient.models import Medication, PatientProfile, Symptom
from src.analysis.temporal import TemporalEngine

# Never auto-collapse (EXECUTION.md locked correction 7).
NEVER_COLLAPSE_DRUGS = {
    "acenocoumarol", "warfarin", "methotrexate", "digoxin", "lithium",
    "phenytoin", "carbamazepine", "valproate", "valproic acid",
    "theophylline", "levothyroxine", "tacrolimus", "ciclosporin",
    "cyclosporine", "gentamicin", "amikacin", "tobramycin", "vancomycin",
}

_SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "LOW": 3}


@dataclass
class ClinicalAlert:
    combo_drugs: List[str]
    combo_str: str
    combo_size: int
    adverse_event: str
    severity_tier: str
    prr: float
    chi_squared: float
    case_count: int
    signal_strength: str
    patient_has_matching_symptom: bool
    matching_symptom_name: Optional[str]
    # Descriptive timing proximity only (unvalidated); None if not applicable.
    temporal_score: float
    # Legacy field names kept for API compatibility: True means *collapsed*
    # (expandable), never deleted/silenced.
    is_suppressed: bool
    suppression_reason: Optional[str]
    # Removed in v2: deprecated shim, always 0.0, never used for sorting.
    # Legacy consumers must remove any priority-score display.
    alert_priority_score: float
    trigger_drug: Optional[str]
    clinical_rationale: str
    assessment_status: str = "LEGACY_SIGNAL_ONLY"


class SignalMatcher:
    def __init__(self, db: Optional[FAERSDatabase] = None):
        self.db = db or FAERSDatabase()

    def match_patient(
        self, profile: PatientProfile, target_date: Optional[date] = None
    ) -> List[ClinicalAlert]:
        ref_date = target_date or date.today()
        active_meds = profile.get_active_medications(ref_date)
        if len(active_meds) < 2:
            return []

        norm_to_med: Dict[str, Medication] = {}
        for m in active_meds:
            norm = m.normalized_name or normalize_drug_name(m.drug_name)["normalized"]
            norm_to_med[norm] = m

        active_norm_drugs = sorted(norm_to_med.keys())
        patient_symptoms = [
            s for s in profile.symptoms
            if s.onset_date is None or s.onset_date <= ref_date
        ]

        alerts: List[ClinicalAlert] = []
        seen = set()
        for k in range(2, min(5, len(active_norm_drugs) + 1)):
            for combo in combinations(active_norm_drugs, k):
                for sig in self.db.query_signals(list(combo)):
                    key = (tuple(combo), sig["adverse_event"])
                    if key in seen:
                        continue
                    seen.add(key)
                    alerts.append(self._evaluate_signal_alert(
                        combo=list(combo), sig=sig, norm_to_med=norm_to_med,
                        patient_symptoms=patient_symptoms, ref_date=ref_date,
                    ))

        alerts.sort(key=lambda a: (
            a.is_suppressed,
            _SEVERITY_RANK.get(a.severity_tier, 4),
            not a.patient_has_matching_symptom,
            -a.case_count,
            -a.prr,
        ))
        return alerts

    def _evaluate_signal_alert(
        self,
        combo: List[str],
        sig: Dict[str, Any],
        norm_to_med: Dict[str, Medication],
        patient_symptoms: List[Symptom],
        ref_date: date,
    ) -> ClinicalAlert:
        adverse_event = sig["adverse_event"].lower()
        prr = float(sig.get("prr", 0.0))
        chi2 = float(sig.get("chi_squared", 0.0))
        case_count = int(sig.get("case_count", 0))
        severity = sig.get("severity_tier", "MODERATE")

        start_dates = [
            norm_to_med[d].start_date
            for d in combo
            if d in norm_to_med and norm_to_med[d].start_date
        ]
        latest_start = max(start_dates) if start_dates else None
        trigger_norm = None
        trigger_drug = None
        if latest_start:
            for d in combo:
                med = norm_to_med.get(d)
                if med and med.start_date == latest_start:
                    trigger_norm, trigger_drug = d, med.drug_name
                    break

        matching_symptom: Optional[Symptom] = None
        for sym in patient_symptoms:
            s_term = sym.meddra_term.lower()
            if adverse_event in s_term or s_term in adverse_event:
                matching_symptom = sym
                break
        has_match = matching_symptom is not None

        # 0.0 = no matching symptom / not applicable (legacy numeric shim;
        # descriptive only, never used for ranking or collapse decisions).
        temporal_score: float = 0.0
        if matching_symptom and trigger_norm and trigger_norm in norm_to_med:
            temporal_score = TemporalEngine.evaluate_pair(
                norm_to_med[trigger_norm], matching_symptom
            ).temporal_score or 0.0

        evans_met = (
            prr >= MIN_PRR_THRESHOLD
            and chi2 >= MIN_CHI2_THRESHOLD
            and case_count >= MIN_CASE_COUNT
        )
        contains_never_collapse = any(d in NEVER_COLLAPSE_DRUGS for d in combo)

        is_collapsed = False
        collapse_reason = None
        if (
            not evans_met
            and not has_match
            and severity in ("LOW", "MODERATE")
            and not contains_never_collapse
        ):
            is_collapsed = True
            collapse_reason = (
                "Collapsed (expandable, audit-logged; not silenced): Evans' "
                f"criteria not met (PRR={prr:.2f}, chi2={chi2:.2f}, "
                f"cases={case_count}) and no matching symptom recorded. "
                "Re-alerts on any regimen, lab or symptom change. "
                "Stable duration alone never collapses an alert."
            )

        combo_display = " + ".join(
            norm_to_med[d].drug_name for d in combo if d in norm_to_med
        )
        rationale = (
            f"Legacy FAERS signal table: {case_count} co-reports of "
            f"{adverse_event.title()} for [{combo_display}] "
            f"(PRR={prr:.2f}, chi2={chi2:.2f}; disproportionality is a "
            "reporting statistic, not incidence or individual risk). "
        )
        if has_match:
            rationale += (
                f"Recorded symptom matches: {matching_symptom.description}. "
                "Clinician review required."
            )
        elif is_collapsed:
            rationale += collapse_reason
        else:
            rationale += "Clinician review required; not collapsed."

        return ClinicalAlert(
            combo_drugs=combo,
            combo_str=combo_display,
            combo_size=len(combo),
            adverse_event=adverse_event.title(),
            severity_tier=severity,
            prr=prr,
            chi_squared=chi2,
            case_count=case_count,
            signal_strength=sig.get("signal_strength", "MODERATE"),
            patient_has_matching_symptom=has_match,
            matching_symptom_name=(
                matching_symptom.description if matching_symptom else None
            ),
            temporal_score=temporal_score,
            is_suppressed=is_collapsed,
            suppression_reason=collapse_reason,
            alert_priority_score=0.0,
            trigger_drug=trigger_drug,
            clinical_rationale=rationale,
        )
