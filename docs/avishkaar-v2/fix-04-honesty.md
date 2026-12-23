# Fix 04/4 — Honesty / README / Handover
Date: 23 Dec 2026. Owned files only; no commit/push/deploy.
Note: `scripts/benchmark_30_cases.py` shows modified in git status — that is a
parallel fixer, not touched by Fixer 4.

## Changed
- **README.md**
  - DDInter measured: 507,655 rows → **234,981 unique pairs** (Major 39,082 /
    Moderate 143,748 / Minor 9,736 / Unknown 42,415; 1,971 drugs; 14 ATC
    files), dated + commit `d52fce6`; "~160k" removed; "never 302k indexed".
  - Demo: baseline **static = 5 computed** (not 7), 2 grouped cards wording,
    "0 new alerts — baseline reviewed (date/labs)" copy.
  - Latency separated: lookup mean 0.36 ms / median 0.23 / p95 0.42 (n=1,000,
    "<15 ms lookup" earned) vs engine 31–51 ms/call, API 30–59 ms, benchmark
    p95 98.7 ms — **no "<15 ms engine" claim** until post-Fixer-2 re-measure.
  - "(in build)" ×4 removed (ddinter/engine/scripts/API now described built).
  - Benchmark: runner built, **no result exists yet**, pending Manasa's
    frozen hashed 30 + real-engine run; do-not-quote retained.
  - Fresh-clone rebuild: venv → pip install → `scripts/build_ddinter_db.py`
    (online first build ~29MB CSVs into gitignored `data/ddinter_csv/`,
    expected 234,981 pairs) → `--offline` cache rebuild (fresh clone has no
    cache, first build online-only) → pytest → uvicorn + health/demo curl
    payload. Degraded mode without DB: health `degraded`,
    `ddinter_available: false`, rules-overlay cards only, not full evidence.
- **src/app.py** (legacy Streamlit copy only, logic untouched)
  - Removed "20.7M+ FDA FAERS Reports" (:866), "5 Indian Clinical Cohorts",
    "Alert Fatigue Suppression", real-world-FDA hero claim, "Empirical 2x2
    PRR… live openFDA", "4.9 / 16 Verified FAERS Signals / 5 Indian Patient
    Cohorts", blind-suppression benchmark note, "Regimen verified stable /
    Zero Uncontrolled Interaction Risks / automatically suppressed" block,
    "Empirical Signal Mining / pre-computed… live openFDA" explorer copy,
    "empirical FAERS disproportionality signal(s)" result line.
  - Replacements state synthetic/legacy data, UNASSESSED ≠ safety, v2 API is
    the audited path. Banned-stat grep clean; `py_compile` passes.
- **docs/avishkaar-v2/MASTER_PLAN_V2.md** — superseded banner only, pointing
  to EXECUTION.md, listing non-quotable plan claims (302k, 7, flat Class B,
  ₹10.8L/>85% GM, 35/35, <15ms engine, ₹16–20L, hardcoded counts).
- **docs/avishkaar-v2/GO_NO_GO.md** (new) — 17-gate Manikanta table per
  audit-03; P0-1 invented DB, P0-2 app.py claim, P0-3 benchmark runner all
  marked ⏳ PENDING RE-AUDIT (parallel fixers), no pass claimed; web/mobile,
  registration, quote/props/deck marked NO-GO/pending with owners.
- **docs/avishkaar-v2/HANDOVER_MANASA.md** (new) — her owned items; exact
  web/mobile banned-content file:line table from audit-03 (re-verified by
  grep 23 Dec, incl. api.ts:449/507 directive lines); interface contracts:
  `indian_fdc_map.json` schema (seed shape, INN/USAN/ATC, null-dose rule),
  `benchmark_30_cases.json` schema + freeze protocol (→ BENCHMARK.md),
  demo API request/response/health contract; computed-static-5 copy rule;
  INR-slider-on-Ramesh warning; CDSCO/NABH/DDInter-licence/latency copy rules.

## Verified
- Engine live: `DDInterStore().stats()` = 507,655 rows / 234,981 pairs,
  levels as in README; Ramesh baseline `static_alert_count=5`, 0 cards;
  +Zerodol-P static 8, cards = GI bleed + Triple Whammy (2 grouped).
- README+app.py grep: no "in build", 160k, 20.7M, 85.7, LOW_RISK_COMPATIBLE,
  glibenclamide. Handover line numbers spot-checked (api.ts:449/507,
  client.js:238).
- Not verified / pending others: P0-1/P0-3 fixes, post-Fixer-2 latency
  re-measurement, full pytest re-run after parallel fixers (not run here to
  avoid racing their edits), Manasa surfaces/registration/quote/deck.
