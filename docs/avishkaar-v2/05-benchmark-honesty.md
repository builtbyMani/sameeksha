# Agent E — Benchmark, Deck & Honesty / Go-No-Go Audit
**Scope:** Master Plan v2.0 (`LADIP_Avishkaar_S4_Winning_Master_Plan_0_ty7b.md`) vs `ladip-jury-audit/` (00,04,05,06,08,09) + `proactivity/ladip-war-plan-claims-verified-2026-12-23.md`. Read-only audit; this file is the only write.
**Date:** 23 Dec 2026 (pre-build). Nothing below is a result — every number must be earned by a run tonight.

## 0. Verdict in one paragraph
The plan's honesty *direction* is right (kill 85.7%, kill invented FAERS, NOT_ASSESSED, cite footers), but it still pre-writes its own results: "7 static alerts → 0", "0 missed Major, 10/10 clean", "<15 ms", "88–92/100", "~₹10.8L ARR, >85% GM", "CDSCO Class B", "replacing ₹16–20L/yr Pharm.D labour" are all stated as facts before any of them is measured or sourced. That is exactly the failure mode the jury audit punished (04: sensitivity 85.7%→**78.6%**, specificity **50% on n=2**, metformin+lisinopril false-fires; 00 P0-1/3/4). **Rule for tonight: the deck may only contain numbers that exist in `benchmark_results.json`, a test log, or a footer citation. Everything else is labelled "hypothesis / target / to be confirmed" or deleted.** Two extra landmines found in this pass: (a) **>85% gross margin contradicts the plan's own 20% consultant rev-share** (20% of revenue out caps GM at 80% before hosting/support); (b) **₹10.8L ARR does not follow from 15 × ₹4,999** (= ₹9.0L) — it silently assumes a tier mix averaging ₹6,000/mo. State the mix or change the number. Also carried from verified-claims sheet + build-start check: `faers_real.db` was found byte-identical to the invented 16-row `faers.db` — **no slide may say "real openFDA" until a genuinely re-queried DB with provenance (query strings, dates, corpus N) exists and is the one the live app reads.**

---

## 1. The 30-case benchmark — design that cannot be gamed (or caught gaming)

### 1.1 Honest labelling (non-negotiable wording)
- Name everywhere: **"Pre-clinical reference benchmark (n=30 constructed cases) — not clinical validation, no patients, no outcomes."**
- Never: "validated", "sensitivity 100%", "clinically proven", "PROOF IT WORKS". Report **counts with denominators** (`9/10`, `0/10`) and, if a % is shown, a Wilson 95% CI beside it. On n=10, 10/10 = 72–100% CI — saying so out loud is a credibility *gain* with a clinical judge (04 §1).
- Slide 7 chart must show failures if any exist. A benchmark with a visible miss + root cause beats a suspicious perfect score (the 85.7% lesson).

### 1.2 Anti-gaming protocol (this is what makes it defensible in Q&A)
1. **Freeze before tuning.** `benchmark_30_cases.json` (cases + expected outcomes + citations) is committed and hashed **before** the runner is first executed against the final engine. Record `cases_sha256` + git commit in `benchmark_results.json`. Any case/expected edit after seeing results ⇒ bump `benchmark_version`, rerun **all 30**, and keep the old results file. No silent case swaps.
2. **Expected outcomes authored from sources, not from engine output.** Each positive case's `expected.must_alert` cites the source that says the interaction is Major/contraindicated (DDInter record, label, guideline, published case). If the only source is "DDInter says Major" and the engine *is* DDInter lookup, say so — that case tests plumbing/decomposition, not discovery. At least the 10 published cases must have a non-DDInter source (case report / label / guideline) so the set isn't purely circular.
3. **Comparator is defined, not vibes.** "Static checker" = *same* DDInter data, all unordered salt pairs, every Minor/Moderate/Major record shown interruptively, no delta/lab gating, no FDC decomposition beyond salt list. LADIP = same data + decomposition + delta/lab gating. Same input, same database — the only difference is the claimed innovation. Alert-reduction % is then arithmetic, not marketing.
4. **Negatives are real negatives.** A negative control = no Major DDInter record **and** no lab contraindication **and** guideline-consistent co-prescription. Minor/Moderate records may exist; expected outcome is "no *interruptive* (red) alert", and any collapsed minor alerts are counted and shown. Do **not** define negative as "zero records" — DDInter will embarrass that live.
5. **Known trap — metformin + lisinopril:** in the old FAERS layer this pair false-fired (PRR 2.03, χ² 282, a=544; 04 §1). It may only be a negative control for the **DDInter+lab engine at eGFR 80**, with expected = "no Major/interruptive alert". If any FAERS/Evans signal is still displayed for it, the case must be moved to adversarial set as a *known false-positive disclosure* case. Decide by what the shipped UI shows, and write the decision in the case `notes`.
6. **Coverage honesty is scored, not assumed.** ≥3 cases contain an unmapped/fake salt; pass = explicit `UNASSESSED` (never silent zero / LOW_RISK). This directly answers jury P0-4.
7. **No cherry-picked latency.** Report median + p95 over the 30 cases on the deployed URL (and localhost separately), cold vs warm stated. "<15 ms" only if p95 earns it.
8. **Reproducibility pack:** one command (`python benchmark_30_cases.py`) regenerates `benchmark_results.json` from the frozen cases file; README links both files + the commit hash. Judge can rerun it — that's the flex.

### 1.3 Metrics (report all; headline only the first three)
| Metric | Definition | Gaming guard |
|---|---|---|
| Major-alert recall (counts) | positives where every `must_alert` fired interruptively / 20 positive cases (10 published + 10 adversarial) | expected frozen pre-run; misses listed by case ID |
| False-interruptive rate | negative controls with ≥1 red alert / 10 | negatives defined §1.2.4; collapsed minors still counted |
| Alert burden vs static | total interruptive alerts LADIP vs static comparator, same 30 inputs; % reduction | comparator defined §1.2.3, same DB |
| Suppression safety | Major pairs present in input but collapsed by delta/lab gating (must be 0; any >0 = P0 fail) | computed from full pair list, not UI |
| Coverage honesty | unmapped-salt cases returning UNASSESSED / all such cases (must be 100%) | fake salts included deliberately |
| FDC decomposition accuracy | brands correctly unpacked to salts+doses / brands in cases | expected salts in JSON, incl. hidden duplicates |
| Lab-drift flip accuracy | drift cases where alert state changes correctly with lab-only change / drift cases | paired before/after in one case |
| Latency | median/p95 ms per case, deployed + local | §1.2.7 |

Explicitly **not** metrics: sensitivity/specificity as clinical performance, priority-score accuracy, "alerts prevented harm", any patient outcome.

### 1.4 The 30 cases (structure + required content; citations to be filled & verified by Manasa — a case without a verified citation does not count as "published")
**A. Published / guideline-anchored positives (P01–P10)** — each needs: regimen as in source, source citation (journal/label/guideline + URL/DOI), the Major interaction the source documents. Suggested archetypes (verify each against a real source before locking; do not invent the citation):
P01 warfarin+aspirin+NSAID bleed · P02 MTX+TMP-SMX myelosuppression · P03 simvastatin+amiodarone dose-cap myopathy · P04 clopidogrel+omeprazole CYP2C19 · P05 digoxin+amiodarone toxicity · P06 ACEi+K-sparing diuretic hyperkalaemia · P07 SSRI+tramadol serotonin syndrome · P08 QT pair (e.g. ondansetron+macrolide) · P09 triple whammy from a published AKI case/cohort · P10 anticoagulant+dual antiplatelet (triple therapy) bleed. *(P01–P03 triples previously false-negatived in FAERS a=0 — fine here: expected is DDInter/rule-based; if FAERS layer disagrees, UI must not contradict the red card.)*

**B. Adversarial Indian FDC / renal-drift (A01–A10)** — the differentiator set:
A01 Ramesh baseline + Zerodol-P (triple whammy + GI bleed) · A02 Ramesh + Combiflam (ibuprofen: bleed + aspirin cardioprotection block) · A03 Zerodol-P + Dolo-650 hidden paracetamol duplication (cumulative dose computed) · A04 eGFR 62→26 lab-only flip: metformin RED + HCTZ efficacy warning, zero new drugs · A05 Glycomet-GP at eGFR 26 from the start (contraindication on entry, not just slider) · A06 Ecosprin-AV + separate atorvastatin brand = hidden statin duplication · A07 Acitrom + NSAID (NTI drug: must **never** be delta-collapsed, INR context) · A08 Meftal-Spas + anticoagulant/SSRI (mefenamic acid hidden NSAID) · A09 AYUSH herb (e.g. ashwagandha/guggul from the 15-herb map) + sedative/anticoagulant — expected per sourced herb record, or UNASSESSED if unsourced (honesty either way) · A10 fake/unmapped salt (`ZylopheneX`) + Telma-H ⇒ UNASSESSED, plus one real pair in same regimen still alerts (partial-coverage behaviour).

**C. Negative controls (N01–N10)** — guideline-consistent, eGFR/labs normal, expected: no red alert (collapsed minors counted):
N01 metformin+lisinopril @ eGFR 80 (see trap §1.2.5) · N02 Ramesh 4-brand baseline alone (the "7→0" claim lives or dies here — count is whatever the run says) · N03 amlodipine+atorvastatin · N04 levothyroxine+amlodipine (timing note ≠ red) · N05 paracetamol ≤2 g/day + telmisartan · N06 metformin+sitagliptin @ eGFR 80 · N07 aspirin 75 + atorvastatin (post-MI standard) · N08 losartan+amlodipine FDC alone · N09 pantoprazole+clopidogrel (the safer PPI choice vs P04) · N10 inhaled salbutamol+budesonide + metformin (non-systemic route). *Each N-case still needs a one-line justification source (guideline/label/DDInter severity check) in `notes` — "we think it's fine" is how specificity 50% happened.*

### 1.5 Exact JSON schema (contract for Manikanta's runner — freeze this)
```jsonc
// benchmark_30_cases.json
{
  "benchmark_version": "1.0.0",
  "frozen_at": "2026-12-23T..+05:30",        // set at freeze commit
  "labelling": "Pre-clinical reference benchmark (n=30 constructed cases). Not clinical validation.",
  "comparator_definition": "Static = same DDInter data, all salt pairs, all severities interruptive, no delta/lab gating.",
  "cases": [
    {
      "case_id": "A01",                        // P01-P10 | A01-A10 | N01-N10, unique
      "set": "published|adversarial|negative",
      "title": "Ramesh baseline + Zerodol-P",
      "source": {                              // required for published; justification for others
        "type": "case_report|guideline|label|ddinter|constructed",
        "citation": "Authors, journal, year",   // null only if type=constructed
        "url_or_doi": "https://…",
        "verified_by": "Manasa", "verified_at": "2026-12-23"
      },
      "patient": { "age": 68, "sex": "M",
        "labs": { "egfr_ml_min": 62, "inr": null, "k_mmol_l": null, "hba1c_pct": 6.9 },
        "conditions": ["HTN","T2DM"] },
      "baseline_brands": [                     // chronic, stable — delta engine may collapse low/mod
        {"brand":"Telma-H","dose":"1 tab OD","stable_months":8}
      ],
      "added_brands": [ {"brand":"Zerodol-P","dose":"1 tab BD","stable_months":0} ],
      "lab_drift": null,                       // or {"field":"egfr_ml_min","from":62,"to":26}
      "expected": {
        "decomposition": {"Telma-H":["telmisartan 40mg","hydrochlorothiazide 12.5mg"]},
        "must_alert_interruptive": [           // [] for negatives
          {"rule_or_pair":"triple_whammy_arb_diuretic_nsaid","severity":"major",
           "salts":["telmisartan","hydrochlorothiazide","aceclofenac"]}],
        "must_not_alert_interruptive": ["…"],   // pairs/rules that must stay collapsed/absent
        "must_return_unassessed_for": [],      // salts, e.g. ["zylopenex"] in A10
        "max_interruptive_alerts": 2,          // burden ceiling per case
        "notes": "Why this expected outcome is clinically right, with source pointer."
      }
    }
  ]
}
```
```jsonc
// benchmark_results.json  (runner output — deck numbers come ONLY from here)
{
  "benchmark_version":"1.0.0","cases_sha256":"…","git_commit":"…","run_at":"…",
  "engine":{"ddinter_records_loaded":0,"ddinter_atc_groups_present":["…"],
            "faers_layer":"absent|real_openfda|class_level","app_version":"…"},
  "per_case":[{"case_id":"A01","pass":true,"interruptive_alerts":2,
    "static_interruptive_alerts":9,"must_alert_fired":["triple_whammy_…"],
    "must_alert_missed":[],"false_interruptive":[],"unassessed_returned":[],
    "decomposition_ok":true,"suppressed_major_pairs":0,"latency_ms":0}],
  "summary":{"major_recall":"x/20","false_interruptive":"x/10",
    "alert_burden":{"ladip_total":0,"static_total":0,"reduction_pct":0},
    "suppression_safety_major_collapsed":0,"coverage_honesty":"x/x",
    "decomposition":"x/x","lab_drift_flips":"x/x",
    "latency_ms":{"median":0,"p95":0,"environment":"deployed|localhost"},
    "failures":[{"case_id":"…","what":"…","root_cause":"…"}]}
}
```
Runner rules: exit non-zero if `suppressed_major_pairs>0` or coverage honesty <100% (safety gates, not vanity metrics); never edit cases file; print failures, don't hide them.

---

## 2. Claim-by-claim audit — Slides 1–10 + plan text
Verdict key: ✅ say it (with footer) · ⚠️ say only in safe wording · ❌ cut / do not say until earned.

| # | Claim (where) | Verdict | Evidence / problem | Safe wording + footer |
|---|---|---|---|---|
| 1 | "66 → **88–92/100**, podium/1st" (plan objective) | ❌ external | Internal target; verified sheet: do-not-say. No rubric guarantees it. | Internal only. Never on slide/README/Q&A. |
| 2 | 12-word hook "Medscape checks one prescription…" (S1) | ⚠️ | Medscape checks multi-drug lists; hook implies otherwise — a judge who uses Medscape will correct you. | Keep as hook only if Q&A answer concedes: "Medscape checks the list you type, in one sitting. It doesn't know the strip bought outside, the other doctor, or last month's eGFR." |
| 3 | "**~90%** clinician alert override" (S2) | ✅ w/ footer | Real: 2024 meta-analysis pooled 90% (95% CI 85.6–95.0, 570,776 Rx) — but non-Indian EHR data; many overrides appropriate (08 §A). "90–96% ignored" = cherry-pick, cut. | "~9 in 10 DDI alerts are overridden where electronic alerts exist (2024 meta-analysis, pooled 90%). Most overrides are sensible — the danger is the one critical alert buried among them. In most of India there's no alert at all." Footer: journal + year + CI. |
| 4 | "~**60%** AYUSH/OTC, ~**19%** disclose" (S2) | ⚠️ | Source is narrower than claim: Indian J Pharmacol 2015, tertiary hospital — 60% **of CAM-using patients** took it concomitantly with allopathic meds; 19% told doctor; 7% were asked (08). Not "60% of Indians use AYUSH/OTC". | "In an Indian tertiary-hospital study, 60% of complementary-medicine users took it alongside allopathic drugs — only 19% told their doctor." Footer: Indian J Pharmacol 2015 + PMC link. |
| 5 | Competitor matrix Medscape/DDInter/Eka vs LADIP (S3); Q&A "Eka **33k clinics**" | ⚠️/❌ | 33k unverified in audits (05: Eka claims 110M+ records, EMR ₹16,999/yr, already markets "longitudinal + no alert fatigue"). Strawman ticks = punished (09). | Verify Eka's current public claim + date it in footer, or drop the number: "Eka Care already markets longitudinal records + low-fatigue alerts inside its EMR." Matrix cells must be checkable facts (free/paid, FDC unpacking Y/N, lab-drift Y/N, NABH export Y/N) — test Medscape/DDInter on Zerodol-P yourselves and screenshot it. |
| 6 | "Static **7 alerts** → LADIP **0**" Ramesh baseline (S4/S5, demo) | ❌ until run | Pre-written result. DDInter bulk CSVs cover only 8/14 ATC groups, **cardiovascular (C) missing** (verified sheet) — telmisartan/HCTZ/aspirin pairs may not even be in the download, so "7" may be un-reproducible from shipped data. Also "0 = lab-cleared" must not hide that collapsed alerts exist. | Whatever N02/A01 actually return: "Static checker fires N alerts on his stable list; LADIP collapses the N known-stable low/moderate ones (audit-logged, one tap to expand) and fires only on what's new." Show collapsed count, never bare "0 alerts = safe". |
| 7 | Triple-whammy + GI-bleed cards; eGFR 62→26 metformin flip (S5) | ✅ mechanism | Clinically sound (verified sheet; metformin contraindicated eGFR<30). Paracetamol ≤2 g/day cap + topical diclofenac + 72 h creatinine = reasonable clinician actions. | Keep, with disclaimer on screen. Don't claim Ω₀₂₅>0 for aceclofenac specifically — class-level only, labelled as such (aceclofenac/acenocoumarol not FDA-approved; exact FAERS ≈ 0). |
| 8 | "DDInter 2.0 **302k** curated records" (S6) | ✅ w/ footer + ⚠️ licence | Real: 302,516 DDI records, 2,310 drugs (NAR 2025). But (a) shipped bulk subset may be far smaller (ATC-C missing) — state records **actually loaded**; (b) licence reported **CC BY-NC-SA (non-commercial)** — "we sell a product built on DDInter" needs the licence answer ready. | "Built on DDInter 2.0 (302,516 graded records, NAR 2025); our local index holds N records [from results JSON]. Research/demo use under CC BY-NC-SA; commercial licence / licensed source is a post-pilot step." |
| 9 | "Real openFDA PRR/ROR/**Ω-shrinkage**" (S6) | ❌ until rebuilt | `faers_real.db` ≡ invented 16-row DB at build start; Ω needs 8-cell counts, top-10 triads pre-cache is plan, not fact. FAERS ≠ risk/prediction (04). | Only claim layers that exist in shipped code with provenance. Safe: "DDInter severity is primary; openFDA disproportionality, where shown, is a secondary corroboration signal with counts — it does not predict individual risk." If Ω isn't computed+tested, delete Ω from slide. |
| 10 | "**<15 ms** SQLite / <20 ms sandbox" (S6, demo) | ❌ until measured | No measurement in plan. | Report benchmark median/p95 + environment. "Sub-second" is safe until then. |
| 11 | "100+ Indian brands + 15 AYUSH herbs" (S6/architecture) | ⚠️ | Count the actual `indian_fdc_map.json` entries that pass decomposition tests; AYUSH entries need sourced interactions or UNASSESSED behaviour. | "N Indian brands mapped salt-by-salt (list in repo)" with real N. |
| 12 | "0 missed Major, **10/10** negative controls clean" (S7) | ❌ until run | Pre-written benchmark result — the exact sin of 85.7%. | Fill from `benchmark_results.json` only, counts + "pre-clinical, n=30" label + failures shown if any. |
| 13 | Real doctor quote (S7) | ⚠️ | Only with real name/qualification/city + consent to quote; a paraphrased/friendly quote presented as validation = fabrication risk. | Quote verbatim, label "pilot-interest reaction, not clinical validation". No quote ⇒ slide says "clinician interviews in progress" — do not invent. |
| 14 | **₹4,999–₹12,999/mo**; ₹249/doctor API (S8) | ⚠️ hypothesis | Inside audit benchmark (₹50k–2L/hospital/yr; module ₹199–499/doctor/mo; whole EMR ₹12–18k/doctor/yr — 06), but no buyer has agreed to it. Note ₹12,999×12=₹1.56L is top of module range for 100–300 beds — expect pushback vs full HMS ₹2–8L/yr. | "Pricing hypothesis: ₹4,999/mo (50–100 beds)…" Footer: benchmark sources. Never "hospitals pay". |
| 15 | "Replacing **₹16–20L/yr** manual Pharm.D audit labour" (plan §1, Q&A) | ❌ | No source in any audit; implies ~4–5 Pharm.D salaries replaced by a ₹60k tool — CEO arithmetic will kill it, and it contradicts "pharmacist-in-the-loop". | Cut. Replace: "supports the pharmacist's NABH reconciliation audit" + pilot-measured time-per-discharge as the KPI you'll prove. |
| 16 | "15 paid hospitals, **~₹10.8L ARR, >85% GM**" (S8) | ❌ as stated | Math: 15×₹4,999×12=₹9.0L; ₹10.8L needs avg ₹6,000/mo tier mix (unstated). >85% GM contradicts 20% consultant rev-share (caps at 80% pre-costs). 6–19-month hospital sales cycles (06) vs "15 paid in 12 months" needs the channel math shown. | "Year-1 target (hypothesis): 5 pilots → 15 paid hospitals; at a stated tier mix that's ~₹X ARR before 20% channel share." Show mix; drop GM% or compute it honestly net of rev-share+hosting+support. |
| 17 | NABH consultants: "1 advises **10–15 hospitals**, 20% recurring" (S8) | ⚠️ | Plausible channel, numbers unsourced in audits. | Label as GTM hypothesis to validate in pilot outreach; don't present 10–15 as researched fact without a source/name. |
| 18 | **NABH** 6th Ed discharge reconciliation (S4/S8/PDF) | ✅ w/ footer | Verified: 6th Ed effective 1 Jan 2025, MOM.4.e Core — reconciliation at transitions incl. discharge; form covers duplicates/omissions/interactions. | Cite MOM.4.e exactly. ❌ extensions: "NABH requires LADIP", "protects TPA/CGHS accreditation" (Q&A) — unsourced, cut. Say "designed to produce the reconciliation record MOM.4.e asks for". |
| 19 | "**CDSCO Class B SaMD**" (S1/S8/Q&A) | ❌ flat claim | Verified sheet: final medical-device-software guidance 21 Jul 2026; class depends on intended use/severity/how much output drives decision; lay (patient) users push class up; guidance dropped "SaMD". Patient Care Link is the class-raising feature. | "Clinician-facing medical device software, human-in-the-loop, intended-use statement written to inform; classification to be confirmed with CDSCO." Keep Care Link non-directive and say why. |
| 20 | "Zero PHI to LLMs / DPDP" (S6) | ⚠️ | Only if code audit confirms no Gemini/external call carries patient data; DPDP compliance is a programme, not a feature. | "No patient data sent to external LLMs in the demo build (verifiable in repo); DPDP-aligned design, formal compliance pre-pilot." |
| 21 | "35/35 tests green" (plan, README) | ⚠️ | Tests ≠ validation (04 §5); count must match actual pytest run at freeze. | "35/35 unit tests (arithmetic, decomposition, fail-safe states) — unit tests, not clinical validation." |
| 22 | Physical strips incl. Zerodol-P (demo/props) | ⚠️ | Zerodol-P is Schedule H (prescription-only) per verified sheet. | Empty/demo strips or printed strip cards + OTC props; don't build demo on buying Rx medicine. |
| 23 | Registration theme / roster (S1, gate) | ⚠️ P0-0 | Tourism-vs-MedTech mismatch risk + 2-member roster (Manikanta+Manasa) vs old 3-member decks (09). | Verify in portal/WhatsApp before anything is printed; deck/README/app all say Team Shouryanga, 2 members, same theme wording as portal. |
| 24 | "India's first / only", patent, lives saved, TAM crores | ❌ | All flagged do-not-say (verified sheet, 06, 08). Eka alone refutes "first longitudinal". | Differentiation = specific, checkable: Indian FDC unpacking + delta/lab gating + NABH PDF + UNASSESSED honesty. |

**Slide footer rule:** every number on S2/S3/S6/S7/S8 gets an 8pt footer: source + year (+ "hypothesis/target" where applicable). If Manasa can't verify the citation tonight, the number comes off the slide — no exceptions, that's the plan's own rule (§4 of user brief) enforced.

---

## 3. Deliverables list (deck / README / Q&A)
**Deck (10 slides per plan §6, PPTX + PDF, both laptops + phone + USB):** speaker notes every slide; QR (live URL) S1+S5+S10; footers per §2; S7 numbers pasted from `benchmark_results.json` (screenshot of file in appendix); S9 changelog slide blank-but-structured for rounds; appendix slides: (i) benchmark table incl. failures, (ii) worked PRR/ROR example with counts, (iii) pricing-hypothesis arithmetic, (iv) regulatory intended-use statement, (v) DDInter licence line. Metadata scrubbed (author = Team Shouryanga, no template residue, no CMR/Redemption/Manisha anywhere — grep the PPTX text). 5-min cut rehearsed ≤4:45; 60 s demo-only cut; CEO cut (Register A only).
**README (must match deck 100%):** one-liner + live URL + QR; what it is/isn't (pre-clinical, clinician-in-loop, disclaimer); architecture as shipped (SQLite, records actually loaded, FAERS layer status truthful); benchmark section linking frozen cases + results + rerun command; test count from actual run; data sources + licences (DDInter CC BY-NC-SA, openFDA); team (2) + roles; no 85.7/98.5/DTAS/PostgreSQL/"Localized"/fork URL. Broken `LADIP_*.pptx` symlinks removed.
**Q&A pack (15 s answers, plan §8 corrected per §2):** Eka (no 33k), free checkers, FAERS bias, unknown drug ⇒ UNASSESSED, suppression safety (NTI never silenced + lab wake-up), CDSCO (safe wording #19), SQLite, DDInter licence, "is 30 cases validation?" (no — pre-clinical reference benchmark, here's the pilot KPI plan), "who pays first + price = hypothesis", Schedule H props, theme/roster. Each answer: claim → evidence pointer (slide/file/commit) → limit admitted. Drill with the failures from the benchmark run, not just the wins.
**Physical/print:** QR desk card, 2 sample NABH PDFs (with disclaimer + sign-off line), strip cards/empty strips, offline 60 s video, hotspot + dongle + chargers.

## 4. Final go/no-go checklist — mapped to tests (all must be green; any ❌ = fix or cut the claim, not "hope")
| # | Gate | Test / evidence artefact | Pass bar |
|---|---|---|---|
| G1 | Registration theme + Team Shouryanga + 2-member roster confirmed | Portal/WhatsApp screenshot saved | Exact match deck/README/app |
| G2 | No invented FAERS anywhere | `grep` repo+deck+README for old scores (85.7, 98.5, DTAS); DB provenance file present | Zero hits; FAERS claim matches shipped DB |
| G3 | DDInter actually loaded, demo pairs hit | Runner `engine.ddinter_records_loaded` + pair tests: digoxin+amiodarone, telmisartan/HCTZ+aceclofenac class path | Records count stated honestly; demo pairs return expected severity or slide/demo changed |
| G4 | Coverage honesty | A10 + sandbox fake-drug test | UNASSESSED 100%, never silent zero |
| G5 | Hero demo | A01/A02/A04 scripted run on deployed URL + localhost | Triple-whammy + bleed cards; eGFR flip; collapsed baseline count = measured N |
| G6 | Benchmark frozen & run | `cases_sha256` + commit in results; rerun reproduces summary | Counts on S7 = results JSON exactly; failures disclosed |
| G7 | Suppression safety | Runner safety gate | `suppressed_major_pairs = 0` |
| G8 | Unit tests | `pytest` log at freeze commit | 100% green; count quoted = actual |
| G9 | Live URL zero-login | Fresh phone, 4G, incognito: load <3 s, demo completable, backend-kill failover tested | No login wall, no 404, failover works |
| G10 | Safety text | UI + PDF + Care Link grep for directive commands; disclaimer present | Zero stop/start patient commands |
| G11 | Citations | Footer audit S2/S3/S6/S7/S8 vs §2 table | Every number sourced or labelled hypothesis or removed |
| G12 | Business math | S8 arithmetic check (tier mix, ARR, GM net of 20%) | Numbers recompute from stated assumptions |
| G13 | Doctor quote | Name/qualification/city + consent note | Verbatim or slide reworded |
| G14 | Props & backups | Pack check: strip cards, QR card, 2 PDFs, offline video, USB deck | All present; Schedule H handled |
| G15 | Rehearsal | 3 timed runs, Register A first 3 min (zero acronyms) | ≤4:45, demo ≤60 s, Q&A ≤15 s/answer |

**No-go triggers (stop and fix before hall):** G1 mismatch, G2 invented data found, G4 silent zero, G7 >0, G9 login/404, any slide number not traceable to results JSON or footer. Everything else is a claim-cut, not a show-stopper.

## 5. What to say when (one-line honesty script)
"We built a delta-first, lab-gated medication-safety workbench for Indian discharge reconciliation. It's pre-clinical: 30 constructed reference cases, no patients yet. Severity comes from DDInter 2.0; anything we can't assess, we say so on screen. Price and ARR are hypotheses; the 90-day pilot exists to measure alert burden, pharmacist acceptance, and time per discharge." — Every clause of that survives Q&A. Nothing stronger currently does.
