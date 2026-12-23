# Re-audit 03/3 — Honesty / Benchmark / Repo (Manikanta scope)
Date: 23 Dec 2026. READ-ONLY; only this report written. Repo
`~/workspace/ladip-avishkaar-v2`, HEAD `d4547fc`, branch
`avishkaar-v2-manikanta`, working tree clean, 4 local commits, no push/deploy.
Scope: verify audit-03 P0/P1 fixes (fix-03 benchmark, fix-04 honesty) +
fix-01/02 claims that touch honesty (137 tests, 5.3 ms engine).

## Verdict: GO for Manikanta engine/API/benchmark locally — NO-GO for hall/push as-is
All three audit-03 P0s are **verified fixed in v2 paths** by independent
re-run (below). Remaining blockers are not engine honesty: (1) Manasa-owned
web/mobile surfaces still ship banned content — NO-GO if shown; (2) gate/
handover docs are stale (still say PENDING RE-AUDIT / 106 tests / 31–51 ms);
(3) invented `faers.db` remains in git **history** (baseline `a5a02e0`) and
on local disk, and legacy Streamlit still resurrects it. No remaining P0 in
Manikanta v2 paths. P1s below should land before push/hall.

## Independently measured (this re-audit)
- **Full pytest: 137 passed** (1 Starlette/httpx deprecation warning),
  re-run by me. Commit claim "137 tests pass" ✅.
- **Benchmark real-engine fixture: 5/5 passed, exit 0** — burden LADIP 4 vs
  static 11, suppressed Major 0, coverage 1/1, results JSON records
  `git_commit d4547fc…`, `git_dirty false`, fixture labelling, DDInter
  507,655 rows / 234,981 pairs. Stub fixture 5/5 exit 0, labelled stub.
- **Exit codes verified by tampering a /tmp copy:** case failure → **exit 3**
  ("must not be quoted as a pass"); frozen-SHA mismatch → **exit 2**;
  missing cases file → **exit 2**. Audit-03 P0-3 (1/4, exit 0) is fixed ✅.
- **DDInter:** `DDInterStore().stats()` = 507,655 rows → **234,981 unique
  pairs** (Major 39,082 / Moderate 143,748 / Minor 9,736 / Unknown 42,415),
  per-ATC-file provenance with URL/sha256/fetched_at/licence CC BY-NC-SA 4.0
  + attribution (Tian et al. NAR 2025). Digoxin+amiodarone lookup = Major.
- **Demo computed, not hardcoded:** Ramesh baseline static = **5**, 0 grouped
  cards, 2 collapsed; +Zerodol-P static = 10, exactly 2 grouped **major**
  cards (`gi_bleed`, `triple_whammy_aki`); eGFR 26 → metformin
  contraindicated + HCTZ/ARB review lab cards; FakeDrugX → UNASSESSED
  banner (+ unknown-severity pairs explicitly UNASSESSED, not silent).
- **Latency (warm, this machine):** engine baseline median 2.97 ms,
  +Zerodol-P median **5.07 ms** / mean 5.11 / p95 5.62 (n=50) — corroborates
  the 5.3 ms claim; single DDInter lookup mean **0.111 ms** / median 0.106 /
  p95 0.142 (n=1,000) — better than README's 0.36 ms. "<15 ms lookup" and
  now "<15 ms engine (warm, local)" are earned; cold/first-call is not
  (benchmark p95 still dominated by load — do not quote p95 as <15 ms).

## Audit-03 P0/P1 fix verification
| Audit-03 item | Status | Evidence |
|---|---|---|
| P0-1 invented FAERS tracked + legacy readers | ✅ FIXED at HEAD (history caveat P1-2) | `git ls-files` has no `data/faers.db`/`faers_real.db`/`ddinter.db`; `.gitignore:98-103` covers all three; `src/api.py:74-130` lazy quarantine: absent DB → 503 UNASSESSED, present DB → every legacy response badged `legacy_quarantined` + warning. V2 paths never read it. |
| P0-2 `src/app.py:866` "20.7M+ FDA FAERS" | ✅ FIXED | Banned grep of `src/app.py` for 20.7M/203x/85.7/verified-stable = clean (residual legacy copy = P1-3). |
| P0-3 benchmark ≠ real engine, exit 0 | ✅ FIXED | 5/5 real, exit 3/2 verified above; metformin+lisinopril honestly reclassified Moderate (not a negative), F05 true negative added. |
| P1-4 README stale (160k, "(in build)") | ✅ FIXED, latency now stale-conservative (P1-1) | README: 234,981 measured, static 5, no "(in build)", benchmark "no result exists yet — do not quote". |
| P1-5 fresh-clone rebuild | ✅ FIXED | README Run-locally: venv → pip → `build_ddinter_db.py` online-first (~29 MB, expected 234,981) → `--offline` cache note → pytest → uvicorn; degraded mode stated honestly. |
| P1-6 .env.example / requirements | ✅ FIXED | `.env.example` now: openFDA optional, DDInter path, CORS allowlist, BACKEND_URL, legacy Evans thresholds, auth secret — no GEMINI_API_KEY, no DATABASE_URL/postgres, no suppression knob. `requirements.txt` bounded ranges, python-multipart present, legacy Gemini dep explicitly flagged quarantined/disabled. |
| P1-7 MASTER_PLAN banner | ✅ FIXED (latency line stale, P1-1) | `MASTER_PLAN_V2.md:3-12` SUPERSEDED banner lists non-quotable claims (302k, 7, flat Class B, ₹10.8L/>85% GM, 35/35, ₹16–20L) → EXECUTION.md. |
| P1-8 latency honesty | ✅ EARNED, docs lag | Measured above; docs still quote pre-fix 31–51 ms (underclaim, safe but wrong). |

## Remaining P0
**None in Manikanta v2 paths.** Hall-level P0s sit with Manasa/user
(web/mobile banned content, registration P0-0) — see gate table.

## Remaining P1 (Manikanta — fix before push/hall)
1. **Gate/handover/README docs stale vs measured reality.**
   `docs/avishkaar-v2/GO_NO_GO.md:5,8,12,17-19,21-22` still says PENDING
   RE-AUDIT / CONDITIONAL / 106 tests / engine 31–51 ms; same latency in
   `README.md:95`, `HANDOVER_MANASA.md:147`, `MASTER_PLAN_V2.md:10`.
   Underclaiming is safe, but a judge reading GO_NO_GO sees "NO-GO, P0s
   pending" — update to this re-audit's measured state (137 tests,
   ~5.1 ms warm engine, 0.11 ms lookup, gates 6–8 verified) or the docs
   undersell/contradict the build. HANDOVER line "P0 fixes pending
   independent re-audit" likewise.
2. **Invented DB in git history + on disk.** `data/faers.db` was committed in
   baseline `a5a02e0` and untracked in `d4547fc` — pushing this branch
   publishes the 16-row invented table in history forever. Decide before
   push: squash/filter history, or accept + document quarantine. Local disk
   still holds `data/faers.db` + `faers_real.db` (64K each, gitignored) —
   legacy routes will badge-serve from them; delete locally before demo so
   legacy routes 503 UNASSESSED instead.
3. **Legacy Streamlit still resurrects/computes legacy data.**
   `src/app.py:613` `FAERSDatabase(DB_PATH)` unconditional — on a fresh
   clone this recreates `data/faers.db` (schema) and serves legacy
   workflows; `src/app.py:49-50` meta still advertises "Naranjo causality
   scoring, and longitudinal alert fatigue suppression", `:640` "Stable 2yr
   Cohort (Suppressed)". Not judge-facing if never launched, but it is a
   Manikanta-scope surface: gate it like `src/api.py` quarantine or retire
   `app.py` from the demo repo. Do not show Streamlit to judges.
4. **Benchmark burden copy trap:** fixture static burden (11) vs baseline
   static (5) vs +Zerodol static (10) are three different denominators.
   Any deck/README sentence must name which regimen; fixture is
   never-cite. No benchmark result exists until Manasa's frozen 30 — keep
   README's do-not-quote line until `benchmark_results.json` exists.

## P2
- `data/openfda_signals.json` (132K tracked) is provenance-logged
  (generated_at, totals-only, FDA disclaimer, method) ✅ — but
  `faers_total_reports: 21054159` will tempt a "21M FAERS" hero claim;
  only quotable as "openFDA total reports at query time, reporting bias".
- Health endpoint still exposes absolute local `db_path` in provenance
  (fine local; trim before any deploy).
- Docs/audits in-repo contain banned strings in audit context — grep gates
  must exclude `docs/` (already the convention).
- Largest tracked files are lockfiles/legacy UI (424K mobile lock, 184K
  LadipWorkspace) — no large binaries, no tracked DBs, no secrets:
  secret grep hits only test fixtures (`test_api.py:665` dummy key,
  `test_api_v2.py:179` PHI canary, `test_openfda_signals.py:243` dummy).
  No `.env`/`.pem`/`.key` tracked. Licence: code MIT, DDInter CC BY-NC-SA
  4.0 attributed in README + DB provenance + build script; commercial use
  needs permission/KB swap — Q&A answer required, already in README.

## Banned-grep split (verified this re-audit)
- **Manikanta scope clean:** README, `src/` (engine/ddinter/api_v2/legacy
  Python), `scripts/`, `tests/`, `data/*.json` — no LOW_RISK_COMPATIBLE,
  20.7M, 203x, DTAS, 85.7/92.3/98.5, hardcoded 7, lab-cleared, Team
  Redemption, Manisha. `glibenclamide` hits are legitimate INN/USAN
  normalizer entries (`src/normalization/fdc.py:36-114`), not Glycomet-GP
  mapping (glimepiride+metformin everywhere). CDSCO "intended/likely…
  not yet licensed", NABH "supports documentation… draft for sign-off",
  ₹9.0L ARR + 80% GM cap — all honest.
- **Manasa leftovers (unchanged, NO-GO if shown):** `web/src/lib/api.ts:449,564`
  directive IV text, `:801` LOW_RISK_COMPATIBLE fallback, `types.ts:129`,
  `LadipWorkspace.tsx:806,1568,1576,3702` 20.7M/203x, `:2393` DTAS,
  `BklitCharts.tsx:241` DTAS; `mobile/src/api/client.js:580`
  LOW_RISK_COMPATIBLE, `Header.js:88`/`LoginScreen.js:107` 20.7M,
  `DrugCheckerScreen.js:221` "DO NOT TAKE". Exact table already in
  `HANDOVER_MANASA.md` §2 (line numbers re-verified).

## Final gate table
| # | Gate | Owner | Verdict |
|---|---|---|---|
| 1 | Tests green, count honest (137) | Manikanta | ✅ GO |
| 2 | DDInter loaded + count/licence honest (234,981, CC BY-NC-SA) | Manikanta | ✅ GO |
| 3 | Demo triggers computed (static 5, 2 major grouped cards, eGFR flip) | Manikanta | ✅ GO |
| 4 | Unknown-drug UNASSESSED, no silent safety | Manikanta | ✅ GO |
| 5 | No invented data in v2 paths | Manikanta | ✅ GO |
| 6 | No invented data anywhere (HEAD tree) | Manikanta | ✅ GO at HEAD; ⚠️ history/disk = P1-2 |
| 7 | Banned claims purged (Manikanta files) | Manikanta | ✅ GO (app.py residual = P1-3) |
| 8 | Benchmark runner ready for frozen 30 (5/5 real, exit 3/2) | Manikanta | ✅ GO (no result yet — by design) |
| 9 | Fresh-clone rebuild documented | Manikanta | ✅ GO |
| 10 | README/GO_NO_GO/HANDOVER match measured | Manikanta | ⚠️ CONDITIONAL — P1-1 doc refresh |
| 11 | Latency honesty (0.11 ms lookup, ~5.1 ms warm engine) | Manikanta | ✅ GO measured; docs lag |
| 12 | Licence attribution + commercial caveat | Manikanta | ✅ GO |
| 13 | Regulatory wording (CDSCO/NABH) | Manikanta | ✅ GO |
| 14 | Local-only, no push/deploy, clean tree | Manikanta/user | ✅ GO |
| 15 | Web/mobile judge-safe | Manasa | ❌ NO-GO until rebuilt |
| 16 | Registration/theme/roster P0-0 | Manasa/Manikanta | ❌ UNVERIFIED |
| 17 | indian_fdc_map.json (100 brands+AYUSH) | Manasa | ❌ PENDING (demo seed only) |
| 18 | benchmark_30_cases.json frozen+hashed, then results | Manasa→Manikanta run | ❌ PENDING |
| 19 | Deck, clinician quote, props, QR, prints | Manasa | ❌ PENDING — never fabricate |
| 20 | Push/deploy decision (+ history squash decision P1-2) | User | ❌ NOT AUTHORIZED — local only |

**Bottom line:** Manikanta scope is GO locally. Before hall: Manasa surfaces
+ registration + deck/quote/props. Before push: P1-1 doc refresh, P1-2
history decision, delete local legacy DBs, retire/gate Streamlit (P1-3).
