"""WP4 ward-hierarchy escalation draft tests.

Golden synthetic case: Ramesh baseline + Zerodol-P -> 2 major grouped
cards. The draft is a deterministic, non-directive sign-off note that
supports NABH MOM.4.e documentation (never "NABH-compliant"), rejects
PHI fields exactly like /evaluate, and carries no generated timestamp.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_v2 import install_validation_handler, router
from src.escalation import DRAFT_DISCLAIMER, build_escalation_draft

BASELINE = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS = {"egfr": 62, "potassium": 4.2, "age": 68}
GOLDEN = {"baseline": BASELINE, "additions": ["Zerodol-P"], "labs": LABS}


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    return TestClient(app)


def draft(client, **payload):
    res = client.post("/api/v1/demo/escalation-draft", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_golden_ramesh_zerodol_draft_contract(client):
    data = draft(client, **GOLDEN)
    assert data["synthetic_only"] is True
    assert data["evaluation_status"] == "ACTION_REQUIRED"
    assert data["disclaimer"] == DRAFT_DISCLAIMER
    d = data["draft"]
    assert d["draft_type"] == "NABH_MOM_4E_RECONCILIATION_DRAFT"
    assert d["disclaimer"] == (
        "DRAFT FOR CLINICIAN SIGN-OFF ONLY \u2014 Clinical decision "
        "support; does not replace physician judgment.")
    assert d["generated_from"] == {
        "source": "deterministic_template",
        "external_calls": "none",
        "synthetic_only": True,
    }
    intake = d["pharmacist_intake_summary"]
    assert intake["confirmed_baseline_meds"] == BASELINE
    assert intake["scanned_outside_strips"] == [
        {"brand": "Zerodol-P", "tier": "confirmed_addition"}]
    # Exactly the 2 major grouped cards, in evaluation order.
    summary = d["major_action_cards_summary"]
    assert len(summary) == 2, summary
    assert "gi_bleed" in summary[0] and "level: major" in summary[0]
    assert "triple_whammy" in summary[1] and "level: major" in summary[1]
    assert d["counts"]["major_cards"] == 2
    assert d["counts"]["collapsed_baseline"] == 2
    assert d["counts"]["unassessed"] == len(intake["unassessed_items"]) >= 1
    signoff = d["rmo_signoff_block"]
    assert signoff["reviewing_physician_name_reg_no"] == ""
    assert signoff["action_taken_options"] == [
        "Held", "Modified", "Continued with Monitoring"]
    assert signoff["action_taken"] is None
    assert signoff["timestamp_signature"] == ""
    # Wording lock: supports documentation, never a compliance claim.
    blob = json.dumps(data).lower()
    assert "nabh-compliant" not in blob
    assert "nabh compliant" not in blob


def test_plain_text_printable_and_non_directive(client):
    text = draft(client, **GOLDEN)["draft"]["plain_text"]
    assert text.startswith(DRAFT_DISCLAIMER)
    assert text.endswith(DRAFT_DISCLAIMER)
    assert "Supports NABH MOM.4.e documentation" in text
    for med in BASELINE:
        assert med in text
    assert "[ ] Held" in text
    assert "[ ] Modified" in text
    assert "[ ] Continued with Monitoring" in text
    assert "Reviewing Physician Name / Reg No.:" in text
    assert "Timestamp / Signature:" in text
    # Template-generated text only (engine mechanism/action text is not
    # copied in): no command to start/stop/alter medication.
    lowered = text.lower()
    for directive in ("stop taking", "discontinue", "start taking",
                      "you must", "do not take"):
        assert directive not in lowered


@pytest.mark.parametrize("phi_field", ["patient_name", "phone", "uhid"])
def test_phi_fields_rejected_422(client, phi_field):
    res = client.post("/api/v1/demo/escalation-draft",
                      json={**GOLDEN, phi_field: "should-not-be-accepted"})
    assert res.status_code == 422, res.text
    assert "should-not-be-accepted" not in res.text


def test_phi_inside_scanned_candidate_rejected_422(client):
    res = client.post("/api/v1/demo/escalation-draft", json={
        **GOLDEN,
        "scanned_candidates": [
            {"brand": "Zerodol-P", "tier": "verify",
             "patient_name": "should-not-be-accepted"}],
    })
    assert res.status_code == 422, res.text
    assert "should-not-be-accepted" not in res.text


def test_unknown_scanned_tier_rejected_422(client):
    res = client.post("/api/v1/demo/escalation-draft", json={
        **GOLDEN,
        "scanned_candidates": [{"brand": "Zerodol-P", "tier": "safe"}],
    })
    assert res.status_code == 422, res.text


def test_volini_gel_topical_exclusion(client):
    d = draft(client, baseline=BASELINE, labs=LABS, scanned_candidates=[
        {"brand": "Volini Gel", "tier": "TOPICAL_NOT_SYSTEMIC"}])["draft"]
    intake = d["pharmacist_intake_summary"]
    assert intake["topical_exclusions"] == ["Volini Gel"]
    assert intake["scanned_outside_strips"] == [
        {"brand": "Volini Gel", "tier": "TOPICAL_NOT_SYSTEMIC"}]
    assert "Volini Gel" in d["plain_text"]
    # Scanned-only topical strip is recorded, not evaluated as a drug.
    assert d["counts"]["major_cards"] == 0


def test_unassessed_drug_listed_never_safe(client):
    d = draft(client, baseline=BASELINE, additions=["FakeDrugX"],
              labs=LABS)["draft"]
    intake = d["pharmacist_intake_summary"]
    assert "FakeDrugX" in intake["unassessed_items"]
    assert intake["scanned_outside_strips"] == [
        {"brand": "FakeDrugX", "tier": "UNASSESSED"}]
    assert "FakeDrugX" in d["plain_text"]
    assert "not evidence of safety" in d["plain_text"]


def test_determinism_identical_draft(client):
    first = draft(client, **GOLDEN)
    second = draft(client, **GOLDEN)
    assert first == second
    # Pure-function path is deterministic too, with no timestamp field.
    evaluation = {"grouped_cards": [], "lab_alerts": [],
                  "duplication_alerts": [], "collapsed_baseline": [],
                  "unassessed": [], "salts": []}
    a = build_escalation_draft(evaluation, baseline=BASELINE,
                               additions=["Zerodol-P"])
    b = build_escalation_draft(evaluation, baseline=BASELINE,
                               additions=["Zerodol-P"])
    assert a == b
    assert "generated_at" not in json.dumps(a)


def test_lab_drift_major_not_double_counted(client):
    # eGFR 26: aggregate lab_drift grouped card + individual lab alerts
    # must yield one line per major finding, moderate ones counted only.
    d = draft(client, baseline=BASELINE,
              labs={"egfr": 26, "potassium": 4.2, "age": 68})["draft"]
    assert d["counts"]["major_cards"] == 1, d["major_action_cards_summary"]
    assert "metformin" in d["major_action_cards_summary"][0].lower()
    assert d["counts"]["moderate_cards"] == 2
