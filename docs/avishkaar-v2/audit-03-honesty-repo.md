# Audit 03/3 — Honesty / Repo / Go-No-Go (Manikanta scope)
Date: 23 Dec 2026. Read-only; only this report written. Repo HEAD `d52fce6`, branch
`avishkaar-v2-manikanta`, working tree clean, 3 commits, no push/deploy.

## Verdict: CONDITIONAL GO (Manikanta engine/API) — NO-GO for hall/push until P0s fixed
Measured truth is good: **106/106 pytest pass** (commit claim verified), DDInter
**507,655 rows / 234,981 unique pairs** (commit claim verified; Major 39,082 /
Moderate 143,748 / Minor 9,736 / Unknown 42,415), Ramesh baseline static=**5**
(not 7), +Zerodol-P = 2 grouped cards (Triple Whammy + GI bleed), eGFR 26 =
4 lab cards, FakeDrugX = UNASSESSED, digoxin+amiodarone = Major card,
/health + /api/v1/health + POST /api/v1/demo/evaluate all 200.
But banned claims still ship in legacy surfaces, the invented DB is still
tracked and read by legacy paths, and the benchmark runner has never passed
against the real engine.

## P0 (Manikanta scope — fix before hall/push)
1. **Invented FAERS still tracked + live in legacy paths.** `data/faers.db`
   is git-tracked (md5 `4d3ee8a5…`, the 16-row/0-case table) and read via
   `src/config.py:19` DB_PATH → `src/api.py:64`, `src/app.py:613`,
   `src/safety/drug_checker.py:65`, `src/analysis/signal_matcher.py:62`.
   EXECUTION #1 said quarantine; v2 demo doesn't use it, but any legacy
   route/Streamlit run still computes from invented rows. Remove from git +
   legacy routes return UNASSESSED/deprecated, or delete legacy surface.
2. **Legacy Streamlit invented stat:** `src/app.py:866` "20.7M+ FDA FAERS
   Reports". Same class as web/mobile hero claims. Delete or retire app.py.
3. **Benchmark runner ≠ real engine (contract mismatch, hidden by stub).**
   Stub fixture: 4/4 pass. Real engine on same fixture: **1/4 pass, exit 0**.
   F01 missed rule ids (fixture expects `triple_whammy_arb_diuretic_nsaid`/
   `gi_bleed_aspirin_nsaid`; engine emits `triple_whammy_aki`/`gi_bleed`,
   `src/engine/rules.py:140-141`) and decomposition format mismatch
   (0/2); F02 metformin+lisinopril fires 1 interruptive (DDInter Moderate —
   negative-control definition must be fixed in BENCHMARK.md/cases, not
   wished clean); F04 4 interruptive > ceiling 2. Worse: runner exits 0
   despite case failures (only suppressed-Major/coverage gates fail) — a
   deck could quote a failing run. Align rule-id vocabulary + decomposition
   schema between runner/engine/BENCHMARK.md, add real-engine fixture test,
   decide exit code on case failures. No benchmark number exists yet;
   README placeholder is honest — keep it that way until Manasa's frozen 30.

## P1 (Manikanta scope)
4. **README stale vs measured:** `README.md:82` "~160k unique pairs
   (audit-measured)" — actual 234,981. `:118-124,152` "(in build)" ×4 —
   built. `:100` benchmark "pending this build" — runner built, results
   pending Manasa. Update to measured numbers with date/commit.
5. **Fresh-clone rebuild gap:** `git archive HEAD` → no `ddinter.db`/CSVs
   (gitignored `data/ddinter*`, correct for CC BY-NC-SA), health =
   `degraded`, engine provenance honestly `ddinter_available: False`, demo
   cards still fire from rules overlay. BUT README Run-locally never
   mentions `scripts/build_ddinter_db.py` (needs network, ~29MB CSVs) —
   Manikanta on a fresh laptop gets a degraded demo with no instruction.
   Add rebuild step + offline note (`--offline` needs CSV cache, also
   gitignored, so first build is online-only — say so).
6. **.env.example / requirements leftovers:** `.env.example:7` GEMINI_API_KEY
   "LLM explanations and OCR", `:11` DATABASE_URL=postgresql://… (Postgres
   claim EXECUTION bans), `:18` MAX_STABILITY_MONTHS_SUPPRESSION=6.0 (blind
   suppression knob, still read `src/config.py:42`); `requirements.txt:12`
   google-generativeai (still used by legacy `src/patient/report_parser.py:30`
   Gemini path — "zero PHI to LLMs" is true only for v2 paths, README scopes
   it correctly, but legacy scan route can still send report text if keyed).
   Pin coherence also unaddressed (numpy/pandas/pyarrow, build-06 note).
7. **MASTER_PLAN_V2.md in repo** contains every banned claim (302k, 7 alerts,
   flat CDSCO Class B, ₹10.8L/>85% GM, 35/35) as plan text. EXECUTION.md
   overrides it, but a judge grepping the repo finds the plan first. Add
   "SUPERSEDED where EXECUTION.md conflicts" banner at top.
8. **Latency honesty:** engine 31–51ms/call local, benchmark p95 98.7ms —
   fine, but any "<15ms" claim (plan) would be false. README makes no
   latency claim. Keep it that way; quote median/p95 if asked.

## P2
- `src/analysis/signal_matcher.py:54,211` alert_priority_score=0.0 shim
  (documented deprecated; consumers in web/mobile still display it).
- Health endpoint leaks absolute local path + full provenance (fine local,
  trim before any deploy).
- Docs/audit files contain banned strings in audit context — acceptable,
  but grep gates must exclude `docs/` or they will always "fail".

## Clean (verified, Manikanta scope)
No LOW_RISK_COMPATIBLE / DTAS / 85.7 / 92.3 / 98.5 / 302k-as-loaded /
hardcoded 7 / 35/35 / flat CDSCO / NABH-compliant / ₹10.8L / >85% GM /
directive patient text / glibenclamide-as-Glycomet / Team Redemption /
Manisha / fork URL in README, src/engine, src/ddinter, src/api_v2,
scripts, tests (hits only as negative assertions). CDSCO wording
"intended/likely… not yet licensed" (README:105, rules.py:15), NABH
"supports documentation… draft for sign-off", ARR ₹9.0L + 80% GM cap,
DDInter CC BY-NC-SA 4.0 attribution in README + DB provenance (URLs,
sha256, fetched_at, licence per ATC file) — exemplary. Glycomet-GP =
glimepiride+metformin everywhere in code/tests.

## Manasa handover list (web/mobile leftovers — NOT Manikanta failures,
## but NO-GO if shown to judges as-is)
- `web/src/lib/api.ts:801` LOW_RISK_COMPATIBLE offline fallback; `:449,564`
  directive "Discontinue… initiate IV Leucovorin"; `:442,466,500` invented
  priority scores 98.4/68.2/97.6; `LadipWorkspace.tsx:806,1568,1576,3702`
  "20.7M+ / 203x"; `:2393` Temporal DTAS; `BklitCharts.tsx:241` DTAS ring;
  `types.ts:129` LOW_RISK_COMPATIBLE type.
- `mobile/src/api/client.js:112,156,200,238` priority 98.5/96.2/97.8/78.0;
  `:204` "Stop Bactrim and Methotrexate immediately. Administer
  Leucovorin"; `:580` LOW_RISK_COMPATIBLE; `Header.js:88`,
  `LoginScreen.js:107` "20.7M+ FDA FAERS"; `TodayScheduleScreen.js:590`
  priority display; `DrugCheckerScreen.js:221` "DO NOT TAKE".
- Plus her owned items: indian_fdc_map.json, benchmark_30_cases.json
  (frozen+hashed), Workbench UI, NABH PDF, deck, clinician quote, props,
  registration P0-0.

## Go/No-Go gate table (Manikanta scope only)
| Gate | Result | Evidence |
|---|---|---|
| Tests green, count honest | ✅ GO | 106 passed, re-run this audit |
| DDInter loaded, count honest | ✅ GO | 234,981 pairs, provenance+licence in DB |
| Demo triggers computed, not hardcoded | ✅ GO | static 5; 2 grouped cards; eGFR flip; UNASSESSED |
| Unknown-drug honesty | ✅ GO | FakeDrugX UNASSESSED, coverage 1/1 |
| No invented data in v2 paths | ✅ GO | engine/API read DDInter+rules only |
| No invented data anywhere in repo | ❌ NO-GO | tracked faers.db + legacy readers (P0-1) |
| Banned claims purged (Manikanta files) | ❌ NO-GO | app.py:866 20.7M (P0-2) |
| Benchmark runner ready for frozen 30 | ❌ NO-GO | real-engine fixture 1/4, exit 0 (P0-3) |
| Fresh-clone rebuild documented | ⚠️ CONDITIONAL | works degraded; README omits DB build (P1-5) |
| README matches measured reality | ⚠️ CONDITIONAL | 160k/in-build stale (P1-4) |
| Licence attribution | ✅ GO | CC BY-NC-SA in README + per-file provenance |
| Local-only, no push/deploy | ✅ GO | clean tree, 3 local commits |

Fix P0-1..3 + P1-4/5/7 (all small) → Manikanta scope is GO.
