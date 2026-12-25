# Sameeksha — Complete Context: Everything Built & Implemented

**Date:** 23 Dec 2026 · **Team Shouryanga** — Manikanta Srigade & Manasa Patra
**Event:** Avishkaar Season 4 Physical Track Finals, AITAM Tekkali, 24–26 Dec 2026
**Repo (local only, NOT pushed/deployed):** `~/workspace/ladip-avishkaar-v2`, branch `avishkaar-v2-manikanta`
**HEAD:** `33458eb` + uncommitted voice work · **Tests:** 375 pass (334 engine/OCR + 41 voice, full suite 23 Dec 2026) · Original `ladip-audit` clone untouched

---

## 1. What Sameeksha is

> **Medscape checks one prescription. Sameeksha catches what happens when 3 Indian doctors don't talk.**

A delta-first medication-safety workbench for Indian discharge reconciliation:
unpacks Indian fixed-dose-combination (FDC) strips into salts, compares a new
prescription against a clinician-reviewed baseline, wakes alerts when labs
drift (e.g. eGFR), scans medicine strips by photo, and produces grouped
clinician action cards for sign-off.

- **Buyer hypothesis:** 50–300-bed Tier-2/3 Indian hospitals; pricing
  hypothesis ₹4,999/mo starter, ₹12,999/mo pro (not validated sales facts)
- **Wedge:** supports documentation for NABH 6th-edition MOM.4.e
  reconciliation, draft for clinician sign-off — never "NABH-compliant"
- **Regulatory wording lock:** CDSCO "intended/likely Class B, subject to
  classification, not yet licensed"
- **Safety boundary:** clinician/pharmacist decision support only. Never tells
  a patient to start/stop a medicine. Unknown = **UNASSESSED**, never "safe"

## 2. How it was built (process)

Manikanta approved Manikanta-only scope, local-only, no push/deploy, full
swarm, audit after each block, adversarial re-audit at the end.

- **v2 engine build (overnight 23 Dec):** 5 read-only audit agents → 6
  parallel builders → 3 independent auditors → 4 fixers → 3 fresh
  re-auditors → 3 fixers → orchestrator verification → commit `8a1fca0`
  (161 tests)
- **OCR build (23 Dec morning):** 4 builders → 3 auditors (all found P0s) →
  4 fixers → 3 re-auditors (found 2 more P0/P1) → 2 final fixers →
  orchestrator probe caught 1 more topical bug → final fixer → 334 tests →
  commit `05a0764`
- Audit reports: `~/workspace/ladip-avishkaar-v2-audits/` + repo
  `docs/avishkaar-v2/`

## 3. Critical corrections discovered (do not revert)

- `data/faers_real.db` was **byte-identical** to invented 16-row
  `data/faers.db` (zero cases). Quarantined; legacy routes 503 UNASSESSED
  when absent. Invented DB remains in baseline commit `a5a02e0` history —
  **push NO-GO until Manikanta decides squash/filter vs accept-and-document**
- **Glycomet-GP 1 = glimepiride 1 mg + metformin 500 mg PR** (not
  glibenclamide)
- DDInter bulk = **234,981 unique pairs** (507,655 rows, 1,971 drugs),
  severity only, no mechanism text, licence **CC BY-NC-SA 4.0** — never
  claim "302k indexed"; commercial use needs permission/KB swap
- **Aceclofenac absent from DDInter** → cited curated overlay, badged
  clinician-review-pending
- Plan's "7 static alerts" was false; engine computes **5**
- Unknown-severity/absent pairs = UNASSESSED coverage gap, never safety
- Baseline collapse requires safe labs incl. **potassium 4.2** + eGFR 62
- Omega is two-drug+event; Triple Whammy = pairwise legs + triad badge;
  negative Omega legs shown as non-signals

## 4. Engine — what it does (measured)

- FDC decomposition, hidden-salt duplication (frequency-aware cumulative
  paracetamol), INN↔USAN, ATC class tags, ~170 generic salts + demo brands,
  brand+strength parsing (Telma-H 40), Zerodol-SP ≠ Zerodol-P
- DDInter SQLite lookup ~0.11–0.36 ms; full engine ~3.9 ms warm;
  concurrency verified 16 threads × 400 evaluations, counts stable
- **Ramesh Rao demo (synthetic, 68M):** baseline Telma-H + Glycomet-GP 1 +
  Atorva 20 + Ecosprin 75 → static **5** (4 moderate + 1 minor), 8
  unknown-severity separate, 2 collapsed / 3 visible, 0 new cards
- **+Zerodol-P or Combiflam** → static **10**, exactly **2 major grouped
  cards**: Triple Whammy AKI + GI bleed (cardioprotection-block claimed for
  ibuprofen only)
- **+Dolo-650** → paracetamol duplication card
- **eGFR 62→26, no new drug** → 1 major lab-drift card; metformin red <30,
  amber <45; glimepiride FDC-withdrawal warning; HCTZ "efficacy likely
  reduced" (never "stops working")
- **FakeDrugX / AYUSH / unknown** → `UNASSESSED — NOT IN DATABASE`
- openFDA disproportionality (PRR/ROR/Omega) provenance-logged secondary
  corroboration only; Triple Whammy legs corroborated, GI-bleed legs
  negative and badged as such
- API: `POST /api/v1/demo/evaluate` zero-login synthetic-only, health
  endpoints, PHI-shaped fields rejected, CORS allowlist, body caps, legacy
  quarantine, web failover code with honest `counts_are_computed=false`
- Benchmark runner: frozen-case SHA-256, Wilson CIs, safety gates;
  fixture 5/5 **never-cite**; **no benchmark result exists** until Manasa's
  frozen 30 cases run
- Legacy purge: DTAS, auto-Naranjo, blind suppression, 0–100 score,
  unknown=safe, directive patient text, wrong brand mappings, invented
  FAERS/accuracy claims, external-LLM use on v2 paths

## 5. OCR strip scan — what it does (measured)

**Flow:** strip photo → RapidOCR (offline ONNX, no cloud, no PHI leaves
machine) → fuzzy matcher → confidence tiers → confirm → engine evaluation.

- **Lexicon:** 253,973 Indian medicines → 246,068 active products, 179,404
  brand-base keys, 1,716 salts, 98.5% composition-dose parsing. Raw CSV +
  174 MB DB **gitignored** (repo MIT ≠ upstream Kaggle scrape terms; local
  demo only, attribution + caveat in provenance). Rebuild:
  `scripts/build_ocr_lexicon.py`
- **Curated OTC overlay** (`data/ocr_curated_overlay.json`, committable):
  18 cited entries / 51 keys for dataset-absent staples — Digene tablet/gel,
  Eno, Gelusil, Pudin Hara, ORS/Electral, Moov, Iodex, Saridon variants,
  Disprin, Shelcal, Limcee, Zincovit, Dettol, Volini gel/spray, Livogen,
  Neurobion. Coverage **38/39 named OTC brands in correct form** (was
  24/40). Unverifiable variants: `salts=null` + verify-always, never invented
- **OCR engine:** preprocessing (EXIF, upscale, contrast/invert variants,
  rotation fallbacks), never fabricates text. Synthetic benchmark 240
  images (30 brands × 8 conditions): **100% core brand recall all
  conditions** — synthetic upper bound, NOT a real-foil claim. Warm scan
  median ~1.75–2.4 s; upside-down ~7 s
- **Matcher safety tiers (never silent wrong pick):**
  - auto-accept only score ≥92 + margin ≥8 + salts resolved + no variant
    ambiguity + OCR confidence ≥0.70
  - verify 75–92 / low margin / lookalikes (Zerodol-P/SP, Telma/Telma-H,
    Glycomet-GP 1/2, Ecosprin/AV, Dolo variants) → candidates shown,
    **no evaluation until confirm tap**
  - suffix-drop guard: bare "Glycomet" verifies with GP variant shown
  - multi-strip photo: confirm-all, partial confirm evaluates nothing
  - topical gate: Volini gel / diclofenac gel → `TOPICAL_NOT_SYSTEMIC`,
    zero cards, composition line inherits topical context
  - unknown → UNASSESSED; salt-kind candidates labelled, not confirmable
    as the strip when a brand exists
  - matching 5–110 ms warm on full lexicon; index builds once (locked),
    startup pre-warm, honest health `ready|warming|degraded|unavailable`
- **API:** `POST /api/v1/demo/scan-strip` (8 MiB cap, magic-byte/dimension
  validation, no persistence beyond transient multipart spool, zero
  external calls), `GET /api/v1/demo/scan-health`. Threadpool handler —
  health 8 ms during a scan. Degraded demo-seed mode labelled honestly if
  lexicon DB absent
- **Live-verified:** Zerodol-P strip scan → confirm → 2 major cards,
  static 10; Volini Gel → TOPICAL_NOT_SYSTEMIC; blurry low-confidence →
  verify

### Hall runbook (OCR)
- Start server ≥1 min early, wait for scan-health `ready`
- **Presenter phone scans only** — 8 concurrent scans queue ~23 s, ~1.3 GB
  RAM; API host needs ≥2 GB
- UI scan timeout 10 s (not 2 s), JPEG capture, render mentions list +
  tier banners, frame confirm-tap as designed safety
- Delete local `data/faers.db` + `data/faers_real.db` before demo

## 6. Quote-safe numbers / banned claims

**Safe:** 234,981 DDInter pairs · static 5 baseline / 10 +Zerodol-P · 2
major grouped cards · engine ~3.9 ms warm · 246,068-product lexicon +
curated OTC overlay, confirm-before-evaluate · synthetic OCR benchmark
100% core recall (upper bound, caveat mandatory) · 375 tests pass

**Banned:** "302k indexed" · "most OTC in India" · "reads any strip" ·
OCR accuracy % without synthetic caveat · "NABH-compliant" · flat CDSCO
Class B · benchmark result (none exists) · 85.7%/98.5/100/180K/20.7M
legacy claims · replacing pharmacist labour / TPA protection / "India's
first"

## 7. Still pending (hall NO-GO items)

**Manasa:** P0-0 Finals Portal/WhatsApp theme+roster+reporting check ·
`indian_fdc_map.json` 100 brands + AYUSH · frozen 30 benchmark cases ·
zero-login workbench UI (legacy web/mobile banned content, exact file:line
list in `docs/avishkaar-v2/HANDOVER_MANASA.md`) · 10-slide deck · clinician
quote (real only) · physical strips/props/QR/prints

**Manikanta:** git-history squash/filter decision before any push · delete
local invented FAERS DBs before demo · deploy blockers:
`SAMEEKSHA_ENABLE_LEGACY_DEMO_AUTH=false` (legacy `LADIP_*` env names
still honoured as fallback after the 25 Dec rename) + web type-check · travel: LB Nagar
11:30 bus 23 Dec, Vijayawada→Tekkali onward unconfirmed

**Verdicts:** Manikanta scope **GO locally** · hall **NO-GO** until Manasa
items + P0-0 · push **NO-GO** until history decision + explicit say-so ·
deploy **NO-GO** until auth flag + web build verified

## 8. Key files

- `README.md` — product truth, OCR section, rebuild instructions
- `docs/avishkaar-v2/HANDOVER_MANASA.md` · `GO_NO_GO.md` · `EXECUTION.md`
- `src/engine.py` (evaluate) · `src/ddinter/` · `src/ocr/` (engine,
  preprocess, lexicon, matcher) · `src/api_ocr.py` · `src/api_v2.py`
- `data/demo_fdc_seed.json` · `data/ocr_curated_overlay.json` ·
  `data/curated_pairs.json` · `data/openfda_signals.json`
- `scripts/build_ocr_lexicon.py` · `scripts/ocr_benchmark.py`
- Tests: `tests/` — 375 passing (engine, API, OCR, voice)

## 9. Voice assistant (added 23 Dec evening, fix wave pending re-audit)

Hybrid deterministic voice: push-to-talk + 3 chips (en-IN/te-IN
templates; hi-IN templates English, Hindi not claimed), Sarvam Saaras
v4 STT / Bulbul v4 Flash TTS primary, Groq Whisper STT backup, browser
Web Speech fallback (Chrome recognition server-based). No LLM answers;
locked templates from regimen/OCR state/engine cards; OCR verify tier
blocks voice evaluation. Measured local: shipped `/voice-query` warm
median 2.7–7.1 ms/chip, TTS cache hit ~0.09 ms; provider latency
vendor-claimed (<150/<250 ms), unmeasured. Audits found hardcoded
confirmed-scan UI default, prewarm/timeout seams — fix wave in flight,
re-audit required before smoothness claims. PHI lock: never "zero PHI
leaves the device" for mic mode. Alternatives research:
`VOICE_ALTERNATIVES.md`. Backend pushed to
github.com/builtbyMani/sameeksha main `6b774d7` (pre-voice); voice
push pending re-audit + explicit scope decision for web files.
