"""WP3 discharge-summary PDF drop tests.

Synthetic PDFs are hand-crafted in memory (minimal PDF with a text
content stream) so the fixture needs no PDF-writer dependency and no
real patient document. The matcher is the REAL offline matcher, same
as scan-strip; tiers asserted as presence + allowed set because
lookalike families (Telma/Telma-H, Zerodol-P/SP) legitimately force
verify tier. PHI header strings must never appear in any response.
"""
import io
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.api_ocr as api_ocr
from src.ocr.pdf_parser import extract_pdf_lines, medication_candidate_lines

PHI_STRINGS = ("Ramesh", "123456", "9876543210", "UHID")


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(api_ocr.router)
    return TestClient(app)


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def make_pdf(pages) -> bytes:
    """Minimal valid PDF; ``pages`` is a list of lists of text lines."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # 1-based object number

    # Object order: catalog, pages, page/content pairs, font last.
    font_id = 3 + 2 * len(pages)
    page_ids = [3 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    add(b"<< /Type /Catalog /Pages 2 0 R >>")
    add(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    for i, lines in enumerate(pages):
        content_id = 4 + 2 * i
        add((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             f"/Contents {content_id} 0 R /Resources "
             f"<< /Font << /F1 {font_id} 0 R >> >> >>").encode())
        ops = ["BT /F1 12 Tf 72 720 Td"]
        for line in lines:
            ops.append(f"({_escape(line)}) Tj 0 -18 Td")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
            + stream + b"\nendstream")
    add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    assert len(objects) == font_id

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


DISCHARGE_LINES = [
    "Discharge Summary",
    "Patient: Ramesh Rao UHID 123456 Phone 9876543210",
    "Address: 1 Synthetic Street, Hyderabad",
    "Discharge Medications:",
    "Tab. Telma-H 40mg OD",
    "Tab. Zerodol-P BD",
    "Volini Gel apply locally",
]


def post_pdf(client, data: bytes, name="discharge.pdf"):
    return client.post(
        "/api/v1/demo/parse-discharge-pdf",
        files={"file": (name, data, "application/pdf")})


def assert_no_phi(response):
    for phi in PHI_STRINGS:
        assert phi not in response.text


# ----------------------------------------------------------------------
# Blueprint verification gate
# ----------------------------------------------------------------------
def test_discharge_pdf_returns_candidates_with_safety_tiers(client):
    response = post_pdf(client, make_pdf([DISCHARGE_LINES]))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["requires_clinician_confirm"] is True
    assert body["requires_confirmation"] is True
    assert body["evaluation"] is None  # confirm-before-apply, never auto
    assert body["provenance"]["external_calls"] == "none"
    assert body["provenance"]["file_persisted"] is False
    assert body["provenance"]["page_count"] == 1
    assert body["provenance"]["pages_extracted"] == 1
    assert_no_phi(response)

    by_brand = {c["brand"]: c for c in body["candidates"]}
    for brand in ("Telma-H", "Zerodol-P"):
        assert brand in by_brand, f"{brand} missing from {sorted(by_brand)}"
        assert by_brand[brand]["tier"] in ("auto_accept", "verify")
        assert by_brand[brand]["systemic"] is True
        assert by_brand[brand]["salts"], f"{brand} salts unresolved"

    assert "Volini Gel" in by_brand
    assert by_brand["Volini Gel"]["systemic"] is False
    topical = {t["brand"]: t for t in body["topical_not_assessed"]}
    assert topical["Volini Gel"]["status"] == "TOPICAL_NOT_SYSTEMIC"
    mention_brands = {m["brand"] for m in body["mentions"]}
    assert {"Telma-H", "Zerodol-P", "Volini Gel"} <= mention_brands


def test_invalid_magic_bytes_returns_400(client):
    response = post_pdf(client, b"Patient: Ramesh Rao, not a pdf")
    assert response.status_code == 400
    assert response.json()["status"] == "INVALID_PDF"
    assert response.json()["candidates"] == []
    assert_no_phi(response)


def test_empty_image_only_pdf_returns_scanned_fallback_200(client):
    response = post_pdf(client, make_pdf([[]]))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SCANNED_PDF_UNSUPPORTED_USE_STRIP_SCAN"
    assert body["candidates"] == []
    assert body["requires_clinician_confirm"] is True


def test_oversize_pdf_returns_413(client):
    response = post_pdf(client, b"%PDF-" + b"0" * (8 * 1024 * 1024))
    assert response.status_code == 413
    assert response.json()["status"] == "PDF_TOO_LARGE"


def test_corrupt_pdf_returns_clean_400_no_500(client):
    response = post_pdf(client, b"%PDF-1.4\nthis is not a real pdf body")
    assert response.status_code == 400
    assert response.json()["status"] == "INVALID_PDF"


def test_encrypted_pdf_returns_clean_status_no_500(client):
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(io.BytesIO(make_pdf([DISCHARGE_LINES])))
    writer = pypdf.PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("synthetic-secret")
    buf = io.BytesIO()
    writer.write(buf)
    response = post_pdf(client, buf.getvalue())
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ENCRYPTED_PDF_UNSUPPORTED"
    assert body["candidates"] == []
    assert body["requires_clinician_confirm"] is True
    assert_no_phi(response)


def test_missing_pypdf_returns_503_not_crash(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdf", None)
    response = post_pdf(client, make_pdf([DISCHARGE_LINES]))
    assert response.status_code == 503
    assert response.json()["status"] == "PDF_PARSER_UNAVAILABLE"
    assert response.json()["candidates"] == []


def test_no_medication_lines_is_unassessed_not_ok(client):
    pdf = make_pdf([["Discharge Summary",
                     "Patient advised rest and review after one week."]])
    response = post_pdf(client, pdf)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "UNASSESSED"
    assert body["candidates"] == []
    assert body["requires_clinician_confirm"] is True


# ----------------------------------------------------------------------
# Parser unit behaviour
# ----------------------------------------------------------------------
def test_medication_filter_keeps_gate_lines_drops_phi_header():
    kept = medication_candidate_lines(DISCHARGE_LINES)
    assert kept == ["Tab. Telma-H 40mg OD",
                    "Tab. Zerodol-P BD",
                    "Volini Gel apply locally"]


def test_extract_caps_pages_at_five():
    pages = [[f"Tab. Zerodol-P BD page {i}"] for i in range(7)]
    result = extract_pdf_lines(make_pdf(pages))
    assert result["status"] == "ok"
    assert result["page_count"] == 7
    assert result["pages_extracted"] == 5
    assert len(result["lines"]) == 5
