# Sameeksha — Autonomous Agent Orchestration Blueprint (`orchestrate.md`, corrected)

> Formerly LADIP (renamed Sameeksha; this is the only historical-name reference in this document).

**Target Codebase:** Sameeksha v2 (FastAPI + SQLite + Next.js + Offline RapidOCR ONNX)\
**Baseline Commit:** `603d6e5` (`388/388` passing tests — the rename commit; `05a0764` exists earlier in history as the `334`-test strip-scan commit and is **not** the baseline for this build)\
**Integration Result:** 555 passing tests at head d12432c on branch `feat/peak-engine-upgrades` (388 baseline + 87 new: WP1 15, WP2 43, WP3 11, WP4 11, RAAS salt resolution 7; 475 at integration, then +80 audit-fix tests = 555 final)\
**Mission:** Implement four high-impact, hospital-grade upgrades—**(1) Multi-Organ Lab-Drift & Freshness Timers**, **(2) Offline Printed Lab-Slip OCR**, **(3) Discharge Summary PDF Drop**, and **(4) Ward-Hierarchy Escalation Draft**—with **zero regressions, zero hallucinations, and zero cloud PHI egress**.

**Status of this document:** Corrected post-implementation blueprint. Every work package below is marked **IMPLEMENTED** with its endpoint, test file, and test count. Where the original blueprint stated a fact that did not match the codebase, the corrected fact is used here and the deviation is recorded in §8. Clinical thresholds in this document are **clinician-review-pending**: they are deterministic engineering values carried over from / reconciled against the pre-existing engine, not clinician-signed-off clinical guidance.

### Work-package status summary

| WP | Status | Endpoint | Test file | New tests |
|---|---|---|---|---|
| WP1 — Multi-organ lab-drift + freshness | IMPLEMENTED | `POST /api/v1/demo/evaluate` (existing route, extended labs) | `tests/test_lab_drift_multi_organ.py` | 15 |
| WP2 — Offline lab-slip OCR | IMPLEMENTED | `POST /api/v1/demo/scan-lab-slip` | `tests/test_lab_slip_ocr.py` | 43 |
| WP3 — Discharge PDF drop | IMPLEMENTED | `POST /api/v1/demo/parse-discharge-pdf` | `tests/test_discharge_pdf.py` | 11 |
| WP4 — Ward escalation draft | IMPLEMENTED | `POST /api/v1/demo/escalation-draft` | `tests/test_escalation_draft.py` | 11 |
| RAAS salt resolution (WP1 enabler) | IMPLEMENTED | — (salt registry, `src/normalization/fdc.py`) | `tests/test_raas_salt_resolution.py` | 7 |
| **Total** | | | | **87** (388 + 87 = 475 at integration; final after two adversarial audits + fixes: 555 at d12432c) |

---

## 0. System Role & Non-Negotiable Safety Locks (READ FIRST)

You are acting as a **Senior Principal Clinical Systems Engineer**. You must obey every constraint below without exception. If any instruction conflicts with a safety lock, **the safety lock wins**.

1. **ZERO Generative LLMs on Clinical Paths:** Never call OpenAI, Anthropic, Gemini, or any external/local LLM to evaluate drug interactions, parse dosing, or generate clinical verdicts. All logic must be 100% deterministic Python.
2. **ZERO Cloud PHI Egress & Zero Disk Persistence:** Never send images, PDFs, or text to external APIs. Never write uploaded files (`scan-strip`, `scan-lab-slip`, `parse-discharge-pdf`) to permanent disk storage—process strictly in memory or transient OS spool and discard immediately.
3. **ZERO Regression on Baseline (`388/388` at `603d6e5`):** All existing tests and the synthetic 68M discharge case (`Ramesh Rao`: `Telma-H`, `Glycomet-GP 1`, `Atorva 20`, `Ecosprin 75`; `eGFR 62`, `K+ 4.2`) must produce **byte-for-byte identical** core results (exact verified numbers in §6.4: baseline `5` static alerts → `2` collapsed / `3` not collapsed, `0` new cards; `+Zerodol-P` → `10` static alerts → `2` major grouped cards; `eGFR 62 → 26` → `1` grouped lab card / `3` alerts / `1` major; `Volini Gel` via `/evaluate` → `unknown_drug` / `UNASSESSED`, with `TOPICAL_NOT_SYSTEMIC` only via the scan/PDF matcher path).
4. **ZERO Invented Clinical Rules or Citations:** Implement *only* the exact deterministic thresholds and drug classes specified in this document. Do not invent additional drug interactions, fake PubMed IDs, or unverified dosing tables. **Corollary (applied in WP1):** where the codebase already implements a stricter (more sensitive) threshold than this blueprint proposes, the stricter existing threshold wins — never loosen a live safety threshold to match a planning document.
5. **ZERO Server RAM Bloat:** Do **not** load a second OCR model or heavy ML library. Reuse the existing pre-warmed RapidOCR ONNX worker threadpool.
6. **Strict Confirm-Before-Apply:** Neither lab-slip OCR nor discharge-PDF parsing may silently mutate clinical state or auto-evaluate without explicit clinician confirmation (`requires_clinician_confirm: true`).
7. **Strict Non-Directive Output:** Never generate text commanding a patient to start, stop, or alter medication. All outputs are strictly clinician decision-support drafts.

---

## 1. Pre-Flight Discovery & Baseline Lock (MANDATORY BEFORE CODING)

Before modifying or creating any file, execute these exact steps and log the outputs:

```bash
# 1. Create an isolated feature branch (never code directly on main/demo branch)
git status
git checkout -b feat/peak-engine-upgrades

# 2. Verify baseline test suite is 100% green
pytest -q
```

**STOP CONDITION:** If `pytest -q` does not pass 100% (`388 passed` at baseline `603d6e5`, or the current exact count) *before* your edits, **HALT** and report the failing test to the user. Do not proceed on a broken baseline.

**Fresh-clone caveat (verified):** The 388-green baseline depends on gitignored runtime data that a fresh clone does **not** contain — the DDInter store (`data/ddinter.db`, CC BY-NC-SA derived data), the OCR lexicon (`data/ocr_lexicon.db` / raw CSV, licence-unverified local demo data), and legacy/runtime DBs. Without that runtime data present, the suite runs **367 passed / 18 failed / 3 skipped**-equivalent (i.e. not green) for data-absence reasons, not code regressions. Rebuild the stores with the repo's build scripts (`scripts/build_ddinter_db.py`, `scripts/build_ocr_lexicon.py`) or copy the runtime data in before treating a non-green run as a baseline failure. Never commit the gitignored runtime data to make a clone green.

**Inspect these files first to match exact coding style, Pydantic schemas, and helpers** (all paths verified to exist; there is **no** `src/engine.py` — the engine is a package):

* `src/engine/evaluate.py` (core evaluator, lab-drift rules, delta compression) and `src/engine/rules.py` (rule/class definitions)
* `src/api_v2.py` (FastAPI routes, PHI field rejection, CORS/body caps)
* `src/api_ocr.py` & `src/ocr/engine.py` (RapidOCR threadpool, 8 MiB cap, magic-byte validation)
* `src/ocr/matcher.py` (safety-tier gates: `auto_accept`, `verify`, `TOPICAL_NOT_SYSTEMIC`, `UNASSESSED`)
* `src/ocr/lab_parser.py` (WP2 deterministic lab-slip parser), `src/ocr/pdf_parser.py` (WP3 discharge-PDF parser)
* `src/escalation.py` (WP4 escalation-draft builder)
* `src/normalization/fdc.py` (FDC → salt resolution and the known-salts registry)

---

## 2. Work Package 1 (WP1): Multi-Organ Lab-Drift (`K+`, `INR`) & Lab Freshness Timers

**Status: IMPLEMENTED** — endpoint `POST /api/v1/demo/evaluate` (existing route; labs contract extended), tests `tests/test_lab_drift_multi_organ.py` (**15 tests**), plus RAAS salt resolution `tests/test_raas_salt_resolution.py` (**7 tests**).

### Objective

Extend Sameeksha's lab-drift engine beyond `eGFR` so it catches **Hyperkalemia (`K+` drift)**, **Anticoagulant Bleeding (`INR` drift)**, and **Stale Labs on Narrow-Therapeutic-Index (NTI) / Renal-Sensitive Drugs**—even when zero new drugs are added.

### Correction to the original blueprint (read before implementing)

Discovery against the baseline showed WP1 was **partly pre-existing**, not greenfield:

* `K+` and `INR` drift rules **already existed** in `src/engine/evaluate.py` before this build, with **stricter thresholds** than the original blueprint proposed (see Exact Rules below). Per Safety Lock 4's corollary, the blueprint's looser thresholds were **not adopted** where they would have weakened live behaviour. What WP1 actually added on top of the pre-existing drift logic: **structured drift codes** (`HYPERKALEMIA_DRIFT_AMBER/RED`, `INR_DRIFT_AMBER/RED`) on the emitted cards, the **INR compounding note**, and the genuinely new **`lab_age_days` freshness gate**.
* The labs request schema **already had** `inr` and `potassium` fields; only `lab_age_days` was new.
* Three RAAS salts in the blueprint's scope — **`olmesartan`, `valsartan`, `perindopril`** — were **missing from the known-salts registry** and therefore could not resolve at all. They were added to `src/normalization/fdc.py` (ARB/ACE-inhibitor classes) as a WP1 enabler, covered by the 7 RAAS salt-resolution tests.

### Target Files

* `src/engine/evaluate.py` (drift codes, INR compounding note, freshness gate; `src/engine/rules.py` for rule/class definitions if needed)
* `src/normalization/fdc.py` (add missing RAAS salts `olmesartan`, `valsartan`, `perindopril`)
* `src/api_v2.py` (accept optional `lab_age_days: int | None = None` in the labs schema; `inr` and `potassium` already exist — do not re-add them; default `None` for 100% backward compatibility)
* `tests/test_lab_drift_multi_organ.py` (new, 15 tests)
* `tests/test_raas_salt_resolution.py` (new, 7 tests)

### Exact Deterministic Rules (DO NOT DEVIATE)

> **Clinician-review-pending:** all thresholds below are deterministic engineering values (pre-existing engine values retained, freshness window newly set) and remain pending clinician review/sign-off. Do not present them as clinician-approved clinical guidance.

#### A. Potassium (`K+`) Drift Rules

* **Target ATC / Salt Scope:** ARBs (`telmisartan`, `losartan`, `olmesartan`, `valsartan`), ACE inhibitors (`ramipril`, `enalapril`, `lisinopril`, `perindopril`), and Potassium-sparing diuretics (`spironolactone`, `eplerenone`).
* **Thresholds (pre-existing, stricter — retained; blueprint's `> 5.2` amber threshold NOT adopted):**
  * `5.0 < K+ < 5.5` (mEq/L): Emit **Moderate / Amber** lab-drift card with structured code `HYPERKALEMIA_DRIFT_AMBER` — elevated potassium with RAAS/K-sparing therapy; review potassium-retaining agents and repeat electrolytes. (Blueprint proposed amber only above `5.2`; the live engine already fired above `5.0`, and loosening it would have silently dropped alerts in the `5.0–5.2` band.)
  * `K+ >= 5.5` (mEq/L): Emit **Major / Red** lab-drift card with structured code `HYPERKALEMIA_DRIFT_RED` — high-risk hyperkalemia with RAAS/K-sparing therapy; urgent clinician review required. (Matches blueprint.)
  * Note: Preserve existing baseline behavior when `K+ == 4.2` (zero drift cards).

#### B. Anticoagulant (`INR`) Drift Rules

* **Target Salt Scope:** Vitamin K antagonists (`acenocoumarol`, `warfarin`).
* **Thresholds (pre-existing, stricter — retained; blueprint's `> 3.5` amber / `>= 4.5` red thresholds NOT adopted):**
  * `3.0 < INR <= 4.0`: Emit **Moderate / Amber** lab-drift card with structured code `INR_DRIFT_AMBER` — supratherapeutic INR on Vitamin K antagonist; elevated bleeding risk, clinician dose review recommended, indication-specific target to be confirmed. (Blueprint proposed amber only above `3.5`; the live engine already fired above `3.0`.)
  * `INR > 4.0`: Emit **Major / Red** lab-drift card with structured code `INR_DRIFT_RED` — critical supratherapeutic INR on Vitamin K antagonist; high bleeding risk, urgent clinician review required. (Blueprint proposed red only at `>= 4.5`; the live engine already fired above `4.0`.)
  * **Co-prescription Escalation (added by WP1):** If `INR > 3.5` AND an antiplatelet (`aspirin`, `clopidogrel`, `prasugrel`, `ticagrelor`) or systemic NSAID (`aceclofenac`, `ibuprofen`, `diclofenac`, `naproxen`) is present in the regimen, append a clear note inside the card: *"Compounded by concurrent antiplatelet/NSAID therapy."* Note the compounding-note trigger (`INR > 3.5`) is deliberately separate from, and stricter than, the amber card threshold (`INR > 3.0`): an amber card at INR 3.2 does not carry the compounding note.

#### C. Lab Freshness Timer (Anti-Over-Suppression Guard) — genuinely new in WP1

* **Target Salt Scope (NTI / Renal-Sensitive):** `metformin`, `digoxin`, `lithium`, `acenocoumarol`, `warfarin`, `methotrexate`.
* **Rule:** If `lab_age_days is not None and lab_age_days > 30` and any target salt above is present in the baseline regimen:
  1. **Block silent baseline alert collapse** for pairs involving that drug (do not treat stale labs as "lab-cleared").
  2. Emit a structured informational/warning flag `LAB_STALE_RECHECK` listing the affected drug(s) and message: *"Labs are >30 days old; baseline safety clearance suspended until fresh labs are reviewed."*
* `lab_age_days` is optional and defaults to `None`; when absent, behaviour is byte-for-byte the pre-WP1 behaviour (no freshness gate, no new flag). The 30-day window is **clinician-review-pending** like the drift thresholds.

### Verification Gate (WP1)

`tests/test_lab_drift_multi_organ.py` (15 tests) and `tests/test_raas_salt_resolution.py` (7 tests) cover, at minimum:

1. `K+ = 4.2` on `Telma-H` → 0 hyperkalemia cards (baseline preserved); amber fires in the retained `5.0 < K+ < 5.5` band (e.g. `K+ = 5.3` → Amber, structured code `HYPERKALEMIA_DRIFT_AMBER`); `K+ = 5.6` → Red (`HYPERKALEMIA_DRIFT_RED`).
2. INR amber in the retained `3.0 < INR <= 4.0` band (`INR_DRIFT_AMBER`); `INR = 4.8` on `Acitrom` + `Ecosprin 75` → Red (`INR_DRIFT_RED`) with the antiplatelet compounding note.
3. `lab_age_days = 45` on `Glycomet-GP 1` → `LAB_STALE_RECHECK` emitted and baseline collapse blocked; `lab_age_days` absent → unchanged baseline behaviour.
4. `olmesartan`, `valsartan`, `perindopril` resolve as known salts with correct ARB/ACE-inhibitor classes.
5. Run `pytest -q` → **100% green** (subject to the §1 fresh-clone runtime-data caveat).

---

## 3. Work Package 2 (WP2): 1-Snap Offline Printed Lab-Slip OCR (`POST /api/v1/demo/scan-lab-slip`)

**Status: IMPLEMENTED** — endpoint `POST /api/v1/demo/scan-lab-slip`, tests `tests/test_lab_slip_ocr.py` (**43 tests**).

### Objective

Eliminate manual typing of discharge lab values by reusing the existing offline RapidOCR threadpool to extract `eGFR`, `Serum Creatinine`, `Potassium (K+)`, `INR`, and `HbA1c` from a photo of a printed lab report.

### Target Files

* `src/ocr/lab_parser.py` (new — pure deterministic regex & range validator)
* `src/api_ocr.py` (add `POST /api/v1/demo/scan-lab-slip`)
* `tests/test_lab_slip_ocr.py` (new, 43 tests)

### Exact Technical Specification

1. **Input Security:** Reuse the exact same `8 MiB` file-size cap, magic-byte image validation, EXIF/rotation preprocessing, and worker threadpool as `scan-strip`. **Zero disk writes.**
2. **Deterministic Parsing (`src/ocr/lab_parser.py`):**
   * Parse OCR text lines using case-insensitive regex patterns for:
     * `egfr`: matches `eGFR`, `Estimated GFR`, `GFR` → plausible physiological range `2.0 <= val <= 180.0` (unit: `mL/min/1.73m²`).
     * `creatinine`: matches `Serum Creatinine`, `S. Creatinine`, `Creatinine` → plausible range `0.2 <= val <= 20.0` (unit: `mg/dL`).
     * `potassium`: matches `Potassium`, `Serum K+`, `K+`, `S. Potassium` → plausible range `1.5 <= val <= 9.5` (unit: `mEq/L`).
     * `inr`: matches `INR`, `PT-INR`, `PT/INR` → plausible range `0.5 <= val <= 15.0`.
     * `hba1c`: matches `HbA1c`, `Glycated Hemoglobin` → plausible range `3.0 <= val <= 20.0` (unit: `%`).
   * **Plausibility Gate:** Any regex match outside its plausible physiological range is **rejected** (set to `null`) to prevent OCR decimal-drop bugs (e.g., `K+ 42` instead of `4.2`).
3. **Response Contract:**

```json
{
  "requires_clinician_confirm": true,
  "extracted_labs": {
    "egfr": { "value": 26.0, "unit": "mL/min/1.73m2", "raw_snippet": "eGFR : 26 mL/min", "confidence": 0.91 },
    "potassium": { "value": 5.4, "unit": "mEq/L", "raw_snippet": "Potassium (K+) 5.4", "confidence": 0.88 },
    "creatinine": null,
    "inr": null,
    "hba1c": null
  },
  "warnings": []
}
```

4. **Zero-PHI Strip:** Do **not** return full raw OCR text of the lab slip (which may contain patient name/age/phone). Return *only* the short matched `raw_snippet` (`<= 40` chars) around each numeric lab value.

### Verification Gate (WP2)

`tests/test_lab_slip_ocr.py` (43 tests) covers:

1. Clean Indian lab-report text fixtures (eGFR, K+, INR, Creatinine, HbA1c).
2. Decimal-drop rejection (`K+ 45` rejected as `null`; `eGFR 999` rejected as `null`).
3. `requires_clinician_confirm` is always `True`.
4. Patient name/phone lines in fixture never appear in response payload.
5. Run `pytest -q` → **100% green** (subject to the §1 fresh-clone runtime-data caveat).

---

## 4. Work Package 3 (WP3): Zero-Integration Discharge PDF Drop (`POST /api/v1/demo/parse-discharge-pdf`)

**Status: IMPLEMENTED** — endpoint `POST /api/v1/demo/parse-discharge-pdf`, tests `tests/test_discharge_pdf.py` (**11 tests**).

### Objective

Allow a ward pharmacist to drag-and-drop an existing hospital's printed Discharge Summary PDF to auto-populate baseline/discharge medicines—piped directly through Sameeksha's existing safety-tier matcher.

### Target Files

* `src/ocr/pdf_parser.py` (new)
* `src/api_ocr.py` (add `POST /api/v1/demo/parse-discharge-pdf`)
* `tests/test_discharge_pdf.py` (new, 11 tests)

### Exact Technical Specification

1. **Dependency (corrected):** Use lightweight **`pypdf`** — added to `requirements.txt` for this work package. Reasoning: `pypdf` is **BSD-licensed**, pure Python, <1 MB, zero heavy binaries, and safe to ship in a commercial hospital product. The codebase already had **PyMuPDF** available, but PyMuPDF is **AGPL-licensed**; building the discharge-PDF runtime path on it would impose AGPL obligations on the shipped product, so it was deliberately **not** used for this endpoint despite already being present. Do not "simplify" this back to PyMuPDF.
2. **Input Security:** Enforce `8 MiB` cap, verify `%PDF-` magic bytes, cap page extraction at first `5` pages, read strictly from `io.BytesIO` in memory (zero disk writes).
3. **Extraction & Safety-Tier Piping:**
   * Extract text lines from the PDF, filter for medication-like lines (e.g., lines containing dosage indicators like `TAB`, `CAP`, `INJ`, `SYP`, `GEL`, `mg`, `mcg`, `OD`, `BD`, `TDS`, `HS`, or matching the local lexicon).
   * Pass each candidate line through the **exact existing** `src/ocr/matcher.py` function.
   * Preserve every existing safety tier (`auto_accept`, `verify`, `TOPICAL_NOT_SYSTEMIC`, `UNASSESSED`). Note this is the path (with `scan-strip`) where a topical such as `Volini Gel` correctly resolves to `TOPICAL_NOT_SYSTEMIC` — see the corrected golden-case note in §6.4.
   * **Scanned-Image PDF Fallback:** If extracted text is empty (`< 20` chars), return `{"status": "SCANNED_PDF_UNSUPPORTED_USE_STRIP_SCAN", "candidates": []}` cleanly—never crash or hang.
   * **Zero-PHI Strip:** Never echo patient demographics (name, UHID, address, phone) back in the JSON response; return *only* matched medicine candidates and `requires_clinician_confirm: true`.

### Verification Gate (WP3)

`tests/test_discharge_pdf.py` (11 tests) covers:

1. Invalid file (non-PDF magic bytes) → HTTP `400`.
2. Synthetic in-memory PDF containing `Tab. Telma-H 40mg OD`, `Tab. Zerodol-P BD`, `Volini Gel` → returns `Telma-H`, `Zerodol-P` (with lookalike verify tier if triggered), and `Volini Gel` (`TOPICAL_NOT_SYSTEMIC`), with `requires_clinician_confirm: true`.
3. Empty/image-only PDF → clean fallback status, HTTP `200`.
4. Run `pytest -q` → **100% green** (subject to the §1 fresh-clone runtime-data caveat).

---

## 5. Work Package 4 (WP4): Two-Step Ward Hierarchy Escalation Draft (`Clinician Verification Note`)

**Status: IMPLEMENTED** — endpoint `POST /api/v1/demo/escalation-draft` (the dedicated-endpoint option was chosen; the `/evaluate` contract was left untouched), builder `src/escalation.py`, tests `tests/test_escalation_draft.py` (**11 tests**).

### Objective

Match real Tier-2/3 Indian hospital hierarchy where B.Pharm/D.Pharm staff pre-screen outside strips and escalate politely to the Duty RMO / Treating Doctor for sign-off (supporting NABH 6th-Ed. MOM.4.e documentation — supports documentation for MOM.4.e; do not claim "NABH-compliant").

### Target Files

* `src/escalation.py` (new — deterministic draft builder)
* `src/api_v2.py` (add `POST /api/v1/demo/escalation-draft`)
* `tests/test_escalation_draft.py` (new, 11 tests)

### Exact Technical Specification

Return a deterministic, structured JSON + plain-text printable draft containing:

* `draft_type`: `"NABH_MOM_4E_RECONCILIATION_DRAFT"`
* `disclaimer`: `"DRAFT FOR CLINICIAN SIGN-OFF ONLY — Clinical decision support; does not replace physician judgment."`
* `pharmacist_intake_summary`: Bullet list of confirmed baseline meds, scanned outside strips, topical exclusions, and `UNASSESSED` items.
* `major_action_cards_summary`: Concise 1-line summary of each active Major DDI or Lab-Drift card.
* `rmo_signoff_block`: Blank fields (`Reviewing Physician Name / Reg No.`, `Action Taken: [ ] Held [ ] Modified [ ] Continued with Monitoring`, `Timestamp / Signature`).
* **PHI Guard:** Reject any patient name/phone/UHID fields in the request just like `/evaluate`.

### Verification Gate (WP4)

`tests/test_escalation_draft.py` (11 tests) covers the draft structure above, the disclaimer/sign-off block, `UNASSESSED`/topical handling in the intake summary, and PHI-field rejection. Run `pytest -q` → **100% green** (subject to the §1 fresh-clone runtime-data caveat).

---

## 6. Anti-Hallucination & Final Self-Audit Protocol (MANDATORY)

After completing WP1–WP4, you **MUST** run and pass all 5 checks before declaring completion:

1. **Full Test Suite:**

   ```bash
   pytest -v
   ```

   All original `388` baseline tests + all `87` new tests must pass with `0` failures and `0` skipped regressions — **555 passed at d12432c** (475 at integration; 555 final after audit fixes). A non-green run on a fresh clone must first be checked against the §1 runtime-data caveat (gitignored `ddinter.db`, `ocr_lexicon.db`/CSV, legacy DBs; without them the baseline alone is 367/18/3) before being called a regression.
2. **Warm Latency Benchmark (corrected surfaces):** State the measurement surface explicitly — engine and API numbers are not interchangeable.
   * **Engine surface** (direct evaluator call, warm): p50 **~2.6 ms**.
   * **API surface** (`POST /api/v1/demo/evaluate` via FastAPI `TestClient`, warm): p50 **~7.4 ms**.
   * Method for both: **20 warmup calls, then 200 timed calls**, p50 of the timed calls. Gate: API warm p50 `< 10 ms`. (The original blueprint's "~3.9 ms warm evaluation engine" figure dated from the `05a0764`-era engine and did not state its surface/method; do not quote it as the current number.)
3. **PHI & Security Audit:** Confirm no new endpoint accepts or logs patient names/phones, no uploaded file is saved to disk, and no external HTTP calls were added.
4. **Synthetic 68M Golden Case Check:** Run the exact `Ramesh Rao` synthetic case (`Telma-H`, `Glycomet-GP 1`, `Atorva 20`, `Ecosprin 75`) and verify the exact numbers:
   * Baseline (`eGFR 62`, `K+ 4.2`) → `5` static alerts, `2` collapsed / `3` not collapsed, `0` new cards.
   * `+Zerodol-P` → `10` static alerts → `2` major grouped cards (Triple Whammy AKI + GI Bleed).
   * `eGFR 62 → 26` → `1` grouped lab card carrying `3` alerts, of which `1` is major. (Not "1 major lab-drift card" as a standalone count — the card groups 3 alerts with 1 major among them.)
   * `Volini Gel` → **via `/evaluate`: `unknown_drug` / `UNASSESSED`** (the evaluator does not know the brand and must not guess). `TOPICAL_NOT_SYSTEMIC` is produced **only via the scan/PDF matcher path** (`scan-strip`, `parse-discharge-pdf`), where the lexicon/matcher recognises the topical formulation. The original blueprint's blanket "`Volini Gel` → `TOPICAL_NOT_SYSTEMIC`" claim was wrong for the evaluate path and is corrected here — never assert topical exclusion from `/evaluate`.
5. **Clean Diff Summary:** Output a concise table listing every modified/created file, exact test count (`388 + 87 = 475` at integration; final **555** at **d12432c**), and any edge cases observed.

---

## 7. Rollback & Emergency Stop Rule

If any Work Package causes a failure in the existing `388` baseline tests, increases server RAM footprint noticeably, or requires guessing an unspecified clinical threshold:

1. **Do NOT hack or silence existing tests.**
2. Revert the breaking change (`git checkout -- <file>`).
3. Report the exact conflict clearly to the user and await instructions.

---

## 8. Deviations from the Original Blueprint (corrections applied)

Each deviation below was forced by a verified fact about the codebase, not by preference. "Blueprint said" → "corrected / implemented".

1. **Product name:** former name → **Sameeksha** throughout (one historical line retained at the top). The rename landed at baseline commit `603d6e5` before this build started.
2. **Baseline commit / test count:** `05a0764` / `334` tests → **`603d6e5` / `388` tests**. `05a0764` still exists in history as the 334-test strip-scan commit; it was stale as a baseline by 54 tests and a rename. All regression gates, the stop condition, and the rollback rule now reference 388.
3. **Engine path:** `src/engine.py` → **`src/engine/evaluate.py` + `src/engine/rules.py`** (the engine is a package; `src/engine.py` does not exist). Full verified path set: `src/api_v2.py`, `src/api_ocr.py`, `src/ocr/engine.py`, `src/ocr/matcher.py`, `src/ocr/lab_parser.py`, `src/ocr/pdf_parser.py`, `src/escalation.py`, `src/normalization/fdc.py`.
4. **WP1 was not greenfield:** `K+`/`INR` drift already existed in the engine; WP1 added structured drift codes, the INR compounding note, and the new `lab_age_days` freshness gate — it did not create drift detection from scratch.
5. **WP1 `K+` amber threshold:** blueprint `5.2 < K+ < 5.5` → **retained live `5.0 < K+ < 5.5`** (red `K+ >= 5.5` unchanged). Adopting the blueprint value would have loosened a live safety threshold (Safety Lock 4 corollary).
6. **WP1 INR thresholds:** blueprint amber `3.5 < INR < 4.5`, red `INR >= 4.5` → **retained live amber `3.0 < INR <= 4.0`, red `INR > 4.0`**. Same no-loosening reason. The compounding-note trigger remains `INR > 3.5` with concurrent antiplatelet/NSAID, as specified.
7. **WP1 labs schema:** blueprint "add `inr` and `lab_age_days`" → **`inr` and `potassium` already existed** in the schema; only `lab_age_days` was added.
8. **WP1 RAAS scope:** blueprint assumed all listed salts resolve → **`olmesartan`, `valsartan`, `perindopril` were missing** from the known-salts registry and were added in `src/normalization/fdc.py` (+7 tests) before the drift scope could be honest.
9. **WP3 PDF dependency:** blueprint "use `pypdf` if already installed or add it" → **`pypdf` (BSD) was added** to `requirements.txt`; the already-present **PyMuPDF (AGPL) was deliberately not used** for the runtime path to avoid AGPL obligations on a commercial hospital product.
10. **WP4 shape:** blueprint offered endpoint *or* an `include_signoff_draft` flag on `/evaluate` → **dedicated `POST /api/v1/demo/escalation-draft`** with builder in `src/escalation.py`; `/evaluate` contract untouched.
11. **Golden case, eGFR drop:** blueprint "`eGFR 62 → 26` → `1` major lab-drift card" → **exact: `1` grouped lab card / `3` alerts / `1` major**.
12. **Golden case, Volini:** blueprint "`Volini Gel` → `TOPICAL_NOT_SYSTEMIC`" → **via `/evaluate` it is `unknown_drug` / `UNASSESSED`; `TOPICAL_NOT_SYSTEMIC` only via the scan/PDF matcher path**. Asserting topical exclusion from `/evaluate` would have been a false-safety claim.
13. **Golden case, baseline:** stated exactly as **`5` static alerts → `2` collapsed / `3` not collapsed, `0` new cards**; `+Zerodol-P` → **`10` static → `2` major grouped cards** (unchanged from blueprint, now pinned as verified numbers).
14. **Latency claim:** blueprint "~3.9 ms warm evaluation engine" (no surface/method) → **engine warm p50 ~2.6 ms; API `TestClient` warm p50 ~7.4 ms; method warmup 20 + 200 calls**, surface always stated, gate API p50 `< 10 ms`.
15. **Fresh-clone reproducibility:** blueprint implied `pytest -q` green from the repo alone → **gitignored runtime data (`ddinter.db`, `ocr_lexicon.db`/CSV, legacy DBs) is required for the 388 green; without it the baseline runs 367/18/3**. The runtime data must be rebuilt/copied, never committed.
16. **Threshold status label:** all drift/freshness thresholds are labelled **clinician-review-pending** — deterministic engineering values, not clinician-signed-off guidance; NABH wording is "supports MOM.4.e documentation", never "NABH-compliant".

**Final state:** WP1–WP4 + RAAS salt resolution IMPLEMENTED on `feat/peak-engine-upgrades`; 388 baseline + 87 new = 475 tests at integration; final confirmed count **555** at head **d12432c**.
