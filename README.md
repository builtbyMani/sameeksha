# LADIP — Longitudinal Adverse Drug Interaction Platform

**Team Shouryanga — Manikanta Srigade & Manasa Patra**
Avishkaar Season 4 Physical Finals build (local development branch; not deployed from this repo state).

> **Medscape checks one prescription. LADIP catches what happens when 3 Indian doctors don't talk.**

LADIP is a delta-first medication-safety workbench for Indian discharge
reconciliation: it unpacks Indian fixed-dose combination (FDC) strips into
their salts, compares a new prescription against a clinician-reviewed
baseline, wakes alerts up when labs drift (e.g. eGFR), and produces a
draft reconciliation sheet for clinician sign-off.

**Safety boundary:** clinician/pharmacist decision support only. LADIP never
tells a patient to start or stop a medicine. Unknown drugs/combinations
return **UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)**; absence
of an alert is never presented as proof of safety.

## Who it is for (hypothesis, to validate in pilots)

- **Beachhead:** 50–300 bed Tier-2/3 Indian hospitals preparing for or
  maintaining NABH medication-reconciliation documentation.
- **Wedge:** discharge reconciliation workbench that supports documentation
  for NABH 6th-edition MOM.4.e reconciliation, as a draft for clinician
  sign-off (not a compliance guarantee).
- **Pricing hypothesis:** ₹4,999/month (50–100 beds) to ₹12,999/month
  (100–300 beds); EMR/pharmacy plugin API ₹249/doctor/month. These are
  pilot hypotheses, not validated willingness-to-pay.
- **Channel hypothesis:** independent NABH accreditation consultants
  (20% recurring referral share — note this caps gross margin at 80%
  before other costs) plus Pharm.D teaching-hospital pilots.
  Year-1 arithmetic shown honestly: 15 hospitals × ₹4,999/month = ₹9.0L
  annualised; any higher figure requires an explicit tier mix.

## How it works

```
Indian strip / brand / salt input
        |
Layer 1  FDC decomposition + INN<->USAN + ATC class tags
         (paracetamol<->acetaminophen, aspirin<->acetylsalicylic acid;
          aceclofenac = NSAID, acenocoumarol = coumarin VKA;
          hidden-salt duplication detection, e.g. cumulative paracetamol)
        |
Layer 2  Evidence, badged by source
         - DDInter 2.0 indexed in local SQLite (primary severity source)
         - openFDA FAERS disproportionality as secondary corroboration only
           (PRR/ROR/chi-squared/Evans; reporting statistics, not risk)
         - Mechanistic class-triad + lab rules (badged as rules)
         - Explicit UNASSESSED state when coverage is absent
        |
Layer 3  Lab-gated delta engine
         - Clinician-reviewed baseline pairs collapse only when labs are
           safe, expandable and audit-logged, re-alerting on any change
         - Major pairs and narrow-therapeutic-index/high-alert drugs
           (e.g. acenocoumarol, methotrexate, digoxin, lithium) never collapse
         - New drug or lab drift -> grouped clinician action cards:
           mechanism/source, safer option or dose cap to consider, lab to consider
```

Counts in the UI/demo are computed from loaded data at a stated threshold
(intra-FDC intended pairs excluded, pair list expandable with provenance).
No alert count is hard-coded. Copy rule: “0 new alerts — baseline reviewed
(date/labs)”, never “lab-cleared”.

### Demo case (synthetic)

Ramesh Rao, 68M, Ward 4B discharge. Baseline: Telma-H
(telmisartan + hydrochlorothiazide), Glycomet-GP 1
(glimepiride 1 mg + metformin 500 mg PR), Atorva 20 (atorvastatin),
Ecosprin 75 (aspirin). Adding Zerodol-P (aceclofenac + paracetamol) or
Combiflam (ibuprofen + paracetamol) surfaces grouped Triple-Whammy AKI and
GI-bleed cards (2 grouped cards; raw pair alerts are more, grouped by
syndrome). Measured on the built database (23 Dec 2026 audit): the baseline
static checker returns **5 computed static alerts** — not 7; the count is
engine-computed from loaded data, so quote the live output, and copy is
"0 new alerts — baseline reviewed (date/labs)" for the delta view.
After adding Zerodol-P the computed static count is **10 graded alerts**
(quote "static 10 after Zerodol-P" only with that regimen named; see
benchmark denominators below), grouped into the 2 major cards above.
Demo labs must include **potassium 4.2 mmol/L** (with eGFR 62 and age 68):
baseline collapse is lab-gated and does not happen on eGFR alone.
Dragging eGFR from 62 to 26 mL/min/1.73m² with no new drug
surfaces the metformin renal card (amber below 45, red below 30; the FDC
also contains glimepiride, so replacement is a clinician decision).

## Data provenance & licence (read before quoting numbers)

- **DDInter 2.0** is licensed **CC BY-NC-SA 4.0**. Hackathon/research use
  with attribution is the basis for this build; a commercial product needs
  permission or a knowledge-base swap. **Measured loaded data (23 Dec 2026
  audit, commit `d52fce6`): 507,655 source rows → 234,981 unique pairs**
  (Major 39,082 / Moderate 143,748 / Minor 9,736 / Unknown 42,415;
  1,971 distinct drugs; 14 ATC files incl. unlinked). Quote that measured
  number, not a headline database size (never "302k indexed"). The health
  endpoint re-reports the loaded count for whatever DB is present.
- **Latency, measured separately (23 Dec 2026 re-audits, local, warm):**
  single DDInter SQLite lookup mean ~0.11–0.36 ms across audits
  (re-audit: mean 0.111 / median 0.106 / p95 0.142 ms, n=1,000) —
  "<15 ms lookup" is earned. Full engine evaluation, warm: baseline
  median 2.97 ms; Ramesh+Zerodol-P median ~5.1 ms (5.07 / mean 5.11 /
  p95 5.62 ms, n=50) — "<15 ms engine (warm, local)" is earned. Cold /
  first call (~31 ms) and benchmark p95 (load-dominated) are **not**
  <15 ms; quote warm only, lookup vs engine separately, with environment.
  Bulk rows carry severity, not mechanism/management text; mechanism and
  action wording is LADIP's own badged overlay, pending clinician review.
- **openFDA FAERS** is a spontaneous-reporting system with reporting bias.
  Disproportionality statistics are a secondary corroboration signal with
  counts and query timestamps shown; they do not predict individual risk.
  Some Indian-market molecules (e.g. aceclofenac, acenocoumarol) are barely
  represented in US FAERS, so class-level corroboration is badged as such.
- **Legacy signal table:** the inherited `data/faers.db` /
  `data/faers_real.db` files in the starting snapshot were byte-identical
  16-row tables with zero case-level rows. They are quarantined legacy
  material, not a real FAERS corpus, and v2 demo paths must not depend on
  them. Any FAERS number shown must come from a provenance-logged rebuild.
  **Git-history warning:** the invented `data/faers.db` was committed in
  baseline `a5a02e0` and untracked at HEAD — pushing this branch as-is
  publishes it in history. Before any push, Manikanta must decide:
  squash/filter history to purge it, or accept and document the quarantine.
  Do not rewrite history without that explicit decision. **Before any demo,
  delete the local `data/faers.db` and `data/faers_real.db`** so legacy
  routes return 503 UNASSESSED instead of badge-serving invented rows.
- **Benchmark:** a 30-case pre-clinical reference benchmark (published +
  adversarial Indian FDC/renal-drift + negative controls) is reported from
  `benchmark_results.json` only, with failures shown. It is not clinical
  validation. The runner (`scripts/benchmark_30_cases.py`) is built;
  **no benchmark result exists yet** — results are pending Manasa's frozen,
  hashed 30 cases and a real-engine run. Do not quote any benchmark number
  until that file exists. **Name the denominator every time:** the 5-case
  real-engine fixture burden (LADIP 4 vs static 11, never cite as a result),
  the Ramesh baseline static count (5), and Ramesh+Zerodol-P static count
  (10) are three different regimens — a burden sentence that does not name
  its regimen is wrong.

## Regulatory positioning (honest wording)

- Intended as clinician-in-the-loop decision support; **intended/likely
  CDSCO Class B, subject to classification, not yet licensed.**
- Supports documentation for NABH 6th-edition MOM.4.e reconciliation as a
  draft for clinician sign-off.
- No patient-identifiable data is sent to external LLMs on v2 paths;
  explanations are deterministic and offline.
- Every alert surface carries the decision-support disclaimer and an
  override/audit log expectation for production use.

## Repository layout (Manikanta scope in this branch)

```
backend/main.py        FastAPI entrypoint (uvicorn backend.main:app)
src/api.py             Legacy + v2 API routes
src/ddinter/           DDInter SQLite store (234,981 unique pairs loaded; DB gitignored, rebuild below)
src/engine/            Delta / lab-drift / triad engine
src/normalization/     Offline legacy normalizer (exact match, UNMAPPED-safe)
src/safety/            Legacy checker, quarantined semantics (never "safe")
src/analysis/          Legacy signal matcher, timeline facts, Naranjo checklist
src/explanations/      Deterministic mechanism overlay (no external LLM)
scripts/               DDInter/openFDA ingestion + benchmark runner
tests/                 Pytest suite
web/  mobile/          Frontends (separate ownership; see execution contract)
docs/avishkaar-v2/     Master plan, audits, execution contract
```

Legacy quarantine notes: blind stable-duration suppression, composite
0–100 priority scores, auto-inflated causality checklists, directive
patient text and unknown-equals-safe semantics have been removed from the
legacy Python modules. The Naranjo module is now an optional
clinician-completed checklist (unknowns score 0, confirmation required).
Timeline output is descriptive timing only, not a causality score.

## Run locally

Fresh clone (the DDInter DB and CSVs are gitignored CC BY-NC-SA data, so a
clone starts **degraded** until you build them — first build needs network):

```bash
python3 -m venv .venv
# requirements-dev.txt includes requirements.txt plus pytest/httpx —
# required for the pytest step below (requirements.txt alone has no pytest).
.venv/bin/pip install -r requirements-dev.txt
# 1) Build DDInter DB — ONLINE first build, downloads ~29MB of ATC CSVs
#    into data/ddinter_csv/ and writes data/ddinter.db (both gitignored).
#    Expected: 507,655 rows -> 234,981 unique pairs. If your count differs,
#    quote your measured count, not this one.
.venv/bin/python scripts/build_ddinter_db.py
#    Later rebuilds can reuse the CSV cache offline:
#    .venv/bin/python scripts/build_ddinter_db.py --offline
#    (--offline needs data/ddinter_csv/ present; a fresh clone has no cache,
#     so the first build is online-only.)
.venv/bin/python -m pytest -q
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000
# health: http://127.0.0.1:8000/api/v1/health
# demo:   POST http://127.0.0.1:8000/api/v1/demo/evaluate
#         {"baseline":["Telma-H","Glycomet-GP 1","Atorva 20","Ecosprin 75"],
#          "additions":["Zerodol-P"],"labs":{"egfr":62,"potassium":4.2,"age":68}}
#         (potassium 4.2 is required for lab-gated baseline collapse)
```

### Windows (PowerShell, Python 3.12)

`rapidocr-onnxruntime>=1.4,<1.5` requires Python <3.13 — use 3.12, not
3.13/3.14. From the repo root in PowerShell:

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install --upgrade pip
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe scripts\build_ddinter_db.py
.\.venv312\Scripts\python.exe scripts\build_ocr_lexicon.py --download
$env:SARVAM_API_KEY="sk_your_real_key"
.\.venv312\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Set the key in the same PowerShell window that starts uvicorn; never commit
or screenshot it. Always launch via the venv interpreter
(`.\.venv312\Scripts\python.exe -m uvicorn ...`), never bare `uvicorn`.

**Fork branch `fork/overnight-2026-12-25`** adds: 34-form deterministic
voice grammar (`docs/voice-grammar.md`), top-brand database/search
(`GET /api/v1/demo/search`, `data/indian_fdc_map.json`), and OCR top-brand
matcher. OCR recognition figures are synthetic-strip measurements, not
real-foil photography accuracy. Unknown medicines return UNASSESSED, never
safe.

**Degraded mode without the DB:** if `data/ddinter.db` is absent, health
reports `degraded`, engine provenance honestly reports
`ddinter_available: false`, and demo cards still fire from the mechanistic
rules overlay — but DDInter pair severity/coverage is absent, so do not
present degraded output as the full evidence stack. Build the DB before
any judging/demo use and confirm health shows the loaded pair count.

Dependency note: keep NumPy/pandas/pyarrow/SciPy versions mutually
compatible (a NumPy 1.x + pyarrow-requiring-NumPy-2.x mix breaks the
Streamlit tests at import). Last independently verified count: **375 tests passed** (334 engine/OCR + 41 voice, full suite re-run 23 Dec 2026 after voice final fix).

Demo API contract (built, synthetic-only, no login, offline-capable once the DB is built):
`POST /api/v1/demo/evaluate` with baseline/additions/labs, returning
computed static vs delta alerts, grouped cards, duplication and lab
alerts, UNASSESSED entries, provenance and disclaimer. `GET /health` and
`GET /api/v1/health` report component readiness with measured counts.

## Strip-scan OCR (demo path, offline)

`POST /api/v1/demo/scan-strip` (multipart image + optional baseline/labs)
reads a medicine strip/box photo with RapidOCR (ONNX, fully offline — no
image or text leaves the machine), fuzzy-matches the raw text against a
local Indian-medicines lexicon, and feeds confirmed salts into the same
delta engine as `/demo/evaluate`. `GET /api/v1/demo/scan-health` reports
OCR/lexicon readiness. Call `src.ocr.engine.prewarm()` at startup (or the
API warmup) so the first scan is not the cold one.

**Confidence tiers — never a silent wrong pick:**
- **auto_accept** (high score, clear margin over lookalikes, salts
  resolved): evaluated immediately.
- **verify** (medium score, lookalike variants like Zerodol-P vs
  Zerodol-SP / Telma vs Telma-H, or multiple medicines in one photo):
  candidates returned, **no evaluation** until a human one-tap confirms
  (`confirm_brand`). This confirm tap is the designed demo flow, not a
  failure mode.
- **unassessed** (no credible match): explicit UNASSESSED, never
  "compatible"; fall back to typing the brand or tapping a strip chip.

**Honest claim wording (audit-02, use this):** "Strip OCR matches
against a local lexicon of 179,404 Indian brand-name variants (246,068
marketed allopathy products, 1,716 salts) built from a public
Indian-medicines dataset, plus a small cited overlay for common OTC
brands the dataset misses (Digene, Eno, ORS, Moov, Saridon, Disprin).
Matches below high confidence, or with lookalike variants, require
one-tap confirmation; unknown strips return UNASSESSED. Composition is
as listed in the source (max two salts per product in the source data) —
verify against the strip." Banned phrasings: "most/all OTC medicines in
India", "reads any strip", "253,973 OTC medicines", "complete
composition", any real-world OCR accuracy % (synthetic ≠ foil).

**Measured (23 Dec 2026, local):** synthetic benchmark
(`scripts/ocr_benchmark.py`, 30 brands × 8 conditions = 240 PIL images:
clean/foil/blur/glare/low-contrast/rot90/rot180/small) — core-brand
recall **100% in every condition** after the rot180 strong-yield stop
fix. This is a pipeline **upper bound on synthetic images, never a
real-foil claim** (no crinkle/specular/curved blister/camera noise).
Warm latency, clean upright single attempt: median ~1.75 s, p95 ~2.2 s
(n=10, quiet VM); rotated180 recovery median ~7.3 s (fallback attempts
trade latency for recovery). Prewarm (cold model load + first inference)
~4.8 s once at startup.

**Lexicon rebuild (fresh clone):** the raw CSV (~31 MB) and built DB
(~174 MB) are gitignored and never redistributed from this repo.

```bash
.venv/bin/python scripts/build_ocr_lexicon.py --download  # online first build
.venv/bin/python scripts/build_ocr_lexicon.py             # offline from cached CSV
```

**Licence caveat:** the source repo is MIT-licensed, but the underlying
CSV mirrors a Kaggle compilation of apparent pharmacy-scrape origin — a
downstream MIT stamp does not relicense scraped data. Local hackathon
demo use with attribution only; do not redistribute the raw dataset or
built DB, and a commercial product needs a properly licensed drug
database. **Degraded mode:** without `data/ocr_lexicon.db`, matching
falls back to the small demo seed only and provenance says
`demo_seed_only` — demo brands still resolve, but do not present that as
lexicon coverage; build the DB before judging/demo use.

## Voice assistant (hybrid, deterministic core)

Push-to-talk + 3 one-tap query chips (en-IN / te-IN). Speech I/O is
decoupled from clinical reasoning: Sarvam AI (Saaras v4 STT ₹0.49/min,
Bulbul v4 Flash TTS ₹2/1k chars, ₹100 free credits) only transcribes and
speaks; a deterministic local intent router renders locked templates from
the regimen, OCR state and engine cards — no generative LLM answers, no
directive start/stop language, OCR `verify` tier blocks voice evaluation
until on-screen confirm. Languages: en-IN + te-IN templates; hi-IN is
accepted for STT/TTS but spoken templates remain English until Hindi
templates are clinician-reviewed — Hindi answers are **not** claimed.
Measured local path (23 Dec 2026, `scripts/voice_latency_benchmark.py`
posts exact UI chip transcripts to the shipped `/voice-query` route):
warm query median **2.7–7.1 ms** per chip (safety chip includes engine
recompute), health ~2.7 ms, seeded TTS cache hit ~0.09 ms. Provider
network latency is **not measured** (no key in audit env): Sarvam
<150 ms STT first-token / <250 ms TTS first-audio are vendor claims.
Template TTS is cached after first synthesis; do not claim pre-cached
chip audio is instant until prewarm-of-answers is re-audited. Default
TTS speaker `shubh_enhi_ads` is an English/Hindi persona — Telugu TTS
quality with it is untested; verify or switch to a `*_te_*` persona.
Fallbacks are free: chips skip STT, and browser Web Speech covers
Sarvam timeout/offline — note Chrome `SpeechRecognition` is
server-based (audio → Google), only local `speechSynthesis` voices are
on-device. Without `SARVAM_API_KEY` the app runs on browser voice
(recognition still cloud in Chrome). Alternatives
researched (Groq Whisper free STT backup, Deepgram $200 credit, Bhashini,
AI4Bharat/Piper offline) in `docs/avishkaar-v2/VOICE_ALTERNATIVES.md`.
**PHI honesty:** spoken templates contain brand/salt names only, but cloud
STT audio cannot be de-identified before transcription — never claim
"zero PHI leaves the device" for mic mode (incl. Chrome recognition);
chips + local browser TTS voices are the on-device path. Demo data is
synthetic.

## Licence

Code: MIT (see `LICENSE`). Third-party data keeps its own licence —
DDInter 2.0 CC BY-NC-SA 4.0 as above; openFDA data per FDA terms.
