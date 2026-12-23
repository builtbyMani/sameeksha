"""Unit tests for signal matching, clinical alert generation, and alert fatigue suppression."""
from datetime import date, timedelta
import pytest

from src.analysis.signal_matcher import SignalMatcher
from src.faers.bulk_loader import FAERSDatabase
from src.patient.memory import PatientStore
from src.patient.models import Medication, PatientProfile, Symptom


def test_signal_matcher_positive_control():
    store = PatientStore()
    db = FAERSDatabase()
    matcher = SignalMatcher(db=db)

    patient = store.get("PT_BLEED_001")
    assert patient is not None

    alerts = matcher.match_patient(patient)
    assert len(alerts) > 0

    # Top alert should be the Warfarin + Aspirin + Ibuprofen combination with GI Hemorrhage
    top_alert = alerts[0]
    assert "gastrointestinal hemorrhage" in top_alert.adverse_event.lower()
    assert top_alert.severity_tier == "CRITICAL"
    assert top_alert.patient_has_matching_symptom is True
    assert top_alert.is_suppressed is False
    assert top_alert.alert_priority_score == 0.0  # 0-100 priority score removed in v2


def test_alert_fatigue_suppression_on_stable_patient():
    store = PatientStore()
    db = FAERSDatabase()
    matcher = SignalMatcher(db=db)

    # Stable patient with Metformin, Lisinopril, Atorvastatin for 2 years without symptoms
    patient = store.get("PT_STABLE_004")
    assert patient is not None

    alerts = matcher.match_patient(patient)

    # v2: Evans-passing signals stay active even on a stable patient (no blind suppression).
    active = [a for a in alerts if not a.is_suppressed]
    assert any(set(a.combo_drugs) == {"lisinopril", "metformin"} for a in active)
    for a in alerts:
        if a.is_suppressed:
            assert "Collapsed (expandable" in a.suppression_reason
