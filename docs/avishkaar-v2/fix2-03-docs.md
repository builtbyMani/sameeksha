# Fixer G3 — docs/app legacy refresh (fix wave 2)
Repo `~/workspace/ladip-avishkaar-v2` HEAD `d4547fc`, local only.
No commit/push/deploy, no history rewrite. Owned files only:
README.md, docs/avishkaar-v2/{GO_NO_GO,HANDOVER_MANASA,MASTER_PLAN_V2}.md,
src/app.py. (Parallel fixer's `src/ddinter/store.py` change untouched.)

## Changes
- **Stale numbers refreshed everywhere owned:** 137 tests at `d4547fc`
  pre-fix-wave-2 with "re-verify after fix wave, quote actual run";
  engine ~5.1 ms warm (baseline median 2.97, +Zerodol median 5.07/mean
  5.11/p95 5.62, cold ~31 ms not <15); lookup ~0.11–0.36 ms mean.
  Removed 106/106, 31–51 ms, PENDING RE-AUDIT, "no <15 ms engine".
- **GO_NO_GO rewritten to re-audit state:** Manikanta GO locally;
  concurrency P0 (re-audit-02) gate 14 = being fixed, pending
  verification, stage claim blocked; hall NO-GO (Manasa surfaces,
  registration P0-0, FDC map, frozen benchmark, deck/quote/props);
  push NO-GO until history decision.
- **Invented DB history/disk:** README + GO_NO_GO + HANDOVER document
  baseline `a5a02e0` contains `data/faers.db`; squash/filter vs
  accept+document decision required before push (Manikanta's explicit
  call, no rewrite done); delete local `data/faers.db` +
  `data/faers_real.db` before demo so legacy routes 503 UNASSESSED.
- **README fresh clone:** install `requirements-dev.txt` (includes
  requirements + pytest/httpx) — `requirements.txt` alone has no pytest.
- **Benchmark denominators named** in README/GO_NO_GO/HANDOVER: fixture
  4 vs static 11 (never cite) ≠ baseline static 5 ≠ +Zerodol-P static 10.
- **HANDOVER §7 status rendering (exact reaudit-01 copy):** red cards
  first → summary → amber coverage chip; baseline / +Zerodol-P
  (static 10) / eGFR-26 banners verbatim; raw `UNASSESSED_PRESENT`
  enum never headlines; sandbox fake drug is the only UNASSESSED
  headline. Demo labs must include potassium 4.2 for collapse
  (README curl example + HANDOVER API example + GO_NO_GO gate 3).
- **src/app.py legacy gate (mirrors api.py):** `FAERSDatabase` /
  `SignalMatcher` / `DrugSafetyChecker` constructed only if
  `data/faers.db` exists (their defaults would resurrect it); absent →
  UNASSESSED stubs (`query_signals=[]`, `match_patient=[]`, checker
  returns UNASSESSED assessment); quarantine banner always rendered
  (present: hand-seeded warning + delete-before-demo; absent:
  UNASSESSED). Meta/topbar/card copy: Naranjo causality + alert-fatigue
  suppression claims removed → optional clinician checklist /
  collapsed-baseline (expandable, audit-logged); SUPPRESSED badge →
  COLLAPSED — EXPANDABLE; "Stable 2yr Cohort (Suppressed)" renamed.
  Residual `suppress*` hits are internal legacy field names only.

## Verification
- `py_compile src/app.py` OK.
- Absent-DB AppTest (`DATA_DIR=/tmp/g3data`): no exception, UNASSESSED
  banner, safety check UNASSESSED, **`faers.db` NOT created**.
- Present-DB: `test_streamlit_app_headless_workflows` +
  `test_streamlit_mobile_menu_and_404_recovery` — 2 passed.
- Stale-number grep (31–51, 106/106, PENDING RE-AUDIT): clean.
  Banned grep: only legitimate hits (HANDOVER banned-content table,
  "never lab-cleared" copy rule).
- Full suite not re-run (parallel fixers editing); 137 is pre-wave
  count, docs say re-verify after fix wave.
