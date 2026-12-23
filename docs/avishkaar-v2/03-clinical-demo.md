# Agent C — Clinical Demo Truth Audit (LADIP Avishkaar v2.0)

**Scope:** Read-only adversarial audit of the Ramesh Rao demo in
`~/workspace/user/files/LADIP_Avishkaar_S4_Winning_Master_Plan_0_ty7b.md`.
No existing files edited, nobody contacted. This file is the only output.

## Verdict: CONDITIONAL PASS — demo is clinically sound, 7-alert claim is NOT locked

The baseline regimen, both NSAID triggers, paracetamol duplication, and the
eGFR 62→26 metformin flip are all real, defensible clinical teaching points.
But three things in the plan as written will get torn apart by a doctor-judge:

1. **"Static Checker: 7 Alerts" is an invented-looking constant.** Seven is
   *plausible* depending on database and severity threshold, but it is not a
   property of the regimen. The engine must compute the actual count from
   DDInter rows actually ingested, and the UI must display that computed
   number with the pair list one tap away. Hard-coding 7 = same sin as the
   invented FAERS table, smaller.
2. **"CDSCO Class B SaMD" stated as fact is an overclaim.** Class B is a
   plausible *intended* classification; it is not assigned until CDSCO
   classifies/licenses it, and under the 2026 CDSCO software guidance the
   same product could land in A, B, or C depending on intended-use wording.
3. **The eGFR-26 card is incomplete in a way a clinician will spot:** stopping
   Glycomet-GP 1 stops *glimepiride too* (one tablet, two salts), and
   glimepiride itself becomes a hypoglycaemia hazard at eGFR 26. The plan
   only mentions metformin + HCTZ. Fix the card, and it becomes stronger.

Everything else below is correction detail. Locked corrections are collected
in §9 — those must be settled before coding the demo data.

---

## 1. Glycomet-GP 1 composition — plan is RIGHT, earlier memory is WRONG

**Resolved: Glycomet-GP 1 = glimepiride 1 mg + metformin 500 mg (prolonged
release), USV.** The number is the glimepiride dose (GP 0.5/1/2/3/4); plain
GP packs hold metformin 500 mg, "850" packs 850 mg, "Forte" 1000 mg.
Glibenclamide (glyburide) is a *different* sulfonylurea found in other brands
(e.g. Daonil, Euglucon, some metformin FDCs) — it is not in Glycomet-GP.
Any code, deck, or memory note saying "Glycomet-GP = glibenclamide +
metformin" must be purged; a pharmacist judge will catch it in seconds, and
it also matters clinically (glibenclamide's active metabolites accumulate in
renal impairment and it is a Beers-criteria avoid in older adults, whereas
glimepiride 1 mg at eGFR 62 is a reasonable low dose).

Sources: Apollo Pharmacy lists "GLIMEPIRIDE-1MG+METFORMIN-500MG, USV"
(https://www.apollopharmacy.in/medicine/glycomet-gp-1mg-tablet); PharmEasy
confirms glimepiride + metformin and that GP1 vs GP2 differ only in
glimepiride strength (https://pharmeasy.in/online-medicine-order/glycomet-gp-1mg-tablet-49209).

**Frequency must be specified in the demo data.** Glycomet-GP 1 once daily =
metformin only 500 mg/day (low but plausible with HbA1c 6.9%); twice daily =
glimepiride 2 mg/day. Lock: **1 tablet OD with breakfast** (or state BD and
accept the higher sulfonylurea exposure). An unspecified frequency is exactly
the kind of gap medication reconciliation exists to catch — don't model it.

## 2. Baseline regimen — plausible, with three missing facts

| Brand | Salts (verified) | Verdict |
|---|---|---|
| Telma-H | Telmisartan 40 mg + hydrochlorothiazide 12.5 mg (Glenmark; an 80/12.5 strength also exists — state 40/12.5 explicitly) | ✓ Standard Indian HTN FDC. https://www.kauverymeds.com/product/telma-h-40mg-tablet-138068 |
| Glycomet-GP 1 | Glimepiride 1 mg + metformin 500 mg PR (USV) | ✓ See §1 |
| Atorva 20 | Atorvastatin 20 mg | ✓ |
| Ecosprin 75 | Aspirin 75 mg (USV) | ✓ https://carex24.com/medicines/ (Ecosprin 75 = aspirin 75 mg) |

4 brands = 6 salts = C(6,2) = 15 pairs. Math ✓.

Missing facts a judge will ask about — add to the patient card before coding:

- **Why aspirin + atorvastatin?** At 68, aspirin for *primary* prevention is
  contested (bleeding risk). State a secondary-prevention indication, e.g.
  "post-MI/stent 2022" or documented ASCVD. One line kills the question and
  also justifies why aspirin must not be casually stopped later.
- **Weight, K⁺, creatinine, allergy, ulcer/GI-bleed history, alcohol use.**
  Weight decides the paracetamol cap (§5); K⁺/creatinine decide whether
  "lab-cleared" is honest on an ARB + diuretic; ulcer history decides whether
  baseline aspirin without a PPI is defensible (at 68 + diabetes it is
  defensible *if* no ulcer history/steroid/anticoagulant — say so).
- **eGFR units:** mL/min/**1.73 m²**. Writing "mL/min" is a small tell.
  eGFR 62 = mildly reduced (G2, near G3a); metformin and glimepiride 1 mg
  are both acceptable there with monitoring. BP 128/80, HbA1c 6.9%:
  plausible, well-controlled. "Stable 8 months" is the right framing for
  delta logic — but see §8 on what "collapsed" may and may not mean.

## 3. The "7 static alerts" — enumerate honestly, then let the engine count

All 15 salt pairs, with what a typical checker (DDInter/Drugs.com-class
database) would plausibly flag. Severity labels below are *expected,
source-dependent* — DDInter 2.0 grades Major/Moderate/Minor/Unknown
(https://ddinter2.scbdd.com/explanation/; 302,516 DDI records across 2,310
drugs, https://pmc.ncbi.nlm.nih.gov/articles/PMC11701621/), and the actual
rows for these pairs must be read from the ingested DB, not assumed.

| # | Pair | Plausible checker flag | Comment |
|---|---|---|---|
| 1 | Telmisartan + HCTZ | **Intended FDC — exclude** | Label: no clinically significant telmisartan–HCTZ interaction; additive BP effect is the point of the tablet. Counting it as an "alert" is padding. |
| 2 | Telmisartan + metformin | Possible minor/moderate in some DBs | Theoretical lactic-acidosis potentiation class warnings; weak. |
| 3 | Telmisartan + glimepiride | Possible moderate | ARBs may enhance hypoglycaemic effect; evidence thin. |
| 4 | Telmisartan + atorvastatin | Usually none/minor | Commonly co-prescribed. |
| 5 | Telmisartan + aspirin | Moderate (class-based) | NSAIDs can blunt ARB effect + renal risk — but this is 75 mg aspirin, not analgesic-dose NSAID; a good judge may call the flag overstated. Keep, with dose caveat in the detail view. |
| 6 | HCTZ + metformin | Minor | Thiazides may raise glucose / theoretical lactic risk. Documented as minor in interaction studies (https://pmc.ncbi.nlm.nih.gov/articles/PMC9124339/table/t2/). |
| 7 | HCTZ + glimepiride | Minor | Thiazide hyperglycaemia vs sulfonylurea; same source as above. Label also says antidiabetic dose adjustment may be needed with thiazides (https://rxdruglabels.com/lib/rx/rx-meds/telmisartan-and-hydrochlorothiazide-7/page/3/). |
| 8 | HCTZ + atorvastatin | Possible minor | Thiazide lipid/glucose effects; many DBs silent. |
| 9 | HCTZ + aspirin | Moderate (class-based) | NSAIDs reduce diuretic/antihypertensive effect; salicylate-toxicity flags are high-dose phenomena, not 75 mg. Same caveat as #5. |
| 10 | Metformin + glimepiride | **Intended FDC — exclude** | Hypoglycaemia risk is a counselling point, not a DDI alert. |
| 11 | Metformin + atorvastatin | Usually none/minor | — |
| 12 | Metformin + aspirin | Possible minor/moderate | Theoretical hypoglycaemia/lactic flags in some DBs. |
| 13 | Glimepiride + atorvastatin | Usually none/minor | Statin glycaemic effect is a class note, rarely a pair alert. |
| 14 | Glimepiride + aspirin | Moderate / "monitor closely" | Salicylates can potentiate sulfonylureas (protein-binding displacement, reduced excretion) → hypoglycaemia. Documented (https://pmc.ncbi.nlm.nih.gov/articles/PMC4074695/). |
| 15 | Atorvastatin + aspirin | Usually none | Guideline-concordant co-therapy post-MI; a checker flagging this as noise proves the noise thesis, but most won't. |

**Count analysis:** Excluding the 2 intra-FDC intended pairs leaves 13
cross-brand pairs. Six are fairly reliably flagged (#3, 5, 6, 7, 9, 14);
adding any one of #2/#8/#12 gives 7; a permissive database (or one counting
DDInter "Unknown" rows, or intra-FDC pairs) gives 8–10; a strict
Major+Moderate-only filter gives ~4–5. **So 7 is defensible as an outcome,
indefensible as a hard-coded claim.** Note also that Drugs.com grades the
*combination product* hydrochlorothiazide/telmisartan as moderately
interacting with aspirin, glimepiride, and metformin
(https://www.drugs.com/drug-interactions/hydrochlorothiazide-telmisartan-index.html?filter=2)
— i.e. alert counts change with the unit of analysis (brand vs salt), which
is itself a good Q&A point if asked.

**Locked rule for coding:**
- Static count = number of DDInter rows (severity ≥ a stated threshold,
  recommend Moderate+Minor, Unknown shown separately) among cross-brand salt
  pairs, computed at runtime, pair list expandable on screen.
- UI copy: "Static pairwise check: **N** alerts (tap to view)" vs "LADIP
  delta: **0 new** — baseline reviewed & audit-logged". Never print 7 in
  deck/slides until the engine actually returns 7 on the frozen DB; then
  cite it as "on DDInter 2.0, threshold X".
- Same rule for the benchmark negative control: metformin + lisinopril at
  eGFR 80 may still return a minor theoretical row in some DBs. Define
  "clean" = **no Major/Moderate actionable alert**, not zero rows, or the
  10/10 claim can fail on a technicality.

## 4. NSAID triggers — both real; don't promise "exactly 2 cards"

Compositions verified: Zerodol-P = aceclofenac 100 mg + paracetamol 325 mg
(Ipca; Zerodol-**SP** adds serratiopeptidase 15 mg — do not confuse strips)
(https://www.kauverymeds.com/product/zerodol-p-tablet-51298). Combiflam =
ibuprofen 400 mg + paracetamol 325 mg.

- **Triple Whammy (ARB + diuretic + NSAID → AKI): real and well-evidenced.**
  Telma-H supplies two legs in one tablet — the demo's best line. Observational
  data: ~31% higher AKI rate for triple vs double therapy, highest in first
  30 days (rate ratio 1.82), Lapi et al. BMJ 2013, summarised at
  https://mightybladder.com/articles/nsaid-ace-inhibitor-diuretic-triple-whammy-kidney-risk.
  Wording discipline: "increases AKI risk", never "can trigger sudden kidney
  failure" as a certainty for one strip; risk concentrates with dehydration,
  illness, older age, CKD — Ramesh (68, eGFR 62, diabetic) is legitimately
  higher-risk, say that instead of inflating the base claim. The telmisartan
  label itself warns NSAIDs + ARB in elderly/volume-depleted/renally impaired
  patients may cause deterioration including acute renal failure and blunt
  the antihypertensive effect
  (https://rxdruglabels.com/lib/rx/rx-meds/telmisartan-and-hydrochlorothiazide-7/page/3/).
- **GI bleed (aspirin 75 + NSAID, age 68): real.** Co-administration of
  low-dose aspirin with NSAIDs should be avoided if possible due to increased
  GI risk; age ≥65 and aspirin are both GI risk factors
  (https://rightdecisions.scot.nhs.uk/media/2649/32-oral-non-steroidal-anti-inflammatory-nsaid.pdf).
- **Cardioprotection block: Combiflam/ibuprofen ONLY.** Ibuprofen
  competitively blocks aspirin's irreversible platelet COX-1 acetylation;
  timing-dependent, and enteric-coated aspirin (Ecosprin is typically
  enteric-coated) makes timing fixes unreliable
  (https://www.fda.gov/files/drugs/published/Science-Background-Paper--Concomitant-Use-of-Ibuprofen-and-Aspirin--Potential-for-Attenuation-of-the-Anti-Platelet-Effect-of-Aspirin--9-8-06.pdf).
  Do **not** claim the same proven antagonism for aceclofenac — the evidence
  is ibuprofen/naproxen/indomethacin-specific. For Zerodol-P the second card
  is GI bleed (+ renal/BP); for Combiflam it is GI bleed + aspirin
  antagonism. The engine must differentiate, or a cardiology-savvy judge
  will.
- **More than 2 raw alerts will fire** (NSAID + glimepiride hypoglycaemia,
  NSAID blunting telmisartan/HCTZ, hyperkalaemia, fluid retention/BP rise,
  paracetamol duplication). Group by syndrome into 2–3 action cards with
  sub-alerts listed inside. Promise "2 red action cards (grouped)", never
  "exactly 2 alerts" — the sandbox must not contradict the demo.
- **Aceclofenac honesty:** it is not US-FDA-approved, so exact openFDA counts
  may be zero/tiny; class-level (NSAID) corroboration + DDInter exact pair is
  the honest stack. Never display an Ω value for aceclofenac that wasn't
  computed from real counts. (Aceclofenac is partly metabolised to
  diclofenac — another reason topical diclofenac as the "safe swap" needs the
  "localised knee pain, minimal systemic absorption" framing, §8.)

## 5. Paracetamol duplication — real, but it's a cumulative-dose calculation

325 mg (Zerodol-P/Combiflam) + 650 mg (Dolo-650) = 975 mg in one co-dose is
**not** itself toxic. The hazard is repeated dosing: Zerodol-P TID (975 mg)
+ Dolo-650 TID (1,950 mg) = 2,925 mg/day; QID + QID ≈ 3,900 mg/day, at the
4 g/day healthy-adult ceiling. Adult max is 4 g/24 h, reduced to ~2–3 g/day
with low body weight (<50 kg), frailty, malnutrition, liver disease, or
chronic alcohol use
(https://www.lancashireandsouthcumbriaformulary.nhs.uk/docs/files/LSCMMG%20Paracetamol%20%E2%80%93%20prescribing%20weight-adjusted%20paracetamol%20in%20the%20community%20Version%201.0.pdf?UNLID=).

Locked behaviour: the alert must ask/show **frequency** and compute total
mg/day from all sources, then compare against a patient-specific cap.
"Hidden duplication — verify total daily paracetamol" is the honest headline;
"hepatotoxicity threshold crossed" only when the computed total crosses the
stated cap. The plan's blanket "paracetamol ≤2 g/day" is conservative-safe
for a frail/low-weight 68-year-old but is **not** the universal adult cap —
either give Ramesh a weight/frailty fact that justifies 2 g, or word it
"consider capping at 2–3 g/day in this older patient; absolute max 4 g/day
from all sources".

## 6. eGFR 62 → 26 — metformin flip is correct; card needs 4 additions

- **Metformin:** FDA label — contraindicated eGFR <30 mL/min/1.73 m²;
  initiation not recommended 30–45; assess benefit/risk if eGFR falls below
  45; discontinue if it falls below 30
  (https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=5647230e-5bc6-1802-e063-6394a90a2724).
  So the slider should go **amber at <45, red at <30** — two thresholds is
  more impressive and more true than one cliff. "RED CONTRAINDICATION —
  lactic acidosis risk" at 26 is label-accurate.
- **Glimepiride (missing in plan):** renal impairment raises sulfonylurea
  hypoglycaemia risk (reduced metabolite elimination); glimepiride should be
  started low / reviewed cautiously in CKD, glyburide avoided
  (https://journals.lww.com/cjasn/fulltext/10.2215/cjn.00580118~medication-safety-principles-and-practice-in-ckd).
  And practically: **the FDC tablet cannot be half-stopped** — discontinuing
  Glycomet-GP 1 for metformin also withdraws glimepiride, so the card must
  say "clinician to replace glycaemic therapy" rather than implying the rest
  continues untouched. Linagliptin as a *clinician-considered* option is
  defensible (no renal dose adjustment;
  https://www.drugs.com/monograph/linagliptin.html) — as an option to
  discuss, not a directive swap, and cost/HF history caveats apply.
- **HCTZ:** traditional teaching is thiazides lose efficacy below eGFR ~30,
  but CLICK (NEJM 2021) showed **chlorthalidone** (not HCTZ) still lowers BP
  in stage 4 CKD (https://www.medscape.com/viewarticle/962402). Honest
  wording: "HCTZ efficacy likely reduced at eGFR 26 — clinician to review
  diuretic choice, electrolytes, BP" — not "HCTZ stops working". A nephrology
  judge quoting CLICK is a gift if you already worded it this way.
- **Telmisartan + context:** at eGFR 26 (especially if this is AKI rather
  than slow CKD progression — state which the slider represents) the ARB
  also needs review for hyperkalaemia/hypotension/AKI, and the *cause* of
  the drop needs assessment. Atorvastatin/aspirin generally continue.
  Add one line: "review Telma-H (K⁺, creatinine, BP)" so the card doesn't
  look like it only knows two drugs.

## 7. NTI never-silence list — directionally right, materially incomplete

Acitrom (acenocoumarol), methotrexate, digoxin, lithium are a good start —
warfarin/digoxin/lithium/phenytoin are classic NTI drugs; methotrexate
appears on several (not all) NTI/high-alert lists
(https://pmc.ncbi.nlm.nih.gov/articles/PMC13610058/table/pharmaceutics-18-01190-t001/).
But a 4-drug list invites "what about phenytoin?" Lock the rule as a
**class rule**, with the list as examples:

> Never auto-collapse: (a) any Major-severity pair; (b) NTI / high-alert
> drugs — anticoagulants (incl. acenocoumarol/warfarin), digoxin, lithium,
> methotrexate, phenytoin, carbamazepine, valproate, theophylline,
> levothyroxine, tacrolimus/ciclosporin/sirolimus, aminoglycosides,
> vancomycin; (c) cumulative-toxicity drugs (paracetamol total dose,
> NSAID burden); (d) hypoglycaemia-risk combinations (insulin,
> sulfonylureas) when labs/meals/renal function change; (e) QT-prolonging
> and serotonergic combinations; (f) anything whose safety depends on a lab
> (INR, K⁺, eGFR, glucose) that is stale or missing.

Also define "collapse" precisely, because "silencing" is the attack word:
collapsed ≠ deleted — visible count, one-tap expansion, audit-logged
reviewer + date, auto re-alert on new drug, dose change, lab drift, or
expiry of the review window. Baseline collapse only when indication,
tolerance, and recent labs are documented; "stable 8 months" alone, without
labs, must not clear anything. Rename UI copy from "Lab-Cleared / 0 Alerts"
to "**0 new alerts — baseline previously reviewed (date, labs)**". "Zero
alerts" for a 6-salt elderly regimen is the sentence a doctor-judge will
quote back at you.

## 8. Action-card wording — clinician-facing, options not orders

Safe pattern per card: **Finding + mechanism/source → "Clinician to
consider…" options → monitoring/lab → disclaimer.** Specific fixes:

- "Hold oral NSAID" → clinician card may say "Avoid/hold oral NSAID pending
  clinician review" (firm is fine for clinicians; the same words must never
  reach the patient Care Link, which only prompts contacting the
  doctor/pharmacist). "Swap to paracetamol ≤2 g/day or topical diclofenac"
  → "Consider paracetamol within a stated total daily cap (all sources) or,
  for localised knee OA pain, topical diclofenac (minimal systemic
  absorption; do not combine with oral NSAID)"
  (https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=937e9ba5-cdad-4e72-a77a-bad699e1b236&version=9).
- "Order Sr. creatinine in 72 h" → reasonable if NSAID already taken in a
  high-risk patient, but present as "consider repeat creatinine/K⁺/BP within
  ~3–7 days (sooner if unwell/dehydrated), counsel on sick-day rules" — a
  single rigid 72 h protocol for every patient is overclaiming a guideline
  that doesn't exist in that form.
- "Add PPI if unavoidable" → add "PPI reduces upper-GI risk only; it does not
  remove renal, BP, CV, or aspirin-antagonism risk; lowest NSAID dose,
  shortest duration"
  (https://rightdecisions.scot.nhs.uk/media/2649/32-oral-non-steroidal-anti-inflammatory-nsaid.pdf).
- Metformin card may be firm ("contraindicated below eGFR 30 per label —
  clinician to discontinue and replace therapy") because the label is firm.
  Everything else stays "consider/review".
- Disclaimer on every card + PDF, but never pitch the disclaimer as legal
  protection; pitch clinician sign-off + override audit log as the safety
  mechanism.

## 9. CDSCO / NABH — defensible vs overclaim

**CDSCO.** Under the Medical Devices Rules 2017 and CDSCO's July 2026
medical-device-software guidance, standalone software is classed by intended
use: condition severity (critical/serious/non-serious) × significance of
output (treat/diagnose, drive management, inform management) — e.g.
serious + drive = Class B, serious + inform = Class A, critical + drive =
Class C, and CDSCO confirms the class on review
(https://indusdesk.com/cdsco/medical-device-registration/;
https://traccglobal.com/blog/cdsco-medical-device-software-license-india/).
LADIP's action cards plausibly "drive clinical management" in serious
conditions → **Class B is a reasonable intended classification, C is not
excludable, and neither is assigned yet.**

- ✅ Defensible: "Designed as clinician-in-the-loop decision support;
  intended-use statement drafted to seek classification (likely Class B)
  under MDR 2017 / CDSCO software guidance; not yet licensed; pilot use only
  under clinician supervision with sign-off and override logging."
- ❌ Overclaim: "CDSCO Class B SaMD" as a current fact; "regulatory shield";
  implying the patient Care Link is outside regulation (untrained-user
  software in serious conditions can be classed *higher*); implying a
  disclaimer removes liability.

**NABH.** Defensible core: NABH 6th edition MOM.4.e requires medication
reconciliation at transition points of patient care, and NABH publishes a
medication-reconciliation form for it
(https://nabh-portal-live.s3.ap-south-1.amazonaws.com/wp-content/uploads/2026/12/02115448/HCO-MOM.4.e_Medication-Reconciliation-Form.docx);
discharge-summary content is separately standardised (AAC.13). So:

- ✅ "Supports documentation for NABH 6th-edition MOM.4.e reconciliation at
  discharge; generates a draft reconciliation sheet for pharmacist/clinician
  verification and sign-off."
- ❌ "NABH-compliant / NABH-certified PDF", "replaces ₹16–20L/year of
  Pharm.D audit labour", "protects TPA/CGHS accreditation" — none of these
  is sourced in the plan; drop or source them. Also note reconciliation is
  broader than DDI checking (omissions, duplicates, dose/frequency/timing,
  allergies, indication, resumed vs discontinued home meds) — the PDF should
  have fields for those, or a NABH assessor-judge will say it isn't
  reconciliation, it's an interaction report with a new title.

**Other wording to purge:** "medically bulletproof", "0 missed Major DDIs"
(outside the named 30-case benchmark, with its definition), "lab-cleared
baseline" (→ §7 wording), "zero coverage silence" claims beyond the
NOT_ASSESSED behaviour actually implemented, and any FAERS Ω number not
computed from real counts.

## 10. Locked corrections before coding (checklist)

1. Glycomet-GP 1 = **glimepiride 1 mg + metformin 500 mg PR, OD with
   breakfast** everywhere; purge glibenclamide mapping.
2. Patient card adds: aspirin/atorvastatin indication (secondary
   prevention), weight, K⁺, creatinine, allergy, ulcer history, alcohol,
   eGFR in mL/min/1.73 m², Telma-H strength 40/12.5.
3. Static alert count **computed from ingested DDInter rows** at a stated
   severity threshold, intra-FDC intended pairs excluded, pair list
   expandable; no hard-coded 7 anywhere (UI, deck, benchmark).
4. NSAID cards grouped by syndrome; aspirin-antagonism claim for
   **ibuprofen only**; aceclofenac evidence = DDInter + class-level, no
   invented Ω.
5. Paracetamol alert computes **total mg/day across sources with
   frequency** vs patient-specific cap; ≤2 g/day only if weight/frailty
   facts justify it, else 2–3 g consideration + 4 g absolute ceiling.
6. eGFR slider: amber <45, red <30; red card covers metformin
   contraindication **+ glimepiride/FDC-withdrawal + HCTZ review (CLICK-safe
   wording) + Telma-H K⁺/creatinine/BP review**; state AKI-vs-CKD framing.
7. Never-collapse rule = class rule in §7 (Major, NTI/high-alert,
   cumulative, lab-dependent, QT/serotonergic, hypoglycaemia-risk);
   collapse = audit-logged, expandable, expiring, re-alerts on change.
   UI: "0 **new** alerts — baseline reviewed (date/labs)", never "0 alerts /
   lab-cleared".
8. Action cards clinician-facing "consider/review" options + monitoring;
   PPI caveat; topical diclofenac only for localised pain, not with oral
   NSAID; patient link issues no stop/start instructions.
9. CDSCO wording = intended/likely Class B, subject to classification, not
   yet licensed. NABH wording = supports MOM.4.e documentation, draft for
   sign-off; PDF includes full reconciliation fields; drop unsourced
   labour-cost/TPA claims.
10. Benchmark "clean" = no Major/Moderate actionable alert (minor
    theoretical rows disclosed), so metformin + lisinopril at eGFR 80 can't
    fail the 10/10 claim on a technicality.

**Bottom line for the parent agent:** keep the demo — it is the right case.
Code the numbers as computed outputs, fix the eGFR card's missing
glimepiride/FDC point, soften CDSCO/NABH to intended/supports language, and
this survives a doctor-judge. Ship it with a hard-coded "7", "CDSCO Class B"
as fact, or "0 alerts", and those three phrases — not the medicine — are
what will be attacked.
