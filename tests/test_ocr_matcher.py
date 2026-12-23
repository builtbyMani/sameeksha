"""OCR fuzzy matcher tests: confusion model, lookalike ambiguity,
auto-accept/margin rules, unassessed honesty, 250k performance.

Safety invariant under test: the matcher NEVER silently picks a wrong
medicine -- ambiguous lookalikes surface as verify with both candidates,
unknowns are unassessed, auto_accept needs score>=92 AND margin>=8 AND
resolved salts AND no variant ambiguity.
"""
import json
import random
import threading
import time

import pytest

from pathlib import Path

import src.ocr.matcher as matcher
from src.ocr.matcher import build_index, match_medicines


def M(lines, **kw):
    """Demo-seed-only matching (lexicon=[]) -- deterministic whether or
    not the real lexicon DB / curated overlay exist on this machine."""
    kw.setdefault("lexicon", [])
    kw.setdefault("overlay_path", "/nonexistent/overlay.json")
    return match_medicines(lines, **kw)


def brands(result):
    return [c["brand"] for c in result["candidates"]]


def top(result):
    assert result["candidates"], result
    return result["candidates"][0]


# ----------------------------------------------------------------------
# Auto-accept: clean, unambiguous, salts resolved
# ----------------------------------------------------------------------

@pytest.mark.parametrize("line,brand", [
    ("Combiflam", "Combiflam"),
    ("COMBIFLAM Tablets", "Combiflam"),
    ("Atorva 20", "Atorva 20"),
    ("Acitrom", "Acitrom"),
    ("Voveran", "Voveran"),
    ("Meftal-Spas", "Meftal-Spas"),
])
def test_auto_accept_clean(line, brand):
    r = M([line])
    assert r["status"] == "auto_accept"
    assert r["requires_confirmation"] is False
    c = top(r)
    assert c["brand"] == brand and c["tier"] == "auto_accept"
    assert c["score"] >= 92 and c["margin"] >= 8
    assert c["salts"], "auto_accept requires resolved salts"
    assert c["composition"]


def test_demo_seed_only_provenance_when_no_lexicon():
    r = M(["Combiflam"])
    assert r["provenance"] == "demo_seed_only"
    assert r["lexicon_size"] > 0


@pytest.mark.skipif(
    not Path("data/ocr_lexicon.db").exists(),
    reason="real lexicon DB not built on this machine")
def test_real_lexicon_db_smoke():
    # Default path: bulk-loads data/ocr_lexicon.db (one-time index
    # build, cached in-process; matching itself is <500 ms warm).
    r = match_medicines(["Zerodol-P"])
    assert r["provenance"] == "lexicon_db"
    assert r["lexicon_size"] > 100_000
    assert r["status"] == "verify"
    assert "Zerodol-P" in brands(r) and "Zerodol-SP" in brands(r)
    t0 = time.perf_counter()
    r = match_medicines(["Augmentin 625 Duo"])
    assert (time.perf_counter() - t0) * 1000 < 500
    assert top(r)["brand"].startswith("Augmentin")
    assert top(r)["salts"]


# ----------------------------------------------------------------------
# OCR confusion model: 0/O 1/l/I 5/S 8/B rn/m cl/d hyphen/space case
# ----------------------------------------------------------------------

@pytest.mark.parametrize("line,brand", [
    ("C0mbiflam", "Combiflam"),      # 0 -> O
    ("Combif1am", "Combiflam"),      # 1 -> l
    ("CombifIam", "Combiflam"),      # I -> l
    ("Cornbiflam", "Combiflam"),     # rn -> m
    ("5helcal-500", "Shelcal-500"),  # 5 -> S
    ("Shelcal 500", "Shelcal-500"),  # hyphen/space
    ("combiflam", "Combiflam"),      # case
])
def test_confusion_folding(line, brand):
    r = M([line])
    assert top(r)["brand"] == brand
    assert top(r)["score"] >= 92


def test_confusion_8_for_b_and_cl_for_d():
    r = M(["Com8iflam"])          # 8 -> B
    assert top(r)["brand"] == "Combiflam"
    r = M(["Clolo 650"])          # cl -> d
    assert "Dolo-650" in brands(r)
    assert r["status"] == "verify"              # Dolo MF lookalike guard


def test_typo_verify_not_auto():
    r = M(["Combiflan"])          # m -> n typo, score ~89
    assert top(r)["brand"] == "Combiflam"
    assert r["status"] == "verify"
    assert r["requires_confirmation"] is True


# ----------------------------------------------------------------------
# Lookalike ambiguity: BOTH candidates, verify, never auto
# ----------------------------------------------------------------------

@pytest.mark.parametrize("line,must_include", [
    ("Zerodol-P", ["Zerodol-P", "Zerodol-SP"]),
    ("Zerodol-SP", ["Zerodol-SP", "Zerodol-P"]),
    ("Zerodol", ["Zerodol-P", "Zerodol-SP"]),
    ("Ecosprin", ["Ecosprin-AV"]),
    ("Ecosprin-AV", ["Ecosprin-AV", "Ecosprin"]),
    ("Ecosprin 75", ["Ecosprin 75", "Ecosprin-AV 75"]),
    ("Glycomet-GP 1", ["Glycomet-GP 1", "Glycomet-GP 2"]),
    ("Glycomet-GP 2", ["Glycomet-GP 1", "Glycomet-GP 2"]),
    ("Glycomet-GP", ["Glycomet-GP 1", "Glycomet-GP 2"]),
    ("Telma", ["Telma", "Telma-H"]),
    ("Telma-H", ["Telma-H", "Telma"]),
    ("Telma-H 40", ["Telma-H 40", "Telma-H 80"]),
    ("Dolo 650", ["Dolo-650", "Dolo MF"]),
    ("Dolo MF", ["Dolo MF", "Dolo-650"]),
    ("Dolo", ["Dolo-650", "Dolo MF"]),
])
def test_lookalikes_verify_with_both(line, must_include):
    r = M([line])
    assert r["status"] == "verify", (line, r)
    assert r["requires_confirmation"] is True
    for b in must_include:
        assert b in brands(r), (line, brands(r))
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])


def test_lookalikes_with_real_lexicon_siblings():
    lex = [
        {"brand": "Glycomet-GP 2",
         "salts": [{"inn": "glimepiride", "dose_mg": 2},
                   {"inn": "metformin", "dose_mg": 500}]},
        {"brand": "Dolo MF",
         "salts": [{"inn": "paracetamol", "dose_mg": 500},
                   {"inn": "mefenamic acid", "dose_mg": 250}]},
        {"brand": "Telma", "salts": [{"inn": "telmisartan", "dose_mg": 40}]},
    ]
    for line, pair in [("Glycomet-GP 1", ("Glycomet-GP 1", "Glycomet-GP 2")),
                       ("Dolo MF", ("Dolo MF", "Dolo-650")),
                       ("Telma-H", ("Telma-H", "Telma"))]:
        r = M([line], lexicon=lex)
        assert r["status"] == "verify"
        assert r["provenance"] == "provided_lexicon"
        for b in pair:
            assert b in brands(r)
        # Real siblings carry salts; nothing is a synthetic placeholder.
        assert all(c["source"] != "known_lookalike" for c in r["candidates"])


def test_strength_mismatch_never_auto():
    # GP 2 text against a seed that only knows GP 1: verify, flagged.
    r = M(["Glycomet-GP 2"])
    gp1 = next(c for c in r["candidates"] if c["brand"] == "Glycomet-GP 1")
    assert gp1["tier"] == "verify"
    assert any("strength_mismatch" in f or "variant_missing" in f
               for f in gp1["flags"])


# ----------------------------------------------------------------------
# Margin rule / threshold rule (custom lexicons isolate the rule)
# ----------------------------------------------------------------------

def test_margin_rule_blocks_auto():
    lex = [{"brand": "Testamol", "salts": [{"inn": "paracetamol"}]},
           {"brand": "Testamolx", "salts": [{"inn": "ibuprofen"}]}]
    r = M(["Testamol"], lexicon=lex)
    assert top(r)["brand"] == "Testamol"
    assert top(r)["score"] >= 92
    assert top(r)["margin"] < 8
    assert r["status"] == "verify"
    assert "Testamolx" in brands(r)


def test_unresolved_salts_block_auto():
    lex = ["Zzuniquebrand"]  # bare base, no composition known
    r = M(["Zzuniquebrand"], lexicon=lex)
    c = top(r)
    assert c["brand"] == "Zzuniquebrand"
    assert c["tier"] == "verify"
    assert "salts_unresolved" in c["flags"]


def test_below_threshold_unassessed():
    r = M(["Xyzabc 500"])
    assert r["status"] == "unassessed"
    assert r["requires_confirmation"] is True
    assert r["unassessed_reason"] and "UNASSESSED" in r["unassessed_reason"]
    assert all(c["tier"] == "unassessed" for c in r["candidates"])


def test_empty_and_boilerplate_only_unassessed():
    for lines in ([], [""], ["Tablets 10 Nos", "Mankind Pharma Ltd",
                              "Batch No ABC1234", "MRP Rs 120"]):
        r = M(lines)
        assert r["status"] == "unassessed"
        assert r["unassessed_reason"]


# ----------------------------------------------------------------------
# Salt-name direct matching + strip context
# ----------------------------------------------------------------------

def test_salt_name_direct_with_dose():
    r = M(["Aceclofenac 100 mg"])
    c = top(r)
    assert c["brand"] == "Aceclofenac"
    assert c["source"] == "salt_name"
    assert c["salts"][0]["inn"] == "aceclofenac"
    assert c["salts"][0]["dose_mg"] == 100


def test_full_strip_lines():
    r = M([
        "ZERODOL-P Tablets",
        "Aceclofenac 100mg + Paracetamol 325mg",
        "Mankind Pharma Ltd",
        "Batch No ABC1234 Exp 12/2027",
    ])
    assert r["status"] == "verify"  # Zerodol-SP lookalike
    assert "Zerodol-P" in brands(r) and "Zerodol-SP" in brands(r)
    assert "Aceclofenac" in brands(r) and "Paracetamol" in brands(r)
    zp = next(c for c in r["candidates"] if c["brand"] == "Zerodol-P")
    assert {s["inn"] for s in zp["salts"]} == {"aceclofenac", "paracetamol"}


def test_candidate_contract_shape():
    r = M(["Combiflam"])
    for key in ("status", "candidates", "requires_confirmation",
                "unassessed_reason"):
        assert key in r
    for key in ("brand", "brand_base", "composition", "salts", "score",
                "margin", "tier", "matched_text", "source"):
        assert key in top(r)


# ----------------------------------------------------------------------
# Performance: 250k brand bases, matching < 500 ms (index pre-built)
# ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def big_index():
    rng = random.Random(7)
    syl = ["ze", "ro", "dol", "com", "bi", "flam", "eco", "spr", "tel",
           "ma", "gly", "co", "met", "lo", "ace", "clo", "para", "ibu",
           "fen", "amo", "cil", "lin", "az", "my", "cin", "pan", "pra",
           "zo", "ome", "cet", "iri", "ne", "levo", "mont", "kast",
           "ator", "rosu", "grel", "war", "rin", "for", "gli", "pir",
           "sita", "tin", "dapa", "empa", "fu", "se", "mide", "spi",
           "lac", "amlo", "pine", "losar", "tan", "val", "olme", "rami",
           "pril", "ena", "bis", "lol", "meto", "car", "neb", "digo",
           "amio", "rone"]
    names = set()
    while len(names) < 250_000:
        n = "".join(rng.choice(syl) for _ in range(rng.randint(2, 4)))
        if len(n) >= 5:
            names.add(n.title())
    return build_index(sorted(names))


def test_250k_matching_under_500ms(big_index):
    assert len(big_index) >= 240_000  # folded-collision dedupe allowance
    lines = ["ZERODOL-P Tablets",
             "Aceclofenac 100mg + Paracetamol 325mg",
             "Mankind Pharma Ltd",
             "Batch No ABC1234 Exp 12/2027"]
    match_medicines(lines, lexicon=big_index)  # warm
    t0 = time.perf_counter()
    r = match_medicines(lines, lexicon=big_index)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert "Zerodol-P" in brands(r)
    assert elapsed_ms < 500, f"matching took {elapsed_ms:.0f} ms at 250k"


# ----------------------------------------------------------------------
# Audit-01 P0-3: dropped / extra variant suffix must verify
# ----------------------------------------------------------------------

def test_bare_glycomet_suffix_drop_verifies_with_sibling():
    # Lexicon has bare Glycomet (metformin only) AND Glycomet-GP 1
    # (glimepiride+metformin): OCR dropping "-GP 1" must not auto-accept
    # metformin-only. Sibling scores 84.2, under the old 85 threshold.
    lex = [{"brand": "Glycomet",
            "salts": [{"inn": "metformin", "dose_mg": 500}]},
           {"brand": "Glycomet-GP 1",
            "salts": [{"inn": "glimepiride", "dose_mg": 1},
                      {"inn": "metformin", "dose_mg": 500}]}]
    r = M(["Glycomet"], lexicon=lex)
    assert r["status"] == "verify"
    assert r["requires_confirmation"] is True
    assert "Glycomet" in brands(r) and "Glycomet-GP 1" in brands(r)
    assert "possible_dropped_variant_suffix" in top(r)["flags"]
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])


def test_bare_glycomet_seed_mode_verifies():
    r = M(["Glycomet"])
    assert r["status"] == "verify"
    assert "Glycomet-GP 1" in brands(r)


@pytest.mark.parametrize("line", ["Combiflam Plus", "Combiflam Strong",
                                  "Combiflam Forte"])
def test_adjacent_variant_token_verifies(line):
    # Variant token beside (outside) the winning span is not ignored.
    r = M([line])
    assert r["status"] == "verify", (line, r)
    assert top(r)["brand"] == "Combiflam"
    assert any(f.startswith("variant_mismatch_adjacent")
               for f in top(r)["flags"])
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])


def test_bare_brand_with_plus_sibling_in_lexicon_verifies():
    lex = [{"brand": "Combiflam",
            "salts": [{"inn": "ibuprofen", "dose_mg": 400},
                      {"inn": "paracetamol", "dose_mg": 325}]},
           {"brand": "Combiflam Plus",
            "salts": [{"inn": "ibuprofen", "dose_mg": 400},
                      {"inn": "paracetamol", "dose_mg": 325},
                      {"inn": "caffeine", "dose_mg": 30}]}]
    r = M(["Combiflam"], lexicon=lex)
    assert r["status"] == "verify"
    assert "Combiflam Plus" in brands(r)


# ----------------------------------------------------------------------
# Audit-01 P0-2: multi-mention -- all distinct medicines returned
# ----------------------------------------------------------------------

def test_two_medicines_both_mentions_confirm_all():
    r = M(["Combiflam", "Atorva 20"])
    assert r["status"] == "verify"  # never evaluate a subset silently
    assert r["requires_confirmation"] is True
    assert r["multiple_medicines"] is True
    assert r["distinct_medicine_count"] == 2
    assert "multiple_medicines_detected" in r["flags"]
    mention_brands = {m["brand"] for m in r["mentions"]
                      if m["distinct_medicine"]}
    assert mention_brands == {"Combiflam", "Atorva 20"}
    assert all(m["requires_confirmation"] for m in r["mentions"]
               if m["distinct_medicine"])


def test_duplicate_mention_merged_not_double_counted():
    r = M(["Combiflam", "Combiflam"])
    assert r["status"] == "auto_accept"
    assert r["distinct_medicine_count"] == 1
    assert brands(r).count("Combiflam") == 1
    assert r["mentions"][0]["occurrences"] == 2


def test_composition_salts_grouped_one_mention():
    r = M(["Aceclofenac 100mg", "Paracetamol 325mg"])
    assert r["distinct_medicine_count"] == 1
    assert r["multiple_medicines"] is False
    assert len(r["mentions"]) == 1
    m = r["mentions"][0]
    assert m["kind"] == "salt_group"
    assert {s["inn"] for s in m["salts"]} == {"aceclofenac", "paracetamol"}
    assert {s["dose_mg"] for s in m["salts"]} == {100.0, 325.0}


def test_brand_plus_composition_line_is_one_medicine():
    r = M(["ZERODOL-P Tablets",
           "Aceclofenac 100mg + Paracetamol 325mg"])
    assert r["distinct_medicine_count"] == 1
    salt_group = next(m for m in r["mentions"] if m["kind"] == "salt_group")
    assert salt_group["composition_of"] == "Zerodol-P"
    assert salt_group["distinct_medicine"] is False


def test_brand_plus_foreign_salt_is_second_medicine():
    r = M(["Combiflam", "Warfarin 5mg"])
    assert r["distinct_medicine_count"] == 2
    assert r["status"] == "verify"
    assert r["multiple_medicines"] is True


# ----------------------------------------------------------------------
# Audit-01 P1-2/P1-3: confidence gating, dose-token noise
# ----------------------------------------------------------------------

def test_low_ocr_confidence_blocks_auto_accept():
    r = M([{"text": "Combiflam", "confidence": 0.40}])
    assert r["status"] == "verify"
    assert top(r)["tier"] == "verify"
    assert "low_ocr_confidence" in top(r)["flags"]
    assert top(r)["ocr_confidence"] == 0.40


def test_high_ocr_confidence_auto_accepts():
    r = M([{"text": "Combiflam", "confidence": 0.95}])
    assert r["status"] == "auto_accept"
    r = M([("Combiflam", 0.69)])
    assert r["status"] == "verify"
    r = M([("Combiflam", 0.70)])
    assert r["status"] == "auto_accept"


@pytest.mark.parametrize("lines,forbidden", [
    (["Aceclofenac 100mg", "Paracetamol 325mg"], {"Iso 20mg", "ISO 10MG"}),
    (["Ibuprofen 400mg Paracetamol 325mg"], {"F 40mg", "P 40mg"}),
    (["Warfarin 5mg"], {"SG 1mg", "SG 2mg"}),
])
def test_dose_tokens_spawn_no_spurious_candidates(lines, forbidden):
    r = M(lines)
    assert not (set(brands(r)) & forbidden), brands(r)
    # No candidate is headed by a dose token match.
    assert all(c["matched_text"].lower() not in
               {"100mg", "325mg", "400mg", "5mg"} for c in r["candidates"])


def test_warfarin_salt_auto_accepts_without_noise():
    r = M(["Warfarin 5mg"])
    assert r["status"] == "auto_accept"
    c = top(r)
    assert c["kind"] == "salt"
    assert c["salts"][0] == {**c["salts"][0], "inn": "warfarin",
                             "dose_mg": 5.0}


# ----------------------------------------------------------------------
# Salt kind, salts contract, dose sanity
# ----------------------------------------------------------------------

def test_salt_candidates_tagged_kind_salt_brand_kind_brand():
    r = M(["ZERODOL-P", "Aceclofenac 100mg + Paracetamol 325mg"])
    kinds = {c["brand"]: c["kind"] for c in r["candidates"]}
    assert kinds["Zerodol-P"] == "brand"
    assert kinds["Aceclofenac"] == "salt"
    assert kinds["Paracetamol"] == "salt"


def test_all_candidate_salts_carry_inn_and_dose_mg():
    for lines in (["Combiflam"], ["Zerodol-P"], ["Warfarin 5mg"],
                  ["Aceclofenac 100mg", "Paracetamol 325mg"]):
        r = M(lines)
        for c in r["candidates"]:
            for s in c["salts"]:
                assert "inn" in s and s["inn"]
                assert "dose_mg" in s


def test_absurd_source_dose_forces_verify():
    lex = [{"brand": "Megadose",
            "salts": [{"inn": "paracetamol", "dose_mg": 600000}]}]
    r = M(["Megadose"], lexicon=lex)
    assert r["status"] == "verify"
    assert "dose_sanity_verify" in top(r)["flags"]


# ----------------------------------------------------------------------
# Curated overlay merge (parallel fixer file, defensive schema)
# ----------------------------------------------------------------------

def _write_overlay(tmp_path, payload):
    p = tmp_path / "overlay.json"
    p.write_text(json.dumps(payload))
    return str(p)


def test_overlay_entries_schema_verify_always_never_auto(tmp_path):
    overlay = _write_overlay(tmp_path, {"entries": [
        {"brand": "Saridon", "verify_always": True, "salts": None,
         "aliases": ["New Saridon"],
         "variants": [
             {"name": "Saridon Head & Body", "verify_always": True,
              "salts": [{"inn": "paracetamol", "dose_mg": 250},
                        {"inn": "propyphenazone", "dose_mg": 150},
                        {"inn": "caffeine", "dose_mg": 50}]},
             {"name": "New Saridon", "verify_always": True,
              "salts": [{"inn": "paracetamol", "dose_mg": 500},
                        {"inn": "caffeine", "dose_mg": 50}]},
             {"name": "Saridon Advance", "verify_always": True,
              "salts": [{"inn": "paracetamol", "dose_mg": 650},
                        {"inn": "caffeine", "dose_mg": 50}]}]},
        {"brand": "Moov", "verify_always": True, "systemic": False,
         "salts": None,
         "variants": [{"name": "Moov Ointment", "verify_always": True,
                       "systemic": False,
                       "salts": [{"inn": "methyl salicylate",
                                  "dose_mg": None}]}]},
    ]})
    # Bare family name: parent exact, ALL variants surfaced, verify.
    r = M(["Saridon"], overlay_path=overlay)
    assert r["status"] == "verify"
    assert top(r)["brand"] == "Saridon"
    assert top(r)["source"] == "curated_overlay"
    for v in ("Saridon Head & Body", "New Saridon", "Saridon Advance"):
        assert v in brands(r), brands(r)
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])
    # Exact variant still never auto-accepts.
    r = M(["New Saridon"], overlay_path=overlay)
    assert top(r)["brand"] == "New Saridon"
    assert top(r)["tier"] == "verify"
    assert "verify_always_overlay" in top(r)["flags"]
    assert {s["inn"] for s in top(r)["salts"]} == {"paracetamol", "caffeine"}
    # Topical overlay: flagged non-systemic, verify.
    r = M(["Moov Ointment"], overlay_path=overlay)
    assert top(r)["brand"] == "Moov Ointment"
    assert top(r)["tier"] == "verify"
    assert top(r)["systemic"] is False
    assert "topical_non_systemic" in top(r)["flags"]


def test_overlay_brands_dict_schema_and_absent_file(tmp_path):
    overlay = _write_overlay(tmp_path, {"brands": {
        "Testeno": {"verify_always": True,
                    "salts": [{"inn": "sodium bicarbonate",
                               "dose_mg": 2320}]}}})
    r = M(["Testeno"], overlay_path=overlay)
    assert top(r)["brand"] == "Testeno"
    assert top(r)["tier"] == "verify"
    # Absent overlay file: honest degraded mode, no fabricated brand.
    r = M(["Testeno"], overlay_path="/nonexistent/overlay.json")
    assert "Testeno" not in brands(r) or \
        top(r)["source"] != "curated_overlay"


# ----------------------------------------------------------------------
# Audit-03 P0-1: cold concurrent index build happens ONCE
# ----------------------------------------------------------------------

def test_cold_concurrent_index_build_once(monkeypatch):
    lex = [{"brand": f"Brand{i}",
            "salts": [{"inn": "paracetamol", "dose_mg": 500}]}
           for i in range(50)]
    builds = []
    real_build = matcher.build_index

    def counting_build(*args, **kwargs):
        builds.append(1)
        time.sleep(0.05)  # widen the race window
        return real_build(*args, **kwargs)

    monkeypatch.setattr(matcher, "build_index", counting_build)
    matcher._index_cache.clear()
    results, errors = [], []

    def worker():
        try:
            results.append(matcher._index_for(
                lex, True, "/nonexistent/overlay.json"))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    matcher._index_cache.clear()
    assert not errors
    assert len(builds) == 1, f"index built {len(builds)} times"
    assert all(r is results[0] for r in results)


# ----------------------------------------------------------------------
# Reaudit-01 P1-NEW-1: topical form tokens never auto-accept as oral
# ----------------------------------------------------------------------

@pytest.mark.parametrize("form", ["Gel", "Cream", "Ointment", "Spray",
                                  "Lotion", "Balm"])
def test_diclofenac_topical_forms_verify_non_systemic(form):
    # Salt line with a topical form: exact salt match, still verify.
    r = M([f"Diclofenac {form}"])
    c = top(r)
    assert c["brand"] == "Diclofenac"
    assert r["status"] == "verify"
    assert r["requires_confirmation"] is True
    assert c["tier"] == "verify"
    assert c["systemic"] is False
    assert c["form"] == form.lower()
    assert "topical_form" in c["flags"]
    assert "topical_non_systemic" in c["flags"]
    assert all(x["tier"] != "auto_accept" for x in r["candidates"])
    assert r["mentions"][0]["systemic"] is False
    assert r["mentions"][0]["tier"] == "verify"


@pytest.mark.parametrize("line", [
    "Diclofenac Sodium Gel",        # salt suffix before form
    "Diclofenac 1% w/w Gel",        # strength before form
    "Diclofenac Diethylamine Gel",
])
def test_topical_form_behind_salt_suffix_and_strength(line):
    r = M([line])
    assert r["status"] == "verify"
    assert top(r)["systemic"] is False
    assert "topical_form" in top(r)["flags"]


def test_oral_diclofenac_tablet_still_auto_accepts():
    r = M(["Diclofenac 50mg Tablet"])
    assert r["status"] == "auto_accept"
    c = top(r)
    assert c["brand"] == "Diclofenac" and c["tier"] == "auto_accept"
    assert c["systemic"] is True and c["form"] is None
    assert "topical_form" not in c["flags"]
    assert r["mentions"][0]["systemic"] is True


@pytest.mark.parametrize("line", ["Paracetamol Syrup",
                                  "Combiflam Tablets"])
def test_oral_forms_unaffected(line):
    r = M([line])
    assert r["status"] == "auto_accept"
    assert top(r)["systemic"] is True
    assert "topical_form" not in top(r)["flags"]
    assert "ambiguous_form" not in top(r)["flags"]


def test_volini_gel_form_token_overrides_tablet_lexicon_row():
    # Lexicon describes Volini as an oral tablet; the tube says Gel.
    lex = [{"brand": "Volini",
            "salts": [{"inn": "diclofenac", "dose_mg": 100}]}]
    r = M(["Volini Gel"], lexicon=lex)
    c = top(r)
    assert c["brand"] == "Volini"
    assert r["status"] == "verify" and c["tier"] == "verify"
    assert c["systemic"] is False
    assert "topical_form" in c["flags"]
    assert r["mentions"][0]["systemic"] is False


@pytest.mark.skipif(
    not Path("data/ocr_curated_overlay.json").exists(),
    reason="curated overlay not present")
def test_volini_gel_real_overlay_topical():
    r = M(["Volini Gel"], overlay_path="data/ocr_curated_overlay.json")
    c = top(r)
    assert c["brand"] == "Volini Gel"
    assert c["tier"] == "verify" and c["systemic"] is False
    assert "topical_form" in c["flags"]


def test_betadine_ointment_topical_vs_solution_ambiguous():
    lex = [{"brand": "Betadine",
            "salts": [{"inn": "povidone iodine", "dose_mg": None}]}]
    r = M(["Betadine Ointment"], lexicon=lex)
    c = top(r)
    assert c["brand"] == "Betadine" and c["tier"] == "verify"
    assert c["systemic"] is False and c["form"] == "ointment"
    assert "topical_form" in c["flags"]
    # Solution is ambiguous (antiseptic vs oral solution): verify,
    # non-systemic until form confirmed, but not labelled topical.
    r = M(["Betadine Solution"], lexicon=lex)
    c = top(r)
    assert c["brand"] == "Betadine" and c["tier"] == "verify"
    assert r["status"] == "verify"
    assert c["systemic"] is False and c["form"] == "solution"
    assert "ambiguous_form" in c["flags"]
    assert "topical_form" not in c["flags"]


def test_betadine_solution_external_use_line_is_topical():
    lex = [{"brand": "Betadine",
            "salts": [{"inn": "povidone iodine", "dose_mg": None}]}]
    r = M(["Betadine Solution", "For external use only"], lexicon=lex)
    c = top(r)
    assert c["systemic"] is False
    assert "topical_form" in c["flags"]
    assert r["distinct_medicine_count"] == 1  # boilerplate is no medicine


@pytest.mark.parametrize("line", ["Ciprofloxacin Eye Drops",
                                  "Ciprofloxacin Ear Drops",
                                  "Diclofenac Eye Drops"])
def test_eye_ear_drops_are_local_not_systemic(line):
    r = M([line])
    assert r["status"] == "verify"
    assert top(r)["systemic"] is False
    assert "topical_form" in top(r)["flags"]
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])


def test_bare_drops_ambiguous_verify():
    r = M(["Diclofenac Drops"])
    c = top(r)
    assert c["brand"] == "Diclofenac" and c["tier"] == "verify"
    assert c["systemic"] is False
    assert "ambiguous_form" in c["flags"]


def test_dusting_powder_topical_bare_powder_not():
    lex_clotri = [{"brand": "Clotrimazole",
                   "salts": [{"inn": "clotrimazole", "dose_mg": None}]}]
    r = M(["Clotrimazole Dusting Powder"], lexicon=lex_clotri)
    assert r["status"] == "verify"
    assert top(r)["systemic"] is False
    assert "topical_form" in top(r)["flags"]
    # ORS powder is oral: bare "powder" must not topicalize it.
    lex = [{"brand": "ORS",
            "salts": [{"inn": "sodium chloride", "dose_mg": 2600}]}]
    r = M(["ORS Powder"], lexicon=lex)
    assert top(r)["systemic"] is True
    assert "topical_form" not in top(r)["flags"]


@pytest.mark.skipif(
    not Path("data/ocr_curated_overlay.json").exists(),
    reason="curated overlay not present")
def test_digene_gel_is_oral_not_topical():
    # Digene Gel is an oral antacid gel (cited systemic in overlay);
    # the blanket gel rule must not mislabel it.
    r = M(["Digene Gel"], overlay_path="data/ocr_curated_overlay.json")
    c = top(r)
    assert c["brand"] == "Digene Gel"
    assert c["systemic"] is True
    assert "topical_form" not in c["flags"]


def test_gel_and_tablet_same_salt_both_surface_verify():
    # Two formulations in one photo: neither swallows the other.
    r = M(["Diclofenac Gel", "Diclofenac 50mg Tablet"])
    assert r["status"] == "verify"
    assert r["requires_confirmation"] is True
    diclo = [c for c in r["candidates"] if c["brand"] == "Diclofenac"]
    assert {c["systemic"] for c in diclo} == {True, False}
    assert r["mentions"][0]["systemic"] is False
    assert r["mentions"][0]["tier"] == "verify"


def test_topical_neighbour_does_not_topicalize_oral_strip():
    lex = [{"brand": "Volini",
            "salts": [{"inn": "diclofenac", "dose_mg": 100}]}]
    r = M(["Combiflam", "Volini Gel"], lexicon=lex)
    assert r["distinct_medicine_count"] == 2
    combi = next(c for c in r["candidates"] if c["brand"] == "Combiflam")
    assert combi["systemic"] is True and combi["tier"] == "auto_accept"
    volini = next(c for c in r["candidates"] if c["brand"] == "Volini")
    assert volini["systemic"] is False and volini["tier"] == "verify"


# ----------------------------------------------------------------------
# Fix-07: composition/salt line inherits adjacent topical brand context
# ----------------------------------------------------------------------

def test_volini_gel_composition_line_inherits_topical():
    # Exact orchestrator probe: the diclofenac composition line must
    # not become a separate systemic auto-accept beside the gel.
    lex = [{"brand": "Volini Gel", "systemic": False,
            "salts": [{"inn": "diclofenac", "dose_mg": None},
                      {"inn": "methyl salicylate", "dose_mg": None}]}]
    r = M(["Volini Gel", "Diclofenac Diethylamine 1.16%"], lexicon=lex)
    diclo = next(c for c in r["candidates"] if c["brand"] == "Diclofenac")
    assert diclo["kind"] == "salt"
    assert diclo["systemic"] is False and diclo["tier"] == "verify"
    assert "topical_non_systemic" in diclo["flags"]
    assert "topical_inherited_from_brand" in diclo["flags"]
    assert all(c["tier"] != "auto_accept" for c in r["candidates"])
    assert r["distinct_medicine_count"] == 1
    salt_group = next(m for m in r["mentions"] if m["kind"] == "salt_group")
    assert salt_group["systemic"] is False
    assert salt_group["distinct_medicine"] is False
    assert salt_group["composition_of"] == "Volini Gel"


@pytest.mark.skipif(
    not Path("data/ocr_curated_overlay.json").exists(),
    reason="curated overlay not present")
def test_volini_gel_composition_line_real_overlay():
    r = match_medicines(["Volini Gel", "Diclofenac Diethylamine 1.16%"])
    diclo = next(c for c in r["candidates"] if c["brand"] == "Diclofenac")
    assert diclo["systemic"] is False and diclo["tier"] == "verify"
    assert "topical_inherited_from_brand" in diclo["flags"]
    assert r["distinct_medicine_count"] == 1


def test_mixed_topical_composition_and_systemic_strip():
    lex = [{"brand": "Volini Gel", "systemic": False,
            "salts": [{"inn": "diclofenac", "dose_mg": None}]}]
    r = M(["Volini Gel", "Combiflam", "Diclofenac Diethylamine 1.16%"],
          lexicon=lex)
    combi = next(c for c in r["candidates"] if c["brand"] == "Combiflam")
    assert combi["systemic"] is True and combi["tier"] == "auto_accept"
    diclo = next(c for c in r["candidates"] if c["brand"] == "Diclofenac")
    assert diclo["systemic"] is False and diclo["tier"] == "verify"
    assert r["distinct_medicine_count"] == 2  # gel + Combiflam only


def test_oral_fdc_composition_line_stays_systemic_auto():
    r = M(["Zerodol-P", "Aceclofenac 100mg + Paracetamol 325mg"])
    salts = [c for c in r["candidates"] if c["kind"] == "salt"]
    assert salts and all(c["systemic"] is True for c in salts)
    assert all(c["tier"] == "auto_accept" for c in salts)
    assert all("topical_inherited_from_brand" not in c["flags"]
               for c in r["candidates"])
    salt_group = next(m for m in r["mentions"] if m["kind"] == "salt_group")
    assert salt_group["systemic"] is True
    assert salt_group["composition_of"] == "Zerodol-P"
    assert r["distinct_medicine_count"] == 1


def test_oral_diclofenac_tablet_beside_gel_not_inherited():
    lex = [{"brand": "Volini Gel", "systemic": False,
            "salts": [{"inn": "diclofenac", "dose_mg": None}]}]
    r = M(["Volini Gel", "Diclofenac 50mg Tablet"], lexicon=lex)
    diclo = next(c for c in r["candidates"] if c["brand"] == "Diclofenac")
    assert diclo["systemic"] is True and diclo["tier"] == "auto_accept"
    assert "topical_inherited_from_brand" not in diclo["flags"]
    assert r["distinct_medicine_count"] == 2


@pytest.mark.skipif(
    not Path("data/ocr_curated_overlay.json").exists(),
    reason="curated overlay not present")
def test_digene_gel_composition_line_not_topicalized():
    # Oral antacid gel exception: neither brand nor its composition
    # line may inherit a topical label.
    r = match_medicines(
        ["Digene Gel", "Aluminium Hydroxide 250mg"],
        overlay_path="data/ocr_curated_overlay.json")
    digene = next(c for c in r["candidates"] if c["brand"] == "Digene Gel")
    assert digene["systemic"] is True
    assert all("topical_inherited_from_brand" not in c["flags"]
               for c in r["candidates"])
    assert all(c["systemic"] is True for c in r["candidates"]
               if c["kind"] == "salt")
