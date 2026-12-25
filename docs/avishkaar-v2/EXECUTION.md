# Sameeksha Avishkaar v2 — Manikanta Execution Contract (local only, no push/deploy)

Scope approved 23 Dec 2026: **Manikanta-only**. Manasa owns indian_fdc_map.json (100 brands),
benchmark_30_cases.json, Workbench UI, NABH PDF UI, deck, clinician quote, props, registration P0-0.
Manikanta owns: DDInter/openFDA SQLite engine, INN/USAN/ATC normalizer interface, lab-drift/triad/
delta engine, FastAPI + local failover code, benchmark runner, tests, README/repo hygiene.
Demo seed brands from the plan are test fixtures only, labelled as such, replaced by Manasa's map when it lands.

## Locked corrections from 5-agent audit (override plan where they conflict)
1. `data/faers_real.db` == invented 16-row `data/faers.db` (md5 identical, 0 cases). No "real openFDA" claim
   until a provenance-logged rebuild is what the code reads. Deleting faers.db alone breaks legacy app:
   v2 routes must not depend on it; legacy paths quarantined, not silently kept.
2. DDInter bulk CSVs: 5 columns, no mechanism/management text. 8 linked ATC files ≈160k unique pairs,
   not 302k. Never claim "302k indexed with mechanism". Mechanism/action = own badged overlay, cited,
   clinician-review-pending. Licence CC BY-NC-SA 4.0: hackathon OK with attribution; commercial product
   needs permission or KB swap — say so in README/Q&A.
3. Cardiovascular pairs (digoxin+amiodarone, telmisartan/HCTZ±NSAID) may be ABSENT from linked bulk.
   HEAD-verify unlinked ATC C/G/J/M/N/S files first. Aspirin in DDInter = "acetylsalicylic acid".
   If absent: cited curated overlay + mechanistic triad rules, badged as such. Sandbox pair must be a
   measured pair, not an assumed one.
4. Glycomet-GP 1 = glimepiride 1mg + metformin 500mg PR. NOT glibenclamide. Purge everywhere.
5. "7 static alerts" is UNCOMPUTED. Engine computes count from loaded data at stated threshold,
   intra-FDC intended pairs excluded, pair list expandable with provenance. No hardcoded 7/0/2 anywhere.
   Copy: "0 new alerts — baseline reviewed (date/labs)", never "lab-cleared / 0 alerts".
   Promise "2 grouped cards", never "exactly 2 alerts" (raw alerts >2, grouped by syndrome).
6. eGFR: metformin amber <45, red <30. Stopping Glycomet-GP also withdraws glimepiride (FDC can't
   half-stop); glimepiride hypoglycaemia hazard at eGFR 26; replacement = clinician-considered option.
   HCTZ: "efficacy likely reduced, review diuretic choice" — never "stops working".
   Paracetamol duplication = cumulative dose calc with frequency; cap wording patient-specific.
   Cardioprotection-block claim: ibuprofen only, not aceclofenac. Creatinine "consider ~3–7 days".
7. Never auto-collapse: Major pairs, NTI/high-alert (acenocoumarol, MTX, digoxin, lithium, phenytoin,
   carbamazepine, valproate, theophylline, levothyroxine, tacrolimus/ciclosporin, aminoglycosides,
   vancomycin), cumulative-toxicity, lab-dependent, QT/serotonergic, hypoglycaemia combos.
   Collapse = audit-logged, expandable, expiring, re-alerts on any change.
8. Unknown salt/combo => `UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)`. Never
   LOW_RISK_COMPATIBLE, never silent zero, never fabricated PRR/reactions in any fallback.
9. Omega is 2-drug+event only: pairwise Omega legs with named MedDRA PT + mechanistic triad badge.
   No 3-drug Omega claim. openFDA: totals-only queries, 404=0, timestamps logged, pre-cache, env-only key.
10. CDSCO: "intended/likely Class B, subject to classification, not yet licensed". NABH: "supports
    documentation for 6th-ed MOM.4.e reconciliation, draft for clinician sign-off". Cut: ₹16–20L labour
    replacement, protects TPA/CGHS, >85% GM (20% rev-share caps at 80%), ₹10.8L ARR unless tier mix shown
    (15×₹4,999 = ₹9.0L). Deck numbers only from benchmark_results.json / test log / footer citation.
11. INR slider on Ramesh is meaningless (no anticoagulant) — API must not fake an INR effect for him.
12. Baseline tests at start: 32 passed, 3 failed (palette/streamlit). Target: all green, count reported
    as measured, never pre-claimed 35/35.

## Interface contracts (parallel builders code to these)
- `src/ddinter/store.py`: `DDInterStore(db_path=None)`, `.lookup(a,b)->dict|None`
  {drug_a, drug_b, level, source}, `.lookup_many(pairs)->list`, `.stats()->dict` {rows, unique_pairs, levels, provenance}
- `src/engine/__init__.py`: `evaluate_regimen(baseline, additions, labs, baseline_reviewed=True)->dict`
  keys: salts[], static_alerts[], static_alert_count, grouped_cards[], collapsed_baseline[],
  duplication_alerts[], lab_alerts[], unassessed[], disclaimer, provenance{}, counts_are_computed=True
  baseline/additions: list of brand or salt strings. labs: {egfr, inr, potassium, age} optional.
- Salt resolution: `data/indian_fdc_map.json` if present (Manasa), else `data/demo_fdc_seed.json`
  (plan demo brands only, fixture-labelled). INN<->USAN: paracetamol<->acetaminophen,
  aspirin<->acetylsalicylic acid; ATC class tags for aceclofenac (NSAID), acenocoumarol (coumarin VKA).
- API: `POST /api/v1/demo/evaluate` public, synthetic-only, offline-capable, zero login.
  `GET /health` and `GET /api/v1/health`. Disclaimer in every response. No PHI to external LLMs on v2 paths.
- Benchmark runner: `scripts/benchmark_30_cases.py --cases <json> --out benchmark_results.json`,
  frozen-case SHA-256 check, non-zero exit if suppressed Major >0 or UNASSESSED coverage <100%.

## Audit gates
After each block: independent audit agent (not the builder) checks diff, tests, banned-string grep
(LOW_RISK_COMPATIBLE, DTAS, auto-Naranjo, directive patient text, hardcoded 7, 85.7, 302k claim),
provenance of every number. P0/P1 fixed before next block. Final full adversarial re-audit + re-run.
Builders do NOT commit (parallel index collisions); orchestrator commits per audited block. No push/deploy.
