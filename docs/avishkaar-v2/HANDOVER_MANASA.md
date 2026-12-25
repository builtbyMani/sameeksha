# Handover to Manasa — Sameeksha Avishkaar v2 (Manikanta scope done locally)

Hi Manasa — Manikanta's backend/engine/API build is in this local repo
(branch `avishkaar-v2-manikanta`, **not pushed/deployed**). Read
`EXECUTION.md` first: it overrides `MASTER_PLAN_V2.md` wherever they conflict
(banner added to the plan). Measured truth: DDInter **234,981 unique pairs**
loaded, Ramesh baseline **static = 5 computed alerts** (not 7), +Zerodol-P =
2 grouped cards, eGFR 62→26 flips metformin, unknown drug = UNASSESSED.
Gate status: `GO_NO_GO.md` — Manikanta scope **GO locally** per re-audits
(375 tests: 334 engine/OCR + 41 voice, full suite re-run 23 Dec; engine
~5.1 ms warm; lookup ~0.11–0.36 ms). Concurrency P0 (re-audit-02) is being
fixed, pending verification. **Hall = NO-GO** until your surfaces, deck,
quote/props and registration land (see GO_NO_GO). Before demo: delete local
`data/faers.db` + `data/faers_real.db`; before push: squash/filter-history
decision on the invented DB in baseline `a5a02e0` (Manikanta's call).

## 1. What you own (per plan + EXECUTION.md)
- `data/indian_fdc_map.json` — 100 high-frequency Indian brands + 15 AYUSH
  herbs (schema in §3; replaces the demo seed fixture)
- `benchmark_30_cases.json` — 10 published + 10 adversarial Indian FDC/renal
  + 10 negative controls, frozen + hashed before first run (schema in §4,
  full contract in `BENCHMARK.md`)
- Discharge Workbench UI (zero-login Ramesh), NABH PDF UI, strip chips/scanner
- 10-slide Avishkaar deck + speaker notes, verified stat citations (footers)
- 1–2 real clinician/pharmacist quotes (never fabricated), physical strips
  (Telma-H, Zerodol-P, Combiflam, Dolo-650), QR desk card, printed PDFs
- **P0-0 registration audit:** Finals Portal/WhatsApp — exact theme, Team
  Shouryanga, 2-member roster (Manikanta + Manasa), reporting slot

## 2. Web/mobile banned content — exact file:line (audit-03, re-verified 23 Dec)
These ship in legacy surfaces today. **NO-GO if shown to judges as-is.**
Fix = delete/replace with computed engine output + UNASSESSED semantics;
never unknown-equals-safe, never directive patient text, no invented scores.

### Web (`web/src/`)
| File:line | Content |
|---|---|
| `lib/api.ts:449` | Directive: "Discontinue Ibuprofen immediately. Hold Warfarin… initiate IV PPI" |
| `lib/api.ts:442,466,500` | Invented priority scores 98.4 / 68.2 / 97.6 |
| `lib/api.ts:507` | Directive: "Hold Simvastatin immediately. Administer IV hydration…" |
| `lib/api.ts:564` | Directive: "Stop Trimethoprim-Sulfamethoxazole and Methotrexate immediately. Initiate IV Leucovorin…" |
| `lib/api.ts:801` | Offline fallback returns `LOW_RISK_COMPATIBLE` for unknown drugs |
| `lib/types.ts:129` | `LOW_RISK_COMPATIBLE` in safety-status type |
| `components/SameekshaWorkspace.tsx:806` | "20.7M+ FDA FAERS Reports" |
| `components/SameekshaWorkspace.tsx:1568,1576` | "20.7M+" / "203x" hero stats |
| `components/SameekshaWorkspace.tsx:2393` | "Temporal DTAS" display |
| `components/SameekshaWorkspace.tsx:2759,2770` | `LOW_RISK_COMPATIBLE` rendering branch |
| `components/SameekshaWorkspace.tsx:3702` | "Queries… against 20.7M FDA FAERS" |
| `components/BklitCharts.tsx:241` | DTAS ring label |

### Mobile (`mobile/src/`)
| File:line | Content |
|---|---|
| `api/client.js:112,156,200,238` | Invented priority scores 98.5 / 96.2 / 97.8 / 78.0 |
| `api/client.js:204` | "Stop Bactrim and Methotrexate immediately. Administer Leucovorin…" |
| `api/client.js:580` | `LOW_RISK_COMPATIBLE` fallback |
| `components/Header.js:88` | "20.7M+ FDA FAERS" |
| `screens/LoginScreen.js:107` | "20.7M+ FDA FAERS • 5 Indian Cohorts" |
| `screens/TodayScheduleScreen.js:590-591` | Priority-score display |
| `screens/DrugCheckerScreen.js:221` | "CONTRAINDICATED — DO NOT TAKE" patient directive |

Also from the web audit: perceived login wall (sign-in/biometric modal),
jargon hero with unverified stats, no `/demo` route, zero fetch timeouts
(sleeping backend = infinite spinner), offline fallback fabricates
PRR/reactions/OCR patient. Target: zero-login Ramesh workbench, 2s timeout
→ deterministic local engine fallback with honest source badge, disclaimer
everywhere, collapsed baseline pairs expandable with provenance.

## 3. Interface: `data/indian_fdc_map.json` (you author; engine consumes)
Engine loads this file if present, else `data/demo_fdc_seed.json`
(plan demo brands only, fixture-labelled — use it as the shape example).
Same shape as the seed:

```jsonc
{
  "_source": "where each composition was verified (label/formulary URL)",
  "brands": {
    "Telma-H": {
      "default_frequency_per_day": 1,
      "frequency_is_assumption": false,        // true if assumed, verify per patient
      "note": "optional clinical caveat",
      "salts": [
        { "inn": "telmisartan", "usan": "telmisartan", "dose_mg": 40,
          "atc": "C09CA07", "classes": ["arb", "antihypertensive"] },
        { "inn": "hydrochlorothiazide", "usan": "hydrochlorothiazide",
          "dose_mg": 12.5, "atc": "C03AA03", "classes": ["thiazide_diuretic"] }
      ]
    }
  }
}
```
Rules: exact INN (Glycomet-GP 1 = **glimepiride 1mg + metformin 500mg PR**,
never glibenclamide; Acitrom = acenocoumarol, never warfarin; Voveran =
diclofenac; Zerodol-P = aceclofenac+paracetamol; Meftal-Spas = mefenamic
acid+dicyclomine); paracetamol↔acetaminophen and aspirin↔acetylsalicylic
acid INN/USAN pairs; ATC + class tags (aceclofenac = NSAID, acenocoumarol =
coumarin VKA / NTI); `dose_mg: null` when strength unspecified — never invent
a dose. Unknown brand/salt must stay unmapped so the engine returns
UNASSESSED, not a guess.

## 4. Interface: `benchmark_30_cases.json` (you author/freeze)
Full schema + freeze protocol: `docs/avishkaar-v2/BENCHMARK.md`. Essentials:
top-level `benchmark_version`, `labelling` (verbatim: *"Pre-clinical
reference benchmark (n=30 constructed cases) — not clinical validation, no
patients, no outcomes."*), `cases[]` with `case_id` P01–P10/A01–A10/N01–N10,
`set`, `source` (published cases need a non-DDInter citation),
`patient{age,sex,labs{egfr_ml_min,inr,k_mmol_l,hba1c_pct},conditions}`,
`baseline_brands[]`/`added_brands[]` `{brand,dose,stable_months}`,
`lab_drift`, `expected{decomposition, must_alert_interruptive[],
drift_must_alert_interruptive[], must_not_alert_interruptive[],
must_return_unassessed_for[], max_interruptive_alerts, notes}`.
Freeze before first run:
`.venv/bin/python scripts/benchmark_30_cases.py --cases benchmark_30_cases.json --print-sha256`
— record hashes + commit. Negative control = no Major/interruptive alert
(collapsed minor/moderate counted and shown), never "zero records"
(metformin+lisinopril at eGFR 80 needs that definition in `notes`).
Deck numbers come only from `benchmark_results.json`, failures shown.

## 5. Interface: demo API (Manikanta built; UI consumes)
- `POST /api/v1/demo/evaluate` — public, synthetic-only, zero login,
  offline-capable once DB built. Extra fields rejected (no PHI smuggling).
  Request: `{"baseline":["Telma-H","Glycomet-GP 1","Atorva 20","Ecosprin 75"],
  "additions":["Zerodol-P"], "labs":{"egfr":62,"inr":null,"potassium":4.2,
  "age":68}, "baseline_reviewed":true}` — **demo labs must include
  potassium 4.2**: collapse is lab-gated and will not happen on eGFR alone,
  so a demo without K+ shows 0 collapsed and breaks the baseline story. (aliases `baseline_brands`/
  `added_brands`, flat `drugs[]` sandbox list also accepted).
  Response keys: `salts[]`, `static_alerts[]`, `static_alert_count`
  (computed — render it, never hardcode), `grouped_cards[]`,
  `collapsed_baseline[]`, `duplication_alerts[]`, `lab_alerts[]`,
  `unassessed[]`, `disclaimer`, `provenance{}`, `counts_are_computed:true`.
- `GET /health` and `GET /api/v1/health` — component readiness + loaded
  pair count; `degraded` when `data/ddinter.db` absent (rebuild steps in
  README; first build online ~29MB, then `--offline` from CSV cache).
- UI must use a 2s timeout with honest fallback badge; fallback may only
  show badged mechanistic rules / UNASSESSED — never fabricated PRR,
  reactions, or "compatible".

### Strip-scan OCR (added 23 Dec, pending re-audit — gates 21–24)
- `POST /api/v1/demo/scan-strip` multipart image + optional
  baseline/labs; `GET /api/v1/demo/scan-health` for readiness. Offline
  RapidOCR, no image leaves the machine. Warm scan ~1.75 s median
  (clean upright) — **do not apply the 2 s evaluate timeout to scan**;
  show a scanning state, allow ~10 s (rotated photos take longer).
  Force JPEG capture in UI (HEIC is rejected honestly).
- Render tiers exactly: **auto_accept** → show matched brand + salts +
  evaluation; **verify** → candidate chips, one-tap confirm
  (`confirm_brand`), NO evaluation/cards until tapped — frame the tap as
  the safety feature ("Sameeksha asks before it guesses"); **unassessed** →
  UNASSESSED banner + type-it / strip-chip fallback, never "compatible".
- Claim wording: README OCR section verbatim-ish (179,404 brand
  variants lexicon + cited overlay, composition as-listed max-2-salts,
  verify against strip). Banned: "most OTC medicines", "reads any
  strip", any OCR accuracy % — synthetic benchmark (100% core recall,
  240 PIL images) is an upper bound, not foil photography; if asked,
  say exactly that.
- Fresh clone: lexicon DB is gitignored; rebuild per README
  (`scripts/build_ocr_lexicon.py --download`). DB absent =
  `demo_seed_only` degraded provenance — surface it, don't hide it.

### Voice assistant (hybrid Sarvam + browser, deterministic core)
- UI: EN/తెలుగు toggle, push-to-talk (never always-on), 3 quick-ask chips
  ("What are my current medicines?" / "When & how long should I take
  them?" / "Is this scanned medicine safe for me?"), live transcript +
  spoken-answer card with provider badge (`Sarvam Voice` /
  `Browser Voice Fallback`) so judges see text + audio together.
- Smoothness rules: chips skip STT; local query measured 2.7–7.1 ms warm
  median on shipped route, TTS cache hit ~0.09 ms — but do NOT claim
  pre-cached chip audio instant until prewarm-of-answers fix is
  re-audited (audit-02 P0). Provider latency vendor-claimed only.
  Show Listening/Checking/Speaking states, never a frozen spinner.
  In hall noise, demo chips first, mic at the table.
- Languages en-IN/te-IN only for templates; hi-IN spoken templates are
  English until reviewed — never claim Hindi answers. Default TTS
  speaker is en/hi persona; Telugu quality untested.
- Safety rendering: OCR verify tier = voice refuses + "confirm on screen"
  prompt; topical/UNASSESSED spoken honestly; every major warning ends
  non-directive ("Do not start this medicine before speaking with your
  doctor or pharmacist"). Never render voice as diagnosis/dosing advice.
- Claims: Sarvam ₹0.49/min + ₹2/1k chars, ₹100 free; alternatives table in
  `VOICE_ALTERNATIVES.md`. Banned: "zero PHI leaves the device" for mic
  mode (cloud STT audio can't be de-identified first, Chrome
  recognition is server-based too); chips + local browser TTS voices
  are the on-device path.

## 6. Copy rules (locked, do not drift)
- Baseline: **"Static checker: 5 alerts → Sameeksha delta-first: 0 new alerts —
  baseline reviewed (date/labs)"** — 5 is the current computed count;
  render the live `static_alert_count`, and if data changes the count,
  the copy changes. Never "7", never "lab-cleared", never "0 alerts".
- Promise **"2 grouped cards"**, never "exactly 2 alerts".
- **INR slider warning:** Ramesh has no anticoagulant, so an INR slider on
  him is meaningless — omit it or disable with explanation. Never fake an
  INR effect. (INR belongs to an Acitrom case if you add one.)
- eGFR: metformin amber <45, red <30; Glycomet-GP FDC can't half-stop
  (glimepiride too); HCTZ "efficacy likely reduced, review diuretic choice".
- CDSCO: "intended/likely Class B, subject to classification, not yet
  licensed". NABH: "supports documentation for 6th-ed MOM.4.e, draft for
  sign-off". DDInter CC BY-NC-SA 4.0 attribution on slide + Q&A answer for
  commercial use (permission or KB swap).
- Latency: lookup ~0.11–0.36 ms mean; engine ~5.1 ms warm local
  (baseline median 2.97 ms) — "<15 ms engine (warm, local)" is earned,
  cold/first call ~31 ms is not. Quote warm only.
- **Benchmark denominators:** fixture burden 4 vs static 11 (5-case fixture,
  never cite), baseline static 5, +Zerodol-P static **10** — name the
  regimen in every burden sentence.
- Patient-facing text never says stop/start a medicine; clinician action
  cards = mechanism/source + option to consider + lab to consider.

## 7. Status rendering — exact copy (re-audit-01, do not drift)
Engine status precedence puts `UNASSESSED_PRESENT` above
`ACTION_REQUIRED`, so hero moments carry that enum with major cards
underneath. **Do not change engine precedence; change rendering order:**
red cards first → summary enumeration → coverage chip (secondary, amber).
Never render the raw enum `UNASSESSED_PRESENT` as the headline badge — it
reads as "system failed" exactly when the demo peaks. The sandbox fake
drug is the one place UNASSESSED headlines.

- **Baseline banner:** "0 new alerts. 5 graded baseline alerts (3 visible,
  2 collapsed — expandable), 8 pairs in DDInter with unknown severity.
  Baseline reviewed at eGFR 62, K+ 4.2." Coverage chip (secondary, amber):
  "Coverage: 8/13 pairs ungraded — not evidence of safety."
- **+Zerodol-P banner (red, first):** "2 new major action cards: Triple
  Whammy AKI + GI bleed." Secondary chip: "10 graded alerts total;
  14 unknown-severity pairs + 1 pair not in database (UNASSESSED)."
  (Quote "static 10 after Zerodol-P" only with that regimen named.)
- **eGFR 26 banner (red, first):** "1 new major lab-drift card —
  metformin contraindicated below eGFR 30 (same drugs, labs changed)."
  Secondary: "Collapse revoked: all 5 baseline alerts visible again."
- **Sandbox fake drug (UNASSESSED headlines here only):** "UNASSESSED —
  NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)."
