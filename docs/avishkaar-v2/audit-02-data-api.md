# Audit 02 — Data / API / Security (independent, adversarial)

Date: 23 Dec 2026 IST. Scope: `~/workspace/ladip-avishkaar-v2` @ `d52fce6`, read-only
except this report. Method: direct SQLite queries, SHA-256 re-verification of cached
CSVs, cProfile, FastAPI TestClient probes (auth/PHI/CORS/errors), independent
recomputation of openFDA PRR/ROR/Omega from stored cells, secret grep (counts only),
inspection of `route.ts`/`demo-client.ts` (no `web/node_modules`, so no tsc/build).

## Verdict: CONDITIONAL FAIL — 3 P0 honesty/security gates before push/deploy/demo-of-whole-app

Data layer itself is unusually honest and verified. The failures are at the seams:
absent-pair silence in the engine, invented FAERS still tracked + loaded by the
legacy app, and wildcard-credentials CORS. Fix those three and this is a pass.

## Verified true (independently measured)

- **DDInter DB**: `pairs` = **234,981** unique sorted pairs, 0 dup/self/unsorted/
  non-lowercase; levels Major 39,082 / Moderate 143,748 / Minor 9,736 / Unknown
  42,415; 1,971 distinct drugs; provenance 14 rows, Σrows 507,655, Σbytes
  29,559,417, single licence `CC BY-NC-SA 4.0`; **all 14 cached CSVs match
  provenance SHA-256 + byte size**. Lookup uses PK index (`SEARCH ... USING INDEX`).
- **Demo pairs**: digoxin+amiodarone **Major (ddinter)**; acetylsalicylic
  acid+ibuprofen **Major**; metformin+lisinopril **Moderate** (not a clean
  negative); telmisartan+aceclofenac / HCTZ+aceclofenac / ASA+aceclofenac
  **absent** (overlay-only); **aceclofenac 0 pairs, paracetamol 0, aspirin 0**
  (acetaminophen 625, acetylsalicylic acid 654, acenocoumarol 116). Build-01
  report is accurate in every number I re-measured.
- **Lookup latency**: n=1,000 mixed hit/miss mean 0.36 ms, median 0.23 ms,
  p95 0.42 ms (max 30.8 ms = first-connection warm-up). "<15 ms lookup" is earned.
- **API happy path**: `GET /health` + `/api/v1/health` 200, readiness `ready`,
  DDInter rows/pairs/levels correct; `POST /api/v1/demo/evaluate` zero-login
  (junk Bearer also accepted — it is public by design), Zerodol-P →
  `ACTION_REQUIRED`, static count **8 computed** (1 Major/6 Moderate/1 Minor;
  baseline-only **5** = 4 Moderate + 1 Minor, Unknown-severity pairs listed
  separately, never counted), disclaimer present, `counts_are_computed=true`.
  FakeDrugX → `UNASSESSED_PRESENT` + banner. Extra/PHI-shaped fields
  (`patient_name`, `phone`, nested `labs.patient_id`) → **422 extra_forbidden**;
  >20 names, bad lab ranges, empty body → 422. 404/405 → `{status,code,detail,path}`.
- **openFDA**: `--check` OK; all 22 pairwise PRR/ROR recompute from stored a/b/c/d
  (0 mismatches >1%); all 10 Omega legs: 8 cells sum exactly to N=21,054,159 and
  Omega recomputes from n111/E111 exactly. **Negative Omega handled honestly**:
  aspirin+NSAID (−0.68), digoxin+amiodarone bradycardia (−0.049), warfarin+aspirin
  (−0.060) all `omega_signal=false`; only Triple-Whammy legs + warfarin+NSAID
  class leg signal. Presence: aceclofenac/acenocoumarol/paracetamol/ASA
  generic_name = 0 (404), medicinalproduct 1,018/3,797. No `api_key` anywhere
  in JSON; disclaimer on document + every row; class-proxy badged.
- **Secrets**: no real keys in tracked files (1 grep hit in `tests/test_api.py`
  is a dummy credential assignment). `.env.example` keys-only. `data/auth.db`,
  `data/ddinter*`, `faers_real.db` gitignored; DDInter derived DB + CSVs not tracked.
- **v2 paths do not read invented FAERS**: no `faers.db`/`DB_PATH` reference in
  `src/engine/`, `src/ddinter/`, `src/api_v2.py`, or the web failover files.

## P0

### P0-1 Absent pair = silent "assessed, no signal" (violates EXECUTION #8)
`src/engine/evaluate.py:184-189`: if overlay and DDInter both miss and the store
exists, the pair is counted `assessed_pairs += 1  # searched DDInter, no row`.
Measured: `baseline=[metformin], additions=[aceclofenac]` →
`overall_status=NO_NEW_ALERTS_ASSESSED, static=0, unassessed=[], pairs_unassessed=0`.
Same for the 3 non-overlaid aceclofenac pairs in the Zerodol-P demo
(aceclofenac+metformin/glimepiride/atorvastatin): `pairs_assessed=25,
pairs_unassessed=0`. Build-01 explicitly said these "remain ABSENT = UNASSESSED,
deliberately not overlaid" — the engine contradicts it. DDInter's own terms:
absence ≠ no interaction.
**Fix**: absent pair → `unassessed_pairs` + `pair_coverage_gap` entry regardless of
store presence (distinguish "searched, no row" in wording); overall status must
not be `NO_NEW_ALERTS_ASSESSED` when any pair is absent. Add regression test with
metformin+aceclofenac. This also changes benchmark coverage semantics — re-run.

### P0-2 Invented FAERS still git-tracked and loaded by the shipped app
`data/faers.db` is **tracked** (`git ls-files`), byte-identical to
`data/faers_real.db` (md5 `4d3ee8a5…`, 16 invented rows, 0 cases).
`src/config.py:19` `DB_PATH = DATA_DIR/"faers.db"`, `src/api.py:64`
`db = FAERSDatabase(DB_PATH)` at import; legacy routes are live in the same app
(`/api/v1/patients` → 401 auth-gated, `/docs` + `/openapi.json` → 200). Health
labels it `legacy_quarantined`, but an authenticated demo user can still be
served invented-signal outputs, and deleting the file breaks app import.
"Quarantined" in README ≠ quarantined in code.
**Fix**: untrack + gitignore `data/faers.db` (keep a quarantine note), make legacy
DB load lazy/optional so the app boots without it, and either disable legacy
signal routes in the v2 build or badge every legacy response as invented-demo
data. Gate: fresh clone boots, `/health` ready after DDInter build, no tracked
invented DB.

### P0-3 CORS wildcard + credentials reflects any origin (deploy gate)
`src/api.py:50-55` `allow_origins=["*"], allow_credentials=True,
allow_methods/headers=["*"]`. Measured: preflight from `https://evil.example`
→ 200 with `access-control-allow-origin: https://evil.example` +
`allow-credentials: true`. Any website can make credentialed calls to the API
(legacy auth routes included) from a victim's browser. Build-03 flagged it;
still unfixed. Fine on localhost, **no-go for any public deploy**.
**Fix**: explicit origin allowlist from env (Vercel domain + localhost), credentials
only for those origins; demo route needs no credentials at all.

## P1

- **P1-1 Engine latency ~30–100 ms, cause found**: cProfile (20 evals, 1.096 s):
  `DDInterStore.stats()` = 0.78 s (**~39 ms/eval**, 71%) — `store.py:154-188`
  does `COUNT(*)` + `GROUP BY level` full scans of 235k rows on **every**
  `evaluate_regimen` via `evaluate.py:31-39`, only to fill provenance.
  Remainder: 25 pair lookups/eval, each opening a new SQLite connection and
  trying up to 4 alias-variant queries (`store.py:111-141`, `evaluate.py:56-71`)
  ≈ 14 ms/eval. Measured API `evaluated_in_ms` 30–59 ms; direct engine 31–100 ms.
  **Fix**: cache `stats()` (instance + module-level store singleton; stats change
  only on rebuild), `lookup_many` on one connection, single `IN`-variant query.
  Simulated stats-cache alone: **mean 7.0 ms, median 6.8 ms** — then "<15 ms
  engine" is earnable; until then claim only "<15 ms DDInter lookup" (0.36 ms).
  Health endpoint pays the same scan per call.
- **P1-2 Overlay provenance mislabelled + double overlay with conflicting grades**:
  static alerts carry `{"type":"DDINTER_2_0","level":"moderate","source":
  "curated_overlay_clinician_review_pending"}` (`evaluate.py:196-198`) — type says
  DDInter for a non-DDInter row. Worse, two overlays disagree: `data/curated_pairs.json`
  grades aceclofenac+aspirin **Moderate** (with rationale "not Major"), while
  `src/engine/rules.py:70-75` grades every NSAID+aspirin **Major**; engine takes
  max → Major, provenance shows both. A judge reading the JSON vs the card sees a
  contradiction. **Fix**: type = actual source; one overlay of record (rules.py
  syndrome layer vs curated_pairs.json pair layer must state which grades, and
  aceclofenac+aspirin grade must be one number with one rationale).
- **P1-3 openFDA signals built but not wired**: no reference to
  `openfda_signals`/omega in `src/engine/`, `src/api_v2.py`, or web failover.
  Cards therefore carry no Omega provenance despite the plan's evidence stack,
  and the negative-Omega honesty (GI-bleed/sandbox legs) is invisible on stage.
  **Fix**: attach leg provenance (incl. non-signal legs, badged) to grouped cards,
  or explicitly scope openFDA as offline appendix data in README/deck.
- **P1-4 Web failover forwards PHI and masks validation**: `route.ts:27-44`
  validates only the three name lists; extra fields (PHI), unvalidated `labs`,
  and `case_id` are forwarded verbatim to the backend (`route.ts:62-68`), and a
  backend 422 is converted to a 200 UNASSESSED fallback (`route.ts:70-74`),
  hiding client bugs/PHI rejection. No body-size limit. `BACKEND_URL` unset →
  silently proxies to `127.0.0.1:8000` in production.
  **Fix**: allowlist-rebuild the payload (baseline/additions/drugs/labs/case_id/
  baseline_reviewed only), validate labs, surface 422 as 422, cap body size,
  fail loudly if `BACKEND_URL` unset in production.
- **P1-5 Shape gate is shallow**: `demo-client.ts:54-75` accepts
  `static_alert_count=-5`, `status="SAFE"`, `source="evil"`, any non-empty
  disclaimer (verified by execution). Fallback itself returns
  `static_alert_count=0, counts_are_computed=true` (`demo-client.ts:96-97`) —
  a UI that renders the count without checking `status` shows "0 alerts".
  **Fix**: count ≥0 and equals `static_alerts.length`, status/source allowlists,
  disclaimer substring check; fallback count → `null` (type change) or UI contract
  test that UNASSESSED never renders a numeric zero.
- **P1-6 PHI echo + free-text case_id**: 422 responses echo rejected PHI values
  back in `detail[].input` (FastAPI default) — reflected into logs/proxies.
  `case_id` (`api_v2.py:83`, max 64) accepts and echoes arbitrary text
  (`MRN-12345` → 200, echoed at `api_v2.py:492`), defeating the synthetic-only
  PHI gate by the front door. **Fix**: strip `input` from validation errors on
  demo routes; constrain `case_id` to a synthetic pattern (e.g. `^[A-Z0-9_-]{1,32}$`
  + reject MRN/phone-like) or drop it.
- **P1-7 Fresh-clone reproducibility**: `data/ddinter.db` is gitignored (correct
  for licence), so a clone has no DDInter until `scripts/build_ddinter_db.py`
  runs (~30 MB download); engine then degrades to UNASSESSED coverage (honest)
  but the demo silently loses its evidence layer. README must carry the exact
  build step + expected counts (234,981) as a go/no-go check, and health
  `readiness=degraded` must be a stage-blocking check, not just a field.
  Note `status:"healthy"` is returned even when degraded (`api_v2.py:210`) —
  monitors keying on `status` will miss a dead evidence layer.
- **P1-8 Requirements incoherence**: no upper bounds anywhere; `pandas>=2.0`
  with unbounded `numpy>=1.24` already broke once (builder had to install
  pandas≥2.2 against numpy 2.5 in the shared venv); current venv `pip check`
  fails (streamlit vs pyarrow 27, via system site-packages). `pytest`+`httpx`
  in production requirements; `google-generativeai` is the deprecated SDK name.
  Clean-install was not re-run by me (read-only); coherence is by inspection.
  **Fix**: pin tested ranges (at minimum `pandas>=2.2`, numpy ceiling), split
  `requirements-dev.txt`, verify one clean venv install + full suite before push.

## P2

- Health leaks absolute filesystem path (`components.ddinter.path`) and the full
  14-row provenance incl. SHA-256/notes on a public endpoint — trim to counts +
  licence for public health; full provenance behind the repo/docs.
- Error shapes inconsistent: 422 = FastAPI `detail[]`, 404/405 =
  `{status,code,detail,path}`, web route 400/422 = `{detail,status}`; errors carry
  no disclaimer. Pick one envelope for v2 routes.
- `engine_version` mismatch: engine returns `2.0.0-avishkaar`, health/config say
  `ladip-engine-v2.0`. One constant.
- README provenance section says linked bulk ≈160k pairs; actual build loads
  234,981 from 14 files (incl. 6 unlinked). Update to the measured number +
  "14 ATC files, 6 unlinked on download page" so README = health = deck.
- `DDInterStore.lookup` swallows `sqlite3.Error` and falls through to overlay —
  a corrupt DB silently downgrades evidence instead of surfacing degraded health.
- `evaluateDemo` timeout message hardcodes "2s" regardless of `timeoutMs`
  (`demo-client.ts:153`); route/client have no tests and were not type-checked
  (no node_modules) — `next build`/`tsc` still owed.
- Baseline static count is overlay-sensitive: DDInter-only cross-brand = 4
  Moderate; engine reports 5 graded (overlay promotes aspirin+HCTZ Unknown→Minor).
  Computed and threshold-stated, so honest — but deck must quote the engine's 5
  with its threshold, not build-01's 4.

## Go / no-go for this layer

No-go until P0-1 (absent-pair UNASSESSED + regression test), P0-2 (invented DB
untracked + app boots without it), and — for any non-localhost exposure — P0-3
(CORS allowlist). P1-1 stats-cache is a ~10-line fix that converts the latency
claim from false to true; do it before quoting any ms number on stage.
