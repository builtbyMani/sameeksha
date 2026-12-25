"""WP1 multi-organ lab drift (K+/INR codes, INR compounding, lab freshness).

Safety lock: existing stricter thresholds are retained, NOT weakened to
the blueprint's looser ones - potassium moderate >5.0 (blueprint >5.2),
major >=5.5 (blueprint >=5.5; strengthened from >5.5, no prior test
pinned 5.5 as moderate); INR moderate >3.0 (blueprint >3.5), major
>4.0 (blueprint >=4.5). New logic is clinician-review-pending.
"""
import math

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_v2 import install_validation_handler, router
from src.engine import evaluate_regimen

RAMESH = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS_62 = {"egfr": 62, "potassium": 4.2, "age": 68}
NOTE = "Compounded by concurrent antiplatelet/NSAID therapy."


class FakeStore:
    def lookup(self, a, b):
        return None

    def stats(self):
        return {"rows": 0, "unique_pairs": 0}


EMPTY = FakeStore()


def lab_codes(result):
    return [a["code"] for a in result["lab_alerts"]]


# ---- potassium drift ----

def test_k42_telma_h_no_hyperkalemia_card():
    r = evaluate_regimen(["Telma-H"], [], {"potassium": 4.2},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"] == []
    assert "HYPERKALEMIA_DRIFT_AMBER" not in lab_codes(r)
    assert "HYPERKALEMIA_DRIFT_RED" not in lab_codes(r)


def test_k53_telma_h_amber_code_moderate():
    r = evaluate_regimen(["Telma-H"], [], {"potassium": 5.3},
                         ddinter_store=EMPTY)
    assert lab_codes(r) == ["HYPERKALEMIA_DRIFT_AMBER"]
    assert r["lab_alerts"][0]["level"] == "moderate"
    assert r["lab_alerts"][0]["salts"] == ["telmisartan"]


def test_k56_and_k55_telma_h_red_code_major():
    for k in (5.5, 5.6):
        r = evaluate_regimen(["Telma-H"], [], {"potassium": k},
                             ddinter_store=EMPTY)
        assert lab_codes(r) == ["HYPERKALEMIA_DRIFT_RED"], k
        assert r["lab_alerts"][0]["level"] == "major", k


def test_k50_boundary_no_card_and_stricter_than_blueprint_kept():
    # Existing >5.0 moderate threshold retained (blueprint >5.2 would
    # miss 5.1); exactly 5.0 is not above threshold.
    r = evaluate_regimen(["Telma-H"], [], {"potassium": 5.0},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"] == []
    r = evaluate_regimen(["Telma-H"], [], {"potassium": 5.1},
                         ddinter_store=EMPTY)
    assert lab_codes(r) == ["HYPERKALEMIA_DRIFT_AMBER"]


def test_raas_scope_class_coverage_present_salts():
    # Blueprint RAAS/K-sparing scope: these salts resolve with the
    # class tags the potassium rule keys on. (olmesartan, valsartan,
    # perindopril do not resolve at all yet - reported, not invented.)
    expected = {
        "telmisartan": "arb", "losartan": "arb",
        "ramipril": "ace_inhibitor", "enalapril": "ace_inhibitor",
        "lisinopril": "ace_inhibitor",
        "spironolactone": "potassium_sparing_diuretic",
        "eplerenone": "potassium_sparing_diuretic",
    }
    for inn, cls in expected.items():
        r = evaluate_regimen([inn], [], {"potassium": 5.3},
                             ddinter_store=EMPTY)
        salt = [s for s in r["salts"] if s["inn"] == inn][0]
        assert cls in salt["classes"], inn
        assert "HYPERKALEMIA_DRIFT_AMBER" in lab_codes(r), inn
        assert inn in r["lab_alerts"][0]["salts"], inn


def test_hypokalemia_and_egfr_codes():
    r = evaluate_regimen(["paracetamol"], [], {"potassium": 2.8},
                         ddinter_store=EMPTY)
    assert lab_codes(r) == ["HYPOKALEMIA_RED"]
    r = evaluate_regimen(["paracetamol"], [], {"potassium": 3.2},
                         ddinter_store=EMPTY)
    assert lab_codes(r) == ["HYPOKALEMIA_AMBER"]
    r = evaluate_regimen(RAMESH, [], {"egfr": 26, "potassium": 4.2,
                                      "age": 68})
    assert "METFORMIN_EGFR_RED" in lab_codes(r)
    assert all(a["code"] for a in r["lab_alerts"])


# ---- INR drift + compounding ----

def test_inr48_acitrom_ecosprin_red_with_compounding_note():
    # Acitrom resolves to acenocoumarol; Ecosprin 75 to aspirin
    # (antiplatelet class).
    r = evaluate_regimen(["Acitrom", "Ecosprin 75"], [],
                         {"inr": 4.8, "egfr": 70, "potassium": 4.2},
                         ddinter_store=EMPTY)
    assert {s["inn"] for s in r["salts"]} == {"acenocoumarol", "aspirin"}
    assert lab_codes(r) == ["INR_DRIFT_RED"]
    assert r["lab_alerts"][0]["level"] == "major"
    assert r["lab_alerts"][0]["mechanism"].endswith(NOTE)


def test_inr_high_without_antiplatelet_or_nsaid_no_note():
    r = evaluate_regimen(["acenocoumarol"], [],
                         {"inr": 4.8, "egfr": 70, "potassium": 4.2},
                         ddinter_store=EMPTY)
    assert lab_codes(r) == ["INR_DRIFT_RED"]
    assert NOTE not in r["lab_alerts"][0]["mechanism"]


def test_inr_amber_with_nsaid_note_and_threshold_boundaries():
    # Moderate band retained at >3.0 (blueprint >3.5); compounding
    # note only when INR > 3.5.
    r = evaluate_regimen(["acenocoumarol", "ibuprofen"], [],
                         {"inr": 3.8, "egfr": 70, "potassium": 4.2},
                         ddinter_store=EMPTY)
    assert lab_codes(r) == ["INR_DRIFT_AMBER"]
    assert r["lab_alerts"][0]["level"] == "moderate"
    assert r["lab_alerts"][0]["mechanism"].endswith(NOTE)
    for inr in (3.2, 3.5):
        r = evaluate_regimen(["Acitrom", "Ecosprin 75"], [],
                             {"inr": inr, "egfr": 70, "potassium": 4.2},
                             ddinter_store=EMPTY)
        assert lab_codes(r) == ["INR_DRIFT_AMBER"], inr
        assert NOTE not in r["lab_alerts"][0]["mechanism"], inr
    r = evaluate_regimen(["acenocoumarol"], [],
                         {"inr": 3.0, "egfr": 70, "potassium": 4.2},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"] == []


# ---- lab freshness ----

def test_lab_age_45_glycomet_stale_recheck_blocks_metformin_collapse():
    r = evaluate_regimen(["Glycomet-GP 1"], [],
                         {**LABS_62, "lab_age_days": 45},
                         ddinter_store=EMPTY)
    assert r["lab_freshness"]["status"] == "LAB_STALE_RECHECK"
    assert r["lab_freshness"]["lab_age_days"] == 45
    assert r["lab_freshness"]["affected_salts"] == ["metformin"]
    assert r["lab_freshness"]["message"] == (
        "Labs are >30 days old; baseline safety clearance suspended "
        "until fresh labs are reviewed.")
    # Status must not read as a clean no-new-alerts clearance.
    assert r["overall_status"] == "ACTION_REQUIRED"
    assert "LAB_STALE_RECHECK" in r["summary"]
    assert "0 new alerts" not in r["summary"]

    # Scoped block in the full baseline: the metformin pair is not
    # collapsed and carries the stale reason; pairs not involving a
    # stale-sensitive salt still collapse as at baseline.
    r = evaluate_regimen(RAMESH, [], {**LABS_62, "lab_age_days": 45})
    assert r["lab_freshness"]["status"] == "LAB_STALE_RECHECK"
    assert r["lab_freshness"]["affected_salts"] == ["metformin"]
    assert all("metformin" not in c["pair"]
               for c in r["collapsed_baseline"])
    stale = [a for a in r["baseline_alerts_not_collapsed"]
             if "metformin" in a["pair"]]
    assert stale and all(
        a["never_collapse_reason"].startswith("LAB_STALE_RECHECK")
        for a in stale)
    assert len(r["collapsed_baseline"]) == 2
    assert len(r["baseline_alerts_not_collapsed"]) == 3
    assert "LAB_STALE_RECHECK" in r["summary"]


def test_lab_age_10_fresh_collapse_as_baseline():
    r = evaluate_regimen(RAMESH, [], {**LABS_62, "lab_age_days": 10})
    assert r["lab_freshness"]["status"] == "LAB_FRESH"
    assert r["lab_freshness"]["affected_salts"] == []
    assert len(r["collapsed_baseline"]) == 2
    assert len(r["baseline_alerts_not_collapsed"]) == 3
    assert "LAB_STALE_RECHECK" not in r["summary"]


def test_lab_age_absent_and_stale_without_sensitive_salt():
    r = evaluate_regimen(RAMESH, [], LABS_62)
    assert r["lab_freshness"]["status"] == "LAB_AGE_NOT_SUPPLIED"
    assert r["lab_freshness"]["lab_age_days"] is None
    r = evaluate_regimen(["Telma-H"], [],
                         {"egfr": 70, "potassium": 4.2,
                          "lab_age_days": 45}, ddinter_store=EMPTY)
    assert r["lab_freshness"]["status"] == \
        "LAB_STALE_NO_AFFECTED_BASELINE_SALT"
    assert r["lab_freshness"]["affected_salts"] == []
    # Boundary: exactly 30 days is not stale.
    r = evaluate_regimen(["Glycomet-GP 1"], [],
                         {**LABS_62, "lab_age_days": 30},
                         ddinter_store=EMPTY)
    assert r["lab_freshness"]["status"] == "LAB_FRESH"


def test_lab_age_days_invalid_rejected():
    for bad in (-1, 3651, math.nan, math.inf, "45", True):
        with pytest.raises(ValueError):
            evaluate_regimen(["Glycomet-GP 1"], [],
                             {**LABS_62, "lab_age_days": bad},
                             ddinter_store=EMPTY)


# ---- golden regression ----

def test_ramesh_golden_unchanged_no_lab_age():
    r = evaluate_regimen(RAMESH, [], LABS_62)
    assert r["static_alert_count"] == 5
    assert len(r["collapsed_baseline"]) == 2
    assert len(r["baseline_alerts_not_collapsed"]) == 3
    assert r["grouped_cards"] == []
    assert r["lab_alerts"] == []


# ---- API surface ----

@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    return TestClient(app)


def test_api_lab_age_days_accepted_and_phi_extra_still_422(client):
    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": ["Glycomet-GP 1"],
        "labs": {"egfr": 62, "potassium": 4.2, "age": 68,
                 "lab_age_days": 45}})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["lab_freshness"]["status"] == "LAB_STALE_RECHECK"
    assert data["lab_freshness"]["affected_salts"] == ["metformin"]
    assert data["status"] == "ACTION_REQUIRED"

    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": RAMESH,
        "labs": {**LABS_62, "lab_age_days": 10}})
    assert res.status_code == 200, res.text
    assert res.json()["lab_freshness"]["status"] == "LAB_FRESH"

    for payload in (
            {"baseline": RAMESH, "patient_name": "x"},
            {"baseline": RAMESH, "labs": {"patient_name": "x"}},
            {"baseline": RAMESH, "labs": {"lab_age_days": -1}},
            {"baseline": RAMESH, "labs": {"lab_age_days": 3651}}):
        assert client.post("/api/v1/demo/evaluate",
                           json=payload).status_code == 422, payload
