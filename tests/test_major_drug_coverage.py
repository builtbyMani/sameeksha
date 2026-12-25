"""Lane 2 (2026-12-25): major-drug coverage + explanation overlay.

User ask: "Pan 40, cetirizine, all these major drugs at least we
should cover them." Every named drug must resolve, search, and
evaluate non-empty (graded or explicit could-not-check with reason).
Mechanism overlay is source-checked explanation only: it never
grades/re-grades a pair and is never badged as DDInter.
"""
import json
from pathlib import Path

from src.engine.evaluate import evaluate_regimen
from src.engine.mechanism_overlay import (
    PATIENT_LINE_BANNED, load_mechanism_overlay,
)
from src.normalization.fdc import load_brand_map, resolve_input
from src.normalization.search import search_drugs

BRAND_MAP, _ = load_brand_map()
BASE = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS = {"egfr": 62, "potassium": 4.2, "age": 68}
DATA = Path(__file__).resolve().parent.parent / "data"

MAJOR = ["Pan 40", "pantoprazole", "cetirizine", "Benadryl", "ORS",
         "Dolo-650", "Combiflam", "Zerodol-P", "Volini Gel"]


def test_major_drugs_resolve_search_evaluate_nonempty():
    for q in MAJOR:
        r = resolve_input(q, BRAND_MAP)
        assert r["mapping_status"] in ("MAPPED", "MAPPED_SALT"), q
        assert r["salts"], q
        hits = search_drugs(q, brand_map=BRAND_MAP)
        assert hits and hits[0]["match_type"] in ("exact", "alias", "salt"), (
            q, hits[:2])
        ev = evaluate_regimen([], [q], {})
        assert ev["grouped_cards"] or ev["static_alerts"] or ev["unassessed"], q
        assert ev["evaluation"]["verdict"] != "no_new_alerts_assessed" or \
            ev["grouped_cards"], q


def test_citrizen_surfaces_cetirizine_first_confirm_required():
    hits = search_drugs("citrizen", brand_map=BRAND_MAP)
    assert hits[0]["name"] == "cetirizine"
    assert hits[0]["match_type"] == "fuzzy"
    assert hits[0]["confirm_required"] is True
    assert hits[0]["skeleton_match"] is True
    names = [h["name"] for h in hits]
    # Dangerous neighbours rank below, never above.
    for neighbour in ("citric acid", "citalopram", "cisplatin"):
        if neighbour in names:
            assert names.index("cetirizine") < names.index(neighbour)
    # Never auto-resolved: resolve stays UNMAPPED with cetirizine as
    # the top did-you-mean suggestion.
    r = resolve_input("citrizen", BRAND_MAP)
    assert r["mapping_status"] == "UNMAPPED" and r["salts"] == []
    assert r["suggestions"][0]["name"] == "cetirizine"
    assert r["suggestions"][0]["confirm_required"] is True


def test_exact_dangerous_neighbours_still_exact():
    for q in ("citalopram", "cisplatin", "citric acid", "cetirizine"):
        hits = search_drugs(q, brand_map=BRAND_MAP)
        assert hits[0]["name"] == q and hits[0]["match_type"] == "salt", q
    # Gibberish still returns no misleading suggestion.
    assert search_drugs("FakeDrugX", brand_map=BRAND_MAP) == []


def test_volini_gel_topical_could_not_check_never_oral_nsaid():
    r = resolve_input("Volini Gel", BRAND_MAP)
    assert [s["inn"] for s in r["salts"]] == [
        "diclofenac", "methyl salicylate", "menthol", "linseed oil"]
    assert r["confirm_required"] is True  # Maxx double-strength variant
    assert all(s["route"] == "topical" for s in r["salts"])
    assert not any("nsaid" in s["classes"] for s in r["salts"])
    hits = search_drugs("Volini Gel", brand_map=BRAND_MAP)
    assert hits[0]["name"] == "Volini Gel"
    # On the demo baseline a gel must not fire oral-NSAID cards
    # (triple whammy / GI bleed) and must say could-not-check.
    ev = evaluate_regimen(BASE, ["Volini Gel"], LABS)
    syndromes = {c["syndrome"] for c in ev["grouped_cards"]}
    assert "triple_whammy_aki" not in syndromes
    assert "gi_bleed" not in syndromes
    assert any(u["type"] == "topical_route_not_assessed"
               for u in ev["unassessed"])
    assert not any("diclofenac" in a["pair"] for a in ev["static_alerts"])


def test_overlay_entries_all_source_checked_and_gradeless():
    doc = json.loads((DATA / "mechanism_overlay.json").read_text())
    assert doc["pairs"], "overlay must not be empty"
    for e in doc["pairs"]:
        assert "level" not in e and "severity" not in e, e
        assert e["sources"] and all(
            s["url"].startswith("http") and s["accessed"] == "2026-12-25"
            for s in e["sources"]), e
        assert e["mechanism"] and e["caveat"] and e["evidence_strength"]
    overlay = load_mechanism_overlay()
    assert len(overlay) == len(doc["pairs"])
    for entry in overlay.values():
        assert entry["badge"] == "clinician-review-pending"
        assert entry["overlay_type"] == "mechanism_overlay_not_ddinter"


def _delta_alert(ev, pair):
    return [a for a in ev["static_alerts"]
            if set(a["pair"]) == set(pair) and a["is_delta"]]


def test_priority_pairs_explained_grades_unchanged():
    # Grades are the pre-existing DDInter grades (reproduced baseline);
    # overlay adds explanation only.
    cases = [
        ("Pan 40", ("atorvastatin", "pantoprazole"), "moderate"),
        ("Pan 40", ("hydrochlorothiazide", "pantoprazole"), "moderate"),
        ("ORS", ("potassium chloride", "telmisartan"), "major"),
        ("Benadryl", ("aspirin", "sodium citrate"), "moderate"),
        ("Benadryl", ("diphenhydramine", "telmisartan"), "moderate"),
    ]
    for add, pair, level in cases:
        ev = evaluate_regimen(BASE, [add], LABS)
        alerts = _delta_alert(ev, pair)
        if not alerts:
            # DDInter DB absent in this environment: pair may be a
            # coverage gap; overlay must not invent a grade for it.
            assert not any(set(a["pair"]) == set(pair)
                           for a in ev["static_alerts"])
            continue
        a = alerts[0]
        assert a["level"] == level, (add, pair, a["level"])
        assert a["grade_source"] == "ddinter_2_0"
        assert a["mechanism_overlay"]["badge"] == "clinician-review-pending"
        assert a["mechanism_overlay"]["sources"]
        assert "bulk data carries no mechanism" not in a["mechanism"]
        assert any(p["type"] == "MECHANISM_OVERLAY"
                   for p in a["provenance"])
        assert not any(p["type"] == "MECHANISM_OVERLAY"
                       and p.get("level") for p in a["provenance"])


def test_patient_line_plain_language_on_every_card():
    for add in ("Pan 40", "ORS", "Benadryl", "Zerodol-P", "Combiflam"):
        ev = evaluate_regimen(BASE, [add], LABS)
        assert ev["grouped_cards"], add
        for card in ev["grouped_cards"]:
            line = card["patient_line"]
            assert line and len(line) > 20, (add, card["syndrome"])
            low = line.lower()
            for banned in PATIENT_LINE_BANNED:
                assert banned not in low, (add, banned, line)
            assert "stop" not in low and "start taking" not in low
    ors = evaluate_regimen(BASE, ["ORS"], LABS)
    assert "potassium" in ors["grouped_cards"][0]["patient_line"].lower()
    assert "bp medicine" in ors["grouped_cards"][0]["patient_line"].lower()
    ben = evaluate_regimen(BASE, ["Benadryl"], LABS)
    assert "dizzy" in ben["grouped_cards"][0]["patient_line"].lower()


def test_cetirizine_evaluate_honest_unknown_never_safe():
    ev = evaluate_regimen(BASE, ["cetirizine"], LABS)
    # No graded delta is claimed; unknown-severity pairs stay explicit
    # could-not-check, never a safe verdict.
    assert ev["overall_status"] != "NO_NEW_ALERTS_ASSESSED"
    assert ev["unassessed"]
    assert not _delta_alert(ev, ("cetirizine", "telmisartan")) or \
        _delta_alert(ev, ("cetirizine", "telmisartan"))[0]["level"]
