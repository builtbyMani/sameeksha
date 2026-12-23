"""Runner tests with stub engines only — no clinical claims, no real cases."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import benchmark_30_cases as bench  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "benchmark_fixture_cases.json"


def load_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_run_with_stub_passes_safety_gates():
    results = bench.run_benchmark(load_fixture(), bench.stub_evaluate_regimen,
                                  engine_label="stub")
    summary = results["summary"]
    assert "not clinical validation" in results["labelling"]
    assert results["fixture"] is True
    assert summary["safety_gates_pass"] is True
    assert summary["suppression_safety_major_collapsed"] == 0
    assert summary["coverage_honesty"]["display"] == "1/1"
    assert summary["false_interruptive_rate"]["display"] == "0/1"
    assert summary["lab_drift_flips"]["display"] == "1/1"
    assert summary["cases_passed"] == summary["cases_total"] == 5
    assert summary["cases_failed"] == 0
    assert summary["all_cases_pass"] is True
    assert bench.exit_code_for(results) == 0
    assert summary["latency_ms"]["median"] is not None
    assert summary["latency_ms"]["p95"] >= summary["latency_ms"]["median"]
    assert results["cases_array_sha256"] == bench.canonical_cases_sha256(
        load_fixture()["cases"])


def test_wilson_ci_on_perfect_small_sample_is_wide():
    ci = bench.wilson_ci(10, 10)
    assert ci["display"] == "10/10"
    assert ci["wilson_95ci"][0] < 0.75  # 10/10 is not certainty; say so
    assert bench.wilson_ci(0, 0) is None


def test_suppressed_major_fails_safety_gate():
    def bad_engine(baseline, additions, labs, baseline_reviewed=True):
        result = bench.stub_evaluate_regimen(baseline, additions, labs, baseline_reviewed)
        result["collapsed_baseline"] = [
            {"id": "hidden_major", "severity": "major", "salts": ["aspirin"]}]
        return result

    results = bench.run_benchmark(load_fixture(), bad_engine, engine_label="stub")
    assert results["summary"]["suppression_safety_major_collapsed"] > 0
    assert results["summary"]["safety_gates_pass"] is False
    assert results["summary"]["failures"]  # failures listed, never hidden


def test_missing_unassessed_fails_coverage_gate():
    def silent_engine(baseline, additions, labs, baseline_reviewed=True):
        result = bench.stub_evaluate_regimen(baseline, additions, labs, baseline_reviewed)
        result["unassessed"] = []  # silent zero: the exact P0 this gate exists for
        return result

    results = bench.run_benchmark(load_fixture(), silent_engine, engine_label="stub")
    assert results["summary"]["coverage_honesty"]["display"] == "0/1"
    assert results["summary"]["safety_gates_pass"] is False


def test_missed_major_is_reported_not_hidden():
    def blind_engine(baseline, additions, labs, baseline_reviewed=True):
        result = bench.stub_evaluate_regimen(baseline, additions, labs, baseline_reviewed)
        result["grouped_cards"] = []
        return result

    results = bench.run_benchmark(load_fixture(), blind_engine, engine_label="stub")
    assert results["summary"]["major_recall"]["successes"] < \
        results["summary"]["major_recall"]["total"]
    assert any(f["case_id"] == "F01" for f in results["summary"]["failures"])


def test_schema_validation_rejects_duplicates_and_bad_sets():
    data = load_fixture()
    data["cases"].append(copy.deepcopy(data["cases"][0]))
    with pytest.raises(bench.SchemaError):
        bench.validate_cases(data)
    data = load_fixture()
    data["cases"][0]["set"] = "invented"
    with pytest.raises(bench.SchemaError):
        bench.validate_cases(data)


def test_nonfixture_case_counts_warn():
    data = load_fixture()
    data.pop("fixture")
    warnings = bench.validate_cases(data)
    assert any("published" in w for w in warnings)


def test_cli_stub_run_and_freeze_hash(tmp_path):
    out = tmp_path / "benchmark_results.json"
    digest = bench.file_sha256(FIXTURE)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "benchmark_30_cases.py"),
         "--cases", str(FIXTURE), "--out", str(out), "--engine", "stub",
         "--expected-sha256", digest],
        capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    results = json.loads(out.read_text(encoding="utf-8"))
    assert results["cases_sha256"] == digest
    assert results["engine"]["label"] == "stub"
    assert "never cite" in results["engine"]["note"]


def test_cli_freeze_hash_mismatch_aborts(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "benchmark_30_cases.py"),
         "--cases", str(FIXTURE), "--out", str(tmp_path / "r.json"),
         "--engine", "stub", "--expected-sha256", "0" * 64],
        capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 2
    assert "SHA-256 mismatch" in proc.stderr


def test_cli_safety_gate_exit_code(tmp_path):
    data = load_fixture()
    # Expect UNASSESSED for a salt the stub knows: coverage must fail -> exit 1.
    data["cases"][2]["expected"]["must_return_unassessed_for"] = ["Telma-H"]
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(data), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "benchmark_30_cases.py"),
         "--cases", str(cases), "--out", str(tmp_path / "r.json"), "--engine", "stub"],
        capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 1
    assert "SAFETY GATE FAILED" in proc.stderr


# ------------------------------------------------- seam regressions (P0-3)
def test_rule_id_aliases_match_real_engine_vocabulary():
    """Legacy plan/fixture ids must match canonical engine ids, and salts
    living in sub_alerts/provenance must be visible to matching."""
    items = [
        {"id": "triple_whammy_aki", "syndrome": "triple_whammy_aki",
         "severity": "major",
         "sub_alerts": [{"pair": ["aceclofenac", "telmisartan"], "level": "moderate"},
                        {"pair": ["aceclofenac", "hydrochlorothiazide"],
                         "level": "moderate"}],
         "provenance": [{"type": "MECHANISTIC_CLASS_RULE",
                         "salts": ["telmisartan", "hydrochlorothiazide",
                                   "aceclofenac"]}]},
        {"id": "gi_bleed", "syndrome": "gi_bleed", "severity": "major",
         "sub_alerts": [{"pair": ["aceclofenac", "aspirin"], "level": "major"}]},
    ]
    assert bench._matches(
        {"rule_or_pair": "triple_whammy_arb_diuretic_nsaid", "severity": "major"},
        items)
    assert bench._matches(
        {"rule_or_pair": "gi_bleed_aspirin_nsaid", "severity": "major"}, items)
    # Salt-subset matching via sub_alerts, no rule id needed.
    assert bench._matches(
        {"salts": ["telmisartan", "hydrochlorothiazide", "aceclofenac"],
         "severity": "major"}, items)
    # Severity is exact: a moderate expectation is not met by a major card
    # that merely shares a salt.
    assert not bench._matches(
        {"salts": ["glimepiride"], "severity": "moderate"},
        [{"id": "lab_drift:x", "severity": "major",
          "salts": ["metformin", "glimepiride"]}])


def test_alert_dedup_grouped_card_plus_lab_or_duplication_entry_counts_once():
    result = {
        "grouped_cards": [
            {"id": "lab_drift:Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
             "title": "Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
             "syndrome": "lab_drift", "severity": "major",
             "sub_alerts": [{"salts": ["metformin", "glimepiride"], "level": "major"}]},
            {"id": "duplication:paracetamol", "syndrome": "duplication",
             "severity": "moderate",
             "title": "Hidden salt duplication - verify total daily paracetamol",
             "sub_alerts": [{"salt": "paracetamol", "level": "moderate"}]},
            # Distinct generic-title pairs must NOT merge.
            {"id": "ddinter_pair", "syndrome": "ddinter_pair", "severity": "moderate",
             "title": "Drug-drug interaction (database pair)",
             "sub_alerts": [{"pair": ["lisinopril", "metformin"], "level": "moderate"}]},
            {"id": "ddinter_pair", "syndrome": "ddinter_pair", "severity": "moderate",
             "title": "Drug-drug interaction (database pair)",
             "sub_alerts": [{"pair": ["aspirin", "warfarin"], "level": "moderate"}]},
        ],
        "lab_alerts": [
            {"title": "Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
             "syndrome": "lab_drift", "level": "major",
             "salts": ["metformin", "glimepiride"]},
        ],
        "duplication_alerts": [
            {"salt": "paracetamol", "syndrome": "duplication", "level": "moderate",
             "headline": "hidden duplication - verify total daily paracetamol"},
        ],
    }
    items = bench._alert_items(result)
    assert len(items) == 4  # lab + duplication + 2 distinct ddinter pairs


def test_decomposition_matches_real_engine_schema_and_dose():
    case = {"expected": {"decomposition": {
        "Telma-H": ["telmisartan 40mg", "hydrochlorothiazide 12.5mg"],
        "Glycomet-GP 1": ["glimepiride 1mg", "metformin 500mg"]}}}
    result = {
        "salts": [
            {"inn": "telmisartan",
             "sources": [{"brand": "Telma-H", "input": "Telma-H", "dose_mg": 40}]},
            {"inn": "hydrochlorothiazide",
             "sources": [{"brand": "Telma-H", "input": "Telma-H", "dose_mg": 12.5}]},
        ],
        "resolved_inputs": [
            {"input": "Glycomet-GP 1", "brand": "Glycomet-GP 1",
             "salts": [{"inn": "glimepiride", "dose_mg": 1},
                       {"inn": "metformin", "dose_mg": 500}]},
        ],
    }
    ok, total, failures = bench._decomposition_check(case, result)
    assert (ok, total, failures) == (2, 2, [])
    result["resolved_inputs"][0]["salts"][1]["dose_mg"] = 1000
    ok, total, failures = bench._decomposition_check(case, result)
    assert ok == 1 and any("dose" in f for f in failures)


def test_real_engine_fixture_integration():
    """The fixture must pass against the REAL engine, not only the stub.
    Skips only when the DDInter DB is absent (fresh clone, F02 needs it)."""
    engine = bench.load_real_engine()
    probe = engine(["Metformin"], ["Lisinopril"], {"egfr": 80, "age": 60})
    if not (probe.get("provenance") or {}).get("ddinter_available"):
        pytest.skip("DDInter DB absent (fresh clone); build it before this test")
    results = bench.run_benchmark(load_fixture(), engine, engine_label="real")
    per_case = {c["case_id"]: c for c in results["per_case"]}
    assert results["summary"]["safety_gates_pass"] is True
    assert results["summary"]["all_cases_pass"] is True, results["summary"]["failures"]
    assert bench.exit_code_for(results) == 0
    # 2 major grouped cards; a moderate hypoglycaemia delta card may also
    # fire (aceclofenac+glimepiride) — ceiling 3, never "exactly 2 alerts".
    assert {"gi_bleed", "triple_whammy_aki"} <= set(per_case["F01"]["interruptive_ids"])
    assert per_case["F01"]["interruptive_alerts"] <= 3
    # Metformin+lisinopril: honest Moderate, not a clean negative.
    assert per_case["F02"]["interruptive_alerts"] == 1
    assert per_case["F02"]["interruptive_ids"] == ["ddinter_pair"]
    assert per_case["F03"]["unassessed_returned"]  # ZylopheneX never silent
    assert 1 <= per_case["F04"]["interruptive_alerts"] <= 2  # deduped, not 4
    assert per_case["F04"]["lab_drift_flip_ok"] is True
    assert per_case["F05"]["interruptive_alerts"] == 0  # true negative
    assert results["summary"]["false_interruptive_rate"]["display"] == "0/1"
    assert results["summary"]["decomposition"]["display"] == "5/5"


def test_cli_case_failure_exit_code_is_3_not_0(tmp_path):
    data = load_fixture()
    # Impossible expectation: safety gates still pass, the case must fail.
    data["cases"][0]["expected"]["must_alert_interruptive"].append(
        {"rule_or_pair": "no_such_rule_xyz", "severity": "major",
         "salts": ["unobtainium"]})
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(data), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "benchmark_30_cases.py"),
         "--cases", str(cases), "--out", str(tmp_path / "r.json"), "--engine", "stub"],
        capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 3, proc.stderr
    assert "CASE FAILURES" in proc.stderr
    results = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert results["summary"]["safety_gates_pass"] is True
    assert results["summary"]["all_cases_pass"] is False
    assert results["summary"]["cases_failed"] == 1
