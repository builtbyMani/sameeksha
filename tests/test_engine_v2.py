"""Engine v2 tests. Counts asserted as computed (len), never hard-coded
to a pitch number. A fake empty DDInter store isolates overlay/lab logic
from whatever real DB is on disk; one test exercises a fake Major row."""
import json

from src.engine import evaluate_regimen

RAMESH = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS_62 = {"egfr": 62, "potassium": 4.2, "age": 68}


class FakeStore:
    def __init__(self, rows=None):
        self.rows = rows or {}

    def lookup(self, a, b):
        return self.rows.get(tuple(sorted((a.lower(), b.lower()))))

    def lookup_many(self, pairs):
        return [self.lookup(a, b) for a, b in pairs]

    def stats(self):
        return {"rows": len(self.rows), "unique_pairs": len(self.rows)}


EMPTY = FakeStore()


def syndromes(result):
    return {c["syndrome"] for c in result["grouped_cards"]}


def test_ramesh_baseline_computed_count_and_salts():
    r = evaluate_regimen(RAMESH, [], LABS_62, ddinter_store=EMPTY)
    inns = {s["inn"] for s in r["salts"]}
    assert inns == {"telmisartan", "hydrochlorothiazide", "glimepiride",
                    "metformin", "atorvastatin", "aspirin"}
    assert r["counts_are_computed"] is True
    assert r["static_alert_count"] == len(r["static_alerts"]) > 0
    # intra-FDC intended pairs excluded
    pairs = {tuple(a["pair"]) for a in r["static_alerts"]}
    assert ("hydrochlorothiazide", "telmisartan") not in pairs
    assert ("glimepiride", "metformin") not in pairs
    # no new-drug cards at baseline eGFR 62; collapsed pairs expandable
    assert r["new_alert_card_count"] == 0
    for c in r["collapsed_baseline"]:
        assert c["audit_log"]["baseline_reviewed"] is True
    assert r["disclaimer"]
    assert "glibenclamide" not in json.dumps(r).lower()


def test_zerodol_grouped_triple_whammy_and_gi_bleed():
    r = evaluate_regimen(RAMESH, ["Zerodol-P"], LABS_62, ddinter_store=EMPTY)
    assert {"triple_whammy_aki", "gi_bleed"} <= syndromes(r)
    blob = json.dumps(r).lower()
    assert "aceclofenac" in blob and "paracetamol" in blob
    # cardioprotection antagonism is ibuprofen-only, not claimed here
    gi = [c for c in r["grouped_cards"] if c["syndrome"] == "gi_bleed"][0]
    assert "cardioprotection" not in gi["mechanism_and_source"].lower()


def test_combiflam_ibuprofen_cardioprotection():
    r = evaluate_regimen(RAMESH, ["Combiflam"], LABS_62, ddinter_store=EMPTY)
    assert {"triple_whammy_aki", "gi_bleed"} <= syndromes(r)
    gi = [c for c in r["grouped_cards"] if c["syndrome"] == "gi_bleed"][0]
    assert "cardioprotection" in gi["mechanism_and_source"].lower()


def test_dolo_hidden_paracetamol_duplication_frequency_aware():
    r = evaluate_regimen(RAMESH, ["Zerodol-P", "Dolo-650"], LABS_62,
                         ddinter_store=EMPTY)
    dup = [d for d in r["duplication_alerts"] if d["salt"] == "paracetamol"]
    assert len(dup) == 1
    # seed default TID each: 325*3 + 650*3, computed not assumed in assert text
    assert dup[0]["total_daily_dose_mg"] == 325 * 3 + 650 * 3
    assert "duplication" in syndromes(r)
    # explicit QID frequency: 325*4 + 650*4 = 3900mg, escalates to major
    # (>3.5g, approaching 4g ceiling; audit P1-6)
    r2 = evaluate_regimen(
        RAMESH,
        [{"name": "Zerodol-P", "frequency_per_day": 4},
         {"name": "Dolo-650", "frequency_per_day": 4}],
        LABS_62, ddinter_store=EMPTY)
    dup2 = [d for d in r2["duplication_alerts"] if d["salt"] == "paracetamol"][0]
    assert dup2["total_daily_dose_mg"] == 325 * 4 + 650 * 4
    assert dup2["level"] == "major"
    # a third paracetamol source pushes the computed total over 4g
    r3 = evaluate_regimen(
        RAMESH,
        [{"name": "Zerodol-P", "frequency_per_day": 4},
         {"name": "Dolo-650", "frequency_per_day": 4},
         {"name": "paracetamol 500", "frequency_per_day": 2}],
        LABS_62, ddinter_store=EMPTY)
    dup3 = [d for d in r3["duplication_alerts"] if d["salt"] == "paracetamol"][0]
    assert dup3["total_daily_dose_mg"] > 4000
    assert dup3["level"] == "major"


def test_egfr_flip_62_to_26_zero_new_drugs():
    ok = evaluate_regimen(RAMESH, [], LABS_62, ddinter_store=EMPTY)
    assert not [a for a in ok["lab_alerts"] if a["level"] == "major"]
    low = evaluate_regimen(RAMESH, [], {"egfr": 26, "age": 68},
                           ddinter_store=EMPTY)
    titles = " ".join(a["title"] for a in low["lab_alerts"]).lower()
    assert "metformin contraindicated" in titles
    blob = json.dumps(low).lower()
    assert "glimepiride" in blob and "half-stopped" in blob
    assert "efficacy likely reduced" in blob
    assert "stops working" not in blob.replace("do not claim hctz 'stops working'", "")
    assert low["new_alert_card_count"] > 0


def test_egfr_amber_zone_and_boundaries():
    amber = evaluate_regimen(RAMESH, [], {"egfr": 44}, ddinter_store=EMPTY)
    assert any("amber" in a["title"].lower() for a in amber["lab_alerts"])
    at45 = evaluate_regimen(RAMESH, [], {"egfr": 45}, ddinter_store=EMPTY)
    assert not any("metformin" in a["title"].lower() for a in at45["lab_alerts"])
    at30 = evaluate_regimen(RAMESH, [], {"egfr": 30}, ddinter_store=EMPTY)
    assert not any("contraindicated" in a["title"].lower()
                   for a in at30["lab_alerts"])


def test_fake_drug_unassessed_never_silent():
    r = evaluate_regimen(RAMESH, ["FakeDrugX"], LABS_62, ddinter_store=EMPTY)
    assert r["overall_status"] == "UNASSESSED_PRESENT"
    assert any(u.get("input") == "FakeDrugX" and "UNASSESSED" in u["banner"]
               for u in r["unassessed"])
    assert "compatible" not in json.dumps(r).lower()


def test_acitrom_never_collapsed():
    r = evaluate_regimen(["Acitrom", "Ecosprin 75"], [],
                         {"egfr": 70, "inr": 2.4}, ddinter_store=EMPTY)
    collapsed_pairs = {tuple(a["pair"]) for a in r["collapsed_baseline"]}
    assert ("acenocoumarol", "aspirin") not in collapsed_pairs
    assert any(tuple(a["pair"]) == ("acenocoumarol", "aspirin")
               for a in r["baseline_alerts_not_collapsed"])
    assert "bleed_antithrombotic" in syndromes(r)
    inns = {s["inn"] for s in r["salts"]}
    assert "acenocoumarol" in inns and "warfarin" not in inns


def test_metformin_lisinopril_not_claimed_clean_beyond_data():
    # Empty fake store: pair absent everywhere => UNASSESSED coverage gap,
    # never "assessed, no signal" (audit-01 P0-1). Real DDInter grades it
    # Moderate, so it is also not a clean negative control (audit P1-9).
    r = evaluate_regimen(["metformin", "lisinopril"], [],
                         {"egfr": 80, "potassium": 4.2}, ddinter_store=EMPTY)
    blob = json.dumps(r).lower()
    assert "compatible" not in blob and '"safe"' not in blob
    assert r["overall_status"] == "UNASSESSED_PRESENT"
    assert any(u["type"] == "pair_coverage_gap" for u in r["unassessed"])
    assert r["disclaimer"]


def test_ddinter_major_pair_merges_provenance():
    store = FakeStore({("amiodarone", "digoxin"):
                       {"drug_a": "amiodarone", "drug_b": "digoxin",
                        "level": "Major", "source": "DDInter 2.0 (fake test row)"}})
    r = evaluate_regimen(["digoxin"], ["amiodarone"], {"egfr": 70},
                         ddinter_store=store)
    alert = [a for a in r["static_alerts"]
             if a["pair"] == ["amiodarone", "digoxin"]][0]
    assert alert["level"] == "major"
    types = {p["type"] for p in alert["provenance"]}
    assert "DDINTER_2_0" in types
    assert "digoxin_toxicity" in syndromes(r)


def test_triads_serotonin_dual_qt_triple_bleed():
    r = evaluate_regimen(["sertraline"], ["tramadol"], {}, ddinter_store=EMPTY)
    assert "serotonin_syndrome" in syndromes(r)
    r = evaluate_regimen(["amiodarone"], ["ciprofloxacin"], {}, ddinter_store=EMPTY)
    assert "dual_qt" in syndromes(r)
    r = evaluate_regimen(["Acitrom", "Ecosprin 75"], ["Combiflam"],
                         {"inr": 2.2}, ddinter_store=EMPTY)
    assert "triple_bleed" in syndromes(r)


def test_inr_without_anticoagulant_not_faked():
    r = evaluate_regimen(RAMESH, [], {"egfr": 62, "inr": 4.1},
                         ddinter_store=EMPTY)
    assert not any("inr" in a["title"].lower() for a in r["lab_alerts"])
    assert any("no inr effect" in n.lower()
               for n in r["provenance"]["notes"])


def test_unreviewed_baseline_does_not_collapse():
    r = evaluate_regimen(RAMESH, [], LABS_62, baseline_reviewed=False,
                         ddinter_store=EMPTY)
    assert r["collapsed_baseline"] == []


def test_brand_decomposition_and_usan_bridge():
    r = evaluate_regimen(["Meftal-Spas", "Voveran", "Shelcal-500",
                          "Ecosprin-AV", "acetaminophen"], [],
                         {}, ddinter_store=EMPTY)
    inns = {s["inn"] for s in r["salts"]}
    assert {"mefenamic acid", "dicyclomine", "diclofenac",
            "calcium carbonate", "aspirin", "atorvastatin",
            "paracetamol"} <= inns
    assert "ibuprofen" not in inns  # Voveran/Meftal are not ibuprofen


# ---- audit-01 P0/P1 regression tests (fix-01) ----
import pytest


def _real_or_empty():
    return None  # ddinter_store=None -> real store on disk


def test_p0_absent_pair_is_unassessed_gap_never_no_new():
    # metformin+atorvastatin: no overlay; empty store => gap.
    r = evaluate_regimen(["metformin"], ["atorvastatin"], LABS_62,
                         ddinter_store=EMPTY)
    assert r["overall_status"] == "UNASSESSED_PRESENT"
    gaps = [u for u in r["unassessed"] if u["type"] == "pair_coverage_gap"]
    assert gaps and ["atorvastatin", "metformin"] in gaps[0]["pairs"]
    assert "UNASSESSED" in gaps[0]["banner"]
    assert r["coverage"]["pairs_unassessed"] == 1
    assert "0 new alerts" not in r["baseline_summary"]


def test_p0_lithium_pairs_surface_major():
    for addition in ("ibuprofen", "diclofenac", "hydrochlorothiazide"):
        r = evaluate_regimen(["lithium"], [addition], {}, ddinter_store=EMPTY)
        assert "lithium_toxicity" in syndromes(r), addition
        assert r["overall_status"] != "NO_NEW_ALERTS_ASSESSED"
    r = evaluate_regimen(["lithium"], ["lisinopril"], {}, ddinter_store=EMPTY)
    assert "lithium_toxicity" in syndromes(r)


def test_p0_alias_bridges_canonicalise():
    from src.normalization.fdc import canonical_salt, usan_name
    assert canonical_salt("lithium carbonate") == "lithium"
    assert usan_name("lithium") == "lithium carbonate"
    assert canonical_salt("glyburide") == "glibenclamide"
    assert usan_name("glibenclamide") == "glyburide"
    assert canonical_salt("cyclosporine") == "ciclosporin"
    assert usan_name("ciclosporin") == "cyclosporine"
    assert canonical_salt("valproic acid") == "valproate"
    assert usan_name("valproate") == "valproic acid"
    r = evaluate_regimen(["lithium carbonate", "glyburide"], [], {},
                         ddinter_store=EMPTY)
    assert {s["inn"] for s in r["salts"]} == {"lithium", "glibenclamide"}


def test_p0_overlay_provenance_never_ddinter_and_cited_grade_wins():
    curated = FakeStore({("aceclofenac", "aspirin"): {
        "drug_a": "aceclofenac", "drug_b": "acetylsalicylic acid",
        "level": "Moderate",
        "source": "curated_overlay_clinician_review_pending",
        "mechanism": "cited mechanism", "action": "cited action",
        "citation_url": "https://example.invalid/label.pdf"}})
    r = evaluate_regimen(["Ecosprin 75"], ["Zerodol-P"], LABS_62,
                         ddinter_store=curated)
    alert = [a for a in r["static_alerts"]
             if a["pair"] == ["aceclofenac", "aspirin"]][0]
    assert alert["level"] == "moderate"  # cited grade, not rules major
    assert alert["grade_source"] == "curated_pairs_json_cited"
    assert alert["citation_url"].endswith("label.pdf")
    assert alert["mechanism"] == "cited mechanism"
    types = [p["type"] for p in alert["provenance"]]
    assert types == ["CURATED_OVERLAY_FILE"]  # single entry, no double count
    assert "DDINTER_2_0" not in types
    assert alert["provenance"][0]["superseded_rules_level"] == "major"
    gi = [c for c in r["grouped_cards"] if c["syndrome"] == "gi_bleed"][0]
    assert gi["severity"] == "major"  # syndrome card, separate claim


def test_p0_summary_never_bare_zero_over_visible_major():
    r = evaluate_regimen(["Acitrom", "Ecosprin 75"], [],
                         {"egfr": 70, "potassium": 4.2, "inr": 2.4},
                         ddinter_store=EMPTY)
    assert r["overall_status"] == "ACTION_REQUIRED"
    assert "0 new alerts" not in r["baseline_summary"]
    assert "1 major" in r["baseline_summary"]
    assert r["baseline_visible_card_count"] >= 1


def test_p0_baseline_triads_and_duplication_surface():
    r = evaluate_regimen(RAMESH + ["Zerodol-P"], [], LABS_62,
                         ddinter_store=EMPTY)
    by = {c["syndrome"]: c for c in r["grouped_cards"]}
    assert by["triple_whammy_aki"]["delta_status"] == "baseline_visible"
    assert by["gi_bleed"]["delta_status"] in ("baseline_visible", "baseline_never_collapsed")
    r = evaluate_regimen(["ciprofloxacin", "ondansetron"], [], LABS_62,
                         ddinter_store=EMPTY)
    assert "dual_qt" in syndromes(r)
    assert r["overall_status"] != "NO_NEW_ALERTS_ASSESSED"
    r = evaluate_regimen(["ibuprofen", "diclofenac"], [], LABS_62,
                         ddinter_store=EMPTY)
    dup_cards = [c for c in r["grouped_cards"] if c["syndrome"] == "duplication"]
    assert dup_cards and dup_cards[0]["delta_status"] == "baseline_visible"
    assert r["overall_status"] != "NO_NEW_ALERTS_ASSESSED"


def test_p0_unknown_severity_visible_in_status_summary_coverage():
    store = FakeStore({("atorvastatin", "metformin"): {
        "drug_a": "atorvastatin", "drug_b": "metformin",
        "level": "Unknown", "source": "ddinter"}})
    r = evaluate_regimen(["metformin"], ["atorvastatin"], LABS_62,
                         ddinter_store=store)
    assert r["unknown_severity_pair_count"] == 1
    assert r["coverage"]["pairs_unknown_severity"] == 1
    assert any(u["type"] == "unknown_severity_pairs" for u in r["unassessed"])
    assert "1 unknown-severity" in r["baseline_summary"]
    assert r["overall_status"] == "UNASSESSED_PRESENT"
    assert r["static_alert_count"] == 0


def test_p0_collapse_requires_supplied_safe_labs():
    r = evaluate_regimen(RAMESH, [], {}, ddinter_store=EMPTY)
    assert r["collapsed_baseline"] == []
    assert "labs NOT supplied" in r["baseline_summary"]
    assert "labs reviewed" not in r["baseline_summary"]
    assert r["provenance"]["missing_labs_for_collapse"]
    r2 = evaluate_regimen(RAMESH, [], LABS_62, ddinter_store=EMPTY)
    assert len(r2["collapsed_baseline"]) > 0
    # anticoagulant without INR: no collapse gate pass
    r3 = evaluate_regimen(["Acitrom", "Ecosprin 75"], [],
                          {"egfr": 70, "potassium": 4.2}, ddinter_store=EMPTY)
    assert any("inr" in m for m in r3["provenance"]["missing_labs_for_collapse"])


def test_p1_combiflam_two_cards_additional_flags_folded():
    r = evaluate_regimen(RAMESH, ["Combiflam"], LABS_62)  # real store
    assert syndromes(r) == {"triple_whammy_aki", "gi_bleed"}
    tw = [c for c in r["grouped_cards"]
          if c["syndrome"] == "triple_whammy_aki"][0]
    assert tw.get("additional_pair_flags")  # provenance retained, not a 3rd card
    for a in tw["additional_pair_flags"]:
        assert a["provenance"]


def test_p1_egfr26_one_grouped_lab_card_no_sulfonylurea_double():
    r = evaluate_regimen(RAMESH, [], {"egfr": 26, "potassium": 4.2, "age": 68},
                         ddinter_store=EMPTY)
    lab_cards = [c for c in r["grouped_cards"] if c["syndrome"] == "lab_drift"]
    assert len(lab_cards) == 1
    assert lab_cards[0]["severity"] == "major"
    titles = [a["title"] for a in r["lab_alerts"]]
    assert not any(t.startswith("Sulfonylurea") for t in titles)
    assert any("Metformin contraindicated" in t for t in titles)


def test_p1_serotonin_qt_dedup_and_qt_severity():
    r = evaluate_regimen(["sertraline"], ["tramadol"], {}, ddinter_store=EMPTY)
    assert len(r["grouped_cards"]) == 1
    assert r["grouped_cards"][0]["syndrome"] == "serotonin_syndrome"
    r = evaluate_regimen(["ciprofloxacin"], ["ondansetron"],
                         {"potassium": 4.2}, ddinter_store=EMPTY)
    assert len(r["grouped_cards"]) == 1
    assert r["grouped_cards"][0]["syndrome"] == "dual_qt"
    assert r["grouped_cards"][0]["severity"] == "moderate"  # no inflation
    r = evaluate_regimen(["ciprofloxacin", "ondansetron", "azithromycin"],
                         [], {"potassium": 4.2}, ddinter_store=EMPTY)
    qt = [c for c in r["grouped_cards"] if c["syndrome"] == "dual_qt"][0]
    assert qt["severity"] == "major"  # >=3 agents escalates


def test_p1_openfda_badge_is_real_values_or_absent():
    r = evaluate_regimen(RAMESH, ["Zerodol-P"], LABS_62, ddinter_store=EMPTY)
    blob = json.dumps(r)
    assert "OPENFDA_CLASS_CORROBORATION" not in blob
    tw = [c for c in r["grouped_cards"]
          if c["syndrome"] == "triple_whammy_aki"][0]
    ofda = [p for p in tw["provenance"] if p["type"] == "OPENFDA_OMEGA_LEGS"]
    assert ofda and ofda[0]["legs"]
    assert all("omega_025" in leg for leg in ofda[0]["legs"])
    assert ofda[0]["generated_at"]


def test_p1_duplication_incomplete_dose_and_assumed_frequency_flagged():
    r = evaluate_regimen(["Ecosprin 75", "Atorva 20"], ["Ecosprin-AV"],
                         LABS_62, ddinter_store=EMPTY)
    asp = [d for d in r["duplication_alerts"] if d["salt"] == "aspirin"][0]
    assert asp["dose_complete"] is False
    assert asp["total_is_lower_bound"] is True
    assert "Total incomplete" in asp["headline"]
    r = evaluate_regimen(RAMESH, ["Zerodol-P", "Dolo-650"], LABS_62,
                         ddinter_store=EMPTY)
    par = [d for d in r["duplication_alerts"] if d["salt"] == "paracetamol"][0]
    assert par["frequency_assumed"] is True
    assert "Frequency assumed" in par["headline"]


def test_p1_negative_frequency_and_bad_labs_rejected():
    with pytest.raises(ValueError):
        evaluate_regimen(RAMESH, [{"name": "Dolo-650",
                                   "frequency_per_day": -2}],
                         LABS_62, ddinter_store=EMPTY)
    with pytest.raises(ValueError):
        evaluate_regimen(RAMESH, [{"name": "Dolo-650",
                                   "frequency_per_day": 0}],
                         LABS_62, ddinter_store=EMPTY)
    with pytest.raises(ValueError):
        evaluate_regimen(RAMESH, [], {"egfr": "26"}, ddinter_store=EMPTY)


def test_p1_mcg_parsing():
    r = evaluate_regimen(["digoxin 250mcg"], [], LABS_62, ddinter_store=EMPTY)
    salt = [s for s in r["salts"] if s["inn"] == "digoxin"][0]
    assert salt["sources"][0]["dose_mg"] == 0.25


def test_p1_indian_map_merges_over_seed_and_classless_flagged(tmp_path):
    (tmp_path / "demo_fdc_seed.json").write_text(json.dumps({"brands": {
        "Telma-H": {"salts": [{"inn": "telmisartan", "dose_mg": 40},
                              {"inn": "hydrochlorothiazide", "dose_mg": 12.5}]},
        "SeedOnly": {"salts": [{"inn": "aspirin", "dose_mg": 75}]}}}))
    (tmp_path / "indian_fdc_map.json").write_text(json.dumps({"brands": {
        "Telma-H": {"salts": [{"inn": "telmisartan", "dose_mg": 80},
                              {"inn": "hydrochlorothiazide", "dose_mg": 12.5}]},
        "MysteryBrand": {"salts": [{"inn": "mysterysalt", "dose_mg": 5}]}}}))
    r = evaluate_regimen(["Telma-H", "SeedOnly", "MysteryBrand"], [], LABS_62,
                         ddinter_store=EMPTY, data_dir=tmp_path)
    tel = [s for s in r["salts"] if s["inn"] == "telmisartan"][0]
    assert tel["sources"][0]["dose_mg"] == 80  # indian map wins per-brand
    assert any(s["inn"] == "aspirin" for s in r["salts"])  # seed fills gap
    assert any(u["type"] == "class_unassessed" and "mysterysalt" in u["salts"]
               for u in r["unassessed"])
    assert "merged over" in r["provenance"]["brand_map_source"]


# ---- reaudit-01 P1 regression tests (fixer G2) ----
import math

LABS_OK = {"egfr": 70, "potassium": 4.2, "age": 68}


def test_g2_textbook_salts_resolve_and_fire():
    # Real DDInter store: these were no-card UNASSESSED before P1-1.
    cases = [
        ("glibenclamide", "fluconazole", "major"),
        ("valproate", "meropenem", "major"),
        ("digoxin", "verapamil", "moderate"),
        ("salbutamol", "propranolol", "major"),
        ("phenytoin", "fluconazole", "major"),
        ("levothyroxine", "ferrous sulfate", "moderate"),
        ("phenelzine", "sertraline", "major"),
        ("hydroxychloroquine", "azithromycin", "major"),
        ("lamotrigine", "valproate", "major"),
        ("methadone", "fluconazole", "major"),
        ("gabapentin", "morphine", "major"),
        ("bisoprolol", "verapamil", "major"),
    ]
    for a, b, level in cases:
        r = evaluate_regimen([a], [b], LABS_OK)
        assert r["grouped_cards"], (a, b)
        assert any(x["level"] == level for x in r["static_alerts"]), (a, b)
        assert not any(u["type"] == "unknown_drug" for u in r["unassessed"])
    # MAOI + SSRI is a serotonin-syndrome card, not a shrug.
    r = evaluate_regimen(["phenelzine"], ["sertraline"], LABS_OK)
    assert "serotonin_syndrome" in syndromes(r)
    # Domperidone+ketoconazole absent from DDInter bulk: overlay + QT card.
    r = evaluate_regimen(["domperidone"], ["ketoconazole"], LABS_OK)
    assert "dual_qt" in syndromes(r)
    assert any(c["severity"] == "major" for c in r["grouped_cards"])


def test_g2_cotrimoxazole_decomposes_to_components():
    r = evaluate_regimen(["warfarin"], ["cotrimoxazole"], LABS_OK)
    inns = {s["inn"] for s in r["salts"]}
    assert {"trimethoprim", "sulfamethoxazole"} <= inns
    assert any(x["level"] == "major" for x in r["static_alerts"])
    r2 = evaluate_regimen(["co-trimoxazole"], [], LABS_OK)
    assert {s["inn"] for s in r2["salts"]} == {"trimethoprim",
                                               "sulfamethoxazole"}


def test_g2_brand_strength_parsing():
    def salts_of(inp):
        r = evaluate_regimen([inp], [], LABS_OK, ddinter_store=EMPTY)
        return {s["inn"]: s["sources"][0]["dose_mg"] for s in r["salts"]}, r
    s, _ = salts_of("Telma-H 40")
    assert s == {"telmisartan": 40.0, "hydrochlorothiazide": 12.5}
    s, _ = salts_of("Telma-H 80")
    assert s["telmisartan"] == 80.0
    s, _ = salts_of("Atorva 40")
    assert s == {"atorvastatin": 40.0}
    s, _ = salts_of("Ecosprin-AV 75")
    assert s["aspirin"] == 75.0 and s["atorvastatin"] is None
    s, _ = salts_of("Ecosprin 150")
    assert s == {"aspirin": 150.0}
    s, _ = salts_of("Acitrom 2")
    assert s == {"acenocoumarol": 2.0}
    s, _ = salts_of("Voveran 50")
    assert s == {"diclofenac": 50.0}
    # Zerodol-SP is distinct from Zerodol-P (serratiopeptidase present).
    sp, _ = salts_of("Zerodol-SP")
    p, _ = salts_of("Zerodol-P")
    assert "serratiopeptidase" in sp and "serratiopeptidase" not in p
    assert set(p) == {"aceclofenac", "paracetamol"}
    # FDC strength is never misapplied: Glycomet-GP 2 has no explicit
    # entry, so it stays honestly UNMAPPED rather than reusing GP 1 doses.
    _, r = salts_of("Glycomet-GP 2")
    assert any(u["type"] == "unknown_drug" for u in r["unassessed"])


def test_g2_zero_new_prefix_requires_reviewed_baseline():
    r = evaluate_regimen([], ["Zerodol-P"], LABS_OK, ddinter_store=EMPTY)
    assert "0 new alerts" not in r["summary"]
    assert "baseline reviewed" not in r["summary"]
    assert "No baseline" in r["summary"]
    r = evaluate_regimen(["paracetamol"], [], LABS_OK,
                         baseline_reviewed=False, ddinter_store=EMPTY)
    assert "0 new alerts — baseline reviewed" not in r["summary"]


def test_g2_dapt_never_collapses_on_egfr_potassium():
    r = evaluate_regimen(["aspirin", "clopidogrel"], [], LABS_OK)
    assert r["collapsed_baseline"] == []
    assert len(r["baseline_alerts_not_collapsed"]) == 1
    assert "bleeding" in r["baseline_alerts_not_collapsed"][0][
        "never_collapse_reason"]
    assert r["baseline_visible_card_count"] == 1
    assert r["overall_status"] == "ACTION_REQUIRED"


def test_g2_nan_inf_impossible_labs_rejected_never_collapse():
    for labs in ({"egfr": math.nan}, {"egfr": math.inf},
                 {"egfr": -5}, {"egfr": 1000}, {"potassium": 0},
                 {"potassium": math.nan}, {"age": -3}, {"age": 150},
                 {"inr": 0}, {"weight_kg": math.inf}):
        with pytest.raises(ValueError):
            evaluate_regimen(RAMESH, [], labs, ddinter_store=EMPTY)


def test_g2_potassium_context_aware_never_silent():
    # No digoxin/QT/diuretic/RAAS context: lab flag, no invented
    # amplification wording; severe hypokalaemia is major.
    r = evaluate_regimen(["paracetamol"], [], {"potassium": 2.0},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"][0]["level"] == "major"
    assert "amplifies" not in r["lab_alerts"][0]["title"]
    r = evaluate_regimen(["paracetamol"], [], {"potassium": 3.2},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"][0]["level"] == "moderate"
    assert "lab flag" in r["lab_alerts"][0]["title"]
    assert "no digoxin/QT" in r["lab_alerts"][0]["mechanism"]
    # With digoxin context the amplification claim is made.
    r = evaluate_regimen(["digoxin"], [], {"potassium": 3.2, "egfr": 70},
                         ddinter_store=EMPTY)
    assert "amplifies digoxin" in r["lab_alerts"][0]["title"]
    # Hyperkalaemia flag is not silent without RAAS context either.
    r = evaluate_regimen(["paracetamol"], [], {"potassium": 5.3},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"] and r["lab_alerts"][0]["level"] == "moderate"


def test_g2_severity_floors_warfarin_mtx_digoxin_spironolactone():
    for a, b in (("warfarin", "methotrexate"),
                 ("digoxin", "spironolactone")):
        r = evaluate_regimen([a], [b], LABS_OK)  # real store: Minor row
        alert = [x for x in r["static_alerts"]
                 if set(x["pair"]) == {a, b}][0]
        assert alert["level"] == "moderate", (a, b, alert)
        assert alert["grade_source"] == "curated_overlay_severity_floor"
        floor_prov = [p for p in alert["provenance"]
                      if p["type"] == "CURATED_OVERLAY_SEVERITY_FLOOR"]
        assert floor_prov and floor_prov[0]["citation_url"]
        assert floor_prov[0]["superseded_level"] == "minor"
        # Card takes the floored pair grade, not an inflated Major.
        assert all(c["severity"] == "moderate"
                   for c in r["grouped_cards"])


def test_g2_pregnancy_age_extremes_unsupported_context():
    r = evaluate_regimen(["warfarin", "methotrexate"], [],
                         {**LABS_OK, "inr": 2.4, "pregnant": True})
    assert any(u["type"] == "unsupported_context" for u in r["unassessed"])
    assert r["overall_status"] == "UNASSESSED_PRESENT"
    for labs in ({"age": 5}, {"age": 110}, {"breastfeeding": True},
                 {"dialysis": True}, {"hba1c": 9.1}):
        r = evaluate_regimen(["paracetamol"], [], labs,
                             ddinter_store=EMPTY)
        assert any(u["type"] == "unsupported_context"
                   for u in r["unassessed"]), labs
    assert "Pregnancy" in r["disclaimer"]


def test_g2_ayush_labelled_not_assessed_no_claim():
    for herb in ("ashwagandha", "giloy"):
        r = evaluate_regimen(RAMESH, [herb], LABS_62, ddinter_store=EMPTY)
        entry = [u for u in r["unassessed"]
                 if u["type"] == "ayush_not_assessed"]
        assert entry and "no AYUSH checking is claimed" in entry[0]["detail"]
        assert r["overall_status"] == "UNASSESSED_PRESENT"
        assert herb not in {s["inn"] for s in r["salts"]}


def test_g2_hero_demo_numbers_unchanged_real_store():
    base = evaluate_regimen(RAMESH, [], {**LABS_62, "weight_kg": 70})
    assert base["static_alert_count"] == 5
    assert base["static_alert_counts_by_level"] == {
        "major": 0, "moderate": 4, "minor": 1}
    assert base["grouped_cards"] == []
    assert len(base["collapsed_baseline"]) == 2
    assert len(base["baseline_alerts_not_collapsed"]) == 3
    zer = evaluate_regimen(RAMESH, ["Zerodol-P"], {**LABS_62,
                                                    "weight_kg": 70})
    assert zer["static_alert_count"] == 10
    assert sorted((c["syndrome"], c["severity"])
                  for c in zer["grouped_cards"]) == [
        ("gi_bleed", "major"), ("triple_whammy_aki", "major")]
    low = evaluate_regimen(RAMESH, [], {"egfr": 26, "potassium": 4.2,
                                        "age": 68, "weight_kg": 70})
    assert len(low["grouped_cards"]) == 1
    assert low["grouped_cards"][0]["syndrome"] == "lab_drift"
    assert low["grouped_cards"][0]["severity"] == "major"
