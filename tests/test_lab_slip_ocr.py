"""Lab-slip OCR tests (WP2 peak build).

Parser tests are pure/deterministic. Endpoint tests monkeypatch the
``src.api_ocr._extract_text`` seam (same pattern as
tests/test_api_ocr.py) so no real OCR model is required; the real
deterministic ``src.ocr.lab_parser`` runs end to end.
"""
import io
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import src.api_ocr as api_ocr
from src.api_v2 import install_validation_handler, router
from src.ocr.lab_parser import parse_lab_lines

PHI_NAME = "Ramesh Rao"
PHI_PHONE = "9876543210"
PHI_UHID = "UHID-2026-88412"

CLEAN_SLIP = [
    {"text": f"Patient Name: {PHI_NAME}  Age: 68 Years  Sex: M",
     "confidence": 0.97},
    {"text": f"Phone: {PHI_PHONE}  {PHI_UHID}", "confidence": 0.96},
    {"text": "eGFR : 26 mL/min/1.73m2", "confidence": 0.91},
    {"text": "S. Creatinine 1.8 mg/dL", "confidence": 0.93},
    {"text": "Potassium (K+) 5.4 mEq/L", "confidence": 0.88},
    {"text": "PT-INR 2.4", "confidence": 0.90},
    {"text": "HbA1c 8.2 %", "confidence": 0.92},
]


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    return TestClient(app)


def lab_image() -> bytes:
    img = Image.new("RGB", (800, 600), "white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def scan_lab(client, image=None):
    return client.post(
        "/api/v1/demo/scan-lab-slip",
        files={"file": ("lab-slip.png", image or lab_image(),
                        "image/png")})


def fake_ocr(monkeypatch, lines):
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {
            "lines": lines,
            "full_text": "\n".join(
                line["text"] if isinstance(line, dict) else line
                for line in lines),
            "engine": "fake-ocr-for-tests"})


def labs(lines):
    return parse_lab_lines(lines)["extracted_labs"]


# --------------------------------------------------------------------------
# Parser: clean Indian lab-report fixtures, all five labs
# --------------------------------------------------------------------------
def test_clean_slip_all_five_labs_with_units_and_confidence():
    result = parse_lab_lines(CLEAN_SLIP)
    extracted = result["extracted_labs"]
    assert result["warnings"] == []
    assert extracted["egfr"] == {
        "value": 26.0, "unit": "mL/min/1.73m2",
        "raw_snippet": "eGFR : 26 mL/min", "confidence": 0.91}
    assert extracted["creatinine"]["value"] == 1.8
    assert extracted["creatinine"]["unit"] == "mg/dL"
    assert extracted["potassium"]["value"] == 5.4
    assert extracted["potassium"]["unit"] == "mEq/L"
    assert extracted["potassium"]["confidence"] == 0.88
    assert extracted["inr"]["value"] == 2.4
    assert extracted["inr"]["unit"] is None
    assert extracted["hba1c"]["value"] == 8.2
    assert extracted["hba1c"]["unit"] == "%"
    for entry in extracted.values():
        assert len(entry["raw_snippet"]) <= 40


@pytest.mark.parametrize("line,lab,value", [
    ("Estimated GFR 62", "egfr", 62.0),
    ("GFR: 45 mL/min", "egfr", 45.0),
    ("Serum Creatinine: 0.9 mg/dL", "creatinine", 0.9),
    ("Creatinine, Serum 1.1", "creatinine", 1.1),
    ("K+ 4.2", "potassium", 4.2),
    ("Serum K+ : 3.9 mEq/L", "potassium", 3.9),
    ("S. Potassium 4.8", "potassium", 4.8),
    ("Potassium level is 5.1", "potassium", 5.1),
    ("INR 1.1", "inr", 1.1),
    ("PT/INR: 3.2", "inr", 3.2),
    ("Glycated Hemoglobin 7.4 %", "hba1c", 7.4),
    ("HbA1c - 6.5%", "hba1c", 6.5),
    ("Potassium 5,4 mEq/L", "potassium", 5.4),  # decimal comma
])
def test_label_alias_formats(line, lab, value):
    assert labs([line])[lab]["value"] == value


def test_plain_strings_have_null_confidence_and_all_keys():
    extracted = labs(["eGFR 26"])
    assert set(extracted) == {"egfr", "creatinine", "potassium",
                              "inr", "hba1c"}
    assert extracted["egfr"]["confidence"] is None
    assert extracted["potassium"] is None


def test_reference_range_line_picks_result_not_range():
    extracted = labs(["Potassium 5.4 (3.5 - 5.1)",
                      "Creatinine 1.8 (0.7 - 1.3) mg/dL",
                      "HbA1c 8.2 % (4.0 - 5.6)"])
    assert extracted["potassium"]["value"] == 5.4
    assert extracted["creatinine"]["value"] == 1.8
    assert extracted["hba1c"]["value"] == 8.2


def test_parenthetical_unit_before_result_not_read_as_value():
    # 1.73 in the unit must never become the eGFR.
    assert labs(["eGFR (mL/min/1.73m2) 26"])["egfr"]["value"] == 26.0
    assert labs(["Potassium (3.5 - 5.1) 5.4"])["potassium"]["value"] == 5.4


def test_column_split_label_and_bare_value_lines():
    extracted = labs(["Potassium", "5.4 mEq/L"])
    assert extracted["potassium"]["value"] == 5.4
    assert extracted["potassium"]["raw_snippet"] == "Potassium 5.4"


# --------------------------------------------------------------------------
# Parser: plausibility gate (decimal-drop rejection)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("line,lab", [
    ("K+ 45", "potassium"),
    ("Potassium 42 mEq/L", "potassium"),
    ("eGFR 999", "egfr"),
    ("Creatinine 180 mg/dL", "creatinine"),
    ("INR 24", "inr"),
    ("HbA1c 82 %", "hba1c"),
    ("Potassium 0.4", "potassium"),   # below plausible floor
    ("eGFR 1", "egfr"),
])
def test_out_of_range_rejected_null_with_warning(line, lab):
    result = parse_lab_lines([line])
    assert result["extracted_labs"][lab] is None
    assert len(result["warnings"]) == 1
    assert "outside plausible range" in result["warnings"][0]
    assert "confirm manually" in result["warnings"][0]


def test_censored_limit_rejected_not_read_as_value():
    result = parse_lab_lines(["eGFR >60 mL/min"])
    assert result["extracted_labs"]["egfr"] is None
    assert "limit" in result["warnings"][0]


def test_rejected_first_then_plausible_later_wins():
    result = parse_lab_lines(["K+ 45", "Potassium 4.5 mEq/L"])
    assert result["extracted_labs"]["potassium"]["value"] == 4.5
    assert len(result["warnings"]) == 1


# --------------------------------------------------------------------------
# Parser: lookalike guards / label anchoring
# --------------------------------------------------------------------------
def test_creatinine_clearance_and_urine_never_fill_creatinine():
    assert labs(["Creatinine Clearance 45 mL/min"])["creatinine"] is None
    assert labs(["Urine Creatinine 120 mg/dL"])["creatinine"] is None
    assert labs(["Creatinine Kinase 210 U/L"])["creatinine"] is None


def test_vitamin_k_and_bare_hb_never_fill():
    assert labs(["Vitamin K 10 mg"])["potassium"] is None
    assert labs(["Vitamin K+ 4.2"])["potassium"] is None
    assert labs(["Hb 11.2 g/dL"])["hba1c"] is None


def test_inr_standalone_token_only_and_pt_seconds_not_inr():
    assert labs(["XINR 2.4"])["inr"] is None
    assert labs(["INRX 2.4"])["inr"] is None
    assert labs(["PT 14.2 sec"])["inr"] is None
    assert labs(["Total Amount INR 500"])["inr"] is None
    extracted = labs(["Prothrombin Time (PT) 28.4 sec  INR 2.4"])
    assert extracted["inr"]["value"] == 2.4


def test_age_weight_phone_numbers_never_captured():
    extracted = labs([
        "Age: 68 Years  Weight: 70 kg  Height: 170 cm",
        f"Phone: {PHI_PHONE}",
        "eGFR category G3a",
        "Potassium/Sodium ratio 0.04",
    ])
    assert all(entry is None for entry in extracted.values())


def test_duplicate_same_value_silent_conflicting_warns_first_kept():
    same = parse_lab_lines(["eGFR 26", "GFR 26 mL/min"])
    assert same["extracted_labs"]["egfr"]["value"] == 26.0
    assert same["warnings"] == []
    conflict = parse_lab_lines(["Potassium 5.4", "K+ 4.2"])
    assert conflict["extracted_labs"]["potassium"]["value"] == 5.4
    assert len(conflict["warnings"]) == 1
    assert "multiple potassium values" in conflict["warnings"][0]
    assert "first kept" in conflict["warnings"][0]


# --------------------------------------------------------------------------
# Parser: zero-PHI output
# --------------------------------------------------------------------------
def test_phi_never_in_parser_output_or_warnings():
    result = parse_lab_lines([
        f"{PHI_NAME} {PHI_PHONE} {PHI_UHID} Potassium 45",
        f"Patient: {PHI_NAME}  eGFR : 26  Phone {PHI_PHONE}",
    ])
    payload = json.dumps(result)
    assert PHI_NAME not in payload
    assert PHI_PHONE not in payload
    assert PHI_UHID not in payload
    assert result["extracted_labs"]["egfr"]["raw_snippet"] == "eGFR : 26"
    assert result["extracted_labs"]["potassium"] is None


def test_snippet_capped_at_40_chars():
    extracted = labs([
        "Estimated Glomerular Filtration Rate (eGFR) : 26 mL/min/1.73m2"])
    assert extracted["egfr"]["value"] == 26.0
    assert len(extracted["egfr"]["raw_snippet"]) <= 40


def test_empty_and_garbage_input_all_null_no_warnings():
    for lines in ([], None, [""], [{"text": "no labs here"}], [42]):
        result = parse_lab_lines(lines)
        assert all(v is None for v in result["extracted_labs"].values())
        assert result["warnings"] == []


# --------------------------------------------------------------------------
# Endpoint: contract, confirm gate, zero-PHI
# --------------------------------------------------------------------------
def test_scan_lab_slip_contract_and_phi_absence(client, monkeypatch):
    fake_ocr(monkeypatch, CLEAN_SLIP)
    res = scan_lab(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "EXTRACTED_REQUIRES_CONFIRMATION"
    assert body["requires_clinician_confirm"] is True
    assert body["warnings"] == []
    assert body["evaluation"] is None
    extracted = body["extracted_labs"]
    assert extracted["egfr"]["value"] == 26.0
    assert extracted["egfr"]["unit"] == "mL/min/1.73m2"
    assert extracted["egfr"]["confidence"] == 0.91
    assert extracted["creatinine"]["value"] == 1.8
    assert extracted["potassium"]["value"] == 5.4
    assert extracted["inr"] == {
        "value": 2.4, "unit": None,
        "raw_snippet": "PT-INR 2.4", "confidence": 0.90}
    assert extracted["hba1c"]["value"] == 8.2
    assert body["disclaimer"]
    assert body["provenance"]["external_calls"] == "none"
    assert body["provenance"]["image_persisted"] is False
    assert body["provenance"]["image_persistence"] == \
        api_ocr.IMAGE_PERSISTENCE
    # Zero-PHI: no full OCR text/lines, no demographics anywhere.
    assert "full_text" not in body
    assert "ocr" not in body
    assert PHI_NAME not in res.text
    assert PHI_PHONE not in res.text
    assert PHI_UHID not in res.text


def test_scan_lab_slip_decimal_drop_null_plus_warning(client, monkeypatch):
    fake_ocr(monkeypatch, [
        {"text": f"{PHI_NAME}  K+ 45  eGFR 999", "confidence": 0.8}])
    res = scan_lab(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["requires_clinician_confirm"] is True
    assert body["status"] == "NO_LABS_FOUND"
    assert body["extracted_labs"]["potassium"] is None
    assert body["extracted_labs"]["egfr"] is None
    assert len(body["warnings"]) == 2
    assert PHI_NAME not in res.text


def test_scan_lab_slip_no_labs_found_honest(client, monkeypatch):
    fake_ocr(monkeypatch, [{"text": "City Diagnostics Report",
                            "confidence": 0.99}])
    res = scan_lab(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "NO_LABS_FOUND"
    assert body["requires_clinician_confirm"] is True
    assert all(v is None for v in body["extracted_labs"].values())
    assert body["warnings"] == []


def test_scan_lab_slip_invalid_image_same_error_as_scan_strip(client):
    res = scan_lab(client, image=b"this is not an image at all")
    assert res.status_code == 422, res.text
    body = res.json()
    assert body["status"] == "INVALID_IMAGE"
    assert body["evaluation"] is None
    res = scan_lab(client, image=b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    assert res.status_code == 422, res.text


def test_scan_lab_slip_oversized_image_413(client):
    big = lab_image() + b"\x00" * (api_ocr.MAX_IMAGE_BYTES + 1)
    res = scan_lab(client, image=big)
    # Body cap for scan-lab-slip matches scan-strip (8 MiB + form
    # overhead), so the handler's own 8 MiB check fires: 413 either way.
    assert res.status_code == 413, res.text
    assert "too large" in res.text or "IMAGE_TOO_LARGE" in res.text


def test_scan_lab_slip_ocr_unavailable_honest_503(client, monkeypatch):
    def boom(data):
        raise api_ocr._OcrUnavailable("src.ocr.engine unavailable (test)")
    monkeypatch.setattr(api_ocr, "_extract_text", boom)
    res = scan_lab(client)
    assert res.status_code == 503, res.text
    body = res.json()
    assert body["status"] == "OCR_UNAVAILABLE"
    assert body["requires_clinician_confirm"] is True
    assert all(v is None for v in body["extracted_labs"].values())
    assert body["provenance"]["external_calls"] == "none"
    assert body["provenance"]["image_persisted"] is False
    assert body["disclaimer"]


def test_scan_lab_slip_engine_unavailable_status_503(client, monkeypatch):
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"status": "engine_unavailable", "lines": []})
    res = scan_lab(client)
    assert res.status_code == 503, res.text
    assert res.json()["status"] == "OCR_UNAVAILABLE"
    assert all(v is None
               for v in res.json()["extracted_labs"].values())
