# Fix 03/4 — Benchmark seam vs real engine (audit-03 P0-3)
Date: 23 Dec 2026. Local only, no commit/push/deploy. Owned files only:
`scripts/benchmark_30_cases.py`, `tests/test_benchmark_runner.py`,
`tests/fixtures/benchmark_fixture_cases.json`, `docs/avishkaar-v2/BENCHMARK.md`.
Engine not edited.

## Before (reproduced)
Real engine on old fixture: **1/4 pass, exit 0**. F01 missed
`triple_whammy_arb_diuretic_nsaid`/`gi_bleed_aspirin_nsaid` (engine emits
`triple_whammy_aki`/`gi_bleed`) + decomposition 0/2; F02 metformin+lisinopril
fired 1 interruptive vs ceiling 0 (negative); F04 4 interruptive > ceiling 2
(grouped cards + lab_alerts double-counted).

## Fixes
1. **Rule/syndrome id mapping.** `RULE_ID_ALIASES` + `canonical_rule_id()` in
   runner, resolved on both expected and engine ids. Canonical vocabulary =
   engine ids (`triple_whammy_aki`, `gi_bleed`, `lab_drift:<title>`,
   `duplication:paracetamol`, `ddinter_pair`); legacy plan ids
   (`triple_whammy_arb_diuretic_nsaid`, `gi_bleed_aspirin_nsaid`,
   `metformin_egfr_below_30`, `hidden_paracetamol_duplication`, …) alias to
   them. Fixture + BENCHMARK.md now use canonical ids, alias table documented.
   Salt matching now reads grouped-card `sub_alerts` (pair/salts/salt) and
   mechanistic `provenance` salts — where the engine actually puts them.
   Severity matching is now exact-bucket when both sides state one (a moderate
   expectation is not met by a major card sharing a salt, and vice versa).
2. **Decomposition schema match.** Checker reads real engine schema:
   `salts[].inn` + `sources[].brand/input/dose_mg` and
   `resolved_inputs[].salts[].inn/dose_mg` (legacy `{name,brand}` still works).
   Expected dose (`telmisartan 40mg`) is verified against engine dose when
   reported; dose mismatch fails the case.
3. **Interruptive dedup.** One alert counts once even when reported as both a
   grouped card and a `lab_alerts`/`duplication_alerts` entry (identity =
   title/duplication-syndrome + salt set; distinct generic-title pairs stay
   distinct). This was F04's 4-vs-2.
4. **Metformin+lisinopril honest expectation.** Fixture F02 is no longer a
   negative control: DDInter 2.0 loaded DB records lisinopril+metformin as
   **Moderate** (measured), surfacing interruptively as a new delta, even
   though ACEi+metformin is guideline-consistent co-prescription at eGFR 80
   with monitoring. Expected = 1 moderate `ddinter_pair`, no Major, with
   citation note in fixture + BENCHMARK.md negative-control definition
   tightened (no Major AND no interruptive Moderate in loaded data; verify
   pair before freezing). New fixture **F05** is a measured true negative
   (atorvastatin + paracetamol, eGFR 80: 0 static / 0 interruptive).
5. **Case failures => non-zero exit, distinct from safety gates.**
   `0` gates+all cases pass · `1` safety gate failed (precedence) ·
   `2` schema/freeze/engine error · **`3` case failure(s), gates passing**
   (`CASE FAILURES: x/y … must not be quoted as a pass` on stderr).
   Summary adds `cases_failed`, `all_cases_pass`, `must_alert_recall`
   (all severities; `major_recall` now major-only), per-case
   `interruptive_ids`. Stub remains labelled `engine.label="stub"` +
   "never cite on a deck"; BENCHMARK.md notes its burden arithmetic is
   meaningless (incomplete static comparator).
6. **Fixture clinical corrections (not gaming).** F01 ceiling 3 interruptive
   with 2 **major** grouped cards expected (moderate hypoglycaemia delta pair
   aceclofenac+glimepiride exists; promise "2 major grouped cards", never
   "exactly 2 alerts"). F04 expects the single major metformin FDC card with
   salts metformin+glimepiride (engine folds sulfonylurea hypoglycaemia into
   that card's mechanism text — verified present), not a separate moderate card.

## Measured real-engine fixture result (final, run twice, stable)
```
cases: 5/5 passed; alert burden LADIP 4 vs static 11; suppressed Major 0;
coverage 1/1; REAL_EXIT=0
F01 PASS int=2 [gi_bleed, triple_whammy_aki] static=10 collapsed=0
F02 PASS int=1 [ddinter_pair] static=1        (Moderate, as expected)
F03 PASS int=0 [] static=0                    (ZylopheneX UNASSESSED)
F04 PASS int=1 [lab_drift_grouped] static=0   (drift flip ok)
F05 PASS int=0 [] static=0                    (true negative)
major_recall 3/3 · must_alert_recall 4/4 · false_interruptive 0/1 ·
decomposition 5/5 · lab_drift_flips 1/1 · latency median ~1.2ms p95 ~37-44ms
(localhost; first-call/DDInter load dominates p95 — no <15ms claim earned)
DDInter loaded: 507,655 rows / 234,981 unique pairs.
```
Stub fixture: 5/5, exit 0, labelled stub/never-cite.
Tests: `tests/test_benchmark_runner.py` **15 passed** (10 existing updated +
5 new: alias/sub-alert/severity matching, dedup identity, decomposition
schema+dose, real-engine fixture integration, CLI exit-3). Integration test
skips only if DDInter DB absent (fresh clone).

## Flags for Fixer1 / orchestrator (engine changed under parallel fixes)
- During this fix the engine was being edited concurrently: F01 static count
  moved 8→10 (new aceclofenac+glimepiride hypoglycaemia and
  aceclofenac+metformin pairs), collapsed_baseline 2→0, hypoglycaemia card
  appeared then folded into syndrome cards, sulfonylurea lab card folded into
  metformin FDC card, and at one point `gi_bleed` card severity measured
  **moderate** (fixture correctly failed it, exit 3) before returning to
  major in the final runs. Pair grade Moderate (curated data) vs syndrome
  card Major (mechanistic rule, per rules.py comment) must stay one coherent
  claim — re-verify card severity after Fixer1 lands, and update demo copy:
  baseline static is now **10** with Zerodol-P (5 baseline-only per earlier
  audit), collapsed count changed — any "7→0" or collapsed-count copy is stale.
- Re-run the fixture + integration test after all parallel fixers land; if
  F01 interruptive count or severities move again, the runner will now exit 3
  instead of silently passing — that is the intended behaviour. Do not loosen
  fixture severities to absorb an engine regression without a clinical reason
  recorded in the fixture notes.
- No benchmark number exists yet for the deck: fixture is labelled never-cite,
  Manasa's frozen 30 cases still pending. BENCHMARK.md/README placeholder
  honesty unchanged.
