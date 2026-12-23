# Agent A — Backend & Schema Audit (LADIP Avishkaar v2.0)

**Mode:** read-only audit of `~/workspace/ladip-audit`; no clone file edited, nothing downloaded/installed/pushed/deployed. Tests were **not executed in the clone** because import/test paths create/write DBs and patient JSON (see §7) — so the plan's "1 failing test" is unverified by this audit.
**Plan audited:** `~/workspace/user/files/LADIP_Avishkaar_S4_Winning_Master_Plan_0_ty7b.md` (164 lines).
**Clone state:** branch `main...origin/main`, origin `https://github.com/builtbyMani/ladip` (primary repo claim **confirmed**), 16 modified files + 2 untracked (`scripts/build_real_signal_db.py`, `src/auth.py`). This is a dirty working tree — the overnight build must start from a fresh local copy/branch decision by parent, never by silently overwriting these uncommitted changes.

---

## 1. Executive verdict

The backend is a working FastAPI shell around a **16-row signal table**, not the plan's 3-tier engine. Almost everything in Manikanta Block 1/2 is greenfield:

| Plan component | Exists? | Evidence |
|---|---|---|
| FastAPI app, health, auth, patient CRUD-ish, check-drug, simulate, scan/extract | ✅ | `backend/main.py` (11 lines, re-exports `src.api:app`), `src/api.py` (815 lines) |
| DDInter 2.0 (~302k) SQLite | ❌ absent | no file, no code, no reference anywhere in backend/src/tests/scripts |
| `indian_fdc_map.json` / FDC decomposition | ❌ absent | normalizer maps each brand to **one** generic (see §4) |
| INN↔USAN + ATC normalizer | ⚠️ partial | only paracetamol→acetaminophen; no ATC field at all |
| Lab-gated attenuation / organ drift (eGFR/INR/K+) | ❌ absent | labs stored as untyped dicts, never read by any engine |
| Mechanistic triad rules | ❌ absent | one hard-coded explanation string for lisinopril+furosemide+naproxen |
| WHO Ω-shrinkage (8-cell) | ❌ absent | no omega code; schema cannot support it (§2) |
| `UNASSESSED`/`NOT_ASSESSED` state | ❌ absent | unknown ⇒ `LOW_RISK_COMPATIBLE` (the exact trap plan §3 bans) |
| Hidden-salt duplication detector | ❌ absent | impossible while FDCs collapse to one salt |
| 30-case benchmark runner/results | ❌ absent | no benchmark files |
| Ramesh Rao demo patient | ❌ absent | existing "Ramesh Sharma" is a different, bleeding case (§5) |
| Zero-login demo route | ❌ | all patient endpoints require Bearer auth; only `/`, health, login, `/simulate` are public |
| Deploy config (Render/Railway/Fly/Docker/Procfile) | ❌ absent | none in repo root |

**Bottom line for parent:** Block 1 is not "download & index" — it is "obtain DDInter under its licence/terms, design schema, build importer, build FDC layer, build delta/lab/triad engine, add a public demo contract, and rewrite the safety semantics of check-drug/simulate." The plan's 60+75+90-minute estimates are optimistic; sequence and checkpoints in §8 de-risk the demo path first.

---

## 2. FAERS databases — independent verification

### 2.1 Identity (parent finding confirmed, with a crucial nuance)

```
md5    data/faers.db       4d3ee8a5b10e577706ca899241d21ec1
md5    data/faers_real.db  4d3ee8a5b10e577706ca899241d21ec1   ← byte-identical, 65,536 bytes each
sha256 both                19a7a797bcefbca76a34f16b1617e9872c3cb17bef023b94c464ed56075e14e3
md5    HEAD:data/faers.db  33adc956a89a0f1918090efca6fcaf5a   = data/faers.db.bak-benchmark (57,344 bytes)
```

So in the **dirty working tree**, `faers.db` has already been overwritten with a copy of `faers_real.db` (git shows `data/faers.db` modified, 57,344 → 65,536 bytes). The **committed** `faers.db` is the hand-typed benchmark (identical to `.bak-benchmark`).

**Plan contradiction #1:** Plan §3/§5 says "delete hand-typed 16-row `data/faers.db`; ship real `faers_real.db`." In the current tree both files contain the *same* 16 rows, and those rows carry openFDA provenance (below) — they are not the hand-typed values. The hand-typed values live in (a) git HEAD's `faers.db`, (b) `data/faers.db.bak-benchmark`, and (c) `scripts/build_signal_db.py:BENCHMARK_SIGNALS` (explicit `a/b/c/d` literals, e.g. warfarin+aspirin+ibuprofen a=184). Deleting `data/faers.db` alone would **break the app**: `src/config.py:19 DB_PATH = DATA_DIR / "faers.db"` is the only DB the API/matcher/checker open; nothing references `faers_real.db` at runtime. And `faers_real.db` is **gitignored + untracked** (`.gitignore`: "ETL build artifacts: data/faers_real.db"), so it will not deploy from the repo as-is. Correct Block-1 action: decide one canonical runtime DB path (env-configurable), commit-or-build it deterministically, and remove the invented seed path (`build_signal_db.py` literals + `.bak-benchmark`) from the shipped tree — not just delete one filename.

### 2.2 Schema and contents (both files)

Tables: `cases`, `case_drugs`, `case_reactions`, `interaction_signals`, `signal_provenance` (+ indexes on combo/tier/case). Counts:

| Table | Rows |
|---|---|
| `cases` / `case_drugs` / `case_reactions` | **0 / 0 / 0** |
| `interaction_signals` | **16** (12 pairs, 4 triples; 4 rows with `case_count=0`) |
| `signal_provenance` | 16 |

`interaction_signals(drug_combo TEXT pipe-joined sorted, combo_size, adverse_event, case_count, prr, prr_ci_lower/upper, ror, chi_squared, ic, severity_tier, signal_strength)`, PK `(drug_combo, adverse_event)`. **No `a,b,c,d` columns, no ROR CI, no IC-lower, no p-value, no Evans flag, no query/provenance columns in the signal row itself.**

`signal_provenance(drug_combo, adverse_event, source, query_date, faers_total_reports, combo_reports, reaction_reports, matched_pt_term, notes)`: all 16 rows say source `openFDA drug/event API (api.fda.gov)`, query_date `2026-09-30`, N=20,692,690. `scripts/build_real_signal_db.py` (untracked) explains the derivation: `a`=case_count, `a+b`=combo_reports, `a+c`=reaction_reports, `d=N-a-b-c`, stats via `DisproportionalityEngine`. So the pairwise/combo-vs-reaction 2×2 is *reconstructable* from provenance+case_count, but:

- **Plan contradiction #2:** there is no case-level data (0 cases) and no 8-cell `n000…n111` for any drug–drug–event triple. True Norén Ω-shrinkage cannot be computed or verified from this DB; it needs 8 fresh openFDA counts per triad (plan already anticipates pre-caching — that is net-new ETL + a new table, §8).
- Coverage is only the 16 legacy benchmark combos (warfarin/aspirin/ibuprofen, simvastatin/amiodarone/amlodipine, methotrexate/TMP-SMX/naproxen, clopidogrel/omeprazole, furosemide/lisinopril/naproxen, amiodarone/ciprofloxacin, lisinopril/metformin, atorvastatin/metformin + sub-pairs). **None** of the demo's key pairs exist: no telmisartan, HCTZ, glimepiride, aceclofenac, paracetamol, digoxin+amiodarone. FAERS tier therefore contributes **zero** evidence to the Ramesh demo as-is; DDInter + triad/lab rules must carry it, with FAERS shown only as class-level corroboration if/when pre-cached.
- 4 rows are zero-case with absurd stored RORs from the Haldane correction (e.g. `amiodarone|amlodipine|simvastatin` a=0, PRR 0.0, **ROR 37,316.75**; `methotrexate|naproxen|trimethoprim-sulfamethoxazole` ROR 1,532,790.93). Any UI/API surfacing ROR for a=0 rows is a credibility landmine; engine fix required (§3).
- Negative-control trap: `lisinopril|metformin` (GI hemorrhage) has a=544, PRR 2.03, χ² 282 — i.e. it *passes* Evans on real FAERS for that event. The plan's benchmark expects Metformin+Lisinopril at eGFR 80 to "stay clean." That cleanliness must come from DDInter severity + lab gating, **not** from FAERS; if the demo/benchmark naively unions FAERS signals, the negative control fires. Define tier precedence explicitly (§6).

### 2.3 Runtime DB behaviour

`src/faers/bulk_loader.py:FAERSDatabase.__init__` calls `init_db()` (CREATE IF NOT EXISTS) on every instantiation — importing `src.api` writes to the DB file; a missing DB silently becomes an empty-schema DB (health then reports 0 signals but still `"healthy"`). `query_signals` does exact pipe-key match only; `search_signals_by_any_drugs` uses `LIKE %drug%` (substring false positives, e.g. "aspirin" inside other tokens) and is not used by the API. No read-only mode, no WAL, new connection per query (fine at demo scale).

---

## 3. Statistics engine (`src/analysis/disproportionality.py`, 173 lines)

Exists and is broadly the plan's "keep" item: PRR + CI, ROR + CI, χ² with Yates, IC (smoothed), Evans (PRR≥2, χ²≥4, a≥3 from `src/config.py` env), strength bands. Caveats to fix/flag before claiming "verified":

1. **Zero-cell ROR explosion** (above): when `a=0`, PRR is forced 0 but ROR still gets Haldane-corrected into five/six figures. Fix: if `a==0`, return ROR 0/None + `signal_strength=NONE`, and never persist/display it.
2. `evaluate_synergy` is the plan-banned uncalibrated synergy ratio (combo PRR / max sub-PRR ≥1.4). Plan §3: delete. It is only used by its own test — safe to remove/replace with Ω + triad rules.
3. IC formula is a home-grown smoothing, not BCPNN posterior IC₀₂₅; label honestly as "IC (smoothed)" or drop from demo claims. Ω₀₂₅ needs its own implementation + unit tests against published worked examples.
4. Rounding to 2dp in the engine loses precision for downstream thresholds; keep full precision internally, round at presentation.

`src/analysis/signal_matcher.py`: enumerates combos k=2..4 of normalized meds, exact-matches the 16-row table, suppresses by (i) Evans-fail + asymptomatic, (ii) **stable ≥6 months + asymptomatic + non-CRITICAL** — precisely the blind time-based suppression plan §3 bans. No lab input, no NTI never-silence list, no delta-vs-baseline concept. `alert_priority_score` (0–100 composite) is the plan-banned priority score; README even advertises "98.5/100". Both must be removed from the demo contract (keep internal sort key if needed, don't expose/claim it).

`src/analysis/temporal.py` = DTAS (plan: remove invented DTAS); `src/analysis/naranjo.py` auto-scores from timeline (plan: optional PvPI checklist only, not auto-inflated). Both are wired into `/alerts` and tests; removing them from the demo path is required, deleting modules is optional if legacy routes keep them clearly labelled — but plan says remove, and Slide 6 honesty favours removal from API responses.

`src/safety/drug_checker.py`: pairwise+triple exact-match against 16 rows + allergy cross-reactivity + age/condition heuristics. Fatal semantics: no signal ⇒ `LOW_RISK_COMPATIBLE` + "COMPATIBLE: No known…" — silent-zero false safety for FakeDrugX, Zerodol-P, everything. Also directive text ("CONTRAINDICATED: Do NOT initiate…"). Must gain `UNASSESSED` (unknown salt/combo), `ASSESSED_NO_SIGNAL` (known salts, DDInter checked, nothing found — still not "safe"), and clinician action-card wording.

`src/explanations/pharmacology.py`: 7 hard-coded rules with directive recommendations ("Discontinue Ibuprofen immediately…"); otherwise, **if `GEMINI_API_KEY` is set, sends drug combo + event to Gemini**; else generic template. `src/patient/report_parser.py` likewise sends report text/images to Gemini when keyed. **Plan contradiction #3:** "zero PHI to external LLMs" is false for existing scan/alert paths in a keyed deployment. Demo endpoint must bypass explainer/parser entirely (deterministic cards), and deployment must either unset the key for demo or gate LLM paths behind explicit non-demo use. Also `google-generativeai` + `gemini-1.5-flash` naming should be re-verified at build time (not audited online here).

---

## 4. Normalization (`src/normalization/rxnorm.py`, 887 lines)

`KNOWN_DRUG_MAP`: brand → **single** `{generic, medicinal_name, default_dose, indication, rxcui, class}`. Confirmed plan §3 breakage, verbatim:

- `acitrom → generic "warfarin"` (medicinal_name says Acenocoumarol; RxCUI is warfarin's 11289)
- `voveran → "ibuprofen"` (label: Diclofenac), `zerodol → "ibuprofen"` (label: Aceclofenac), `meftal → "ibuprofen"` (label: Mefenamic Acid) — all share ibuprofen RxCUI 5640
- `combiflam → "ibuprofen"` only (paracetamol 325 dropped ⇒ duplication detector impossible)
- `glycomet → "metformin"` only (glimepiride dropped), `telma → "telmisartan"` only (HCTZ dropped), `ecosprin → "aspirin"` (no Ecosprin-AV/atorvastatin variant), `dolo → "acetaminophen"` ✅ (the one correct INN↔USAN bridge)
- No entries for the actual demo strings `Telma-H`, `Glycomet-GP 1`, `Zerodol-P`, `Dolo-650`, `Meftal-Spas`, `Shelcal-500`: `clean_name` strips digits and keeps hyphens, so `Telma-H→"telma-h"`, `Glycomet-GP 1→"glycomet-gp"`, `Zerodol-P→"zerodol-p"` — none in map, subword check also fails (`"telma-h"` is one token) ⇒ falls through to **live RxNorm API** (2 requests, 4s timeout each) then to cleaned-token fallback. Consequences: demo latency/network dependence, non-determinism, and normalized names that match nothing in any DB.
- Unknown drug (FakeDrugX) ⇒ RxNorm approximateTerm may return *some* candidate (fuzzy!) and silently rename it — the opposite of `UNASSESSED`. Demo/sandbox path must be **offline, exact/fuzzy-local only, with explicit unmapped state**; RxNorm live lookup must be opt-in and never in the timed demo path.
- `Medication.__post_init__` auto-normalizes via this map, and `PatientStore.merge_records` dedupes by single normalized name — FDC salts would collide/overwrite. New FDC layer must sit *above* Medication (brand → list of salts with doses/classes), not shoehorned into `normalized_name`.

---

## 5. API + auth surface (`src/api.py`, `src/auth.py`, `backend/main.py`)

Routes (all duplicated under `/api/v1/...` and `/api/...`): `GET /`, favicons, `GET health`, `POST auth/login`, `GET auth/me`, `GET patients`, `GET patients/{id}`, `GET patients/{id}/schedule`, `GET patients/{id}/alerts|analysis`, `POST patients/{id}/check-drug`, `POST simulate` (**public**), `POST patients/extract-timeline`, `POST patients/{id}/scan-report`, `POST patients/{id}/scan-base64|scan`.

- **Health:** plan Block 3 says verify `/health`; actual path is `/api/v1/health` (alias `/api/health`). Add `/health` alias. Health returns FAERS stats only — must add ddinter/faers/demo-engine readiness + row counts + versions, and fail (503/degraded) if DDInter missing/empty instead of always `"healthy"`.
- **Auth:** `src/auth.py` (untracked, 244 lines) is demo-grade but sound mechanism: PBKDF2-HMAC-SHA256 (200k iters) hashes in `data/auth.db` (gitignored), HMAC-signed 12h tokens, `LADIP_AUTH_SECRET` env or ephemeral secret (sessions die on restart — deployment must set it). 5 public demo accounts seeded at import (`init_auth_db()` in `src/api.py`); passwords are in source by design. Any valid token can read **all** patients (no per-patient RBAC — acknowledged in code). For Avishkaar: keep auth on patient endpoints; add a **separate public, read-only, synthetic-only demo endpoint** (§6). Do not "strip the login wall" by unauthenticating patient data.
- **Existing Ramesh ≠ demo Ramesh:** auth `ramesh` → `PT_BLEED_001` "Ramesh Sharma", 68M, warfarin+aspirin+ibuprofen, active GI bleed, INR 3.8. Plan hero is "Ramesh Rao, 68M, Ward 4B discharge", Telma-H+Glycomet-GP 1+Atorva 20+Ecosprin 75, eGFR 62, stable. Reusing PT_BLEED_001 or the `ramesh` login for the hero demo would contradict the pitch and break tests expecting the bleed case. Create a distinct synthetic demo case (e.g. `DEMO_RAMESH_RAO`) served by the demo endpoint, not by mutating the cohort.
- **CORS:** `allow_origins=["*"]` with `allow_credentials=True` — invalid/unsafe combination for credentialed browser calls; restrict to the Vercel origin(s) + localhost for demo deploy.
- **Import side effects:** importing `src.api` creates dirs (`src/config.py` mkdirs), opens/creates FAERS DB, seeds auth DB, constructs Gemini clients if keyed. Cold-start + read-only-filesystem deploys can fail; move init to startup/lifespan with clear errors, and make demo engine load lazily/read-only.
- **Error contract:** custom handler returns `{status, code, detail, path}` for API 404s; validation errors are FastAPI default 422. Demo contract should use one documented error shape (§6).
- `backend/main.py` is only a re-export; `uvicorn backend.main:app` is the deploy entrypoint. No `__main__` port-from-env handling — cloud deploy needs `$PORT` support (Block 3).

### requirements.txt (16 lines)

`fastapi, uvicorn, streamlit, pandas, numpy, scipy, statsmodels, requests, pytesseract, Pillow, pymupdf, google-generativeai, plotly, python-dotenv, pytest, pydantic` — all `>=` floors, no upper pins/lockfile.

- **Missing `python-multipart`** — required by `UploadFile/File/Form` routes; plan Block 1 correctly flags it. Without it those routes fail at runtime in a clean venv.
- **Missing `httpx`** — required by Starlette/FastAPI `TestClient` used across `tests/test_api.py`; clean-venv test run will fail collection. (Verify at build; add to a dev/test requirements split.)
- Heavy/unused for API deploy: `streamlit+pandas+plotly` (only `src/app.py`), `statsmodels`/`numpy` (no imports found in backend/src/tests/scripts), `pytest` in prod requirements. Split `requirements.txt` (API runtime) vs `requirements-dev.txt` vs optional Streamlit; smaller image = faster cold start (plan's anti-sleep goal).
- `pytesseract` is only a wrapper — needs system `tesseract` binary; OCR will silently degrade on cloud images without it (another reason strip chips are primary, OCR secondary).
- No broken `LADIP_*.pptx` symlinks exist in this clone (plan Block 1 item is already moot here; check the real repo/other machines before claiming the fix).

---

## 6. Required demo API contract (Manikanta-owned, frontend-consumable)

One deterministic, offline, public, synthetic-only endpoint; existing authed endpoints unchanged except safety semantics. Suggested contract (parent/frontend to lock field names once):

`POST /api/v1/demo/evaluate` (alias `/api/demo/evaluate`), no auth, no PHI, no external calls (no RxNorm/openFDA/Gemini), target p95 < 50ms local (DDInter lookup <15ms is a sub-budget, not whole-request).

Request:
```json
{
  "case_id": "ramesh_rao_68m",
  "baseline_brands": ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"],
  "added_brands": ["Zerodol-P"],
  "labs": {"egfr_ml_min_1_73": 62, "inr": null, "potassium_mmol_l": null, "age_years": 68},
  "baseline_stable_months": 8
}
```
Sandbox variant: `{"drugs": ["Digoxin", "Amiodarone"], "labs": {...}}` and `{"drugs": ["FakeDrugX", "Telma-H"]}` (plan Go/No-Go also uses `ZylopheneX` — support any unmapped string identically).

Response must contain, at minimum:
- `resolved_brands[]`: input → salts `[{inn, usan, atc, dose_mg, class}]`, `mapping_status: MAPPED|UNMAPPED`; unmapped brands listed in `unassessed[]` with banner text `UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)`.
- `salts[]` deduplicated with cumulative dose per salt (paracetamol duplication: Zerodol-P 325 + Dolo-650 650 ⇒ duplication card with total mg and cap guidance).
- `static_alerts[]` (all DDInter pairs among current salts, severity, mechanism/management, source) + `static_alert_count`.
- `delta_alerts[]` / `action_cards[]`: only new-or-worsened vs baseline and lab-drift cards, grouped by mechanism (Triple Whammy = one card, GI bleed = one card) so Zerodol-P/Combiflam yields **exactly the 2 plan cards**, each `{id, title, severity, mechanism, safer_alternative_or_cap, lab_to_order, provenance[]}` where provenance entries are typed: `DDINTER_2_0 | MECHANISTIC_CLASS_RULE | OPENFDA_CLASS_CORROBORATION | LAB_RULE`, with counts/timestamps when FAERS-derived. Combiflam variant adds cardioprotection-block wording inside the GI-bleed card (plan), not a surprise third card unless parent decides otherwise.
- `collapsed_baseline[]` + `collapsed_count` + `attenuation_rationale` (lab-gated; NTI drugs Acitrom/MTX/Digoxin/Lithium never collapsed — enforce in engine, assert in tests).
- `lab_alerts[]`: eGFR 62→26 with zero added drugs ⇒ Metformin RED contraindication card + HCTZ reduced-efficacy warning; thresholds explicit (`egfr < 30`), boundary behaviour documented/tested (30.0 exactly).
- `coverage`: `{assessed_pairs, unassessed_pairs, ddinter_version/rows, faers_provenance_date}` and overall `status: ACTION_REQUIRED|NO_NEW_ALERTS_ASSESSED|UNASSESSED` — **never** `LOW_RISK_COMPATIBLE`/`SAFE` for unknown or merely-unfound combos. Digoxin+Amiodarone ⇒ DDInter Major card; FakeDrugX ⇒ `UNASSESSED` even if the other drug is known.
- `disclaimer` string in every response; `engine_version`, `evaluated_in_ms`.
- Baseline expectation to verify, not hard-code: 4 brands → 6 salts → 15 pairs; plan claims 7 static low/moderate alerts → 0 delta at eGFR 62. **Plan contradiction risk #4:** the true DDInter count for those 15 pairs is unknown until DDInter is loaded. Engine must compute it; if it isn't 7 (or if any baseline pair is Major), parent/Manasa must adjust pitch numbers — never fabricate/filter to hit 7. Same for "exactly 2 cards": grouping rules must be principled (by mechanism+action), with suppressed/merged pair alerts still visible in `static_alerts[]` for audit.

Also: `GET /health` + `/api/v1/health` extended as in §5; `POST /simulate` either upgraded to the same semantics (UNASSESSED, FDC-aware) or deprecated in favour of demo/evaluate so judges can't hit the old silent-zero path.

---

## 7. Tests — current state and required plan

Current: **35 test functions** (`test_api.py` 25, `test_disproportionality.py` 4, `test_signal_matcher.py` 2, `test_temporal.py` 4) — count matches plan's "35/35", but:

- Plan's "1 failing test" is **unverified** (not run here; running in-clone would mutate `data/patients/*.json`, auth/FAERS DBs, caches — several tests write/delete patient files and log in at import time, `tests/test_api.py:6-14`). First build step: run in the fresh local repo copy, record exact failures, then fix.
- Tests encode banned behaviour: DTAS (`test_dtas_*`), auto-Naranjo ≥5 with 10 questions, `alert_priority_score ≥ 80`, 6-month suppression, Streamlit/UI string-and-colour compliance. Removing DTAS/Naranjo/priority/suppression per plan **will** break these — update/replace them deliberately; new total will not be 35, so README/deck badge must state the real new count (plan's fixed "35/35" becomes stale the moment demo tests are added).
- No tests for: FDC decomposition, duplication, lab drift, triads, UNASSESSED, DDInter lookup, Ω, benchmark, demo endpoint, authz boundaries of demo route, offline determinism.

Required test plan (Block 2, Manikanta):
1. **Unit:** normalizer/FDC (Telma-H→2 salts, Glycomet-GP 1→2, Zerodol-P→aceclofenac+paracetamol, Combiflam→ibuprofen+paracetamol, Dolo-650, Acitrom→acenocoumarol≠warfarin, Voveran→diclofenac, Meftal-Spas→mefenamic+dicyclomine); duplication totals; disproportionality incl. a=0 ROR fix + Evans boundaries; Ω-shrinkage vs published example + Ω₀₂₅ sign cases; lab rules at eGFR 62/30/29.9/26; NTI never-silence; triad rules (Triple Whammy/Bleed/Serotonin/Dual QT) positive+negative.
2. **Contract/API:** demo scenarios exactly as §6 (baseline, +Zerodol-P, +Combiflam, +Dolo-650, eGFR 62→26 zero-new-drugs, Digoxin+Amiodarone Major, FakeDrugX/ZylopheneX UNASSESSED, Metformin+Lisinopril eGFR 80 clean-as-assessed); no-auth access to demo, auth still required for patients; disclaimer present; no `LOW_RISK_COMPATIBLE` anywhere in demo responses; response-time assertion (generous CI bound, e.g. <500ms, with local p95 measured separately for the <15ms lookup claim).
3. **Data:** DDInter importer on a fixture CSV (dedup directed pairs, severity mapping, index exists, row-count/provenance recorded); FAERS provenance reconstruction check; benchmark runner over Manasa's `benchmark_30_cases.json` → `benchmark_results.json` with 0 missed Major + 10/10 negative controls as *computed* outputs.
4. **Isolation:** tmp DBs/patient dirs via env/fixtures; no test writes into repo `data/`; no network (block/monkeypatch requests + Gemini) so suite is deterministic offline.
5. **Smoke (Block 3):** clean-venv install from split requirements, `uvicorn backend.main:app` boot, `/health` 200 with component counts, demo curls for all §6 scenarios, phone-over-4G check owned by deploy step.

---

## 8. Exact Manikanta Block 1 / Block 2 file-level plan (no deviation; gaps flagged)

### Block 1 (tonight) — DB core + repo hygiene
1. **Schema decision first (30 min):** inspect DDInter 2.0 download format/licence/attribution terms *before* promising 302k rows (plan assumes CSVs; unverified here, no download in this audit). Define `data/ddinter.db`: `ddi_pairs(drug_a_norm, drug_b_norm, severity, mechanism, management, source_ref)` with sorted-pair PK + index, `ddinter_meta(version, downloaded_at, row_count, licence_note)`. Define canonical FAERS path + env override in `src/config.py` (`LADIP_FAERS_DB`, `LADIP_DDINTER_DB`); stop runtime dependence on gitignored `faers_real.db` (either commit the 64KB DB with provenance or build it in deploy from script+cache — parent decision; committing is demo-safer).
2. **New:** `scripts/build_ddinter_db.py` (import, normalize INN/USAN, dedup, index, print row/severity counts, fail loudly on schema drift). **New:** `src/ddinter/__init__.py`, `src/ddinter/store.py` (read-only sqlite URI, pair lookup, batch pairs for ≤15–28 pairs in one query).
3. **Fix:** `src/analysis/disproportionality.py` a=0 ROR; remove `evaluate_synergy` (+ its test) per plan. **Quarantine:** `scripts/build_signal_db.py` hand-typed literals + `data/faers.db.bak-benchmark` out of shipped tree; keep `build_real_signal_db.py` as the only FAERS builder, extended later for Ω pre-cache table `omega_triads(...)` with 8 cells + query timestamp + Ω/Ω₀₂₅.
4. **Fix:** `requirements.txt` add `python-multipart`; split dev (`pytest`, `httpx`) and Streamlit extras; pin upper bounds or add lockfile. Verify clean venv boot + `/api/v1/health`.
5. **Checkpoint #1 gate:** Digoxin+Amiodarone returns DDInter Major via store lookup; FakeDrugX returns UNMAPPED/UNASSESSED from the new resolver stub — *not* via old `/simulate` (which would silently return 0 signals = false-safe).

### Block 2 (morning) — engine + benchmark
6. **New:** `src/normalization/fdc.py` consuming Manasa's `indian_fdc_map.json` (brand→salts[{inn,usan,atc,dose,class}], AYUSH entries flagged as such); exact + local fuzzy match only; unmapped ⇒ UNASSESSED. Patch `src/normalization/rxnorm.py` wrong generics (acitrom/voveran/zerodol/meftal) or bypass it in demo path entirely — bypass is safer; legacy routes keep working.
7. **New:** `src/engine/` (or `src/safety/` extension): `delta.py` (static vs delta, lab-gated attenuation, NTI never-silence), `lab_rules.py` (eGFR/INR/K+/age), `triads.py` (Triple Whammy/Bleed/Serotonin/Dual QT class rules), `cards.py` (3-part clinician action cards + disclaimer), `evaluate.py` orchestrating §6 contract. Remove DTAS/auto-Naranjo/priority/directive text from demo responses; legacy `/alerts` either updated or clearly legacy.
8. **API:** add `POST /api/v1/demo/evaluate` + `GET /health` alias + extended health in `src/api.py`; restrict CORS; ensure demo path makes zero external calls. Upgrade or deprecate `/simulate` semantics.
9. **Benchmark:** `scripts/benchmark_30_cases.py` reading Manasa's JSON, writing `benchmark_results.json` (per-case static/delta/missed-Major/negative-control verdicts + summary). Numbers for Slide 7 come only from this file.
10. **Tests:** §7 suite; fix the (to-be-confirmed) failing legacy test; update banned-behaviour tests; report exact new pass count.
11. **Checkpoint #2 gate:** all §6 scenarios green via TestClient + curl; baseline static count computed and reported to parent/Manasa even if ≠7.

### Risks / open decisions for parent
- DDInter access/licence/format and true baseline alert count (unknown until loaded) — biggest schedule + pitch-number risk.
- Ω pre-cache needs 8 openFDA queries × 10 triads with rate limits (client throttles 1.5s/keyless, 0.25s/keyed; cache exists in `data/openfda_cache/`) — feasible, but class-level queries for aceclofenac/acenocoumarol need ATC-class proxy definitions locked with Manasa; never present class corroboration as exact-pair FAERS.
- Dirty clone: 16 modified + 2 untracked files include the auth system and real-DB builder the plan depends on; fresh local repo must include them deliberately (parent said local-only, no push — noted).
- Deployment (Block 3, out of this audit's scope): no deploy config, `$PORT`, CORS, `LADIP_AUTH_SECRET`, DB shipping, and Gemini-key policy all need explicit setup; free-tier sleep remains a demo risk mitigated only by frontend failover + localhost + video per plan.

---

## 9. Plan claims contradicted by code/data (summary)

1. "`faers_real.db` real vs `faers.db` invented 16-row" — currently byte-identical; invented values are in HEAD/`build_signal_db.py`/`.bak-benchmark`; runtime only opens `faers.db`; `faers_real.db` gitignored/untracked.
2. "Verified PRR/ROR/χ²-Yates/Evans" — engine exists but a=0 RORs are absurd in stored data; IC is non-standard smoothing; no Ω at all; 0 cases ⇒ nothing recomputable from DB alone.
3. Baseline "7 static alerts → 0 delta" and "exactly 2 red cards" — uncomputed claims until DDInter+FDC+grouping exist; must be measured, not hard-coded.
4. "Zero PHI to external LLMs" — false in keyed deployments for existing explainer/parser paths.
5. "Fix 1 failing test, 35/35" — failure unverified; 35 is current count, will change when plan-mandated removals/additions land.
6. "Delete broken `LADIP_*.pptx` symlinks" — none in this clone.
7. "`/health` 200" — path doesn't exist yet (`/api/v1/health` does).
8. Ramesh hero case, DDInter, FDC map, lab/triad/UNASSESSED engines, benchmark, deploy config — all absent, not partial.
