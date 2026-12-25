# Sameeksha

**Delta-first medication reconciliation for Indian hospitals.**

> Medscape checks one prescription. Sameeksha catches what happens when
> three Indian doctors don't talk.

Sameeksha is a clinician/pharmacist decision-support backend that reconciles
a patient's full medicine list — Indian brands, fixed-dose combinations
(FDCs), over-the-counter strips and lab values — and alerts only on **what
changed**: a new medicine, a duplicated salt, or drifting labs. Known,
clinician-reviewed baseline alerts collapse quietly instead of re-alarming
on every check, which is how alert fatigue is avoided.

**Team Shouryanga — Manikanta Srigade & Manasa Patra**
Avishkaar Season 4, Physical Track finals build. Synthetic demo data only;
not deployed for clinical use.

**Patient mobile app (frontend):** https://github.com/builtbyMani/sameeksha-frontend

---

## Why it exists

An elderly patient collects medicines from a cardiologist, a diabetologist,
an orthopaedic surgeon and a pharmacy counter. Nobody checks the combined
list. Indian brand names hide the salts inside — Telma-H is telmisartan +
hydrochlorothiazide; Glycomet-GP 1 is glimepiride + metformin — so a checker
that needs generic names typed in by hand fails at the counter. Discharge is
the riskiest moment: hospital medicines, home medicines and OTC purchases
collide, with no proof reconciliation ever happened.

Sameeksha's answer is **delta-first reconciliation**:

1. Check the existing regimen; collapse known/stable alerts when labs are safe.
2. When a new medicine is added, surface only what changed because of it,
   grouped into clinical action cards — not a wall of pair alerts.
3. Treat lab drift as a delta too: same medicines, kidney function drops,
   new card.

## Features

- **Deterministic interaction engine** — zero LLM in the clinical path.
  Same input, same answer, every time. Indian brand → salt normalization
  with FDC decomposition, hidden-salt duplication detection and strength
  parsing (Zerodol-P and Zerodol-SP are different products).
- **DDInter 2.0 knowledge base** — 234,981 unique interaction pairs across
  1,971 drugs, severity-graded, indexed in local SQLite. A cited curated
  overlay covers aceclofenac, which DDInter lacks. Unknown drugs or pairs
  return **UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)**;
  absence of an alert is never presented as proof of safety.
- **Lab-aware rules** — eGFR, potassium and INR thresholds with lab-freshness
  checks. Stale labs do not silently collapse alerts.
- **Strip-scan OCR** — offline RapidOCR against a 246,068-product Indian
  medicine lexicon. Lookalike brands force an on-screen confirm tap;
  nothing is evaluated until confirmed. Topical products return
  `TOPICAL_NOT_SYSTEMIC` instead of systemic alerts.
- **Lab-slip OCR** — photograph a lab report to fill lab values, with the
  same confirm-before-use honesty.
- **Discharge-summary PDF drop** — extract the medicine list from a hospital
  discharge PDF (BSD-licensed `pypdf`) and reconcile it, with decompression
  caps, rate limits and synthetic-data warnings on the demo surface.
- **NABH escalation draft** — generates a draft reconciliation/escalation
  note for pharmacist or RMO sign-off, with patient identifiers screened out.
  Draft only; a human signs. It supports documentation for NABH 6th-edition
  MOM.4.e reconciliation — it is not a compliance guarantee.
- **Patient voice assistant** — deterministic English/Telugu intent router
  (Sarvam primary, Groq backup, browser fallback). Voice is a patient-side
  feature, not part of the hospital product. Emergency, pregnancy, child
  and stop/change-dose guards run before any evaluation.
- **Evidence layer** — openFDA FAERS as secondary corroboration only:
  provenance-logged disproportionality legs plus a live API lookup
  (`GET /api/v1/demo/faers-signal?drug_a=&drug_b=`) returning the count of
  FAERS reports mentioning both drugs and the top reported reactions.
  Signal only — FAERS reports do not prove causation, and the signal
  never changes the DDInter interaction grade. Roadmap: Level 2 bulk
  FAERS ETL with deduplication and disproportionality; Level 3
  clinician-validated signal thresholds. It supports; it never decides.

## Architecture

```text
  Strip photo / discharge PDF / lab slip / typed brand / voice
                              |
                              v
  +---------------------------------------------------------------+
  |  Input layer (confirm-before-evaluate)                        |
  |  RapidOCR strip scan - pypdf discharge parse - lab-slip OCR   |
  |  deterministic voice intents (en/te)                          |
  +---------------------------------------------------------------+
                              |
                              v
  +---------------------------------------------------------------+
  |  Normalization                                                |
  |  Indian brand -> salts, FDC decomposition, INN<->USAN,        |
  |  ATC classes, hidden-salt duplication                         |
  +---------------------------------------------------------------+
                              |
                              v
  +---------------------------------------------------------------+
  |  Delta engine (deterministic, no LLM)                         |
  |  DDInter pairs - triad rules - lab-drift rules - grouping     |
  |  baseline collapse gated on safe, fresh labs                  |
  |  unknown -> UNASSESSED, never "safe"                          |
  +---------------------------------------------------------------+
                              |
                              v
        Grouped action cards + coverage honesty + draft note
              for clinician/pharmacist sign-off
```

## Quickstart

Requires **Python 3.12** (RapidOCR needs `<3.13`). A fresh clone starts
degraded until the two local databases are built; the first DDInter build
needs network access.

### Windows (PowerShell)

```powershell
git clone https://github.com/builtbyMani/sameeksha.git
cd sameeksha
git checkout demo/peak-2026-12-25
py -3.12 -m venv .venv312
.\.venv312\Scripts\python -m pip install -r requirements.txt
.\.venv312\Scripts\python scripts\build_ddinter_db.py
.\.venv312\Scripts\python scripts\build_ocr_lexicon.py
$env:SARVAM_API_KEY="your_key_no_quotes"   # optional, voice only
.\.venv312\Scripts\python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

### macOS / Linux

```bash
git clone https://github.com/builtbyMani/sameeksha.git
cd sameeksha
git checkout demo/peak-2026-12-25
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/build_ddinter_db.py
.venv/bin/python scripts/build_ocr_lexicon.py
export SARVAM_API_KEY="your_key"           # optional, voice only
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Start the server at least one minute before presenting so OCR pre-warm
finishes. Verify:

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/demo/scan-health    # wait for "ready"
curl http://127.0.0.1:8000/api/v1/demo/voice-health
```

For a phone on the same Wi-Fi, point the app at the laptop's LAN IP,
e.g. `http://192.168.1.10:8000` — not `127.0.0.1`.

## Configuration

Copy `.env.example` to `.env`. Keys stay server-side only; never put them
in a frontend bundle and never commit a real key.

| Variable | Purpose |
| --- | --- |
| `SARVAM_API_KEY` | Optional. Sarvam speech-to-text / text-to-speech. |
| `GROQ_API_KEY` | Optional. Groq Whisper speech-to-text backup. |
| `SAMEEKSHA_CORS_ORIGINS` | Comma-separated CORS allowlist. |
| `SAMEEKSHA_AUTH_SECRET` | Session signing secret. |
| `SAMEEKSHA_DDINTER_DB` | Path to the built DDInter SQLite database. |
| `SAMEEKSHA_OCR_WARMUP` | Pre-warm OCR models at startup. |
| `SAMEEKSHA_ENABLE_LEGACY_DEMO_AUTH` | Keep `false` outside local demo. |

The product was renamed from LADIP on 25 Dec 2026. `SAMEEKSHA_*` is the
primary prefix; legacy `LADIP_*` names are still honoured as a fallback so
existing demo setups keep working.

Without speech keys the voice layer degrades honestly to browser speech;
the clinical engine has no external dependency.

## API

Demo endpoints are zero-login and synthetic-data only. PHI-shaped fields
are rejected, uploads are size/type capped and rate-limited, and nothing
uploaded is persisted beyond the request.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Engine and database readiness |
| `POST` | `/api/v1/demo/evaluate` | Delta reconciliation evaluation |
| `GET` | `/api/v1/demo/faers-signal` | openFDA FAERS pair signal (signal-only, never changes grade) |
| `GET` | `/api/v1/demo/scan-health` | OCR readiness |
| `POST` | `/api/v1/demo/scan-strip` | Medicine strip OCR + confirm tiers |
| `POST` | `/api/v1/demo/scan-lab-slip` | Lab report OCR |
| `POST` | `/api/v1/demo/parse-discharge-pdf` | Discharge PDF medicine extraction |
| `POST` | `/api/v1/demo/escalation-draft` | NABH draft note for sign-off |
| `GET` | `/api/v1/demo/voice-health` | Speech provider status |
| `POST` | `/api/v1/demo/voice-prewarm` | Pre-generate chip answer audio |
| `POST` | `/api/v1/demo/voice-query` | Deterministic voice intent router |
| `POST` | `/api/v1/demo/voice-stt` | Speech-to-text |
| `POST` | `/api/v1/demo/voice-tts` | Text-to-speech |

## Demo script (synthetic patient)

Ramesh Rao, 68, baseline: **Telma-H + Glycomet-GP 1 + Atorva 20 +
Ecosprin 75**, eGFR 62, potassium 4.2.

1. **Baseline** — 5 static alerts computed, collapsed and quiet.
   Correct wording: "0 new alerts — baseline reviewed", never "0 alerts"
   or "lab-cleared".
2. **Add Zerodol-P** (OTC painkiller) — 10 static alerts, **2 major grouped
   cards**: Triple Whammy kidney injury and GI bleed. Unknown-severity
   pairs are shown separately, not hidden.
3. **Drop eGFR to 26**, no new drugs — 1 grouped major lab card
   (3 lab alerts): metformin risk, glimepiride-withdrawal warning,
   diuretic efficacy note.
4. **Add an unknown drug** — `UNASSESSED`, clinical judgment required.
   The system would rather say "could not check" than fake safety.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

**589 tests passed** on the demo branch (verified 25 Dec 2026), including
golden demo cases, OCR confirm tiers, voice guards, PDF caps and PHI
screening. There is no clinical benchmark result yet; a frozen 30-case
reference benchmark is prepared but not yet run, and no accuracy figure
should be quoted until it is.

## Safety, honesty and regulatory status

- **Decision support only.** Sameeksha never tells a patient to start or
  stop a medicine. Every alert is for a clinician or pharmacist to verify.
- **UNASSESSED means not in database** — not evidence of safety. Unknown
  severity can never render as green.
- **Synthetic demo data only** on the demo surface. Do not upload real
  patient documents to a zero-login endpoint.
- **DDInter is CC BY-NC-SA 4.0** — it cannot ship in a commercial product.
  A production release requires a commercial licence or an owned knowledge
  base. The OCR lexicon's upstream licence is likewise unverified; raw data
  files are gitignored and rebuilt locally.
- **CDSCO:** intended/likely Class B, subject to classification, **not yet
  licensed**.
- **NABH:** supports documentation for 6th-edition MOM.4.e reconciliation
  as a draft for clinician sign-off. Not "NABH-compliant".
- **Pricing** (₹4,999–₹12,999/month for 50–300 bed hospitals) is a pilot
  hypothesis with zero paying hospitals to date, not validated
  willingness-to-pay.

## Repository structure

```text
backend/        FastAPI entrypoint (uvicorn backend.main:app)
src/engine/     Delta, triad and lab-drift engine
src/ddinter/    DDInter SQLite store and lookup
src/normalization/  Brand -> salt, FDC decomposition
src/ocr/        Strip scan, lab-slip OCR, discharge PDF parsing
src/voice/      Deterministic intent router and speech providers
src/api_v2.py   Demo evaluation API
src/api_ocr.py  Scan endpoints
src/api_voice.py  Voice endpoints
scripts/        Database builders and benchmarks
tests/          Pytest suite
docs/           Design, audit and demo documentation
web/ mobile/    Legacy surfaces, quarantined from the demo path
```

## Licence

MIT — see [LICENSE](LICENSE). Third-party data (DDInter, OCR lexicon,
openFDA) remains under its own terms as noted above.
