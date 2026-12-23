# Final Re-Audit 02 — Data / API / Security / Perf

Date: 23 Dec 2026 IST. Scope: `~/workspace/ladip-avishkaar-v2` @ `d4547fc`,
read-only except this report (probes in `/tmp`, legacy-absent simulated via
`DATA_DIR`/`LADIP_LEGACY_FAERS_DB` env + temp dirs; repo file never deleted;
`git status` clean after). Verified against `fix-02-data-api.md` /
`audit-02-data-api.md`, plus new-hunt: injection/SQL, path traversal,
oversized payloads, concurrency/cache, secrets, fresh-clone in `/tmp`.

## Verdict: NO-GO (stage / push / deploy) until P0-1 is fixed

Sequential single-user local demo works and every audit-02 fix I re-measured
is real. But concurrent use — exactly what judges' phones + presenter laptop
do — silently corrupts DDInter lookups and can change the static alert
count. That is a correctness P0 in a clinical-count demo. Fix the shared
connection, re-run a concurrency regression, then this layer is a
conditional GO for local/stage; public deploy additionally needs the
P1 legacy/auth/payload gates below.

## Audit-02 fixes verified true (independently measured)

- **faers.db untracked + app works absent**: `git ls-files data` has no
  `faers.db`/`ddinter.db`/`auth.db`; `.gitignore:98-103` covers them.
  With `LADIP_LEGACY_FAERS_DB=/tmp/.../absent.db`: `/health` 200 ready,
  demo evaluate 200, legacy simulate/alerts/check-drug **503
  `LEGACY_FAERS_QUARANTINED`/UNASSESSED**, absent file **not resurrected**.
  Fresh clone in `/tmp`: no `data/faers.db`, no `data/ddinter.db`, health
  `status:"degraded"`/`readiness:"degraded"` (HTTP 200), demo still fires
  grouped cards with `provenance.ddinter_available:false`, legacy 503.
- **Legacy badge when present**: unauthenticated simulate and auth
  alerts/check-drug return `legacy_quarantined:true` +
  `legacy_data_warning` naming the 16-row hand-seeded table.
- **CORS**: preflight from `https://evil.example`,
  `http://localhost:3000.evil.example`, `null` → 400, no
  `access-control-allow-origin`; `http://localhost:3000` → 200 with exact
  origin + credentials. Wildcard stripped in `src/config.py`.
- **Latency re-measured**: engine Ramesh+Zerodol-P eGFR62 mean **5.09 ms**
  / median 3.92 / p95 6.46 (n=100, sequential); API via TestClient mean
  9.91 / median 9.77 / p95 11.70 ms (n=50). "<15 ms engine mean" earned
  sequentially (see P0-1 for concurrent). Baseline static **5**, Zerodol-P
  **10**, Combiflam 10, eGFR26 lab cards fire, FakeDrugX → UNASSESSED.
- **Aliases**: lithium→lithium carbonate (Major vs furosemide),
  glibenclamide→glyburide, ciclosporin→cyclosporine,
  valproate/sodium valproate→valproic acid all hit real DDInter rows.
  SQLi probe `digoxin' OR '1'='1` → `None` (parameterized placeholders,
  `src/ddinter/store.py:195-203`).
- **openFDA wiring incl. negative Omega**: Zerodol-P attaches
  `aspirin_nsaid_gi_haemorrhage` Ω₀₂₅=-0.682 `omega_signal:false` with
  explicit "NO Omega signal… not evidence of safety" text, plus positive
  triple-whammy legs badged corroboration-only; Combiflam adds exact
  ibuprofen legs; digoxin+amiodarone attaches two negative legs
  (-0.049, -0.754) as non-signal. `provenance.openfda` + health summary
  present.
- **Health**: degraded status fixed; public health has no absolute path /
  no provenance rows (counts, levels, licence, file count only).
  Corrupt DB probe: `last_error` + `stats.db_error` surfaced, lookup
  returns overlay/`None`, never fabricated rows.
- **422 no value echo**: secret value absent from 422 body; MRN case_id
  rejected; NaN lab rejected. (Field-*name* echo remains — P2-1.)
- **Web shape gate executed in Node 24** (type-stripping, no
  `web/node_modules` so no tsc/build): valid=true; negative count, `SAFE`,
  evil source, count mismatch, computed=false+numeric → all false;
  fallback `static_alert_count:null`, `counts_are_computed:false`.
  Route allowlist-rebuild, 16 KB declared cap, labs/case_id validation,
  backend-422→422, production `BACKEND_URL` unset→UNASSESSED fallback all
  confirmed by inspection (`web/src/app/api/demo/route.ts:69-209`).
- **Cache poisoning**: mutating returned `stats()` does not poison shared
  cache (deepcopy works).
- **Secrets**: no real API keys/private keys in tracked files (pattern
  grep clean); `.env.example` keys-only, no Gemini/Postgres/suppression
  knob. Demo passwords in `src/auth.py` are public-by-design (see P1-4).
- **Tests**: full suite **137 passed** in repo venv.

## P0

### P0-1 Concurrent DDInter lookups corrupt results / wrong alert count
`src/ddinter/store.py:76,139-159,178-203,225-246`: one process-shared
`sqlite3.Connection` (`check_same_thread=False`) is used by every
`DDInterStore` instance, but queries serialise only on the *instance*
lock (`self._lock`), not a shared lock. The docstring at `:139` claims
serialisation "via `_query_lock()`" — no such method exists. Concurrent
`execute()` on one connection interleaves cursor state.
Measured: 16 threads × 25 lookup+stats, 3 trials → **101–132 bad results
and 11–15 exceptions per 800 checks** (`IndexError: tuple index out of
range` at `store.py:203` `row["drug_a"]`, `TypeError`). Worse, 8-thread
concurrent `evaluate_regimen` (80 runs, Ramesh+Zerodol-P): 79×
`static_alert_count=10`, **1× `static_alert_count=11`** — silently wrong
clinical count, no error (engine `_ddinter_lookup` swallows exceptions
per variant, `src/engine/evaluate.py:66-70`, then overlay fills gaps).
FastAPI sync endpoints run in a threadpool, so presenter + judge phones
hit this live.
**Fix**: one global lock around every shared-connection execute+fetch
(lookup_many and stats), or per-thread connections / a small pool.
Add a concurrency regression test (≥8 threads, exact count equality)
and re-measure latency under lock (lookups are ~0.3 ms; still <15 ms).

## P1

- **P1-1 Legacy routes persist PHI before the 503 quarantine check.**
  `src/api.py:739-740` extract-timeline does `store.save(new_profile)`
  *before* `_require_legacy()`; scan-report `:814-815` and scan-base64
  `:859-860` `store.merge_records(...)` (which saves,
  `src/patient/memory.py:merge_records`) before `_require_legacy()`.
  Measured with legacy DB absent: extract returned 503 **and** created
  `patients/PT_REAUDIT_999.json` with parsed meds in the temp data dir.
  Quarantined route must not ingest/store clinical documents.
  **Fix**: `_require_legacy()` first line in all three handlers (or
  disable legacy ingestion routes in v2 build entirely).
- **P1-2 API status masks a graded static alert in sandbox.**
  `src/api_v2.py:660-668` derives `status` only from
  grouped/lab/duplication cards + unassessed. Measured
  `drugs:[Metformin, Lisinopril]` eGFR80 → engine
  `overall_status:"ACTION_REQUIRED"`, `static_alert_count:1` (Moderate),
  but API `status:"NO_NEW_ALERTS_ASSESSED"`. Web gate accepts it
  (`demo-client.ts:78-119` also accepts NO_NEW+non-empty unassessed and
  ACTION_REQUIRED with zero cards — both verified true in Node).
  A UI keying on `status` shows "no new alerts" over a Moderate pair.
  **Fix**: status must consider unreviewed static alerts / honour engine
  `overall_status`; shape gate should reject status↔payload
  inconsistencies (NO_NEW with unassessed or static>0 unreviewed).
- **P1-3 Oversized-payload / DoS surface still open outside web route.**
  Demo API has no body cap (2 MB junk field parsed fully then 422;
  `baseline`+`additions`+`drugs` each allow 20 names = 60 total,
  `src/api_v2.py:112-115`, no total cap). Legacy: `await file.read()`
  unbounded (`src/api.py:682,784`), `ScanBase64Request.image_base64`
  unbounded (`:169`; 5 MB probe decoded+processed, 272 ms),
  `SimulateComboRequest.drugs` unbounded (`:173`; 5,000-drug simulate
  200 in 53 ms when DB present, echoes all tokens). Web route cap is
  bypassable for memory: `request.text()` at `route.ts:132` reads the
  whole body before the byte check at `:139` (only the declared
  `content-length` is pre-checked; chunked/lying clients stream
  unbounded into memory), and backend `res.json()` (`:188`) is unbounded.
  **Fix**: server body-size middleware / streaming cap, total-name cap,
  upload/base64/list caps, stream-capped route body + backend response.
- **P1-4 Auth is deploy-unsafe (demo-grade, but shipped in same app).**
  Any demo token reads any patient (measured: ramesh token →
  `PT_MTX_003` full record 200; no RBAC, `src/api.py:429-467`), demo
  credentials are in tracked source (`src/auth.py` DEMO_ACCOUNTS), login
  has no rate limit and enumerates users by timing (wrong-password:
  existing user ~173–209 ms PBKDF2 vs unknown user ~4–5 ms, same 401
  body). Fine for synthetic localhost demo; **no-go for any public
  deploy** with these routes enabled. **Fix**: disable legacy auth/patient
  routes in deployed v2, or RBAC + rate-limit + constant-time dummy-hash
  verify + remove seeded creds.
- **P1-5 Fresh-clone README instructions are wrong + degraded seam.**
  (a) README installs only `requirements.txt` (`README.md:160`) then runs
  `pytest` (`:170`), but pytest/httpx moved to `requirements-dev.txt` —
  clean-venv probe: `No module named pytest`. Fix README to
  `requirements-dev.txt` for tests. (b) Engine ignores
  `LADIP_DDINTER_DB`/`DATA_DIR` (`src/engine/evaluate.py:46`
  `DDInterStore()` default path) while health honours it
  (`src/api_v2.py:194`): measured health `degraded` with env pointing at
  absent DB while engine still served full DDInter provenance — and the
  reverse (health ready, engine degraded) is equally possible.
  (c) Degraded clone demo returns `static_alert_count:10,
  counts_are_computed:true` from overlay/rules with
  `ddinter_available:false` only inside provenance; shape gate passes it
  as a normal computed result. UI must badge degraded, or API should set
  a top-level degraded flag / null count. (d) Build script `--offline`
  downloads on cache miss (`scripts/build_ddinter_db.py:92-101`:
  offline+cache-hit→cache, else `requests.get`), contradicting its
  "no network" help (`:135-136`) and README; measured fresh-clone
  `--offline` downloaded ~29 MB and built the DB. In an air-gapped venue
  it hangs/fails instead of a clear cache-miss error. Also `--codes`
  with no valid code would build/replace an empty DB without complaint
  (`:139-152,190` unlink-then-create, non-atomic).
- **P1-6 Requirements coherence only partly verified.** Ranges/upper
  bounds + dev split are in place and `pip install --dry-run -r
  requirements-dev.txt` resolves clean. But a true clean-venv install
  could not complete here: `/tmp` is a 512 MB tmpfs and the
  streamlit/pandas/scipy stack exhausts it (`No space left on device`
  mid-install; not a repo fault). Existing repo venv `pip check` still
  fails (streamlit 1.69 vs system-site-packages pyarrow 27). Owed before
  push: one clean install on a normal disk + `pip check` + full suite,
  exactly as fix-02 flagged. Legacy stack (streamlit/plotly/pymupdf/
  deprecated `google-generativeai`) inflates the runtime image for a
  v2 path that needs none of it.

## P2

- **P2-1 422 echoes submitted field names** (`src/api_v2.py:60` loc
  includes extra-field key verbatim; secret-as-key probe reflected in
  body). Values are stripped; keys should be too (allowlist loc parts).
  `case_id:"1234-5678-9012"` (Aadhaar-shaped) accepted+echoed — pattern
  only rejects MRN/UHID/phone prefixes and ≥7 all-digit ids.
- **P2-2 Demo response leaks absolute DB path** in
  `provenance.ddinter_stats.db_path` (`src/engine/evaluate.py:56-62`),
  undoing the health-endpoint trim. Engine version also still split:
  health `ladip-engine-v2.0` vs evaluate `2.0.0-avishkaar`.
- **P2-3 Path traversal is env-only, patient_id is safe-but-colliding.**
  `DATA_DIR=../../../tmp/...` escapes the repo and `config.py` mkdirs
  there at import (env-trusted, but a copied `.env` is a footgun; no
  containment check). `PatientStore._get_path` sanitises traversal
  (`../../etc/passwd` → flat filename) but `PT/1`, `PT 1`, `PT_1` all
  collide to `PT_1.json`, empty id → `.json`; saves are non-atomic,
  unlocked (concurrent merge = lost update / torn JSON).
  `DDInterStore` builds a sqlite URI by string interpolation
  (`store.py:153-157`); a `?` in an env-supplied path can alter URI
  params — use `Path.as_uri()`/quote.
- **P2-4 Dead LIKE-wildcard SQL** `search_signals_by_any_drugs`
  (`src/faers/bulk_loader.py:192-212`): unescaped `%`/`_` in drug names
  match arbitrary combos; currently uncalled. Escape or delete.
  All other SQL is parameterized (grep-verified).
- **P2-5 Store cache keys**: stats cache key is (path, mtime, size,
  curated *path*) — curated overlay content edits and same-size/same-mtime
  DB swaps serve stale stats in-process (`store.py:225-246`). Overlay
  lookup itself reloads per instance, so stats can disagree with lookup.
- **P2-6 Web route/client seams**: route drops backend lab aliases
  (`egfr_ml_min` etc. silently ignored, `route.ts:69-119` canonical keys
  only) while backend accepts them — a UI using aliases gets a silent
  no-lab evaluation; route spreads backend JSON unfiltered to the client
  (`route.ts:193-197`, extra fields pass the shape gate — verified);
  client masks 413 as UNASSESSED fallback (`demo-client.ts:188-198`,
  only 422 throws); validation errors carry no disclaimer. No
  `web/node_modules`, so route/client remain un-type-checked (tsc/build
  still owed).
- **P2-7 README latency paragraph is stale** (quotes 31–51 ms engine /
  "no <15 ms engine claim") after the fix measured ~5 ms; update with
  the sequential measurement + environment, or keep the conservative
  wording deliberately. Health returns HTTP 200 when degraded —
  monitors must key on body `status`, documented nowhere for ops.

## Go / no-go for this layer

**NO-GO** for stage/push/deploy until **P0-1** (shared-connection
concurrency) is fixed and regression-tested — it corrupts the exact
numbers the demo exists to show, under exactly demo conditions.
Local sequential demo: GO. Public deploy additionally blocked by
P1-1 (legacy PHI persistence), P1-3 (payload caps), P1-4 (auth/RBAC).
P1-2/P1-5 should be fixed before judging because they are honesty seams
(status masking, degraded-count, README/offline claims) a sharp judge
or a fresh-clone teammate will hit first.
