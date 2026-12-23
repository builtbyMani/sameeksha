# Builder 6/6 — Legacy purge + test hygiene

Repo: `~/workspace/ladip-avishkaar-v2` · Manikanta-only, local only, **no commit made**.
Owned files only edited (9 files, +826/−631). Parallel builders' files untouched.

## Test result (measured, at report time)

- Baseline given: 32 passed, 3 failed.
- Full suite now: **103 passed, 3 failed** (parallel builders added tests during the run).
- `tests/test_api.py`: **27 passed, 1 failed** (palette, non-owned mobile files — below).
- Both Streamlit tests now pass.

## What was purged / changed

### `src/safety/drug_checker.py` (rewritten semantics, same signature)
- Unknown/unmapped drug → `UNASSESSED` + banner
  `UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)`.
- Mapped drug, no legacy signal → `NO_SIGNAL_IN_LEGACY_DB`, explicitly
  "not an assessment of safety / not compatibility". No safe/compatible state exists.
- Directive text removed; recommendations are clinician review/consider/monitor.
- Added `mapping_status` + `disclaimer` fields (defaults, backward compatible).
- NSAID/bleed vulnerability lists expanded (aceclofenac, diclofenac,
  mefenamic acid, acenocoumarol, DOACs).

### `src/analysis/signal_matcher.py`
- Blind 6-month/stable-duration suppression **deleted**.
- Collapse only when: Evans' criteria fail AND no matching symptom AND
  LOW/MODERATE tier AND no NTI/high-alert drug (acenocoumarol, warfarin,
  MTX, digoxin, lithium, phenytoin, carbamazepine, valproate, theophylline,
  levothyroxine, tacrolimus/ciclosporin, aminoglycosides, vancomycin).
  Reason states expandable/audit-logged/re-alerts; legacy field names
  `is_suppressed`/`suppression_reason` kept for API compatibility.
- 0–100 priority score removed from sorting (severity → symptom → cases → PRR).
  `alert_priority_score` is a deprecated shim, always `0.0`, so legacy
  Streamlit/API serialisers do not crash. **Consumers must remove display.**
- Rationale states PRR is a reporting statistic, not incidence/risk.

### `src/analysis/temporal.py`
- DTAS branding/claim removed. Descriptive timing categories + dechallenge
  fact only; summary states "not a causality assessment".
- Unknown dates → `temporal_score=None`; dechallenge no longer inflates score.

### `src/analysis/naranjo.py`
- Auto-inflation removed: `has_literature_reports` / `objective_evidence` /
  `alternative_causes` default `None` → "Do not know", score 0.
  Only explicitly clinician-supplied answers score; timeline-derived answers
  remain flagged `auto_evaluated`.
- Summary: "Naranjo checklist (clinician confirmation required)…";
  added `clinician_confirmation_required=True`, `auto_inflated=False`.
- Explicit-input arithmetic unchanged (standard checklist scoring).

### `src/analysis/severity.py`
- Added `SeverityTier.UNASSESSED`; unrecognised reaction → UNASSESSED
  (was guessed MODERATE). Grey `#6B6B6B` colour.

### `src/explanations/pharmacology.py`
- External LLM/Gemini path **deleted**; deterministic offline overlay only.
  `api_key` accepted for legacy callers and ignored. No PHI leaves process.
- Directive recommendations ("discontinue immediately" etc.) replaced with
  clinician review/consider/monitor wording; lethal/fatal/profound softened.
- Unlisted combo → explicit UNASSESSED mechanism, nothing invented.
- PRR no longer described as risk multiplier. Disclaimer in every response.

### `src/normalization/rxnorm.py`
- Wrong generics fixed: Acitrom→**acenocoumarol** (not warfarin, RxCUI cleared),
  Voveran→**diclofenac**, Zerodol→**aceclofenac**, Meftal→**mefenamic acid**
  (none → ibuprofen). Added aceclofenac/acenocoumarol/diclofenac/mefenamic
  acid/glimepiride/hydrochlorothiazide entries.
- FDC entries declare `ingredients` and "decompose, do not single-salt":
  Zerodol-P, Meftal-Spas, Telma-H, Glycomet-GP (glimepiride+metformin),
  Ecosprin-AV, Shelcal, Combiflam, Sumo, Imol, co-trimoxazole brands,
  Augmentin/Moxikind.
- Live fuzzy RxNorm renaming **deleted**: offline exact/local match only.
  Unknown → `mapping_status=UNMAPPED` + UNASSESSED banner, empty RxCUI.
- `Dolo-650` → acetaminophen (trailing-hyphen clean fix);
  embedded FDC numbers (Glycomet-GP **1**) no longer presented as FDC dose.
- Return dict gains `ingredients` + `mapping_status` (additive, compatible).

### `tests/test_api.py`
- Streamlit form test fixed honestly: input is inside `st.form`, so test now
  sets value + clicks form submit in the same run (root cause of that failure
  after deps were fixed).
- Naranjo/suppression assertions replaced with honest ones: checklist
  total <5 without clinician input, confirmation wording, priority shim 0.0,
  Evans-passing lisinopril+metformin stays active, collapsed reason explicit.
- New tests: unknown drug → UNASSESSED via API; Indian brand mappings;
  pharmacology offline/non-directive/UNASSESSED mechanism. (+3 tests)

### `README.md` (rewritten to v2 truth)
Hook, Team Shouryanga (Manikanta + Manasa), buyer/pricing as hypotheses with
corrected arithmetic (15×₹4,999=₹9.0L; 20% rev-share caps GM at 80%),
3-layer architecture, DDInter CC BY-NC-SA 4.0 caveat + ~160k linked-pair
audit figure with measured-count instruction, FAERS bias + legacy
byte-identical 16-row quarantine, benchmark placeholder (do not quote),
CDSCO "intended/likely Class B, subject to classification, not yet licensed",
NABH "supports documentation… draft for sign-off", local run instructions,
no pre-claimed test count. No invented stats.

## Grep gate (owned files)

`LOW_RISK_COMPATIBLE|DTAS|85.7|92.3|98.5|180K|302k|Localized|PostgreSQL|glibenclamide|Gemini|Discontinue|Do NOT initiate|Stop immediately|Alert Fatigue Suppression`
→ clean except one negative assertion in `tests/test_api.py`
(`assert "Discontinue" not in …`), which is the gate working as intended.

## Remaining failures — exact orchestrator fixes (non-owned files)

1. **Palette** `test_palette_and_mobile_bundle_integrity`: banned `#94A3B8`
   in mobile (11 hits: `mobile/src/components/BklitChart.js:247`,
   `Header.js:445`, `PatientAvatar.js:366`, `screens/LoginScreen.js:150,158,280,299,757`,
   `screens/TodayScheduleScreen.js:420,642,1038`). Not one line — replace with
   approved muted token, e.g.:
   `grep -rl '#94A3B8' mobile/src | xargs sed -i 's/#94A3B8/#6B6B6B/g'`
   (also `web/src/components/HormnIllustrations.tsx:673`, outside test scan).
   I did not edit mobile (not owned) or weaken the test.
2. **`tests/test_signal_matcher.py`** (not owned) encodes banned behaviour:
   - line 28 `assert top_alert.alert_priority_score >= 80.0`
     → `assert top_alert.alert_priority_score == 0.0  # score removed in v2`
   - `test_alert_fatigue_suppression_on_stable_patient`: Evans-passing
     lisinopril+metformin must now stay active. Replace loop assertion with:
     active contains lisinopril+metformin; collapsed alerts all have
     `"Collapsed (expandable" in suppression_reason`.
3. **Legacy consumers still displaying banned concepts** (not owned):
   `src/app.py:1041-1042,1132-1140,1232,1274` priority/DTAS display;
   `src/app.py:1455,1460` LOW_RISK_COMPATIBLE status map (new statuses
   UNASSESSED / NO_SIGNAL_IN_LEGACY_DB fall through to generic label);
   `src/api.py:522,702,770,812` serialises `alert_priority_score`/`priority`
   (0.0 shim — remove fields or keep documented-deprecated).
4. **Dependency coherence** (requirements not owned): Streamlit failures were
   env, not app code — NumPy 1.26 vs pyarrow requiring NumPy 2, plus
   pandas/pyarrow churn. Venv now coherent (numpy 2.5.5, pandas 3.1.2,
   scipy 1.18.1, pyarrow 27) and Streamlit tests pass, but streamlit
   metadata wants `pyarrow<27`. Pin a coherent set in requirements, e.g.
   `numpy>=2.0`, `pandas>=2.2`, `scipy>=1.14`, `pyarrow>=17,<27`,
   and verify clean-venv install.

## Notes / risks

- Legacy checker/matcher still read the quarantined 16-row signal table;
  semantics are now honest, but v2 demo must use DDInter/engine paths.
- `temporal_score` numeric proximity remains as a descriptive legacy field;
  it is not used for ranking/collapse in owned code. Remove display in app.py.
- No commit, no push, no deploy. Original `ladip-audit` untouched by this builder.
