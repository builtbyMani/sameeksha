"""Lane B (2026-12-25): top Indian brand search/resolve/evaluate coverage.

Regression for: searching a common medicine (garbled 'bennett Railway',
possibly Benadryl) showed nothing, and some drugs produced no evaluation.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from coverage_top_brands import QUERIES, measure  # noqa: E402
from src.engine.evaluate import evaluate_regimen  # noqa: E402
from src.normalization.fdc import load_brand_map, resolve_input  # noqa: E402
from src.normalization.search import search_drugs  # noqa: E402

BRAND_MAP, _ = load_brand_map()


def salts_of(name):
    r = resolve_input(name, BRAND_MAP)
    return r, [s["inn"] for s in r["salts"]]


def test_top_brand_coverage_is_complete_and_never_empty():
    result = measure()
    assert result["n"] == len(QUERIES) == 74
    assert result["resolved"]["pct"] == 100.0, [
        r["query"] for r in result["rows"] if not r["resolved"]]
    assert result["search_hit"]["pct"] == 100.0, [
        r["query"] for r in result["rows"] if not r["search_hit"]]
    # Every single-drug evaluation returns a non-empty verdict (graded
    # or explicit UNASSESSED with reason), never a bare NO_NEW.
    assert result["evaluated"]["pct"] == 100.0, [
        r["query"] for r in result["rows"] if not r["evaluated"]]


def test_benadryl_resolves_searches_and_evaluates():
    r, salts = salts_of("Benadryl")
    assert salts == ["diphenhydramine", "ammonium chloride", "sodium citrate"]
    assert r["confirm_required"] is True  # DR/dry-cough variants differ
    assert "benadryl.co.in" in r["composition_source"]
    hits = search_drugs("Benadryl", brand_map=BRAND_MAP)
    assert hits[0]["name"] == "Benadryl" and hits[0]["match_type"] == "exact"
    ev = evaluate_regimen([], ["Benadryl"], {})
    assert ev["evaluation"]["verdict"] == "unassessed"
    assert "variant_confirm_required" in ev["evaluation"]["unassessed_reasons"]
    assert ev["overall_status"] != "NO_NEW_ALERTS_ASSESSED"


def test_garbled_query_surfaces_benadryl_as_unconfirmed_suggestion():
    hits = search_drugs("bennett railway", brand_map=BRAND_MAP)
    assert hits, "garbled search must not show nothing"
    assert hits[0]["name"] == "Benadryl"
    assert hits[0]["match_type"] == "fuzzy"
    assert hits[0]["confirm_required"] is True
    # Fuzzy is never auto-resolved into a salt.
    r, salts = salts_of("bennett railway")
    assert r["mapping_status"] == "UNMAPPED" and salts == []
    assert r["suggestions"] and r["suggestions"][0]["name"] == "Benadryl"


def test_single_drug_evaluation_is_explicit_unassessed_not_safe():
    ev = evaluate_regimen([], ["Dolo 650"], {})
    assert ev["overall_status"] == "UNASSESSED_PRESENT"
    assert ev["evaluation"]["verdict"] == "unassessed"
    assert ev["evaluation"]["unassessed_reasons"] == ["no_pair_to_assess"]
    assert "not a finding of safety" in ev["unassessed"][0]["detail"]


def test_fdc_brand_splitting_and_generic_split():
    assert salts_of("Augmentin 625")[1] == ["amoxicillin", "clavulanic acid"]
    assert salts_of("Pan-D")[1] == ["pantoprazole", "domperidone"]
    assert salts_of("Montair-LC")[1] == ["montelukast", "levocetirizine"]
    assert salts_of("amoxicillin + clavulanic acid")[1] == [
        "amoxicillin", "clavulanic acid"]
    assert salts_of("telmisartan/hydrochlorothiazide")[1] == [
        "telmisartan", "hydrochlorothiazide"]
    # Partial split is never silently accepted.
    r, salts = salts_of("paracetamol + fakemycin")
    assert r["mapping_status"] == "UNMAPPED" and salts == []


def test_variant_ambiguous_brands_are_confirm_required_not_guessed():
    for name in ("Saridon", "Wikoryl", "Ascoril", "Crocin", "Anacin",
                 "Corex", "Shelcal", "Gelusil", "Digene", "Vitamin D",
                 "Calcium", "Ferrous", "Insulin"):
        r, salts = salts_of(name)
        assert salts, name
        assert r["confirm_required"] is True, name
    # Wikoryl phenylephrine dose conflicts (5 vs 10mg): dose stays null.
    r, _ = salts_of("Wikoryl")
    phenyl = [s for s in r["salts"] if s["inn"] == "phenylephrine"][0]
    assert phenyl["dose_mg"] is None
    # Saridon bare must not claim propyphenazone (Head & Body only).
    assert "propyphenazone" not in salts_of("Saridon")[1]
    assert "propyphenazone" in salts_of("Saridon Head & Body")[1]


def test_new_pair_rules_grade_instead_of_empty():
    # Sedative burden: Benadryl (diphenhydramine) + Corex (codeine).
    ev = evaluate_regimen(["Benadryl"], ["Corex"], {})
    assert any(c["syndrome"] == "sedative_burden" and c["severity"] == "major"
               for c in ev["grouped_cards"])
    # Metronidazole + warfarin graded major via overlay.
    ev = evaluate_regimen(["warfarin"], ["Metronidazole"], {})
    assert any(set(a["pair"]) == {"metronidazole", "warfarin"}
               and a["level"] == "major" for a in ev["static_alerts"])
    # Antacid chelation: Digene + levothyroxine.
    ev = evaluate_regimen(["Thyronorm"], ["Digene"], {})
    assert any(a["syndrome"] == "absorption_chelation"
               for a in ev["static_alerts"])
    # Pan-D domperidone QT stacking with azithromycin.
    ev = evaluate_regimen(["Pan-D"], ["Azithral 500"], {})
    assert any(c["syndrome"] == "dual_qt" for c in ev["grouped_cards"])


def test_unknown_pair_is_unassessed_never_fabricated_safe():
    ev = evaluate_regimen(["Benadryl"], ["warfarin"], {})
    assert ev["overall_status"] == "UNASSESSED_PRESENT"
    assert ev["evaluation"]["pairs_unassessed"] >= 1
    assert ev["static_alerts"] == []
