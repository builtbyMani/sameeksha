"""Pre-merge audit (25 Dec 2026, section A) demo-ready fixes.

1. pypdf pin in requirements-v2.txt — covered in
   tests/test_runtime_requirements.py.
2. PDF decompression caps BEFORE extract_text (bomb synthetics).
3. Rate limit + concurrency cap on the 3 new unauthenticated
   endpoints (scan-lab-slip, parse-discharge-pdf, escalation-draft),
   voice pattern (per-IP, 60 s window, 429).
4. PHI screening/redaction in the WP4 draft, including the exact
   reproduced audit case (name + DOB + PAN in free-text baseline).
5. Synthetic-only warning on WP2/WP3 responses.

All fixtures synthetic; no real patient document anywhere.
"""
import io
import json
import zlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import src.api_ocr as api_ocr
import src.api_v2 as api_v2
from src.escalation import build_escalation_draft, contains_identifier
from src.ocr.pdf_parser import (
    MAX_PAGE_CONTENT_BYTES, PdfTooLargeError, extract_pdf_lines,
)
from src.rate_limit import reset_rate_limits
from tests.test_discharge_pdf import DISCHARGE_LINES, make_pdf

BASELINE = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS = {"egfr": 62, "potassium": 4.2, "age": 68}


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(api_v2.router)
    api_v2.install_validation_handler(app)
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clean_rate_limits(monkeypatch):
    monkeypatch.delenv("SAMEEKSHA_DEMO_RATE_LIMIT_PER_MIN",
                       raising=False)
    monkeypatch.delenv("LADIP_DEMO_RATE_LIMIT_PER_MIN", raising=False)
    reset_rate_limits()
    yield
    reset_rate_limits()


def post_pdf(client, data: bytes):
    return client.post(
        "/api/v1/demo/parse-discharge-pdf",
        files={"file": ("discharge.pdf", data, "application/pdf")})


def lab_image() -> bytes:
    img = Image.new("RGB", (800, 600), "white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def post_lab(client):
    return client.post(
        "/api/v1/demo/scan-lab-slip",
        files={"file": ("lab-slip.png", lab_image(), "image/png")})


# ----------------------------------------------------------------------
# 2. PDF decompression caps before extraction
# ----------------------------------------------------------------------
def _flate_bomb_pdf(repeats: int = 120_000) -> bytes:
    """One page whose FlateDecode content stream decompresses to
    several MB of text operators from a tiny compressed file."""
    content = (b"BT /F1 12 Tf 72 720 Td\n"
               + b"(Tab. Zerodol-P BD) Tj 0 -18 Td\n" * repeats
               + b"ET")
    assert len(content) > MAX_PAGE_CONTENT_BYTES
    compressed = zlib.compress(content, level=9)
    assert len(compressed) < 200_000  # bomb: small in, huge out
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
         b"/Contents 4 0 R /Resources "
         b"<< /Font << /F1 5 0 R >> >> >>"),
        (b"<< /Length " + str(len(compressed)).encode()
         + b" /Filter /FlateDecode >>\nstream\n" + compressed
         + b"\nendstream"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def test_flate_bomb_rejected_before_extraction():
    with pytest.raises(PdfTooLargeError):
        extract_pdf_lines(_flate_bomb_pdf())


def test_flate_bomb_endpoint_413_no_candidates(client):
    response = post_pdf(client, _flate_bomb_pdf())
    assert response.status_code == 413, response.text
    body = response.json()
    assert body["status"] == "PDF_TOO_LARGE"
    assert body["candidates"] == []
    assert body["synthetic_only"] is True


def _many_pages_pdf(declared_count: int, kid_refs: int) -> bytes:
    """Page tree with many Kids refs to one shared page object."""
    kids = " ".join(["3 0 R"] * kid_refs)
    content = b"BT /F1 12 Tf 72 720 Td (Tab. Zerodol-P BD) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        (f"<< /Type /Pages /Kids [{kids}] "
         f"/Count {declared_count} >>").encode(),
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
         b"/Contents 4 0 R /Resources "
         b"<< /Font << /F1 5 0 R >> >> >>"),
        (b"<< /Length " + str(len(content)).encode()
         + b" >>\nstream\n" + content + b"\nendstream"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def test_declared_page_count_bomb_rejected_before_extraction():
    with pytest.raises(PdfTooLargeError):
        extract_pdf_lines(_many_pages_pdf(declared_count=100_000,
                                          kid_refs=1))


def test_lying_page_count_tree_walk_rejects():
    # /Count claims 1; the tree really has 500 leaves. The budgeted
    # walk counts references and rejects — list(reader.pages) is
    # never materialised.
    with pytest.raises(PdfTooLargeError):
        extract_pdf_lines(_many_pages_pdf(declared_count=1,
                                          kid_refs=500))


def test_oversize_bytes_rejected_by_parser_itself():
    with pytest.raises(PdfTooLargeError):
        extract_pdf_lines(b"%PDF-" + b"0" * (8 * 1024 * 1024))


def test_normal_pdf_still_extracts_golden_lines():
    result = extract_pdf_lines(make_pdf([DISCHARGE_LINES]))
    assert result["status"] == "ok"
    assert result["page_count"] == 1
    assert "Tab. Telma-H 40mg OD" in result["lines"]


# ----------------------------------------------------------------------
# 3. Rate limit + concurrency on the 3 new endpoints
# ----------------------------------------------------------------------
def test_escalation_rate_limited_429(client, monkeypatch):
    monkeypatch.setenv("SAMEEKSHA_DEMO_RATE_LIMIT_PER_MIN", "2")
    payload = {"baseline": BASELINE, "additions": ["Zerodol-P"],
               "labs": LABS}
    assert client.post("/api/v1/demo/escalation-draft",
                       json=payload).status_code == 200
    assert client.post("/api/v1/demo/escalation-draft",
                       json=payload).status_code == 200
    third = client.post("/api/v1/demo/escalation-draft", json=payload)
    assert third.status_code == 429, third.text
    assert third.json()["status"] == "RATE_LIMITED"
    assert third.json()["synthetic_only"] is True


def test_discharge_pdf_rate_limited_429(client, monkeypatch):
    monkeypatch.setenv("SAMEEKSHA_DEMO_RATE_LIMIT_PER_MIN", "1")
    assert post_pdf(client, make_pdf([DISCHARGE_LINES])
                    ).status_code == 200
    second = post_pdf(client, make_pdf([DISCHARGE_LINES]))
    assert second.status_code == 429, second.text
    assert second.json()["status"] == "RATE_LIMITED"
    assert "real patient" in second.json()["synthetic_only_warning"]


def test_lab_slip_rate_limited_429(client, monkeypatch):
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"lines": [{"text": "eGFR : 26 mL/min/1.73m2",
                                 "confidence": 0.9}],
                      "full_text": "eGFR : 26", "engine": "fake"})
    monkeypatch.setenv("SAMEEKSHA_DEMO_RATE_LIMIT_PER_MIN", "1")
    assert post_lab(client).status_code == 200
    second = post_lab(client)
    assert second.status_code == 429, second.text
    assert second.json()["status"] == "RATE_LIMITED"


def test_upload_concurrency_cap_503(client):
    # Hold both heavy-work slots: the next upload is rejected
    # immediately instead of queueing in the threadpool.
    assert api_ocr._heavy_work_semaphore.acquire(blocking=False)
    assert api_ocr._heavy_work_semaphore.acquire(blocking=False)
    try:
        response = post_pdf(client, make_pdf([DISCHARGE_LINES]))
        assert response.status_code == 503, response.text
        assert response.json()["status"] == "SERVER_BUSY"
    finally:
        api_ocr._heavy_work_semaphore.release()
        api_ocr._heavy_work_semaphore.release()


def test_escalation_concurrency_cap_503(client):
    acquired = [api_v2._escalation_semaphore.acquire(blocking=False)
                for _ in range(4)]
    assert all(acquired)
    try:
        response = client.post(
            "/api/v1/demo/escalation-draft",
            json={"baseline": BASELINE, "labs": LABS})
        assert response.status_code == 503, response.text
        assert response.json()["status"] == "SERVER_BUSY"
    finally:
        for _ in acquired:
            api_v2._escalation_semaphore.release()


# ----------------------------------------------------------------------
# 4. PHI screening / redaction (WP4)
# ----------------------------------------------------------------------
AUDIT_CASE = "Ramesh Rao DOB 12/05/1960 PAN ABCDE1234F Telma-H"


def test_audit_case_library_draft_never_echoes_phi():
    # Exact reproduced pre-merge audit case, direct library use.
    draft = build_escalation_draft(
        {}, baseline=[AUDIT_CASE],
        additions=["Ramesh Rao 12/05/1960"],
        scanned=[{"brand": "Ramesh Rao 12/05/1960", "tier": "verify"}])
    blob = json.dumps(draft)
    for leaked in ("Ramesh", "Rao", "12/05/1960", "ABCDE1234F",
                   "Telma-H"):
        assert leaked not in blob, leaked
    assert "[redacted-dob]" in draft["plain_text"]
    assert "[redacted-pan]" in draft["plain_text"]


def test_audit_case_api_rejected_422_never_echoed(client):
    response = client.post("/api/v1/demo/escalation-draft", json={
        "baseline": [AUDIT_CASE], "additions": ["Zerodol-P"],
        "labs": LABS})
    assert response.status_code == 422, response.text
    for leaked in ("Ramesh", "12/05/1960", "ABCDE1234F"):
        assert leaked not in response.text


@pytest.mark.parametrize("entry", [
    "Telma-H Aadhaar 1234 5678 9012",
    "Telma-H 123456789012",
    "Patient Name: Ramesh Rao Telma-H",
    "Mr Ramesh Rao Telma-H",
    "Telma-H phone 98765 43210",
    "Telma-H +91 9876543210",
    "DOB: 12-05-1960 Telma-H",
    "PAN: ABCDE1234F Telma-H",
])
def test_identifier_entries_screened_and_redacted(client, entry):
    assert contains_identifier(entry)
    draft = build_escalation_draft({}, baseline=[entry], additions=[])
    blob = json.dumps(draft)
    for leaked in ("Ramesh", "1234 5678", "98765", "ABCDE1234F",
                   "12-05-1960", "Telma-H"):
        assert leaked not in blob, (entry, leaked)
    assert "[redacted-" in draft["plain_text"]
    response = client.post("/api/v1/demo/escalation-draft", json={
        "baseline": [entry], "labs": LABS})
    assert response.status_code == 422, (entry, response.text)
    assert entry not in response.text


@pytest.mark.parametrize("brand", [
    "Pan 40", "Dolo 650", "Volini Gel", "Glycomet-GP 1",
    "Ecosprin 75", "Telma-H", "Stopain", "Zerodol-P",
])
def test_legit_brands_not_identifier_screened(client, brand):
    assert not contains_identifier(brand)
    response = client.post("/api/v1/demo/escalation-draft", json={
        "baseline": [brand], "labs": LABS})
    assert response.status_code == 200, (brand, response.text)
    assert brand in response.json()["draft"]["plain_text"]


def test_unassessed_input_phi_redacted():
    draft = build_escalation_draft(
        {"unassessed": [{"input": "Ramesh Rao 98765 43210 FakeDrug"}]},
        baseline=BASELINE, additions=[])
    blob = json.dumps(draft)
    assert "Ramesh" not in blob and "98765" not in blob
    assert "[redacted-phone]" in blob


def test_golden_draft_unchanged_by_screening(client):
    response = client.post("/api/v1/demo/escalation-draft", json={
        "baseline": BASELINE, "additions": ["Zerodol-P"], "labs": LABS})
    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    assert draft["counts"]["major_cards"] == 2
    assert draft["pharmacist_intake_summary"][
        "confirmed_baseline_meds"] == BASELINE
    assert "[redacted" not in draft["plain_text"]


# ----------------------------------------------------------------------
# 5. Synthetic-only warning on WP2/WP3
# ----------------------------------------------------------------------
def test_discharge_pdf_synthetic_warning_every_path(client):
    ok = post_pdf(client, make_pdf([DISCHARGE_LINES]))
    assert ok.status_code == 200
    for response in (ok,
                     post_pdf(client, b"not a pdf"),
                     post_pdf(client, make_pdf([[]]))):
        body = response.json()
        assert body["synthetic_only"] is True
        assert "do not upload real patient" in \
            body["synthetic_only_warning"]
        assert "do not upload real patient" in body["disclaimer"]


def test_lab_slip_synthetic_warning_every_path(client, monkeypatch):
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"lines": [{"text": "eGFR : 26 mL/min/1.73m2",
                                 "confidence": 0.9}],
                      "full_text": "eGFR : 26", "engine": "fake"})
    ok = post_lab(client)
    assert ok.status_code == 200, ok.text
    bad = client.post(
        "/api/v1/demo/scan-lab-slip",
        files={"file": ("x.png", b"not an image", "image/png")})
    for response in (ok, bad):
        body = response.json()
        assert body["synthetic_only"] is True
        assert "do not upload real patient" in \
            body["synthetic_only_warning"]
        assert "do not upload real patient" in body["disclaimer"]
