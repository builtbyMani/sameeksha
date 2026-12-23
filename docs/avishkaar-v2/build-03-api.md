# Builder 3/6 — API + failover code

Scope: Manikanta-only, local only, no push/deploy, **no git commit made**.
Owned files only: `src/api_v2.py` (new), `src/api.py` (6-line router mount),
`src/config.py` (+DDINTER_DB_PATH/ENGINE_VERSION), `requirements.txt`
(+python-multipart, +httpx), `tests/test_api_v2.py` (new),
`web/src/app/api/demo/route.ts` (new), `web/src/lib/demo-client.ts` (new).
`LadipWorkspace.tsx`/`page.tsx` untouched.

## Implemented

- `POST /api/v1/demo/evaluate` (+ `/api/demo/evaluate` alias): public,
  zero-login, synthetic-only. Request: `baseline`/`additions`/`drugs`
  (aliases `baseline_brands`/`added_brands`), `labs{egfr,inr,potassium,age}`
  (aliases egfr_ml_min_1_73/potassium_mmol_l/age_years), `case_id`,
  `baseline_reviewed`. Validation: ≤20 names/list, non-empty ≤80 chars,
  lab ranges, extra fields rejected (PHI-shaped fields get 422).
- Engine contract: dynamic `from src.engine import evaluate_regimen`
  per request, so the parallel engine is picked up when it lands.
  Response passthrough + normalised contract keys, `disclaimer` always,
  `counts_are_computed=true`, `source`, `engine_version`, `status`
  (UNASSESSED / ACTION_REQUIRED / NO_NEW_ALERTS_ASSESSED — never safe),
  `evaluated_in_ms`, `synthetic_only=true`. No RxNorm/openFDA/LLM calls.
- Fallback (engine import/call failure): clearly badged
  `source="backend_fallback"`, deterministic triad (Triple Whammy, GI bleed,
  ibuprofen-only antiplatelet note), paracetamol duplication, lab rules
  (metformin amber <45/red <30 incl. Glycomet-GP FDC half-stop note,
  HCTZ low-eGFR, K+≥5.5 RAAS, INR>4 only with coumarin — INR not faked
  for Ramesh), unknown ⇒ UNASSESSED banner, plus an explicit
  pairwise-coverage UNASSESSED entry instead of a silent zero.
  No fabricated PRR/ROR/counts anywhere.
- `GET /health` + `/api/v1/health` (+`/api/health`): `status="healthy"`
  (legacy contract) with honest `readiness` (ready/degraded),
  `components.engine{loaded,version}`, `components.ddinter{loaded,rows,
  unique_pairs,levels,provenance}` via `DDInterStore.stats()` contract
  (sqlite table-count fallback if store absent; rows=null/0, never
  invented), demo-fallback status, disclaimer, and legacy
  `faers_database` field marked `legacy_quarantined`.
  Router is mounted before legacy health in `src/api.py`, so v2 health wins.
- Next.js failover: `route.ts` proxies to `$BACKEND_URL/api/v1/demo/evaluate`
  with 2s `AbortController`, validates request + response shape; success
  returns payload with `source="backend"` (+`engine_source` preserved),
  any failure returns shape-compatible UNASSESSED payload
  `source="local_fallback"`. `demo-client.ts`: `evaluateDemo()` 2s timeout,
  `isDemoEvaluateResponse()` shape gate, `localUnassessedFallback()`.
  No local engine data is bundled in these files, so fallback assesses
  nothing and says so — UI renders amber UNASSESSED, never green.

## Verification (measured)

- `.venv/bin/python -m pytest tests/test_api_v2.py` → **10 passed**
  (health both paths, baseline, Zerodol-P grouped cards, Combiflam,
  paracetamol duplication, eGFR 62→26 flip, FakeDrugX UNASSESSED,
  no-auth + validation, INR-not-faked, main-app mount).
  Tests pass against both fallback (before engine landed) and the real
  engine (after it landed in parallel).
- Legacy `tests/test_api.py::test_health_endpoint` → passed (11 total with above).
- Live TestClient smoke on main app: health `readiness="degraded"`
  (engine loaded `ladip-engine-v2.0`, DDInter rows=0 — db not built yet),
  Zerodol-P evaluate `source=backend_engine`, grouped cards
  `[gi_bleed, triple_whammy_aki]`, computed static count reported by
  engine (not hardcoded here), ~2.9ms.
- `demo-client.ts` runtime-checked via node strip-types:
  fallback shape validates (`local_fallback / UNASSESSED / true`).
  `route.ts` not type-checked: `web/node_modules` absent in this tree;
  needs `next build`/`tsc` once deps are installed (Manasa/orchestrator).

## Notes / risks for orchestrator + auditor

- Environment fix applied in shared `.venv`: installed `pandas>=2.2`
  (venv numpy 2.5.5 vs system pandas binary incompatibility broke
  `src.api` import / main-app test). No repo file changed for this.
- Engine baseline output currently includes a resolved-input note
  "NOT glibenclamide" — salts are correctly glimepiride, but a naive
  banned-string grep will flag the word. Auditor/engine builder may want
  the note reworded.
- DDInter DB not present yet at report time ⇒ health honestly degraded
  and engine responses carry UNASSESSED coverage entries. Re-run health
  after DDInter builder lands; readiness should flip to ready.
- CORS wildcard+credentials in legacy `src/api.py` left untouched
  (outside minimal-mount ownership); flag for deploy block.
