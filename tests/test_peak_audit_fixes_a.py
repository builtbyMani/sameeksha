"""Peak adversarial audit #1, Fix Lane A (engine/API): P1-5, P1-4,
P1-2, P1-6a, P1-6b. Golden Ramesh numbers must stay exact."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.engine as engine_module
from src.api_v2 import _fallback_evaluate, install_validation_handler, router
from src.engine import evaluate_regimen

RAMESH = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS_62 = {"egfr": 62, "potassium": 4.2, "age": 68}
NOTE = "Compounded by concurrent antiplatelet/NSAID therapy."


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    return TestClient(app)


# ---- golden regression (exact) ----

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


# ---- P1-5: lab_age_days strict at the API boundary ----

@pytest.mark.parametrize("bad", [True, "45", 45.0, 45.5])
def test_api_lab_age_days_rejects_bool_string_float(client, bad):
    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": RAMESH, "labs": {**LABS_62, "lab_age_days": bad}})
    assert res.status_code == 422, (bad, res.text)


def test_api_lab_age_days_accepts_json_integer(client):
    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": RAMESH, "labs": {**LABS_62, "lab_age_days": 45}})
    assert res.status_code == 200, res.text
    assert res.json()["lab_freshness"]["status"] == "LAB_STALE_RECHECK"
    assert res.json()["lab_freshness"]["lab_age_days"] == 45


# ---- P1-4a: stale, no sensitive salt -> summary carries stale caveat ----

def test_stale_no_sensitive_salt_summary_not_clean():
    r = evaluate_regimen(["Telma-H"], [],
                         {"egfr": 70, "potassium": 4.2, "lab_age_days": 45})
    assert r["lab_freshness"]["status"] == \
        "LAB_STALE_NO_AFFECTED_BASELINE_SALT"
    assert "stale" in r["lab_freshness"]["message"].lower()
    # Summary must not read as a clean "labs supplied" clearance.
    assert "LAB_STALE_NO_AFFECTED_BASELINE_SALT" in r["summary"]
    assert "stale labs" in r["summary"]
    assert "freshness is NOT claimed" in r["summary"]


# ---- P1-4b: lab age supplied but no actual lab values ----

@pytest.mark.parametrize("age", [10, 45])
def test_lab_age_supplied_no_labs_never_fresh(age):
    r = evaluate_regimen(["Telma-H"], [], {"lab_age_days": age})
    assert r["lab_freshness"]["status"] == "LAB_AGE_SUPPLIED_NO_LABS"
    assert r["lab_freshness"]["lab_age_days"] == age
    assert "no actual lab values" in r["lab_freshness"]["message"]
    assert "Labs are <=30 days old" not in r["lab_freshness"]["message"]
    assert "LAB_AGE_SUPPLIED_NO_LABS" in r["summary"]


def test_lab_age_no_labs_stale_sensitive_salt_still_listed():
    r = evaluate_regimen(["Glycomet-GP 1"], [], {"lab_age_days": 45})
    assert r["lab_freshness"]["status"] == "LAB_AGE_SUPPLIED_NO_LABS"
    assert r["lab_freshness"]["affected_salts"] == ["metformin"]
    assert r["lab_freshness"]["affected_baseline_salts"] == ["metformin"]
    assert "metformin" in r["lab_freshness"]["message"]


def test_lab_age_with_some_lab_values_still_fresh():
    # Only the all-absent case is LAB_AGE_SUPPLIED_NO_LABS; a supplied
    # eGFR with a fresh age remains LAB_FRESH.
    r = evaluate_regimen(["Telma-H"], [],
                         {"egfr": 70, "lab_age_days": 10})
    assert r["lab_freshness"]["status"] == "LAB_FRESH"


# ---- P1-4c: sensitive salt only in additions + stale labs ----

def test_stale_sensitive_salt_in_additions_recheck():
    r = evaluate_regimen(["Telma-H"], ["digoxin"],
                         {"egfr": 70, "potassium": 4.2, "lab_age_days": 45})
    lf = r["lab_freshness"]
    assert lf["status"] == "LAB_STALE_RECHECK"
    assert lf["affected_salts"] == ["digoxin"]
    assert lf["affected_baseline_salts"] == []
    assert lf["affected_addition_salts"] == ["digoxin"]
    assert "assessed against stale labs" in lf["message"]
    assert "LAB_STALE_RECHECK" in r["summary"]
    assert "assessed against stale labs" in r["summary"]
    assert r["overall_status"] != "NO_NEW_ALERTS_ASSESSED"


def test_stale_sensitive_in_baseline_and_additions_collapse_unchanged():
    # Baseline collapse blocking stays baseline-scoped: Ramesh stale
    # collapse counts are the same with a sensitive addition present.
    r = evaluate_regimen(RAMESH, ["digoxin"],
                         {**LABS_62, "lab_age_days": 45})
    lf = r["lab_freshness"]
    assert lf["status"] == "LAB_STALE_RECHECK"
    assert lf["affected_baseline_salts"] == ["metformin"]
    assert lf["affected_addition_salts"] == ["digoxin"]
    assert lf["affected_salts"] == ["digoxin", "metformin"]
    assert len(r["collapsed_baseline"]) == 2
    assert len(r["baseline_alerts_not_collapsed"]) == 3


# ---- P1-2: fallback always carries lab_freshness ----

def test_fallback_lab_freshness_supplied_and_absent():
    r = _fallback_evaluate(RAMESH, [], {**LABS_62, "lab_age_days": 45},
                           True, "test")
    assert r["lab_freshness"]["status"] == \
        "LAB_FRESHNESS_NOT_ASSESSED_FALLBACK"
    assert r["lab_freshness"]["lab_age_days"] == 45
    assert "not assessed in degraded fallback" in \
        r["lab_freshness"]["message"]
    r = _fallback_evaluate(RAMESH, [], LABS_62, True, "test")
    assert r["lab_freshness"]["status"] == "LAB_AGE_NOT_SUPPLIED"
    assert r["lab_freshness"]["lab_age_days"] is None


def test_api_engine_failure_fallback_has_lab_freshness(client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("engine down")
    monkeypatch.setattr(engine_module, "evaluate_regimen", boom)
    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": RAMESH, "labs": {**LABS_62, "lab_age_days": 45}})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["source"] == "backend_fallback"
    assert data["lab_freshness"]["status"] == \
        "LAB_FRESHNESS_NOT_ASSESSED_FALLBACK"
    assert data["lab_freshness"]["lab_age_days"] == 45


def test_api_engine_validation_fallback_has_lab_freshness(client):
    # Potassium 0.5 passes the API schema but the engine rejects it as
    # implausible -> degraded fallback; lab_freshness must be present.
    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": RAMESH,
        "labs": {"egfr": 62, "potassium": 0.5, "lab_age_days": 45}})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["source"] == "backend_fallback"
    assert data["degraded"] is True
    assert data["lab_freshness"]["status"] == \
        "LAB_FRESHNESS_NOT_ASSESSED_FALLBACK"


# ---- P1-6a: INR compounding is class-based; topical excluded ----

@pytest.mark.parametrize("salt", ["ketorolac", "etoricoxib"])
def test_inr_compounding_class_based_nsaid(salt):
    r = evaluate_regimen(["Acitrom", salt], [],
                         {"inr": 3.8, "egfr": 70, "potassium": 4.2})
    assert [a["code"] for a in r["lab_alerts"]] == ["INR_DRIFT_AMBER"]
    assert r["lab_alerts"][0]["mechanism"].endswith(NOTE)


@pytest.mark.parametrize("topical", ["diclofenac gel", "Volini Gel"])
def test_inr_compounding_topical_gel_does_not_trigger(topical):
    r = evaluate_regimen(["Acitrom", topical], [],
                         {"inr": 3.8, "egfr": 70, "potassium": 4.2})
    # Topical forms never resolve to a systemic nsaid salt here.
    assert "diclofenac" not in {s["inn"] for s in r["salts"]}
    assert all("nsaid" not in s["classes"] for s in r["salts"])
    assert any(u["type"] == "unknown_drug" for u in r["unassessed"])
    assert NOTE not in r["lab_alerts"][0]["mechanism"]


# ---- P1-6b: common single-salt brands resolve ----

@pytest.mark.parametrize("brand,inn,dose", [
    ("Brufen 400", "ibuprofen", 400),
    ("Clopilet 75", "clopidogrel", 75),
    ("Deplatt 75", "clopidogrel", 75),
    ("Warf 5", "warfarin", 5),
])
def test_common_brands_resolve_single_salt(brand, inn, dose):
    r = evaluate_regimen([brand], [], LABS_62)
    assert [s["inn"] for s in r["salts"]] == [inn]
    assert r["salts"][0]["sources"][0]["dose_mg"] == dose
    assert not any(u["type"] == "unknown_drug" for u in r["unassessed"])


@pytest.mark.parametrize("brand,inn", [
    ("Brufen", "ibuprofen"), ("Clopilet", "clopidogrel"),
    ("Deplatt", "clopidogrel"), ("Warf", "warfarin"),
])
def test_common_brands_bare_name_dose_unverified(brand, inn):
    r = evaluate_regimen([brand], [], LABS_62)
    assert [s["inn"] for s in r["salts"]] == [inn]
    assert r["salts"][0]["sources"][0]["dose_mg"] is None


def test_inr38_acitrom_brufen400_compounds():
    r = evaluate_regimen(["Acitrom", "Brufen 400"], [],
                         {"inr": 3.8, "egfr": 70, "potassium": 4.2})
    assert {s["inn"] for s in r["salts"]} == {"acenocoumarol", "ibuprofen"}
    assert [a["code"] for a in r["lab_alerts"]] == ["INR_DRIFT_AMBER"]
    assert r["lab_alerts"][0]["mechanism"].endswith(NOTE)
