"""Adversarial audit #2, Fix Lane C (final small fixes).

1. Escalation screening bypasses: email / labelled hospital ID /
   spaced-letter directive / halt-cease-avoid verbs in a scanned
   brand must be rejected (422, never echoed) and redacted for
   direct library use, without breaking legitimate brands that
   merely contain a verb or a strength. A bare personal name cannot
   be distinguished from a brand, so the draft claim is softened to
   match reality (echoes names as typed; verify before sign-off).
2. Dual coumarin: acenocoumarol + warfarin at INR > 3.5 appends a
   duplicate-anticoagulation compounding note to the INR card
   (same > 3.5 trigger as antiplatelet/NSAID compounding; no broad
   same-class duplication card).
Golden Ramesh numbers must stay exact.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_v2 import install_validation_handler, router as v2_router
from src.engine import evaluate_regimen
from src.escalation import build_escalation_draft

RAMESH = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS_62 = {"egfr": 62, "potassium": 4.2, "age": 68}
DUAL_NOTE = ("Compounded by dual Vitamin K antagonist therapy "
             "(acenocoumarol + warfarin) - duplicate anticoagulation.")
LEGIT_BRANDS = ["Stopain", "Starten", "Pan 40", "Dolo 650",
                "Brufen 400", "Glycomet-GP 1", "Ecosprin 75",
                "Telma-H"]


@pytest.fixture(scope="module")
def v2_client():
    app = FastAPI()
    app.include_router(v2_router)
    install_validation_handler(app)
    return TestClient(app)


def _draft_post(client, brand):
    return client.post("/api/v1/demo/escalation-draft", json={
        "baseline": ["Telma-H"], "additions": [],
        "scanned_candidates": [{"brand": brand, "tier": "verify"}]})


# ----------------------------------------------------------------------
# Golden regression (exact): static 5 / collapsed 2 / not-collapsed 3 /
# grouped 0; +Zerodol-P static 10 / grouped 2; eGFR 26 grouped 1 /
# lab alerts 3.
# ----------------------------------------------------------------------
def test_golden_ramesh_exact():
    r = evaluate_regimen(RAMESH, [], LABS_62)
    assert r["static_alert_count"] == 5
    assert len(r["collapsed_baseline"]) == 2
    assert len(r["baseline_alerts_not_collapsed"]) == 3
    assert r["grouped_cards"] == []
    r = evaluate_regimen(RAMESH, ["Zerodol-P"], LABS_62)
    assert r["static_alert_count"] == 10
    assert len(r["grouped_cards"]) == 2
    r = evaluate_regimen(RAMESH, [], {**LABS_62, "egfr": 26})
    assert len(r["grouped_cards"]) == 1
    assert len(r["lab_alerts"]) == 3


# ----------------------------------------------------------------------
# 1a. Audit #2 bypasses are rejected 422 and never echoed
# ----------------------------------------------------------------------
@pytest.mark.parametrize("brand", [
    # The four audit #2 bypasses, verbatim.
    "Zerodol-P ramesh@example.com",
    "Zerodol-P UHID123456",
    "S T O P medicines",
    "Halt Zerodol-P",
    # Same families, other spellings.
    "s.t.o.p medicines",
    "S.T.O.P Zerodol-P",
    "Cease Zerodol-P",
    "Avoid Zerodol-P",
    "Zerodol-P MRN 123456",
    "Zerodol-P Patient ID ABC123",
    "Zerodol-P IP No 1234",
    "Zerodol-P OP No: 1234",
    "ramesh@example.com",
])
def test_escalation_scanned_brand_bypass_rejected_422(v2_client, brand):
    res = _draft_post(v2_client, brand)
    assert res.status_code == 422, res.text
    assert brand not in res.text
    for token in ("ramesh@example.com", "UHID123456", "123456"):
        assert token not in res.text


# ----------------------------------------------------------------------
# 1b. Legitimate brands still pass 200, unredacted
# ----------------------------------------------------------------------
@pytest.mark.parametrize("brand", LEGIT_BRANDS)
def test_escalation_legit_brand_still_200_unredacted(v2_client, brand):
    res = _draft_post(v2_client, brand)
    assert res.status_code == 200, res.text
    draft = res.json()["draft"]
    strips = draft["pharmacist_intake_summary"]["scanned_outside_strips"]
    assert strips == [{"brand": brand, "tier": "verify"}]
    assert brand in draft["plain_text"]
    assert "[redacted" not in draft["plain_text"]


# ----------------------------------------------------------------------
# 1c. Direct library use redacts the same bypasses; legit intact
# ----------------------------------------------------------------------
def test_escalation_library_redacts_bypasses():
    draft = build_escalation_draft(
        {"grouped_cards": [], "lab_alerts": [], "duplication_alerts": [],
         "collapsed_baseline": [], "unassessed": []},
        baseline=["Zerodol-P ramesh@example.com",
                  "Zerodol-P UHID123456"],
        additions=["S T O P medicines", "Halt Zerodol-P",
                   "Cease Zerodol-P", "Avoid Zerodol-P"],
        scanned=[{"brand": "s.t.o.p medicines", "tier": "verify"}]
        + [{"brand": b, "tier": "verify"} for b in LEGIT_BRANDS])
    blob = json.dumps(draft)
    for leaked in ("ramesh@example.com", "UHID123456", "S T O P",
                   "s.t.o.p", "Halt", "Cease", "Avoid"):
        assert leaked not in blob, leaked
    assert "[redacted-" in draft["plain_text"]
    strips = draft["pharmacist_intake_summary"]["scanned_outside_strips"]
    assert [s["brand"] for s in strips[1:]] == LEGIT_BRANDS


# ----------------------------------------------------------------------
# 1d. Bare name: cannot distinguish from a brand -> honest claim
# ----------------------------------------------------------------------
def test_escalation_name_alone_claim_matches_reality(v2_client):
    res = _draft_post(v2_client, "Ramesh Rao")
    assert res.status_code == 200, res.text
    text = res.json()["draft"]["plain_text"]
    # Echoed as typed (screening cannot tell a name from a brand)...
    assert "Ramesh Rao" in text
    # ...so the claim says exactly that, not an absolute.
    assert "identifiers must not be entered" in text
    assert "draft echoes clinician-entered names as typed" in text
    assert "verify before sign-off" in text
    assert "draft echoes clinician-entered medicine names only" \
        not in text


# ----------------------------------------------------------------------
# 2. Dual coumarin compounding note on the INR card
# ----------------------------------------------------------------------
def _inr_alerts(result):
    return [a for a in result["lab_alerts"]
            if str(a.get("code") or "").startswith("INR_DRIFT")]


def test_dual_coumarin_inr38_compounding_note():
    r = evaluate_regimen(["Acitrom", "Warf 5"], [],
                         {"inr": 3.8, "egfr": 70, "potassium": 4.2})
    assert {s["inn"] for s in r["salts"]} == \
        {"acenocoumarol", "warfarin"}
    alerts = _inr_alerts(r)
    assert [a["code"] for a in alerts] == ["INR_DRIFT_AMBER"]
    assert alerts[0]["level"] == "moderate"
    assert DUAL_NOTE in alerts[0]["mechanism"]
    # Scope: no broad same-class duplication card was added.
    assert r["duplication_alerts"] == []


def test_dual_coumarin_inr_above_4_red_card_note():
    r = evaluate_regimen(["Acitrom", "Warf 5"], [],
                         {"inr": 4.2, "egfr": 70, "potassium": 4.2})
    alerts = _inr_alerts(r)
    assert [a["code"] for a in alerts] == ["INR_DRIFT_RED"]
    assert alerts[0]["level"] == "major"
    assert DUAL_NOTE in alerts[0]["mechanism"]


def test_dual_coumarin_inr24_no_card_no_note():
    r = evaluate_regimen(["Acitrom", "Warf 5"], [],
                         {"inr": 2.4, "egfr": 70, "potassium": 4.2})
    assert _inr_alerts(r) == []
    assert all(DUAL_NOTE not in a["mechanism"]
               for a in r["lab_alerts"])


def test_dual_coumarin_inr32_amber_without_note_trigger_is_35():
    # Documented trigger: > 3.5, consistent with antiplatelet/NSAID
    # compounding. INR 3.0-3.5 fires the amber card without the note.
    r = evaluate_regimen(["Acitrom", "Warf 5"], [],
                         {"inr": 3.2, "egfr": 70, "potassium": 4.2})
    alerts = _inr_alerts(r)
    assert [a["code"] for a in alerts] == ["INR_DRIFT_AMBER"]
    assert DUAL_NOTE not in alerts[0]["mechanism"]


def test_single_coumarin_inr38_no_dual_note():
    r = evaluate_regimen(["Acitrom"], [],
                         {"inr": 3.8, "egfr": 70, "potassium": 4.2})
    alerts = _inr_alerts(r)
    assert [a["code"] for a in alerts] == ["INR_DRIFT_AMBER"]
    assert DUAL_NOTE not in alerts[0]["mechanism"]
    assert "dual Vitamin K antagonist" not in alerts[0]["mechanism"]
