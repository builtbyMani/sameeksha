# Fix 02 — Data/API P0/P1 (audit-02 + audit-03 env/latency)

Date: 23 Dec 2026 IST. Local only, no commit/push/deploy (orchestrator
untracks `data/faers.db`; this fix makes code not need it).
Owned files only: `src/api.py`, `src/api_v2.py`, `src/config.py`,
`src/ddinter/store.py`, `web/src/app/api/demo/route.ts`,
`web/src/lib/demo-client.ts`, `tests/test_api_v2.py`,
`tests/test_ddinter.py`, `requirements.txt`, `.env.example`
(+ new `requirements-dev.txt` for the dev-deps split).

## Latency (measured, Ramesh + Zerodol-P, eGFR 62)

| | Before | After |
|---|---|---|
| `evaluate_regimen` mean | **40.53 ms** (median 36.83, p95 59.84, n=30) | **5.43 ms** (median 5.39, p95 6.03, max 6.62, n=100) |
| API `evaluated_in_ms` | 30–59 ms (audit-02) | mean 9.20 / median 4.14 ms (n=30, incl. openFDA attach; parallel fixers on CPU) |
| `DDInterStore.stats()` x10 | 224.7 ms | cached (shared, see below) |

Target "<15 ms evaluate mean" met. Cause was audit-02 P1-1 exactly:
`stats()` full scans per evaluation + new connection per lookup.
Fix: process-shared read-only connection + shared stats cache in
`store.py`, keyed by DB (mtime, size) so a rebuild reopens/re-scans.
Shared (not per-instance) because the engine constructs a fresh
`DDInterStore` per evaluation. `lookup_many` = one variant-set query.
Corrupt DB now surfaces `last_error`/`stats()["db_error"]` (audit P2).

## Fixes

- **P0-2 legacy FAERS lazy/optional** (`src/api.py`, `src/config.py`):
  no import-time `FAERSDatabase(DB_PATH)`; `_legacy_components()` checks
  file existence first (its `__init__` would otherwise recreate the
  invented DB — verified absent file is NOT resurrected). Legacy signal
  routes (alerts, check-drug, simulate, extract-timeline, scan-report,
  scan-base64) return **503 `LEGACY_FAERS_QUARANTINED` / UNASSESSED**
  when absent; when present every such response carries
  `legacy_quarantined: true` + `legacy_data_warning`. App + v2 demo +
  health verified working with DB absent. Duplicate legacy health route
  removed (v2 owns `/health`, `/api/v1/health`, `/api/health`).
  `LADIP_LEGACY_FAERS_DB` env override for tests/fresh clones.
- **P0-3 CORS** (`src/config.py`, `src/api.py`): `LADIP_CORS_ORIGINS`
  env allowlist, default localhost:3000/8000 only; `"*"` stripped in
  code, never wildcard+credentials; methods/headers narrowed.
  Test: evil origin not reflected, localhost:3000 allowed.
- **Store vocabulary aliases** (verified in built DB first):
  DDInter has `lithium carbonate`/`glyburide`/`cyclosporine`/
  `valproic acid` (no bare lithium/glibenclamide/ciclosporin/valproate).
  Added alias groups lithium↔lithium carbonate,
  glibenclamide↔glyburide, ciclosporin↔cyclosporine,
  valproate/sodium valproate↔valproic acid. Fixture tests for each.
- **P1-3 openFDA wired** (`src/api_v2.py`): `data/openfda_signals.json`
  loaded cached-by-mtime; pairwise Omega legs attached to grouped-card
  provenance (`OPENFDA_OMEGA_LEG`) by card id, exact ibuprofen legs only
  when ibuprofen is in the regimen, warfarin leg only with warfarin.
  **Negative Omega_025 = explicit non-signal**: "NO Omega signal… No
  Omega claim is made; does not negate DDInter/mechanistic severity and
  is not evidence of safety" (GI-bleed aspirin+NSAID and
  digoxin+amiodarone legs tested). Positive legs badged
  corroboration-only, class-proxy flagged. Response
  `provenance.openfda` + health `components.openfda_signals` summary.
  Missing file => provenance says no Omega claim made.
- **P1-4 web route** (`route.ts`): 16 KB body cap (413), allowlist
  payload rebuild (unknown/PHI fields stripped, never forwarded),
  labs range-validated, synthetic `case_id` pattern, backend **422
  propagated as 422** (sanitised), `BACKEND_URL` unset in production =>
  honest UNASSESSED fallback instead of silent localhost proxy.
- **P1-5 shape gate** (`demo-client.ts`): rejects negative/non-integer/
  mismatched counts, `SAFE`-style statuses, unknown sources, weak
  disclaimers (verified by executing the module in Node type-stripping:
  valid=true; negative/SAFE/evil/mismatch=false). Fallback now
  `static_alert_count: null`, `counts_are_computed: false` (type
  `number | null`); backend fallback in `api_v2.py` matches. Client
  `evaluateDemo` throws `DemoValidationError` on 422 instead of masking.
- **P1-6 PHI echo / case_id** (`src/api_v2.py`, `src/api.py`):
  `install_validation_handler` strips `input`/`url` from all 422s
  (tested: secret value and `"input":` absent). `case_id` pattern
  `^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$` + MRN/UHID/phone/mobile prefix and
  long-digit rejection.
- **P1-7/P2 health**: `status: "degraded"` when readiness degraded
  (was always healthy); public health trimmed — no absolute path, no
  full provenance rows; counts + levels + licence + provenance file
  count only. Store singleton cached for health.
- **P1-8 requirements**: coherent ranges with upper bounds
  (`pandas>=2.2.2`, numpy ceiling, etc.), pytest/httpx split to
  `requirements-dev.txt`, deprecated `google-generativeai` flagged
  legacy-only. Clean-venv install NOT re-run (shared venv; `pip check`
  still shows pre-existing streamlit/pyarrow system-site-packages
  conflict) — orchestrator should verify one clean install pre-push.
- **audit-03 P1-6 env/config**: `.env.example` purged of
  `GEMINI_API_KEY`, `DATABASE_URL` (postgresql claim),
  `MAX_STABILITY_MONTHS_SUPPRESSION`; added `LADIP_CORS_ORIGINS`,
  `LADIP_DDINTER_DB`, `BACKEND_URL` notes. `src/config.py`: suppression
  knob removed; `GEMINI_API_KEY` is now an empty constant, env
  deliberately not read (legacy parser import kept, Gemini path off —
  no PHI to external LLMs).
- Status precedence: action cards no longer masked by UNASSESSED
  coverage gaps (`ACTION_REQUIRED` first, unassessed still listed).

## Tests

`tests/test_api_v2.py + tests/test_ddinter.py + tests/test_api.py`:
**58 passed**. New tests: vocabulary aliases, stats cache across
instances + cache-poisoning guard, corrupt-DB error surfacing, 422
no-echo, case_id pattern, openFDA positive/negative Omega wiring,
digoxin negative-Omega, CORS evil-vs-localhost, legacy absent => 503 +
demo/health OK + file not resurrected, legacy present => badged.
One pre-existing assertion updated: aceclofenac cardioprotection test
now allows the engine's explicit negation wording (parallel fixer).

## Not done / owed elsewhere

- `data/faers.db` untrack + gitignore: orchestrator (per brief).
- Web `tsc`/`next build`: no `web/node_modules`; demo-client logic
  executed via Node type-stripping, route.ts reviewed but not
  type-checked. UI must render `static_alert_count: null` as
  "not assessed" (Manasa workbench contract).
- Clean venv install + `pip check` verification pre-push.
- P0-1 absent-pair UNASSESSED is engine-owned (parallel fixer);
  static count moved 8→10 during this session from their changes.
