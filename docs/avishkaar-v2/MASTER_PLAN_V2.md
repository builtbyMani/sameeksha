# Sameeksha — Avishkaar Season 4 Winning Master Plan (v2.0 — Audited)

> **⚠️ SUPERSEDED WHERE `EXECUTION.md` CONFLICTS — read `EXECUTION.md` first.**
> This plan is kept for provenance. Its pre-audit claims are **not** quotable:
> "302k indexed" (measured loaded: 234,981 unique pairs), "7 static alerts"
> (engine-computed: 5 on the Ramesh baseline), flat "CDSCO Class B"
> (intended/likely, subject to classification, not yet licensed),
> ₹10.8L ARR / >85% gross margin (15×₹4,999 = ₹9.0L; 20% rev-share caps GM
> at 80%), "35/35 tests" (137 passed at `d4547fc` pre-fix-wave-2; re-verify
> after the fix wave), "<15 ms" without qualification (lookup ~0.11–0.36 ms
> mean; engine ~5.1 ms warm local, cold ~31 ms — quote warm only),
> ₹16–20L labour replacement, and any hardcoded
> alert count. Locked corrections: `docs/avishkaar-v2/EXECUTION.md`.
> Measured numbers: `README.md` + `docs/avishkaar-v2/GO_NO_GO.md`.
**Team:** Team Shouryanga (`Manikanta Srigade` & `Manasa`)  
**Event:** Avishkaar Season 4 Physical Finals · AITAM Tekkali · 24 Dec (9:30 AM) – 26 Dec (3:00 PM), 2026  
**Objective:** Take Sameeksha from **66/100 → 88–92/100** (Top-10 CEO Pitch → Podium / 1st Place)

---

## 1. Locked Identity (Zero Drift From Here)

Say the exact same four sentences to every mentor, judge, and CEO:

* **Product Name:** **Sameeksha** (renamed from LADIP, 25 Dec 2026) — *Longitudinal Adverse Drug Interaction Platform* (remove "Localized" everywhere).
* **12-Word Hook:** *"Medscape checks one prescription. Sameeksha catches what happens when 3 Indian doctors don't talk."*
* **Core Buyer & Wedge:** **50–300 bed Tier-2/3 Indian hospitals** paying **₹4,999–₹12,999/month** for a NABH 6th Edition discharge reconciliation workbench (replacing ₹16–20L/year of manual Pharm.D audit labor) + a locked **Post-Discharge Care Link** for the patient's family.
* **Non-Negotiable Safety Boundary:** Clinician/pharmacist decision support (**CDSCO Class B SaMD**). The patient Care Link **never** tells a patient to stop a drug or start treatment—it only flags outside strips/OTC meds and prompts them to contact their doctor/pharmacist.

---

## 2. 7-Agent Adversarial Audit (10 Landmines Caught & Fixed)

| # | Red-Team Agent | Fatal Flaw Caught | Locked Fix in Plan v2.0 |
| :---: | :--- | :--- | :--- |
| **1** | **Rules & Registration** | Potential theme mismatch (Avishkaar synthesis lists Tourism & Travel for Hidden Gem vs Sameeksha MedTech). | **P0-0 (Verify Immediately):** Confirm Sameeksha's exact registered Theme, Team Name (`Team Shouryanga`), and 2-member roster in Finals Portal/WhatsApp before check-in. |
| **2** | **Pharmacology & Data** | **US-FAERS Non-US Molecule Bug:** Aceclofenac (*Zerodol-P*) and Acenocoumarol (*Acitrom*) are not FDA-approved in the US, so exact openFDA queries can return `0` live. | Build an **INN $\leftrightarrow$ USAN + ATC Class Normalizer** (`Paracetamol` $\leftrightarrow$ `Acetaminophen`; `Aceclofenac` $\rightarrow$ `ATC M01AB / NSAID`; `Acenocoumarol` $\rightarrow$ `ATC B01AA / Coumarin VKA`). Pair exact **DDInter 2.0** + **openFDA class-level corroboration**, and pitch the US-FAERS gap as your India USP. |
| **3** | **Clinical Cardiology** | Putting *Acitrom + Ecosprin-AV* in a green "Lab-Cleared Baseline" invites clinical attack for silencing a high-bleed pair. | Switch Ramesh Rao's baseline to a textbook 4-brand Indian chronic regimen: **`Telma-H` + `Glycomet-GP 1` + `Atorva 20` + `Ecosprin 75`**. Static checkers fire 7 real low/moderate noise alerts; zero high-risk pairs are suppressed. |
| **4** | **CEO Panel & Sponsors** | Sponsors are mostly business/IT/industrial CEOs (Bombay Dyeing, Zenpaq, CCC, Instacks, Rsequence, etc.), not pharmacologists. | **Two-Register Pitch Rule:** Minutes 0–3 are pure human + business English (zero stats/medical acronyms). Technical, clinical, and regulatory depth live on **Slide 6 & Q&A**. |
| **5** | **Math & Schema** | True WHO Norén $\Omega$-shrinkage needs all 8 cells ($n_{000}\dots n_{111}$); fetching 8x openFDA calls live per triple risks timeouts. | Keep verified pairwise **PRR/ROR/$\chi^2$-Yates/Evans**; pre-cache exact 8-cell openFDA $\Omega_{025}$ for the **top 10 critical triads**; pair with a deterministic **Mechanistic Class-Triad Rule Engine** (Triple Whammy, Triple Bleed, Serotonin, Dual QT). |
| **6** | **Stage Demo & Infra** | Overhead auditorium lights ruin OCR on shiny foil strips, and free-tier cloud backends sleep or 404. | **Triple-Safe Demo:** (1) Camera OCR + **instant 1-tap visual strip photo chips** right underneath; (2) Non-sleeping FastAPI deploy + 5-min uptime ping; (3) **2-second timeout auto-failover** inside Next.js API routes with zero login wall. |
| **7** | **GTM & Investor** | "25 hospitals in 90 days" via cold sales triggers CEO skepticism. | **Channel-Led GTM:** Partner with independent **NABH Accreditation Consultants** (20% recurring referral fee; 1 consultant advises 10–15 hospitals) + **Pharm.D teaching hospital pilots**. Realistic Y1: 5 pilots in 90 days $\rightarrow$ 15 paid hospitals in 12 months (~₹10.8L ARR). |
| **8** | **Validation & Honesty** | Synthetic prescriptions that all trigger Triple Whammy look circular; uncited stats get punished. | Source the **30-Case Pre-Clinical Reference Benchmark** from 10 published clinical regimens + 10 adversarial Indian FDC/renal-drift cases + 10 true negative controls (verify *Metformin + Lisinopril* at normal eGFR 80 stays clean). Cite every slide stat in footers. |
| **9** | **Workload & Bandwidth** | Backend bottleneck on one person risks a 4 AM crash before travel. | **Balanced 50/50 Split:** Manasa owns data curation (`indian_fdc_map.json`, 30-case benchmark JSON, citations), Workbench UI, NABH PDF, 10-slide deck, clinician proof, and props. Manikanta owns DDInter/openFDA SQLite engine, Lab-Drift/Triad/$\Omega$ math, cloud + edge-failover deploy, and GitHub/test hygiene. |
| **10** | **Avishkaar Scoring** | Avishkaar scores **integrating jury suggestions** across 3 rounds + Top-10 CEO pitch (*Rush To Go* credited this for podium). | Build an in-app **Jury Changelog** tab and **Slide 9 ("48h Live Jury Changelog")**. Deliberately harvest Round 1 critiques, ship them with live Git commit hashes before Round 2, and open Round 2 by demoing *their* requested feature. |

---

## 3. Surgical "Kill vs. Replace" Table

| DELETE IMMEDIATELY (Fatal Traps) | SHIP INSTEAD (Winning Standard) |
| :--- | :--- |
| Hand-typed 16-row `data/faers.db` & circular "PROOF IT WORKS" slide | **3-Tier Evidence Stack:** Indexed **DDInter 2.0** (~302k curated DDIs) + real **`faers_real.db`** (openFDA provenance) + explicit **`NOT_ASSESSED`** state |
| Broken `85.7% / 92.3%`, `98.5/100` priority score, `"VALIDATED"` = PyTest | **Reproducible 30-Case Pre-Clinical Reference Benchmark** (Static alerts vs Sameeksha Delta alerts, 0 missed Major DDIs, 10/10 negative controls clean) |
| Silent zero / `LOW_RISK_COMPATIBLE` for unknown combos | Explicit **`UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)`** banner whenever a salt or combo is unmapped |
| Uncalibrated synergy ratio, invented `DTAS`, auto-inflated `Naranjo = Probable` | Verified **PRR/ROR/$\chi^2$-Yates** + pre-cached **WHO Norén $\Omega$-shrinkage** ($\Omega_{025} > 0$) + Mechanistic Triad rules; Naranjo only as optional PvPI checklist |
| Blind `"auto-suppress after 6 stable months"` | **Lab-Gated Attenuation:** Collapse stable low/mod baseline only when labs (`eGFR`, `INR`, `K+`) are safe; **never** auto-silence NTI/cumulative drugs (*Acitrom, MTX, Digoxin, Lithium*) |
| `"Stop immediately, initiate IV leucovorin"` directive patient text | Clinician Action Card: *(1) Mechanism & Source, (2) Safer Alternative / Dose Cap, (3) Lab to Order* + unavoidable disclaimer everywhere |
| Broken Indian mappings (`Acitrom`$\rightarrow$warfarin, `Voveran/Zerodol/Meftal`$\rightarrow$ibuprofen) | Accurate `indian_fdc_map.json`: **Acitrom** (*Acenocoumarol*), **Voveran** (*Diclofenac*), **Zerodol-P** (*Aceclofenac + Paracetamol*), **Meftal-Spas** (*Mefenamic Acid + Dicyclomine*), **Telma-H** (*Telmisartan + HCTZ*), **Ecosprin-AV**, **Shelcal-500** + 15 AYUSH herbs |
| `"50+ alerts for 8 meds"` math blunder & US-only framing | Exact pairwise math ($\binom{8}{2} = 28$ max pairs) + 100% Indian clinical story (FDCs, AYUSH nondisclosure, NABH, PvPI/ABDM) |
| Login wall, hero jargon, Gantt chart, retrospective bleeding Ramesh | **Zero-login Discharge Workbench**, **Longitudinal Risk + eGFR Curve**, interactive **eGFR/INR slider**, **jury-triggered physical strip scan** |
| PostgreSQL claim, 3 members (Manisha), Team Redemption, fork URL, broken `.pptx` symlinks, stale `24/24` badge | **Indexed SQLite** (<15ms ward-edge resilience), **Team Shouryanga (Manikanta + Manasa)**, clean primary repo matching live code, `35/35` green tests |

---

## 4. The Hero Live Demo (Ramesh Rao, 68M — Ward 4B Discharge)

### Medically Bulletproof Chronic Baseline (Stable 8 Months · eGFR 62 mL/min · BP 128/80)
1. **`Telma-H`** $\rightarrow$ `Telmisartan 40mg` (ARB) + `Hydrochlorothiazide 12.5mg` (Diuretic) *(2 legs of the Triple Whammy inside 1 pill!)*
2. **`Glycomet-GP 1`** $\rightarrow$ `Metformin 500mg` + `Glimepiride 1mg`
3. **`Atorva 20`** $\rightarrow$ `Atorvastatin 20mg`
4. **`Ecosprin 75`** $\rightarrow$ `Aspirin 75mg`

*4 Indian brands = 6 active salts ($\binom{6}{2} = 15$ possible pairs). Static pairwise checker fires **7 low/moderate noise alerts** $\rightarrow$ Sameeksha displays: **`Static Checker: 7 Alerts` vs `Sameeksha Delta-First: 0 New Alerts (Lab-Cleared Baseline — Audit Logged)`**.*

### 60-Second Stage Choreography
1. **0:00–0:10 — Baseline Comparison:** Open Ramesh Rao directly (zero login). Point to `7 Static Alerts` collapsed to `0 New Alerts`.
2. **0:10–0:25 — Jury Pulls the Trigger:** Hand physical strips (`Zerodol-P`, `Combiflam`, `Dolo-650`) to a judge. Scan their chosen strip (or tap its visual strip chip if glare hits). `Zerodol-P` unpacks to **`Aceclofenac 100mg + Paracetamol 325mg`**.
3. **0:25–0:42 — The Spike & Action Cards:** Risk Trajectory Curve spikes vertically at Day 0. **2 Red Action Cards** surface:
   * **TRIPLE WHAMMY AKI (MAJOR):** `Telma-H` (ARB + Diuretic) + `Zerodol-P` (NSAID). *Action:* Hold oral NSAID; swap to Paracetamol ($\le 2\text{g/day}$) or topical Diclofenac; order Sr. Creatinine in 72h.
   * **GI BLEED RISK (MAJOR):** `Ecosprin 75` + NSAID. *Action:* Avoid oral NSAID with low-dose Aspirin; add PPI if unavoidable.
   * *(Optional 5s bonus: Add `Dolo-650` $\rightarrow$ catches hidden cumulative Paracetamol duplication.)*
4. **0:42–0:53 — Longitudinal Mic-Drop (Zero New Drugs):** Drag **`eGFR` slider from `62` $\rightarrow$ `26 mL/min`**. **`Glycomet-GP 1` (Metformin)** flips instantaneously to **RED CONTRAINDICATION (eGFR < 30 — Lactic Acidosis Risk; Hold Metformin)** + HCTZ reduced-efficacy warning.
5. **0:53–1:00 — B2B Proof + Zero Coverage Silence:** Click **"Export NABH Discharge Reconciliation PDF"**, then open **"Live Sandbox"** and invite the judge to test `Digoxin + Amiodarone` (hits DDInter 2.0 in <20ms) or a fake drug name (returns explicit `UNASSESSED`).

---

## 5. Exact 2-Person Pre-Campus Sprint (Dec 23 — Lock by 6:00 PM)

*Mandatory sleep block for both: **2:45 AM – 8:00 AM**.*

### Block 1: Tonight (12:40 AM – 2:45 AM) — Kill the Biggest P0s
| Manikanta (Backend & DB Core) | Manasa (Registration, Data & UI Skeleton) |
| :--- | :--- |
| 1. Inspect `faers_real.db` schema; delete invented 16-row `data/faers.db` from active code & repo. | 1. **P0-0:** Verify Avishkaar Finals Portal/WhatsApp for exact Theme, Team Name, 2-member roster, and reporting slot. |
| 2. Download & index **DDInter 2.0 CSVs** into `ddinter.db` (indexed on sorted `(drug_a_norm, drug_b_norm)`, <15ms lookups). | 2. Curate **`indian_fdc_map.json`**: 100 high-frequency Indian brands + 15 AYUSH herbs mapped to exact INN + USAN + ATC class. |
| 3. Fix `requirements.txt` (`python-multipart`), verify clean `venv` install, delete broken `LADIP_*.pptx` symlinks, verify primary repo URL. | 3. Remove login wall on demo route so `/` lands directly on **Ramesh Rao, 68M**. |

> **Checkpoint #1 (2:45 AM):** Manasa pushes `indian_fdc_map.json`. Manikanta confirms `Digoxin + Amiodarone` (Major) and `FakeDrugX` (`NOT_ASSESSED`) work locally.

### Block 2: Morning (8:00 AM – 12:30 PM) — Engine, Math & Workbench UX
| Manikanta (Engine, Math & Benchmark Runner) | Manasa (Workbench UX, PDF & Benchmark Cases) |
| :--- | :--- |
| 1. Wire `indian_fdc_map.json` + INN $\leftrightarrow$ USAN/ATC normalizer + **Hidden Salt Duplication Detector**. | 1. Curate **`benchmark_30_cases.json`** (10 published clinical + 10 Indian FDC/renal-drift + 10 clean negative controls incl. *Metformin + Lisinopril* at eGFR 80) + verify all Slide 2 stat citations. |
| 2. Implement **Lab-Gated Attenuation + Organ-Drift (`eGFR`/`INR`/`K+`/`age`)** + pre-cached top-10 openFDA $\Omega_{025}$ + Mechanistic Triad rules + 3-part Clinician Action Cards + disclaimer. Remove `DTAS`, auto-Naranjo, and directive patient text. | 2. Upgrade Workbench UI: Top comparison strip (`7 Static` vs `0 Delta`), **Risk + eGFR Trajectory Curve**, interactive `eGFR`/`INR` sliders, Strip Scanner + 4 visual strip chips (`Zerodol-P`, `Combiflam`, `Dolo-650`, `Meftal-Spas`), 1-click **NABH PDF** (`jsPDF`), **Open Sandbox** tab, empty **Jury Changelog** tab. |
| 3. Fix the 1 failing unit test (`35/35` green) & run `benchmark_30_cases.py` $\rightarrow$ export `benchmark_results.json`. | 3. Buy physical props (~₹60): **Telma-H, Zerodol-P, Combiflam, Dolo-650**. |

> **Checkpoint #2 (12:30 PM):** Manasa merges Workbench UI + `benchmark_30_cases.json`. Manikanta hands over exact `benchmark_results.json` numbers for Slide 7.

### Block 3: Afternoon (12:30 PM – 5:00 PM) — Deploy, Proof & Avishkaar Deck
| Manikanta (Zero-Fail Cloud + Edge Deploy) | Manasa (Real Doctor Proof + 10-Slide Deck) |
| :--- | :--- |
| 1. Deploy FastAPI + `ddinter.db` + `faers_real.db` live (Render/Railway/Fly.io non-sleeping + 5-min uptime ping). Verify `/health` 200 OK. | 1. Call/visit **1–2 real Indian doctors or Pharm.D pharmacists**. Show Ramesh's demo + NABH PDF. Capture real name, qualification, city, and 1-sentence pilot reaction quote. |
| 2. Connect `ladip.vercel.app` with **2-second timeout Next.js edge failover** + CORS. Confirm zero PHI sent to Gemini APIs. | 2. Build brand-new **10-Slide Avishkaar S4 Deck** (zero CMR/Team Redemption leftovers, QR on Slides 1 & 5, speaker notes on every slide). |
| 3. Final README & repo audit (live URL, `35/35` badge, SQLite architecture, real benchmark table). Test on phone over 4G. | 3. Export `.pptx` + `.pdf` (laptop, USB, Drive). Print **1 QR desk card** + **2 sample NABH Discharge PDFs**. |

### Block 4: Final Sync & Rehearsal (5:00 PM – 6:00 PM — Together)
1. Run **3 timed 5-minute rehearsals** with physical strips (target: **4:45**).
2. Record a **60-second 1080p offline backup video** of the live demo.
3. Drill Red-Team Q&A (15 seconds max per answer).
4. Pack check: 4 strips, printed QR + 2 NABH PDFs, USB-C/HDMI dongle, chargers, power bank, hotspot data pack.

---

## 6. 10-Slide Avishkaar Deck Map & 5-Minute Choreography

| Slide | Headline & Core Visual | Owner | Time |
| :---: | :--- | :---: | :---: |
| **1** | **Sameeksha — Delta-First Medication Safety Firewall** · 12-word hook · **Big QR (`ladip.vercel.app`)** · Team Shouryanga | Manasa | 0:20 |
| **2** | **Why Indian Patients Fall Through the Cracks** · Cross-doctor fragmentation + hidden FDCs + ~60% AYUSH/OTC (~19% disclosed) + **~90% clinician alert override rate** (cited in footer) | Manasa | 0:35 |
| **3** | **Why Free Checkers & Single-Clinic EMRs Miss This** · Clean matrix: Medscape / DDInter 2.0 vs Eka Care vs **Sameeksha** | Manasa | 0:25 |
| **4** | **The 3-Layer Mechanism (Zero Jargon)** · `Telma-H` + `Zerodol-P` $\rightarrow$ Delta + Lab-Drift Filter $\rightarrow$ Action Card + NABH PDF + Locked Care Link | Manikanta | 0:25 |
| **5** | **LIVE DEMO (Switch Straight to App)** · Big QR · Hand strips $\rightarrow$ **Zerodol-P + eGFR `62`$\rightarrow$`26` + NABH PDF + Live Open Sandbox** | Manikanta | 1:20 |
| **6** | **Honest Evidence, Speed & Safety Architecture** · DDInter 2.0 (302k) + real openFDA PRR/ROR/$\Omega$ + INN $\leftrightarrow$ USAN Indian FDC bridge + `NOT_ASSESSED` fail-safe + <15ms SQLite + zero-PHI DPDP | Manikanta | 0:30 |
| **7** | **Pre-Clinical Reference Benchmark & Clinician Proof** · 30-case before/after bar chart (0 missed Major DDIs, 10/10 negative controls clean) + **real Indian doctor quote** | Manasa | 0:30 |
| **8** | **Business Model, Channel GTM & Regulatory Shield** · NABH Tier-2/3 hospitals (**₹4,999–₹12,999/mo**) via **NABH Consultants (20% rev-share) + Pharm.D pilots** · Y1: 15 paid (~₹10.8L ARR, >85% GM) · **CDSCO Class B SaMD** | Manasa | 0:35 |
| **9** | **48-Hour Avishkaar Jury Changelog** *(Populated live on campus)* · Round 1 & Round 2 judge critiques $\rightarrow$ exact Git commits shipped | Manikanta | 0:10 |
| **10** | **90-Day AP/Telangana Pilot Roadmap & Team** · 5-hospital pilot corridor (Vizag–Srikakulam–Vijayawada–Hyderabad) $\rightarrow$ HMIS/ABHA FHIR API · Team Shouryanga + Repeat QR | Manikanta | 0:10 |

---

## 7. On-Campus 48-Hour Execution (24 Dec – 26 Dec)

* **24 Dec Morning (Setup):** Verify cloud API + hotspot + MacBook `localhost` failover. Lay out QR standee, 4 physical strips, and printed NABH PDFs.
* **24 Dec Afternoon (Round 1):** Deliver 60s Zerodol-P + eGFR demo; let judge test Open Sandbox. **Manasa transcribes every judge critique word-for-word.** End by asking: *"What is the #1 safeguard you'd want us to ship before Round 2?"*
* **24 Dec Night – 25 Dec Morning (Feedback Sprint):** Manikanta ships top 2 technical/clinical judge requests with clean Git commit hashes + updates in-app **Jury Changelog**. Manasa updates **Slide 9** and refines any mentor-flagged slides.
* **25 Dec (Round 2):** **Open Round 2 by demoing Round 1's shipped judge feature live**, then show 30-case benchmark + clinician quote + NABH Consultant GTM.
* **25 Dec Night – 26 Dec Morning (Round 3 & Code Freeze):** **Freeze code 3 hours before Top-10 announcements.** Final smoke test on phones + laptop; verify offline backup video.
* **26 Dec Afternoon (Top-10 CEO Pitch):** Pure CEO English (Register A), tactile physical strip + eGFR slider, hand physical NABH PDF to lead CEO, close on 48h execution velocity.

---

## 8. Red-Team Q&A Kill-Shot Matrix (15-Second Answers)

| Judge Attack | 15-Second Counter-Strike |
| :--- | :--- |
| **"Eka Care already has 33k clinics & DDI alerts."** | *"Eka only sees prescriptions inside Eka EMR and fires static alerts. Indian elderly patients visit 3 clinics on paper slips + buy OTC FDCs. Sameeksha is EMR-agnostic, unpacks outside strips, and runs lab-gated delta triage. Eka is a Phase-2 API customer."* |
| **"DDInter 2.0 and Medscape are free."** | *"They don't unpack `Zerodol-P` or `Telma-H`, don't track eGFR drift across visits, and don't export NABH reconciliation logs. Hospitals pay ₹4,999/mo to replace ₹16L/yr of manual Pharm.D audit labor and protect TPA/CGHS accreditation."* |
| **"FAERS has reporting bias—you can't predict risk!"** | *"100% agree—we never claim FAERS predicts individual risk. Clinical severity comes from curated DDInter 2.0 and KDIGO/Beers rules. Real openFDA PRR/ROR/$\Omega$ is strictly a transparent secondary corroboration signal with sample counts shown."* |
| **"What if a drug isn't in your database?"** | *"Any unmapped salt or unassessed combo explicitly returns `UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)`. We never show false safety."* |
| **"Isn't silencing chronic alerts dangerous?"** | *"We banned blind time-based suppression. Narrow-therapeutic-index drugs like Acitrom, Methotrexate, Digoxin, and Lithium are never auto-silenced. Standard pairs collapse only when recent labs are safe and wake up automatically on lab drift."* |
| **"What about CDSCO regulation & liability?"** | *"Positioned as CDSCO Class B SaMD—clinician-in-the-loop decision support with mandatory human sign-off and override logging. The patient Care Link never issues stop/start medical commands."* |
| **"Why SQLite instead of PostgreSQL?"** | *"Indexed SQLite gives sub-15ms edge speed and full offline resilience for Tier-2/3 hospital wards with flaky Wi-Fi. Multi-tenant audit logs migrate cleanly to PostgreSQL via SQLAlchemy."* |

---

## 9. Final Go / No-Go Gate (Must Be 10/10 Green Before Entering Hall)

- [ ] Finals Portal confirms exact **Theme**, **Team Shouryanga**, and **2-member roster** (`Manikanta + Manasa`).
- [ ] `ladip.vercel.app` opens on a random phone over 4G in `<3s` with **zero login wall** and **zero 404s**.
- [ ] Zero invented 16-row FAERS rows exist anywhere in code, live app, or GitHub; `ddinter.db` + `faers_real.db` are live.
- [ ] `Digoxin + Amiodarone` returns real DDInter Major severity; `ZylopheneX + Telma-H` returns explicit `UNASSESSED`.
- [ ] `Zerodol-P` on Ramesh's 4-brand baseline fires **Triple Whammy AKI + GI Bleed**, and dragging **`eGFR 62` $\rightarrow$ `26`** wakes up **Metformin RED** with zero new drugs.
- [ ] `pytest` is **100% green**, `benchmark_results.json` shows **10/10 negative controls clean** (incl. *Metformin + Lisinopril* at normal eGFR), and README matches deck 100%.
- [ ] Zero directive patient commands appear anywhere; clinical disclaimer appears on screen and NABH PDF.
- [ ] At least **1 real Indian doctor/pharmacist quote** is on Slide 7, and every slide stat has a verified footer citation.
- [ ] **4 physical strips**, **printed QR card**, **2 printed NABH PDFs**, and **60s offline backup video** are packed.
- [ ] Full 2-person pitch rehearsed cold in **$\le 4:45$** with zero jargon in the first 3 minutes.