# Builder 5/6 — Benchmark Runner Report

Scope: Manikanta-only (runner + schema + metrics). No Manasa 30 cases authored;
only a labelled 4-case fixture. Local only, no push/deploy, **no git commit made**
(orchestrator commits per audited block). Read EXECUTION.md + 05-benchmark-honesty.md first.

## Files owned & written (only these)
- `scripts/benchmark_30_cases.py` — runner CLI + importable `run_benchmark()`
- `tests/test_benchmark_runner.py` — 10 tests, stub engines only
- `tests/fixtures/benchmark_fixture_cases.json` — fixture-labelled, never cite on deck
- `docs/avishkaar-v2/BENCHMARK.md` — exact schema Manasa fills, freeze protocol, deck citation rules
- this report

## Implemented per audit
- Honest labelling in CLI, results JSON, fixture and docs: "Pre-clinical reference
  benchmark (constructed cases) — not clinical validation, no patients, no outcomes."
- Frozen-case verification: `--expected-sha256` (file bytes, mismatch = exit 2, no run),
  `--print-sha256` freeze step, optional in-file `frozen_cases_sha256` verified against
  canonical cases-array hash. Runner never edits the cases file.
- Schema validation: required keys, unique case_ids, valid sets, brand entries,
  warnings for published cases without citation/url, DDInter-only published sourcing
  (circularity), lab_drift without drift expectation, non-fixture set counts != 10/10/10.
- Static comparator = engine `static_alerts`/`static_alert_count` (same data, all pairs
  interruptive, no delta/lab gating) vs LADIP interruptive =
  grouped_cards + duplication_alerts + lab_alerts (deduped). No hardcoded counts.
- Metrics: Major recall, false-interruptive rate on negatives, alert burden
  LADIP vs static + reduction %, suppressed-Major count, UNASSESSED coverage,
  FDC decomposition accuracy, lab-drift flip accuracy (fires after, not before),
  latency median/p95 (nearest-rank) + environment. Proportions as counts +
  Wilson 95% CI (10/10 CI lower bound <0.75 is asserted in tests).
- Failures listed per case and in summary; nothing hidden.
- Safety gates: exit 1 if suppressed Major > 0 or UNASSESSED coverage < 100%;
  exit 2 on schema/freeze/engine errors; exit 0 otherwise.
- `benchmark_results.json` provenance: cases file + array SHA-256, git commit,
  git dirty flag, UTC run timestamp, engine label + engine provenance,
  DDInter store stats when importable (else null — absence reported, not invented).
- Engine contract: `evaluate_regimen(baseline, additions, labs, baseline_reviewed=True)`
  with labs mapped egfr_ml_min->egfr, k_mmol_l->potassium, age, hba1c.
  Tolerant matching: rule-id match OR all expected salts co-occurring in one
  interruptive item; major expectations require major severity when reported.
- Stub engine (`--engine stub`, deterministic, fixture brands incl. Glycomet-GP 1 =
  glimepiride + metformin) for runner tests; stub results labelled
  "STUB ENGINE — fixture only, never cite on a deck."

## Verification (measured)
- `.venv/bin/python -m pytest tests/test_benchmark_runner.py -q` → **10 passed**.
  Covers: fixture pass + gates, Wilson width, suppressed-Major gate, silent-zero
  coverage gate, missed-Major reporting, schema rejects, count warnings,
  CLI stub run + freeze hash, hash-mismatch abort (exit 2), safety exit 1.
- CLI fixture run (stub): 4/4 passed, suppressed Major 0, coverage 1/1,
  drift flip 1/1, decomposition 2/2. Alert burden LADIP 3 vs static 2 on the
  fixture (stub static counts pair cards only; lab alert is LADIP-only) —
  fixture arithmetic only, not a claim.
- Real-engine run attempted: exit 2 with clear error — `src/engine/` currently has
  only `rules.py` (parallel builder in flight), no `evaluate_regimen` yet.
  Runner inserts repo root on sys.path so it will import correctly once landed.
  **Re-run against real engine + Manasa's frozen 30 cases is still required**;
  no benchmark result exists yet and none is claimed.

## Open items for orchestrator / other builders
1. Engine builder: land `src/engine/__init__.py:evaluate_regimen` per EXECUTION.md;
   ensure `static_alerts` really is the ungated comparator and collapsed items
   carry severity (suppressed-Major detection depends on it).
2. Manasa: author + freeze `benchmark_30_cases.json` per BENCHMARK.md schema
   (incl. `drift_must_alert_interruptive` on drift cases) before first real run.
3. Then: one-command run with `--expected-sha256`, deck numbers copied only from
   that `benchmark_results.json` with version/hash/commit footer.
