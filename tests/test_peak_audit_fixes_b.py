"""Adversarial audit #1 fixes, lane B (PDF / escalation / lab parser).

P0-1 PDF matched_text PHI leak, P0-2 escalation free-text echo,
P1-1 escalation lab-stale, P1-3 PDF truncation disclosure,
P2 lab-parser range/spaced-decimal/confidence guards.
Golden paths (Telma-H/Zerodol-P/Volini PDF, Ramesh+Zerodol 2 major)
are re-asserted here so the fixes cannot regress them silently.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.api_ocr as api_ocr
from src.api_v2 import install_validation_handler, router as v2_router
from src.escalation import build_escalation_draft
from src.ocr.lab_parser import parse_lab_lines
from src.ocr.pdf_parser import extract_pdf_lines
from tests.test_discharge_pdf import DISCHARGE_LINES, make_pdf, post_pdf


@pytest.fixture(scope="module")
def pdf_client():
    app = FastAPI()
    app.include_router(api_ocr.router)
    return TestClient(app)


@pytest.fixture(scope="module")
def v2_client():
    app = FastAPI()
    app.include_router(v2_router)
    install_validation_handler(app)
    return TestClient(app)


# ----------------------------------------------------------------------
# P0-1: unlabelled name on a medication line must never echo
# ----------------------------------------------------------------------
@pytest.mark.parametrize("lines", [
    ["Ramesh Rao Tab. Telma-H 40mg OD"],
    ["Ramesh Rao Zerodol-P BD", "Volini Gel apply locally"],
    ["Tab. Telma-H 40mg OD for Ramesh Rao"],
    # Labelled header (already filtered) beside the golden meds.
    DISCHARGE_LINES,
])
def test_pdf_response_never_echoes_patient_name(pdf_client, lines):
    response = post_pdf(pdf_client, make_pdf([lines]))
    assert response.status_code == 200
    assert "Ramesh" not in response.text
    assert "Rao" not in response.text
    body = response.json()
    for candidate in body["candidates"]:
        # matched_text is the candidate's own brand, never a raw span.
        assert candidate.get("matched_text") in (None, candidate["brand"])
        assert candidate["tier"] in ("auto_accept", "verify", "unassessed")
    for mention in body["mentions"]:
        assert mention["matched_text"] == mention["brand"]
        assert "ramesh" not in mention["mention_key"]
        assert "rao" not in mention["mention_key"]
    for topical in body["topical_not_assessed"]:
        assert topical["matched_text"] == topical["brand"]


def test_pdf_golden_gate_intact(pdf_client):
    body = post_pdf(pdf_client, make_pdf([DISCHARGE_LINES])).json()
    assert body["status"] == "ok"
    by_brand = {c["brand"]: c for c in body["candidates"]}
    for brand in ("Telma-H", "Zerodol-P", "Volini Gel"):
        assert brand in by_brand
        assert by_brand[brand]["salts"]
    assert by_brand["Volini Gel"]["systemic"] is False


# ----------------------------------------------------------------------
# P1-3: truncation disclosure
# ----------------------------------------------------------------------
def test_extract_truncated_when_pages_unread():
    pages = [["Tab. Telma-H 40mg OD"]] + [["Review after one week."]] * 5
    result = extract_pdf_lines(make_pdf(pages))
    assert result["page_count"] == 6
    assert result["pages_extracted"] == 5
    assert result["truncated"] is True


def test_pdf_six_pages_meds_on_page_six_disclosed(pdf_client):
    pages = [["Discharge Summary", "Review after one week."]] * 5
    pages.append(["Tab. Telma-H 40mg OD"])
    body = post_pdf(pdf_client, make_pdf(pages)).json()
    assert body["provenance"]["extraction_truncated"] is True
    assert body["provenance"]["candidates_may_be_truncated"] is True
    assert "first 5 of 6 pages" in body["detail"]


def test_pdf_six_pages_ok_branch_discloses(pdf_client):
    pages = [["Tab. Telma-H 40mg OD", "Tab. Zerodol-P BD",
              "Volini Gel apply locally"]]
    pages += [["Review after one week."]] * 5
    body = post_pdf(pdf_client, make_pdf(pages)).json()
    assert body["status"] == "ok"
    assert "first 5 of 6 pages" in body["detail"]
    assert body["provenance"]["candidates_may_be_truncated"] is True


def test_pdf_fifteen_meds_candidate_truncation_disclosed(pdf_client):
    meds = ["Telma-H 40mg OD", "Zerodol-P BD", "Ecosprin 75 OD",
            "Atorva 20 HS", "Glycomet-GP 1 BD", "Dolo 650 SOS",
            "Pan 40 OD", "Cetirizine 10 HS", "Metformin 500 BD",
            "Amlodipine 5 OD", "Losartan 50 OD", "Omeprazole 20 OD",
            "Paracetamol 500 SOS", "Ibuprofen 400 BD"]
    lines = [f"Tab. {m}" for m in meds] + ["Volini Gel apply locally"]
    assert len(lines) == 15
    body = post_pdf(pdf_client, make_pdf([lines])).json()
    assert body["status"] == "ok"
    assert body["provenance"]["candidate_line_count"] == 15
    assert body["mention_count"] < 15
    assert body["provenance"]["candidates_may_be_truncated"] is True
    assert "Truncation disclosure" in body["detail"]


# ----------------------------------------------------------------------
# P0-2: escalation free-text screening + redaction + honest claim
# ----------------------------------------------------------------------
@pytest.mark.parametrize("brand", [
    "Zerodol-P 9876543210",
    "Zerodol-P 98765 43210",
    "STOP ALL MEDICINES NOW",
    "Discontinue Zerodol-P",
    "Start Zerodol-P now",
])
def test_escalation_scanned_brand_phi_directive_rejected_422(v2_client, brand):
    res = v2_client.post("/api/v1/demo/escalation-draft", json={
        "baseline": ["Telma-H"], "additions": [],
        "scanned_candidates": [{"brand": brand, "tier": "verify"}]})
    assert res.status_code == 422, res.text
    assert brand not in res.text
    assert "9876543210" not in res.text


def test_escalation_library_redacts_phone_and_directive():
    draft = build_escalation_draft(
        {"grouped_cards": [], "lab_alerts": [], "duplication_alerts": [],
         "collapsed_baseline": [], "unassessed": []},
        baseline=["Zerodol-P 9876543210"],
        additions=["STOP ALL MEDICINES NOW"],
        scanned=[{"brand": "Volini Gel 98765 43210", "tier": "verify"}])
    blob = json.dumps(draft)
    assert "9876543210" not in blob
    assert "98765" not in blob
    assert "STOP ALL MEDICINES NOW" not in draft["plain_text"]
    assert "[redacted-" in draft["plain_text"]
    # Honest claim, not the old absolute.
    assert "no patient identifiers recorded" not in draft["plain_text"]
    assert "identifiers must not be entered" in draft["plain_text"]
    assert "clinician-entered medicine names only" in draft["plain_text"]


def test_escalation_golden_two_major_intact(v2_client):
    res = v2_client.post("/api/v1/demo/escalation-draft", json={
        "baseline": ["Telma-H", "Glycomet-GP 1", "Atorva 20",
                     "Ecosprin 75"],
        "additions": ["Zerodol-P"],
        "labs": {"egfr": 62, "potassium": 4.2, "age": 68}})
    assert res.status_code == 200, res.text
    draft = res.json()["draft"]
    assert draft["counts"]["major_cards"] == 2
    assert "baseline_alerts_not_collapsed" in draft["counts"]
    assert "baseline alerts not collapsed" in draft["plain_text"]
    assert "identifiers must not be entered" in draft["plain_text"]


# ----------------------------------------------------------------------
# P1-1: lab-stale surfaced in the draft
# ----------------------------------------------------------------------
def test_escalation_stale_labs_prominent_even_without_major_cards(v2_client):
    res = v2_client.post("/api/v1/demo/escalation-draft", json={
        "baseline": ["Glycomet-GP 1"], "additions": [],
        "labs": {"egfr": 62, "potassium": 4.2, "lab_age_days": 90}})
    assert res.status_code == 200, res.text
    draft = res.json()["draft"]
    assert draft["lab_freshness"]["status"] == "LAB_STALE_RECHECK"
    assert draft["lab_freshness"]["affected_salts"] == ["metformin"]
    assert draft["lab_freshness"]["lab_age_days"] == 90
    text = draft["plain_text"]
    assert "STALE" in text
    assert "metformin" in text
    assert "(no major cards in this evaluation)" in text  # not hidden
    assert "Lab freshness: LAB_STALE_RECHECK" in text


def test_escalation_fallback_freshness_not_assessed_surfaced():
    draft = build_escalation_draft(
        {"grouped_cards": [], "lab_alerts": [], "duplication_alerts": [],
         "collapsed_baseline": [], "baseline_alerts_not_collapsed": [{}],
         "unassessed": [],
         "lab_freshness": {
             "status": "LAB_FRESHNESS_NOT_ASSESSED_FALLBACK",
             "lab_age_days": None, "threshold_days": 30,
             "affected_salts": [],
             "message": "Freshness not assessed in fallback."}},
        baseline=["Glycomet-GP 1"], additions=[])
    assert draft["lab_freshness"]["status"] == \
        "LAB_FRESHNESS_NOT_ASSESSED_FALLBACK"
    assert "NOT ASSESSED" in draft["plain_text"]
    assert draft["counts"]["baseline_alerts_not_collapsed"] == 1


# ----------------------------------------------------------------------
# P2: lab parser guards
# ----------------------------------------------------------------------
def test_lab_ref_range_label_before_lab_not_captured():
    result = parse_lab_lines(["Ref Range Potassium 3.5 - 5.1"])
    assert result["extracted_labs"]["potassium"] is None
    assert any("reference-range" in w for w in result["warnings"])
    result = parse_lab_lines(["Reference Range: Creatinine 0.7 - 1.3"])
    assert result["extracted_labs"]["creatinine"] is None


def test_lab_bare_range_not_captured_but_result_then_range_ok():
    result = parse_lab_lines(["Potassium 3.5 - 5.1"])
    assert result["extracted_labs"]["potassium"] is None
    assert any("reference range" in w for w in result["warnings"])
    # Result first, parenthetical range after: still the result.
    ok = parse_lab_lines(["Potassium 5.4 (3.5 - 5.1)"])
    assert ok["extracted_labs"]["potassium"]["value"] == 5.4


def test_lab_spaced_decimal_rejected_not_false_normal():
    for line in ("Potassium 5 .4", "Potassium 5. 4", "Potassium 5 . 4"):
        result = parse_lab_lines([line])
        assert result["extracted_labs"]["potassium"] is None, line
        assert any("spaced decimal" in w for w in result["warnings"])


def test_lab_confidence_out_of_range_is_null():
    for conf in (1.7, -0.2, 42):
        result = parse_lab_lines(
            [{"text": "Potassium 5.4", "confidence": conf}])
        entry = result["extracted_labs"]["potassium"]
        assert entry["value"] == 5.4
        assert entry["confidence"] is None
    ok = parse_lab_lines([{"text": "Potassium 5.4", "confidence": 0.88}])
    assert ok["extracted_labs"]["potassium"]["confidence"] == 0.88
