# Audit 01/3 — Clinical/Engine Adversarial Audit (independent, read-only)

Repo: `~/workspace/ladip-avishkaar-v2` @ d52fce6. Engine run directly via
`.venv/bin/python` against the built DDInter DB (234,981 unique pairs).
No repo files edited.

## Verdict: CONDITIONAL FAIL — demo triggers work, coverage-silence + provenance bugs are stage-fatal

The choreographed path is real: baseline graded 5 (4 moderate + 1 minor),
+Zerodol-P = 2 grouped major cards, eGFR 62→26 flips metformin red,
FakeDrugX = UNASSESSED, digoxin+amiodarone = Major. But an adversarial
judge typing one unscripted pair (lithium+ibuprofen) gets **"0 new alerts —
baseline reviewed" / NO_NEW_ALERTS_ASSESSED for a classic major interaction**,
and the Zerodol-P provenance **labels curated overlay rows as DDINTER_2_0**.
Those two classes of bug — silent absence and mislabelled provenance — are
exactly what the v2 honesty reframe exists to kill. Fix P0s before stage.

P0 = honesty/clinical-safety blocker. P1 = fix before demo. P2 = polish.

## Measured scenario table (auditor-run)

| Scenario | static (graded) | Unknown-sev | cards (new) | collapsed / not | status |
|---|---|---|---|---|---|
| Ramesh baseline eGFR62 | 5 (4M+1m) | 8 | 0 (0) | 2 / 3 | NO_NEW_ALERTS_ASSESSED |
| +Zerodol-P | 8 (1Maj+6M+1m) | 14 | 2 major (2) | 2 / 3 | ACTION_REQUIRED |
| +Combiflam | 10 (1Maj+8M+1m) | 15 | **3** (2 major + 1 moderate ddinter_pair) | 2 / 3 | ACTION_REQUIRED |
| +Zerodol-P+Dolo-650 | 8 | 14 | 3 (incl. duplication 2925mg moderate) | 2 / 3 | ACTION_REQUIRED |
| +Dolo-650 alone | 5 | **14** | 0 (0) | 2 / 3 | NO_NEW_ALERTS_ASSESSED |
| eGFR 45 / 44 / 30 | 5 | 8 | 0 / 1 amber / 1 amber | 2/3 → 0/5 | — |
| eGFR 29 / 26 | 5 | 8 | **4 lab cards** (1 major + 3 moderate) | 0 / 5 | ACTION_REQUIRED |
| FakeDrugX (add or baseline) | 5 / 0 | 8 / 0 | 0 | — | UNASSESSED_PRESENT ✓ |
| Acitrom+Ecosprin 75 baseline | 1 major | 0 | 1 baseline_never_collapsed (0 new) | 0 / 1 | ACTION_REQUIRED + "0 new alerts" summary |
| digoxin+amiodarone baseline / delta | 1 major | 0 | 1 (0 new) / 1 (1 new) | 0 / 1 | ACTION_REQUIRED ✓ |
| metformin+lisinopril eGFR80 | 1 moderate | 0 | 0 | 0 / 1 | NO_NEW_ALERTS_ASSESSED |
| metformin+unknown salt | 0 | 0 | 0 | — | UNASSESSED_PRESENT ✓ |
| Dual NSAID (Zerodol+Combiflam on Ramesh) | 13 | 15 | 5 | 2 / 3 | ACTION_REQUIRED |
| Dual NSAID bare baseline (ibuprofen+diclofenac) | 1 moderate | 0 | **0** (duplication major exists, no card) | 0 / 1 | **NO_NEW_ALERTS_ASSESSED** |
| Serotonin sertraline→+tramadol / baseline | 1 major | 0 | **2 cards, 1 pair** / 1 | — | ACTION_REQUIRED |
| QT ciprofloxacin→+ondansetron / baseline | 1 moderate | 0 | **2 cards** (major triad + moderate pair) / **0** | 0 / 1 | ACTION / **NO_NEW** |
| Triple bleed Acitrom+Ecosprin+Zerodol | 3 major | 2 | 1 grouped ✓ | 0 / 1 | ACTION_REQUIRED |

---

## P0 findings

### P0-1. Absent DDInter row = "assessed, no signal" — coverage silence, incl. lithium
`src/engine/evaluate.py:182-187`: if overlay and DDInter both miss and a store
exists, `assessed_pairs += 1  # searched DDInter, no row: assessed, no signal`.
Measured: **lithium+ibuprofen and lithium+diclofenac and lithium+HCTZ all return
static 0, cards 0, NO_NEW_ALERTS_ASSESSED, "0 new alerts"** — NSAID/thiazide
lithium toxicity is textbook major. Root cause compounds: DDInter vocabulary
has `lithium carbonate`, engine canonical is `lithium`
(`src/normalization/fdc.py:70`, no bridge in INN_USAN_BRIDGE), so every lithium
pair misses. Same alias hole: `glibenclamide` (DDInter: `glyburide`),
`ciclosporin` (`cyclosporine`), `valproate` (`valproic acid`); truly absent
vocabulary: aceclofenac, domperidone, etoricoxib, gliclazide, insulin (generic).
Aceclofenac consequence on the hero demo: +Zerodol-P has 25 cross-brand pairs,
5+… graded 8 + unknown 14 = 22 accounted; **aceclofenac+metformin/glimepiride/
atorvastatin silently vanish** (build-01 predicted UNASSESSED for these; engine
does the opposite). Violates EXECUTION #8 and build-01's "absent everywhere →
caller must render UNASSESSED".
**Fix:** absent row → `unassessed` pair entry (type `pair_not_in_database`) +
overall UNASSESSED_PRESENT (or a distinct coverage-gap status that can never
render as NO_NEW); add salt→DDInter-name bridges (lithium→lithium carbonate,
glibenclamide→glyburide, ciclosporin→cyclosporine, valproate→valproic acid);
add overlay pairs for lithium+NSAID/thiazide/ACE-ARB. Regression tests for each.

### P0-2. Curated overlay rows mislabelled as DDINTER_2_0 in provenance
`src/engine/evaluate.py:192-194` hardcodes `{"type": "DDINTER_2_0", ...}` for
whatever the store returns, but `DDInterStore.lookup` also returns
`data/curated_pairs.json` overlay rows. Measured +Zerodol-P provenance:
aceclofenac+aspirin/telmisartan/HCTZ all show
`{'type':'DDINTER_2_0','level':'moderate','source':'curated_overlay_clinician_review_pending'}`
— aceclofenac has **0 DDInter pairs**; presenting overlay as DDInter on stage
is a provenance falsehood a judge can check in 30 seconds.
**Fix:** provenance type from `row["source"]` (`ddinter` → DDINTER_2_0,
`curated_overlay…` → CURATED_OVERLAY_FILE); pass through mechanism/action/
citation_url (currently dropped at evaluate.py:64-65, raw keeps 4 fields only).

### P0-3. Two competing overlays, conflicting severities, max-wins silently
`src/engine/rules.py:72-85` (in-code overlay: NSAID+aspirin **major**,
NSAID+VKA major at :92-104) duplicates `data/curated_pairs.json` (aceclofenac+
aspirin **moderate**, aceclofenac+acenocoumarol **moderate**, with citations and
a documented conservative rationale). Engine takes max level
(evaluate.py:189-191), so the cited conservative grade is silently overridden
by the uncited in-code grade, and both provenances are shown as if independent
corroboration. They are the same claim counted twice.
**Fix:** one overlay source of truth (the cited JSON), rules.py keeps only
syndrome grouping/mechanism text keyed to it; severity conflicts must raise,
not max-merge. Decide aceclofenac+aspirin grade explicitly with clinician
rationale (GI-bleed card can stay major via syndrome rule, pair grade moderate).

### P0-4. "0 new alerts" summary + NO_NEW status while visible alerts exist
`src/engine/evaluate.py:605-609`: summary prints "0 new alerts — baseline
reviewed" whenever no *new* cards and no unassessed — including Acitrom+
Ecosprin (1 major baseline card), digoxin+amiodarone, MTX+trimethoprim,
warfarin+aspirin, and Ramesh baseline itself (**3 not-collapsed moderate
alerts remain visible**; only 2 of 5 collapsed). `new_alert_card_count=0`
(evaluate.py:582) likewise excludes baseline_never_collapsed. Any UI rendering
summary/count headline-first will say zero over a major bleed pair.
**Fix:** summary must enumerate: "0 new delta cards; N baseline alerts remain
visible (M major), K collapsed, U unknown-severity pairs" — never a bare zero.
Rename status or gate NO_NEW_ALERTS_ASSESSED on zero visible alerts too.

### P0-5. Baseline triads/duplications never surface as cards (reviewed = silenced)
`delta_involved()` (evaluate.py:454-455) requires an addition (or unreviewed
baseline) for triple-whammy/serotonin/QT/triple-bleed cards; duplication cards
require `is_delta` (evaluate.py:539). Measured reviewed baselines: Ramesh+
Zerodol-P as baseline → **no triple-whammy card** (only GI-bleed major);
ciprofloxacin+ondansetron → 0 cards, NO_NEW; sertraline+tramadol+sumatriptan →
no serotonin card; ibuprofen+diclofenac → duplication **major** alert, 0 cards,
NO_NEW; Telma-H twice → 2 duplication moderates, 0 cards, "0 new alerts".
Never-collapse (evaluate.py:81-88) only stops collapsing; it does not surface.
EXECUTION #7: collapse = re-alerts on change, never-silence classes must stay
visible — a reviewed baseline containing the syndrome is precisely the
"silencing" attack.
**Fix:** baseline triad/duplication findings emit cards with
`delta_status="baseline_never_collapsed"` (like major pairs already do at
evaluate.py:563-576); QT/serotonergic/NTI moderate pairs likewise.

### P0-6. Unknown-severity pairs are invisible in status/summary (8 of 13 baseline pairs)
Baseline: 5 graded + **8 unknown-severity** of 13 cross-brand pairs; +Dolo-650
alone jumps unknown 8→14 with 0 cards and NO_NEW summary. Unknown pairs are
listed in `unknown_severity_pairs` but never affect `overall_status`,
`baseline_summary`, or cards (evaluate.py:196-209, 584-588). "0 new alerts"
over a regimen where most pairs are ungraded is the false-safety shape the
plan bans; DDInter "Unknown" ≠ assessed-safe.
**Fix:** unknown-severity count in summary + coverage block headline;
delta unknown pairs (new drug) listed as UNASSESSED-severity findings, not
buried. Deck copy: "5 graded alerts, 8 pairs present in DDInter with unknown
severity" — or the static-count claim is incomplete.

### P0-7. Collapse allowed with no labs at all
`labs_safe=True` default (evaluate.py:242); missing eGFR/K+/INR never blocks.
Measured baseline with `labs={}`: 2 collapsed, summary claims "baseline
reviewed (labs as supplied)" with none supplied. Clinical audit §7: collapse
only when recent labs documented; "stable 8 months" alone clears nothing.
**Fix:** collapse requires egfr + potassium present (and INR if anticoagulant);
else not-collapsed with reason "labs missing/stale".

---

## P1 findings

### P1-1. Static count 5 is a hybrid, not a static-checker comparator
Pure DDInter cross-brand baseline = 4 moderate + 9 unknown (build-01). Engine
5 = 4 moderate + 1 minor, where the minor (aspirin+HCTZ) is overlay-upgrading a
DDInter Unknown row, and 3 moderates carry overlay-minor mechanisms (severity
from DDInter, mechanism text arguing the flag is "overstated at 75mg" —
rules.py:60-70 vs displayed moderate). Delta engine and "static checker" share
the same overlay, so 5→0-new is not an independent comparator; threshold text
(evaluate.py:602) doesn't disclose the overlay contribution.
**Fix:** report counts split by source (DDInter-graded / overlay-graded /
unknown); mechanism must match displayed severity or carry both grades visibly.

### P1-2. Combiflam fires a 3rd, boilerplate card — "2 grouped cards" promise breaks
+Combiflam = gi_bleed + triple_whammy + **ddinter_pair moderate**
(ibuprofen+glimepiride, ibuprofen+metformin) with duplicated boilerplate
mechanism ("DDInter 2.0 severity row; bulk data carries no mechanism text…"
×2, evaluate.py:213-216, 532) and generic alternative/lab. Zerodol-P shows 2
only because aceclofenac pairs are absent/overlay-mapped — inconsistent demo
arithmetic depending on strip chosen.
**Fix:** syndrome-map NSAID+sulfonylurea (hypoglycaemia) and NSAID+metformin
(renal/lactic context) in overlay, or fold ddinter_pair sub-alerts into the
triad/GI cards as "additional pair flags"; script must say "2 red cards +
additional moderate pair flags" for Combiflam.

### P1-3. eGFR 26 = 4 lab cards, sulfonylurea double-counted
Metformin major card already contains glimepiride-withdrawal + hypoglycaemia
warning (evaluate.py:346-365); separate sulfonylurea moderate card
(evaluate.py:408-413) repeats it. Plus thiazide + ARB moderates = 4 cards for
the "one slider flip" mic-drop, and collapse revokes to 0/5. Content is
clinically right (CLICK-safe HCTZ, FDC half-stop, linagliptin as option,
AKI-vs-CKD prompt); presentation dilutes it.
**Fix:** group lab_drift at eGFR<30 into one renal-drift card with 4
sub-findings, metformin major headline; keep amber 30–44 single card (works).

### P1-4. Duplicate cards for one pair (serotonin/QT delta)
sertraline+tramadol delta = ddinter_pair major + serotonin_syndrome major
(0 sub-alerts); ciprofloxacin+ondansetron = dual_qt **major** + ddinter_pair
moderate — triad layer inflates a moderate pair to major with no dose/QTc/
electrolyte context, and dedupe (evaluate.py:578-581) keys by syndrome so
both survive. Card count inflation undermines "grouped" claim.
**Fix:** triad card absorbs its constituent pair alerts as sub-alerts
(covered_syndromes mechanism, evaluate.py:496-501, extended); QT severity
moderate unless ≥3 agents / K+ low / known long-QT, else state escalation rule.

### P1-5. rules.py overlay has zero citations; curated citations never reach output
`grep http src/engine/rules.py` = nothing. ~40 overlay pairs (rules.py:48-155)
carry mechanism/action with no citation_url, accessed date, or per-pair source;
only a header comment. curated_pairs.json citations exist but are dropped
(P0-2). Triple-whammy card additionally claims
`OPENFDA_CLASS_CORROBORATION` provenance (evaluate.py:482-484) with no query,
count, timestamp, or cache reference — an uncomputed corroboration badge,
exactly what EXECUTION #9 forbids implying.
**Fix:** citation_url + accessed per overlay pair (or explicit
"class-rule, clinician-review-pending, no pair citation" badge in output);
remove OPENFDA badge until a provenance-logged pre-cache is actually read.

### P1-6. Duplication dose math undercounts and hides assumptions
- Ecosprin 75 + Ecosprin-AV: aspirin total reported **75mg**, atorvastatin
  **20mg** — AV doses are null in seed, `total_daily_dose_mg` sums known only
  (evaluate.py:155-158); `dose_complete=False` exists on salt but duplication
  headline/card never says "total incomplete, strength unverified".
- Paracetamol TID+TID = 2925mg moderate ✓ math; QID+QID = 3900mg still
  moderate (cap 3000 exceeded, evaluate.py:285-292) with no escalation near
  4g; weight 45kg cap 2000 exceeded at 2925, same moderate. Headline never
  states frequencies are assumed TID (flag only inside sources[]).
- Negative/zero frequency accepted: freq −2 → total **−1950mg** moderate card;
  freq 0 still fires triad cards. No input validation (string eGFR crashes
  TypeError at evaluate.py:244 — API layer must catch, engine shouldn't 500).
**Fix:** incomplete-dose banner in duplication card; severity escalation
>3.5g or >cap×1.25; headline includes assumed frequency; validate
frequency>0, dose≥0, numeric labs with typed errors.

### P1-7. mcg dose parsing 1000× wrong
`src/normalization/fdc.py:254`: only `g` converts; "digoxin 250mcg" →
dose_mg **250.0**. Any mcg drug (digoxin, levothyroxine) dose math is garbage.
**Fix:** mcg/µg ÷1000; test.

### P1-8. Brand-map precedence + classless salts break never-collapse/triads
`load_brand_map` (fdc.py:186-214) uses indian_fdc_map.json **instead of** seed
— if Manasa's map lacks a demo brand or class tags, demo breaks / salts arrive
classless (`_normalise_brand_entry` fdc.py:160-175: unknown salt → classes []),
so never-collapse, triad, lab rules silently don't fire for that salt.
**Fix:** merge maps (Manasa wins per-brand, seed fills gaps, source labelled
per brand); classless resolved salt → UNASSESSED-class warning in output.

### P1-9. metformin+lisinopril "negative control" is a moderate static alert, no card
Measured static 1 moderate (DDInter), not collapsed (metformin lab-dependent),
0 cards, NO_NEW summary. Benchmark "clean = no Major/Moderate" definition
(clinical audit §10) **fails on this pair** — do not put it in the 10/10
negative set as clean; disclose as known moderate theoretical row.

---

## P2 findings

- **P2-1.** INR 4.1 on Ramesh (no anticoagulant): note buried in
  provenance.notes, status NO_NEW. Correctly not faked as drug effect
  (EXECUTION #11 ✓), but an INR that high is itself an abnormal lab — surface
  as lab flag "confirm result/indication", not a provenance footnote.
- **P2-2.** Empty regimen → NO_NEW_ALERTS_ASSESSED + "0 new alerts". Gate
  summary on ≥1 resolved salt.
- **P2-3.** Action wording otherwise passes clinical audit: clinician
  consider/review, PPI upper-GI-only caveat (rules.py:75, 89), topical
  diclofenac localised/not-with-oral-NSAID, creatinine ~3–7 days,
  cardioprotection ibuprofen-only (rules.py:86-90, aceclofenac card clean ✓),
  metformin "discontinue" is label-firm and clinician-addressed ✓, disclaimer
  on every card ✓. Exceptions: hyperkalaemia "urgent" is appropriate;
  duplication "consider LFTs if supratherapeutic suspected" fine.
- **P2-4.** Age only used for triple-whammy note (evaluate.py:469); no
  age≥65 GI/renal escalation elsewhere, paracetamol cap ignores age/frailty
  unless weight<50. State cap basis in card.
- **P2-5.** `evaluated_in_ms` 25–65ms per call (per-lookup connections);
  "<15ms" claim must not be made for full evaluate, only single DDInter lookup.
- **P2-6.** tests/test_engine_v2.py encodes current semantics (no assertion on
  unknown-severity visibility, absent-pair UNASSESSED, baseline triad cards,
  provenance type, lithium) — P0 fixes need new tests, not just code.

## What passed adversarially
FakeDrugX/unknown salt UNASSESSED verbatim ✓; Acitrom never collapsed +
major card ✓; digoxin+amiodarone Major with DDInter provenance ✓;
Glycomet-GP = glimepiride+metformin ✓; intra-FDC pairs excluded ✓;
eGFR amber<45/red<30 boundaries exact (45 clean, 44 amber, 30 amber, 29 red) ✓;
INR not faked on Ramesh ✓; triple-bleed grouped to 1 card ✓; dual-NSAID +
paracetamol duplication both fire on brand path ✓; no hard-coded 7/0/2 in
engine counts ✓; disclaimer + CDSCO intended/likely wording ✓.

## Fix order
P0-1 absent-pair UNASSESSED + alias bridges → P0-2/P0-3 provenance single
overlay → P0-4/P0-6 summary/status honesty → P0-5 baseline surfacing →
P0-7 labs-required collapse → P1-2 Combiflam grouping → rest. Re-run this
scenario table after fixes; lithium+ibuprofen, QT baseline, dual-NSAID
baseline, and +Dolo unknown-severity are the regression sentinels.
