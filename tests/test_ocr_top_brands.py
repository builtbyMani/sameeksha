"""Top-brand strip recognition (Lane C, 25 Dec 2026).

User complaint: OCR of a medicine strip is not exact; the most-used
brands must be recognised. Root cause measured before the fix: with
the gitignored lexicon DB absent, 14/26 named brands were UNASSESSED
on exact OCR text (no entry in demo seed / overlay / salt names).

Contract pinned here:
  * every named brand, exact OCR text -> correct top candidate,
    never unassessed, salts resolved;
  * exact + unambiguous -> auto_accept;
  * exact but lookalike-family / variant-ambiguous / verify-always
    -> verify with the sibling shown (confirm-before-evaluate);
  * glued/confused printings (DOLO650, Dolo 65O, GP1, Pand) resolve
    to the same brand;
  * unknowns stay UNASSESSED; a wrong lookalike never auto-accepts.
"""
import pytest

from src.ocr.matcher import match_medicines


def M(lines, **kw):
    # No bulk lexicon DB (gitignored/absent in a fresh checkout), but
    # the committed curated overlay stays on: Saridon/Shelcal variant
    # traps live there and are part of the shipped recognition path.
    kw.setdefault("lexicon", [])
    return match_medicines(lines, **kw)


def top(result):
    assert result["candidates"], result
    return result["candidates"][0]


def brands(result):
    return [c["brand"] for c in result["candidates"]]


# (printed brand, expected top candidate, expected status on exact text)
TOP_BRANDS = [
    ("Dolo 650", "Dolo-650", "verify"),        # Dolo MF lookalike guard
    ("Paracetamol", "Paracetamol", "auto_accept"),
    ("Crocin", "Crocin", "auto_accept"),
    ("Combiflam", "Combiflam", "auto_accept"),
    ("Zerodol-P", "Zerodol-P", "verify"),      # Zerodol-SP, margin < 8
    ("Telma-H", "Telma-H", "verify"),          # Telma lookalike guard
    ("Glycomet-GP 1", "Glycomet-GP 1", "verify"),  # GP 2 guard
    ("Ecosprin 75", "Ecosprin 75", "verify"),  # Ecosprin-AV 75 guard
    ("Atorva 20", "Atorva 20", "auto_accept"),
    ("Pan-D", "Pan-D", "auto_accept"),
    ("Augmentin 625", "Augmentin 625", "auto_accept"),
    ("Azithral 500", "Azithral 500", "auto_accept"),
    ("Allegra", "Allegra", "verify"),          # Allegra-M may be dropped
    ("Cetirizine", "Cetirizine", "auto_accept"),
    ("Benadryl", "Benadryl", "verify"),        # formula varies by variant
    ("Saridon", "Saridon", "verify"),          # variant trap (overlay)
    ("Voveran", "Voveran", "auto_accept"),
    ("Brufen", "Brufen", "auto_accept"),
    ("Rantac", "Rantac", "verify"),            # Rantac-D may be dropped
    ("Thyronorm", "Thyronorm", "auto_accept"),
    ("Lasix", "Lasix", "auto_accept"),
    ("Acitrom", "Acitrom", "auto_accept"),
    ("Asthalin", "Asthalin", "auto_accept"),
    ("Sinarest", "Sinarest", "verify"),        # formula varies by variant
    ("Montair-LC", "Montair-LC", "auto_accept"),
    ("Shelcal", "Shelcal", "verify"),          # Shelcal XT sibling shown
]


@pytest.mark.parametrize("printed,expected,status", TOP_BRANDS)
def test_top_brand_exact_recognised(printed, expected, status):
    r = M([printed])
    assert r["status"] == status, (printed, r)
    c = top(r)
    assert c["brand"] == expected
    assert c["score"] == 100.0
    assert c["tier"] == status
    if printed != "Saridon":  # overlay parent salts intentionally null
        assert c["salts"], f"{printed}: salts must resolve"
        assert all(s["inn"] and "dose_mg" in s for s in c["salts"])
    if status == "auto_accept":
        assert r["requires_confirmation"] is False
        assert c["margin"] >= 8 and not c["flags"]
    else:
        assert r["requires_confirmation"] is True


@pytest.mark.parametrize("printed,expected", [
    ("DOLO650", "Dolo-650"),          # glued strength
    ("Dolo 65O", "Dolo-650"),         # O for 0 in strength
    ("Ecosprin75", "Ecosprin 75"),
    ("Augmentin625", "Augmentin 625"),
    ("Atorva 2O", "Atorva 20"),
    ("Glycomet GP1", "Glycomet-GP 1"),  # glued variant digit
    ("Pan D", "Pan-D"),               # hyphen read as space
    ("Pand", "Pan-D"),                # hyphen dropped, glued
    ("MontairLC", "Montair-LC"),
    ("Montair LC", "Montair-LC"),
    ("C0mbiflam", "Combiflam"),       # 0 for O in brand
    ("Cornbiflam", "Combiflam"),      # rn for m
    ("5helcal 500", "Shelcal-500"),   # 5 for S
    ("Azithral 5OO", "Azithral 500"),
])
def test_glued_and_confused_printings(printed, expected):
    r = M([printed])
    assert top(r)["brand"] == expected, (printed, brands(r))
    assert top(r)["score"] >= 92


@pytest.mark.parametrize("printed,must_include", [
    ("Telma", ["Telma", "Telma-H"]),            # dropped -H
    ("Glycomet", ["Glycomet", "Glycomet-GP 1"]),
    ("Ecosprin", ["Ecosprin", "Ecosprin-AV"]),
    ("Augmentin", ["Augmentin 625", "Augmentin 375"]),
    ("Azithral", ["Azithral 500", "Azithral 250"]),
    ("Montair", ["Montair", "Montair-LC"]),     # dropped -LC
    ("Allegra", ["Allegra", "Allegra-M"]),
    ("Shelcal", ["Shelcal", "Shelcal XT"]),
    ("Glycomet-GP l", ["Glycomet-GP 1", "Glycomet-GP 2"]),  # 1/l garble
])
def test_ambiguous_bare_brand_verifies_with_siblings(printed, must_include):
    r = M([printed])
    assert r["status"] == "verify", (printed, r)
    assert r["requires_confirmation"] is True
    for b in must_include:
        assert b in brands(r), (printed, brands(r))
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])


def test_wrong_lookalike_never_auto_accepts():
    # Strength/variant text that is NOT the top brand must not be
    # silently auto-accepted as its sibling.
    for printed in ("Augmentin 375", "Azithral 250", "Glycomet-GP 2",
                    "Zerodol-SP", "Telma-H 80", "Atorva 40"):
        r = M([printed])
        c = top(r)
        assert c["brand"] == printed, (printed, brands(r))
        if c["tier"] == "auto_accept":
            assert c["score"] == 100.0


def test_strength_on_next_ocr_line_joins_brand():
    # Foil layout: OCR splits "Dolo" / "650" into two lines; bare
    # "Dolo" alone tops at Dolo MF (wrong variant, measured 25 Dec).
    r = M(["Dolo", "650", "Paracetamol Tablets IP 650 mg"])
    assert top(r)["brand"] == "Dolo-650"
    assert r["status"] == "verify"  # Dolo MF lookalike guard remains


def test_unknown_stays_unassessed():
    r = M(["FakeDrugX 500"])
    assert r["status"] == "unassessed"
    assert r["requires_confirmation"] is True
    assert "UNASSESSED" in r["unassessed_reason"]


def test_low_ocr_confidence_blocks_auto_for_new_brands():
    r = M([{"text": "Pan-D", "confidence": 0.55}])
    assert top(r)["brand"] == "Pan-D"
    assert r["status"] == "verify"
    assert "low_ocr_confidence" in top(r)["flags"]
