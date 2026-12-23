"""Offline tests for the OCR lexicon using a tiny fixture CSV in tmp_path.

No network, no dependence on the real data/ocr_lexicon.db build.
"""
import csv

import pytest

from src.ocr.lexicon import (
    Lexicon, build_lexicon, extract_brand_base, normalize_key,
    parse_composition,
)

FIXTURE_ROWS = [
    # id, name, price, discontinued, manufacturer, type, pack, comp1, comp2
    ("1", "Dolo 650 Tablet", "30.0", "FALSE", "Micro Labs Ltd",
     "allopathy", "strip of 15 tablets", "Paracetamol (650mg)", ""),
    ("2", "Zerodol-P Tablet", "70.0", "FALSE", "Ipca Laboratories Ltd",
     "allopathy", "strip of 10 tablets", "Aceclofenac (100mg)",
     "Paracetamol (325mg)"),
    ("3", "Glycomet-GP 1 Tablet PR", "120.0", "FALSE", "USV Pvt Ltd",
     "allopathy", "strip of 10 tablets", "Glimepiride (1mg)",
     "Metformin (500mg)"),
    ("4", "Ascoril LS Syrup", "110.0", "FALSE", "Glenmark Pharmaceuticals",
     "allopathy", "bottle of 100 ml Syrup", "Ambroxol (30mg/5ml)",
     "Levosalbutamol (1mg/5ml)"),
    ("5", "Neurobion Forte Tablet", "40.0", "FALSE", "Procter & Gamble",
     "allopathy", "strip of 30 tablets", "Vitamin B6 (Pyridoxine) (10mg)",
     "Methylcobalamin (500mcg)"),
    ("6", "Betadine 10% Ointment", "90.0", "FALSE", "Win-Medicare Pvt Ltd",
     "allopathy", "tube of 20 gm Ointment", "Povidone Iodine (10% w/w)", ""),
    ("7", "Oldbrand 500 Tablet", "10.0", "TRUE", "Acme Ltd",
     "allopathy", "strip of 10 tablets", "Paracetamol (500mg)", ""),
    ("8", "Mystery Drops", "50.0", "FALSE", "Acme Ltd",
     "allopathy", "bottle of 15 ml Drops", "Adrenaline (NA)", ""),
    ("9", "Telma H Tablet", "200.0", "FALSE", "Glenmark Pharmaceuticals",
     "allopathy", "strip of 10 tablets", "Telmisartan (40mg)",
     "Hydrochlorothiazide (12.5mg)"),
    ("10", "Augmentin 625 Duo Tablet", "223.42", "FALSE",
     "Glaxo SmithKline Pharmaceuticals Ltd", "allopathy",
     "strip of 10 tablets", "Amoxycillin (500mg)", "Clavulanic Acid (125mg)"),
]
HEADER = ["id", "name", "price(₹)", "Is_discontinued", "manufacturer_name",
          "type", "pack_size_label", "short_composition1",
          "short_composition2"]


@pytest.fixture()
def lexicon(tmp_path):
    csv_path = tmp_path / "fixture.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(FIXTURE_ROWS)
    db_path = tmp_path / "ocr_lexicon.db"
    build_lexicon(csv_path, db_path, source_url="fixture://test",
                  fetched_at="2026-12-23T00:00:00+00:00")
    with Lexicon(db_path) as lex:
        yield lex


# --- composition parsing ---------------------------------------------------

def test_parse_plain_mg():
    salt = parse_composition("Paracetamol (650mg)")
    assert salt["salt_name"] == "Paracetamol"
    assert salt["dose_value"] == 650.0 and salt["dose_unit"] == "mg"
    assert salt["dose_mg"] == 650.0 and salt["dose_parsed"]


def test_parse_mcg_converts_to_mg():
    salt = parse_composition("Methylcobalamin (500mcg)")
    assert salt["dose_unit"] == "mcg"
    assert salt["dose_mg"] == pytest.approx(0.5)


def test_parse_syrup_concentration_mg_per_5ml():
    salt = parse_composition("Ambroxol (30mg/5ml)")
    assert salt["dose_value"] == 30.0 and salt["dose_unit"] == "mg"
    assert salt["dose_per_value"] == 5.0 and salt["dose_per_unit"] == "ml"
    # Concentration is not an absolute dose: dose_mg must stay None.
    assert salt["dose_mg"] is None


def test_parse_percent_w_w():
    salt = parse_composition("Povidone Iodine (10% w/w)")
    assert salt["dose_value"] == 10.0 and salt["dose_unit"] == "%"
    assert salt["dose_basis"] == "w/w" and salt["dose_mg"] is None


def test_parse_na_keeps_salt_name():
    salt = parse_composition("Adrenaline (NA)")
    assert salt["salt_name"] == "Adrenaline"
    assert salt["dose_parsed"] is False and salt["dose_mg"] is None


def test_parse_dose_is_last_paren_group():
    salt = parse_composition("Vitamin B6 (Pyridoxine) (10mg)")
    assert salt["salt_name"] == "Vitamin B6 (Pyridoxine)"
    assert salt["dose_mg"] == 10.0


def test_parse_empty_is_none():
    assert parse_composition("") is None
    assert parse_composition("   ") is None


# --- brand base extraction ---------------------------------------------------

@pytest.mark.parametrize("name,base", [
    ("Dolo 650 Tablet", "Dolo"),
    ("Zerodol-SP Tablet", "Zerodol SP"),
    ("Zerodol-P Tablet", "Zerodol P"),
    ("Glycomet-GP 1 Tablet PR", "Glycomet GP"),
    ("Telma H Tablet", "Telma H"),
    ("Telma-AM Tablet", "Telma AM"),
    ("Crocin Pain Relief Tablet", "Crocin Pain Relief"),
    ("Augmentin 625 Duo Tablet", "Augmentin Duo"),
    ("Betadine 10% Ointment", "Betadine"),
    ("Ascoril LS Syrup", "Ascoril LS"),
    ("Volini 100mg Tablet SR", "Volini"),
    ("Benadryl DR Syrup", "Benadryl DR"),
    ("Azithral XL 200 Liquid", "Azithral XL"),
    ("Meftal-Spas Tablet", "Meftal Spas"),
    ("Allegra Suspension Raspberry & Vanilla", "Allegra"),
])
def test_extract_brand_base(name, base):
    assert extract_brand_base(name) == base


def test_normalize_key():
    assert normalize_key("Zerodol-SP  Tablet") == "zerodol sp tablet"
    assert normalize_key("Glycomet-GP 1") == "glycomet gp 1"


# --- lexicon DB / API --------------------------------------------------------

def test_stats(lexicon):
    stats = lexicon.stats()
    assert stats["total_medicines"] == 10
    assert stats["discontinued"] == 1
    assert stats["allopathy_active_otc_relevant"] == 9
    assert stats["unique_brand_bases"] == 10
    assert stats["fdc_medicines_2_salts"] == 6
    # 16 composition fields, 1 is (NA) -> 15 dose-parsed.
    assert stats["composition_fields"] == 16
    assert stats["composition_dose_parsed"] == 15
    assert stats["composition_dose_parsed_pct"] == pytest.approx(93.75)
    assert stats["provenance"][0]["rows"] == 10
    assert stats["provenance"][0]["sha256"]


def test_lookup_brand_base_fdc_salts(lexicon):
    rows = lexicon.lookup_brand_base("zerodol-p")  # normalises input
    assert len(rows) == 1
    salts = {s["salt_key"]: s for s in rows[0]["salts"]}
    assert set(salts) == {"aceclofenac", "paracetamol"}
    assert salts["paracetamol"]["dose_mg"] == 325.0
    assert rows[0]["otc_relevant"] is True


def test_lookup_unknown_base_is_empty(lexicon):
    assert lexicon.lookup_brand_base("Digene") == []


def test_all_brand_bases_cached_and_otc_only(lexicon):
    bases = lexicon.all_brand_bases()
    assert "dolo" in bases and "zerodol p" in bases
    assert "oldbrand" not in bases  # discontinued excluded from vocabulary
    assert lexicon.all_brand_bases() == bases


def test_search_prefix(lexicon):
    hits = lexicon.search_prefix("glyco")
    assert [h["name"] for h in hits] == ["Glycomet-GP 1 Tablet PR"]
    assert lexicon.search_prefix("") == []
    assert lexicon.search_prefix("zzz") == []


def test_missing_db_raises_with_rebuild_hint(tmp_path):
    with pytest.raises(FileNotFoundError, match="build_ocr_lexicon"):
        Lexicon(tmp_path / "nope.db")


# --- honesty flags: dose_suspect + composition truncation -------------------

def test_parse_suspect_dose_flagged():
    # Audit P1-3 example: mg mislabelled gm upstream.
    salt = parse_composition("Proanthocyanidin (1250gm)")
    assert salt["dose_mg"] == 1_250_000.0 and salt["dose_suspect"] is True
    assert parse_composition("Paracetamol (650mg)")["dose_suspect"] is False
    assert parse_composition("Ambroxol (30mg/5ml)")["dose_suspect"] is False


def test_row_flags_known_incomplete_and_truncation_risk(lexicon):
    ascoril = lexicon.lookup_brand_base("Ascoril LS")[0]
    assert ascoril["composition_incomplete"] is True
    assert ascoril["composition_missing_salts"] == ["guaifenesin"]
    assert ascoril["composition_truncation_risk"] == "known"
    zerodol = lexicon.lookup_brand_base("Zerodol P")[0]
    assert zerodol["composition_incomplete"] is False
    # Any 2-salt FDC may be truncated by the source cap: risk, not proof.
    assert zerodol["composition_truncation_risk"] == "possible_2salt_cap"
    dolo = lexicon.lookup_brand_base("Dolo")[0]
    assert dolo["composition_truncation_risk"] == "none"
    assert dolo["any_dose_suspect"] is False
    assert all("dose_suspect" in s for s in dolo["salts"])


def test_stats_honesty_fields(lexicon):
    stats = lexicon.stats()
    assert stats["dose_suspect_salts"] == 0
    assert "zerodol sp" in stats["known_incomplete_brand_bases"]
    assert stats["curated_overlay_entries"] >= 18


# --- curated OTC overlay ------------------------------------------------------

from src.ocr.lexicon import (  # noqa: E402
    load_curated_overlay, lookup_overlay, overlay_brand_bases,
)

REQUIRED_OVERLAY_BRANDS = {
    "Digene", "Eno", "Gelusil", "Pudin Hara", "ORS", "Electral", "Moov",
    "Iodex", "Saridon", "Disprin", "Shelcal-500", "Shelcal XT", "Limcee",
    "Zincovit", "Dettol", "Volini", "Livogen", "Neurobion Forte",
}


def test_overlay_covers_required_brands_with_citations():
    entries = load_curated_overlay()
    assert {e["brand"] for e in entries} >= REQUIRED_OVERLAY_BRANDS
    for entry in entries:
        assert entry["source"] and entry["form"]
        assert isinstance(entry["verify_always"], bool)
        assert isinstance(entry["systemic"], bool)
        for node in [entry] + list(entry.get("variants") or []):
            assert node["source"], entry["brand"]
            if node.get("salts") is None:
                # Unverified composition must never auto-accept.
                assert node["verify_always"] is True
                assert node.get("note") or node.get("source")
            else:
                for salt in node["salts"]:
                    assert salt["inn"] and salt["note"]
                    assert salt["dose_mg"] is None or isinstance(
                        salt["dose_mg"], (int, float))


def test_overlay_variant_traps_verify_always():
    by_brand = {e["brand"]: e for e in load_curated_overlay()}
    saridon = by_brand["Saridon"]
    assert saridon["verify_always"] and saridon["salts"] is None
    para = {v["name"]: next(s["dose_mg"] for s in v["salts"]
                            if s["inn"] == "paracetamol")
            for v in saridon["variants"]}
    assert para == {"Saridon Head & Body": 250, "New Saridon": 500,
                    "Saridon Advance": 650}
    for brand in ("Digene", "Gelusil", "Moov", "Volini", "Pudin Hara"):
        assert by_brand[brand]["salts"] is None, brand  # variant-split
        assert by_brand[brand]["verify_always"] is True
    # Non-systemic products must be flagged, never evaluated as oral.
    for brand in ("Dettol", "Moov", "Iodex", "Volini"):
        assert by_brand[brand]["systemic"] is False, brand
    # Electral is WHO ORS but pack size varies: verify, salts present.
    assert by_brand["Electral"]["verify_always"] is True
    assert by_brand["Electral"]["salts"]
    # Unverifiable variants carry salts=null, not invented composition.
    moov_cream = next(v for v in by_brand["Moov"]["variants"]
                      if v["name"] == "Moov Cream")
    assert moov_cream["salts"] is None and moov_cream["verify_always"]


def test_overlay_lookup_and_bases():
    assert [e["brand"] for e in lookup_overlay("saridon")] == ["Saridon"]
    assert [e["brand"] for e in lookup_overlay("Volini Gel")] == ["Volini"]
    assert lookup_overlay("zzzunknown") == []
    bases = overlay_brand_bases()
    for key in ("digene", "eno", "ors", "electral", "dettol", "shelcal xt"):
        assert key in bases
