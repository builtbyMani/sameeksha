# Fixer G1 — Concurrency / API P0+P1 (reaudit-02)

Date: 23 Dec 2026 IST. Base: `~/workspace/ladip-avishkaar-v2` @ `d4547fc`.
No commit/push/deploy. Only owned files edited:
`src/ddinter/store.py`, `src/api.py`, `src/api_v2.py`, `src/config.py`,
`web/src/app/api/demo/route.ts`, `web/src/lib/demo-client.ts`,
`tests/test_ddinter.py`, `tests/test_api_v2.py`,
`scripts/build_ddinter_db.py` (offline fix). Other modified files in the
tree belong to parallel fixers and were not touched.

## Verdict

P0-1 fixed and regression-tested; all assigned P1s fixed. Full suite
**150 passed** (was 137; +13 new tests). Remaining deploy blockers are
documented, not hidden: legacy demo auth must be disabled for any
public deploy (flag below), README note owed by README owner.

## P0-1 Concurrent DDInter corruption — FIXED

Root cause confirmed: process-shared `sqlite3.Connection`
(`check_same_thread=False`) queried under per-instance locks.
Fix in `src/ddinter/store.py`: one process-global `_QUERY_LOCK`
serialises every execute+fetch on the shared connection across ALL
instances/threads (`lookup_many`, all three `stats()` queries as one
snapshot, and `_connect()` close/replace of a stale cached connection,
which is the same corruption class). Docstring no longer claims a
nonexistent `_query_lock()`. Bonus P2-3: sqlite URI built via
`Path.resolve().as_uri()` so `?` in an env path cannot smuggle URI
params.

Measured after fix (repo venv, real `data/ddinter.db`):

- Engine sequential Ramesh+Zerodol-P n=100: mean **4.15 ms**, median
  3.79, p95 4.39, `static_alert_count=10` (lock cost negligible).
- Engine concurrent **16 threads × 25 = 400 evaluations: counts
  `{10}` only, 0 errors**, wall 2.50 s (6.24 ms/eval amortised).
  Before: 1/80 silently returned 11.
- Store concurrent 16×25 lookup+stats (audit probe shape): **0 bad,
  0 errors**, wall 0.29 s. Before: 101–132 bad + 11–15 exceptions /800.
- API sequential via TestClient n=50: mean 12.05 ms, median 10.22.

Regression tests: `test_concurrent_lookups_and_stats_never_corrupt`
(fixture DB, 16×25, exact row/stats equality) and
`test_concurrent_engine_static_count_stable_10` (16 threads, 80
evaluations, all exactly 10; skips honestly if DDInter DB unbuilt).

## P1-1 Legacy PHI persistence before quarantine — FIXED

`_require_legacy()` is now the first statement in extract-timeline,
scan-report, and scan-base64 (before parse/decode/merge/save), and in
check-drug before patient load. Redundant post-persist checks removed.
Test `test_legacy_quarantine_never_persists_profile`: legacy DB absent
→ all three routes 503, `PT_REAUDIT_FIX_999.json` never created, absent
DB not resurrected.

## P1-2 Status masking graded alerts — FIXED

`src/api_v2.py` status now honours engine `overall_status` and counts
unreviewed static alerts (delta pairs, `baseline_alerts_not_collapsed`,
static alerts not accounted for by `collapsed_baseline`) as
ACTION_REQUIRED. Measured: `drugs:[Metformin, Lisinopril]` eGFR 80 →
`status=ACTION_REQUIRED`, `overall_status=ACTION_REQUIRED`,
`static_alert_count=1` (was NO_NEW_ALERTS_ASSESSED).
NO_NEW now requires every static alert collapsed-as-reviewed and no
unassessed gaps.

Web shape gate (`demo-client.ts`) rejects status↔payload
inconsistency. Node 24 probe: masked-Moderate NO_NEW=false,
ACTION with no evidence=false, NO_NEW+unassessed=false,
UNASSESSED with empty unassessed (computed)=false, clean NO_NEW=true,
all-collapsed NO_NEW=true, ACTION with evidence=true, fallback=true.

## P1-3 Oversized payload / DoS — FIXED

- ASGI `BodySizeLimitMiddleware` (in `src/api_v2.py`, installed by
  `install_validation_handler` so main app and bare-router app both get
  it): content-length pre-check + streaming chunk count with abort
  past cap, before FastAPI/pydantic parse. Caps: demo 16 KB, login
  4 KB, simulate 16 KB, upload/scan-base64 8 MB, default 1 MB → 413
  with UNASSESSED body.
- Demo total-name cap 24 (was 20+20+20=60), mirrored in web route.
- Legacy field caps: simulate ≤20 drugs × ≤80 chars, check-drug name
  ≤80, login username ≤128/password ≤256, base64 ≤7,000,000 chars and
  decoded ≤5 MB (413), upload read capped at 6 MB+1 (never unbounded
  `file.read()`), `raw_text` ≤200,000 chars (413).
- Web route: request body stream-capped at 16 KB before buffering
  (`readBodyCapped`, cancels past cap); backend response stream-capped
  at 1 MB (no unbounded `res.json()`); client rejects declared
  response length >1 MB.

Tests: 20 KB demo body → 413; 25 total names → 422; 21-drug simulate
→ 422; 8.1 MB upload → 413.

## P1-4 Auth deploy-unsafe — GATED + rate-limit + timing

Patient scoping was assessed and is **not feasible without breaking
tests/workflow**: ramesh token legitimately lists the cohort, reads
PT_STABLE_004 alerts, extracts PT_CLINICAL_006 (existing tests assert
all three). Chosen safest gate keeping v2 demo + tests green:

- `LADIP_ENABLE_LEGACY_DEMO_AUTH` (`src/config.py`): default enabled
  for LOCAL demo only, documented in code as a **deploy blocker** —
  any public deploy MUST set `=false`, which 503s login, auth/me, all
  patient routes, ingestion, and simulate, while `/health` and
  `POST /api/v1/demo/evaluate` stay up. Test
  `test_legacy_auth_flag_disables_legacy_keeps_v2` proves both halves.
  README note still owed by README owner (README not in owned files).
- Login rate limit: 10 failures per (IP, username) / 5 min → 429;
  success clears. Test drives 11 failures → 401×10 then 429.
- Timing equalisation: unknown user runs dummy PBKDF2-HMAC-SHA256 at
  the same 200k iterations before 401. Measured: unknown
  [218, 184, 182] ms vs wrong-password [176, 190, 225] ms (was
  ~5 ms vs ~190 ms).

## P1-5b/c Engine env + degraded prominence — FIXED

- `DDInterStore()` default path now honours `LADIP_DDINTER_DB`, else
  `DATA_DIR/ddinter.db` (replicating `src.config` DATA_DIR rules), so
  engine and health always read the same file. Tests for both env vars.
- Degraded demo is prominent: top-level `degraded: true`,
  `evidence_status: "DEGRADED_DDINTER_UNAVAILABLE"`,
  `degraded_warning`, and `provenance.degraded/ddinter_available=false`
  whenever DDInter is unavailable or the fallback ran; full-evidence
  responses carry `degraded:false`/`evidence_status:"FULL"`. Web gate
  rejects `ddinter_available:false` without the degraded badge
  (Node probe: missing badge=false, badged=true). Test with
  env-pointed absent DB: degraded badge present, grouped cards still
  ACTION_REQUIRED (degraded never masks action).

## P1-5d Build script --offline — FIXED

`scripts/build_ddinter_db.py`: `--offline` on cache miss raises an
honest `FileNotFoundError` ("refusing to download") with zero network
attempts; `--codes` with no valid code errors before touching the DB;
empty build (no provenance/no pairs) exits without replacing the DB;
build is atomic (temp DB + `os.replace` only after complete success).
Tests: offline cache miss → nonzero exit, no DB created; invalid codes
→ sentinel DB byte-identical.

## Tests

- `tests/test_ddinter.py tests/test_api_v2.py`: **43 passed**.
- Full suite: **150 passed**, 1 pre-existing Starlette/httpx warning.
- `py_compile` clean on all owned Python files.
- Web TS: no `web/node_modules`, so no tsc/build (still owed, as in
  reaudit); `demo-client.ts` executed under Node 24 type-stripping
  with the consistency probe above. `route.ts` reviewed by inspection
  (imports next/server, not Node-runnable standalone).

## Not in scope / still owed by others

- README fixes (P1-5a dev requirements, latency paragraph, legacy-auth
  deploy-blocker note) — README not owned here.
- P1-6 clean-venv install + `pip check` on a normal disk.
- P2s beyond the store URI fix (422 field-name echo, db_path in demo
  provenance, DATA_DIR containment, LIKE wildcards, stats cache keys,
  web lab-alias/seam items) — untouched except where they overlapped
  assigned P1s.
- Public deploy remains NO-GO until `LADIP_ENABLE_LEGACY_DEMO_AUTH=false`
  is set in the deploy environment (and P1-6 is discharged).
