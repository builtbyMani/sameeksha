# Re-audit 01/3 — Clinical/Engine (final, independent, read-only)

Repo `~/workspace/ladip-avishkaar-v2` @ d4547fc. Engine run directly
(`.venv/bin/python`, real 28MB DDInter store, 234,981 pairs) over ~120
adversarial scenarios; `tests/test_engine_v2.py` re-run: **30 passed**.
No repo files edited.

## Verdict: CONDITIONAL GO (choreographed demo) — open-sandbox P1s remain

Every audit-01 P0 is genuinely fixed and verified below; the stage path
(baseline → +Zerodol-P → eGFR 26) is honest and reproducible. No remaining
P0 (no silent false-safety found in any probe — every miss now surfaces as
UNASSESSED). Remaining P1s are vocabulary coverage, status-copy semantics,
and a few severity/validation edges that a judge probing off-script will
hit. They do not block the scripted demo; they do block claiming a general
open sandbox.

## Audit-01 P0/P1 fix verification (auditor-measured)

| Fix | Verified result |
|---|---|
| P0-1 absent pair = UNASSESSED + bridges | lithium+ibuprofen → ACTION, lithium_toxicity major (DDInter via lithium-carbonate bridge); lithium+HCTZ, lithium+telmisartan/lisinopril major cards; glibenclamide+warfarin and glyburide+warfarin both → moderate DDInter (bridge works both ways); ciclosporin/cyclosporine+clarithromycin major; +Zerodol-P now 1 coverage gap (aceclofenac+atorvastatin) instead of vanishing |
| P0-2 provenance typing | Zero mislabelled DDINTER_2_0 in baseline/+Zerodol/+Combiflam sweep. Aceclofenac pairs = `CURATED_OVERLAY_FILE` + citation_url + "NOT a DDInter record" note; Combiflam GI = DDINTER_2_0 major + CURATED_OVERLAY explicitly "not independent corroboration" |
| P0-3 single overlay grade | aceclofenac+aspirin pair moderate (cited) with `superseded_rules_level: major` + grade_reconciliation; GI card stays major as separate syndrome claim, stated on card. Counts split by grade source |
| P0-4 summary/status honesty | Summary always enumerates new/baseline-visible/visible-major/collapsed/unknown/gaps/unassessed/labs. Acitrom+Ecosprin → ACTION + "1 baseline visible card; 1 visible (1 major)". No bare zero over visible findings (one residual prefix bug, P1-3 below) |
| P0-5 baseline surfacing | Ramesh+Zerodol as baseline → both major cards `baseline_visible`; QT baseline moderate card; serotonin baseline major; dual-NSAID baseline duplication major; Telma-H×2 → 2 duplication cards |
| P0-6 unknown-severity visible | Baseline 8 unknown pairs in summary + UNASSESSED_PRESENT; +Dolo alone unknown 8→14, status UNASSESSED (was NO_NEW) |
| P0-7 labs-required collapse | labs={} → 0 collapsed, "labs NOT supplied in full"; eGFR-only → 0 collapsed; INR missing with anticoagulant → collapse blocked, `missing_labs_for_collapse` populated |
| P1-1 static split | Baseline 5 = 4 DDInter + 1 rules-overlay minor, disclosed in `static_alert_counts_by_grade_source` + threshold text |
| P1-2 Combiflam grouping | Exactly 2 cards (was 3); NSAID+glimepiride/metformin folded as additional_pair_flags/sub-alerts. +Zerodol static now **10** (9 moderate + 1 minor; cited 3 / rules 3 / DDInter 4), unknown 14, gap 1 — script must quote 10, not 8 |
| P1-3 eGFR grouping | eGFR 26 → **1 grouped lab_drift major card**, 3 sub-findings (metformin major incl. Glycomet-GP half-stop + glimepiride withdrawal, thiazide CLICK-safe, ARB review); collapse revoked 0/5. Boundaries exact: 45 clean, 44/30 amber moderate, 29/26 red major |
| P1-4 serotonin/QT dedupe | 1 card per pair; QT 2 agents moderate, 3 agents major; serotonin sertraline+tramadol major (constituent major), linezolid combos major |
| P1-5 citations/OpenFDA | OPENFDA badge replaced by `OPENFDA_OMEGA_LEGS` with omega/omega_025/signal/class_proxy/generated_at; GI-bleed legs honestly negative (omega_025 −0.68/−0.84, signal=false) — must be rendered as non-signal, never as a corroboration tick. Rules overlay carries `no_pair_citation_class_rule_clinician_review_pending` |
| P1-6 duplication math | Ecosprin+Ecosprin-AV: dose_complete=false, lower-bound headline; paracetamol TID+TID 2925 moderate, QID+QID 3900 major, 30kg patient 2925 → major (weight cap works); freq ≤0/string/bool and negative dose raise ValueError |
| P1-7 mcg | digoxin 250mcg = 0.25mg ✓; levothyroxine 100mcg = 0.1mg ✓ |
| P1-8 map merge/classless | Not re-probed with a Manasa map (none on disk); classless-salt UNASSESSED path exists in code. Residual risk stands until her map lands |
| P1-9 metformin+lisinopril | Still 1 moderate DDInter alert, 0 cards — now status ACTION_REQUIRED (visible baseline alert). Must not be sold as a clean negative control |

Demo numbers confirmed: **baseline static 5 (4 moderate + 1 minor),
unknown-severity 8, collapsed 2, visible 3, 0 cards; +Zerodol-P 2 major
cards (GI bleed + triple whammy), static 10, unknown 14, gap 1;
eGFR 62→26 = 1 major lab card.** Warm evaluate ≈5.5ms (first call ~31ms —
quote warm only).

## Stage copy judgement: UNASSESSED_PRESENT is honest but must not headline

Status precedence (evaluate.py:889-894) puts UNASSESSED above
ACTION_REQUIRED, so the hero moments render as UNASSESSED_PRESENT with
2 major cards underneath. That is the honest coverage truth (14
unknown-severity pairs + 1 gap is most of the pair space), but as a
headline badge it reads as "system failed" exactly when the demo peaks,
and at baseline it reads as failure when nothing is wrong. Do not change
engine precedence; change rendering order. Exact copy for Manasa:

- **Baseline banner:** "0 new alerts. 5 graded baseline alerts (3 visible,
  2 collapsed — expandable), 8 pairs in DDInter with unknown severity.
  Baseline reviewed at eGFR 62, K+ 4.2." Coverage chip (secondary, amber):
  "Coverage: 8/13 pairs ungraded — not evidence of safety."
- **+Zerodol-P banner (red, first):** "2 new major action cards: Triple
  Whammy AKI + GI bleed." Secondary chip: "10 graded alerts total;
  14 unknown-severity pairs + 1 pair not in database (UNASSESSED)."
- **eGFR 26 banner (red, first):** "1 new major lab-drift card —
  metformin contraindicated below eGFR 30 (same drugs, labs changed)."
  Secondary: "Collapse revoked: all 5 baseline alerts visible again."
- Never render the raw enum `UNASSESSED_PRESENT` as the headline; render
  cards → summary enumeration → coverage chip. Sandbox fake drug is the
  one place UNASSESSED headlines: "UNASSESSED — NOT IN DATABASE
  (CLINICAL JUDGMENT REQUIRED)."

## New findings

### P1 (fix before open sandbox / judge Q&A)

- **P1-1. Salt vocabulary holes turn textbook majors into UNASSESSED.**
  `KNOWN_SALTS` (fdc.py:66, resolve fdc.py:314-319) lacks fluconazole,
  meropenem, verapamil, propranolol, ketoconazole, ferrous sulfate,
  cotrimoxazole/trimethoprim-sulfamethoxazole, phenelzine, lamotrigine,
  methadone, hydroxychloroquine, apomorphine, gabapentin, bisoprolol.
  Measured no-card UNASSESSED: glibenclamide+fluconazole,
  valproate+meropenem, digoxin+verapamil, salbutamol+propranolol,
  domperidone+ketoconazole, phenytoin+fluconazole,
  levothyroxine+ferrous sulfate, warfarin+cotrimoxazole,
  phenelzine+sertraline (MAOI+SSRI!), hydroxychloroquine+azithromycin.
  Honest (never false-safe) but a judge typing any of these sees the
  system shrug at a classic. Fix: add these salts + classes (one-line
  each); bridges already handle the DDInter-name side.
- **P1-2. Brand+strength inputs mostly UNMAPPED.** Telma-H 40, Atorva 40,
  Ecosprin-AV 75, Ecosprin 150, Zerodol-SP, Voveran 50, Acitrom 2/4,
  Crocin 650, Augmentin 625, Pan/Pantocid 40, Lasix, Stamlo/Amlong 5,
  Cardace 5 all unknown_drug (seed-only map; Manasa's map pending).
  Honest, but strip-scan/OCR will produce exactly these strings. Fix:
  strip trailing strength and retry brand, or Manasa map must include
  strength variants; demo chips must use exact seed strings.
- **P1-3. "0 new alerts — baseline reviewed" prefix fires with no baseline.**
  Empty baseline + ["Zerodol-P"] and single-drug baselines →
  NO_NEW_ALERTS_ASSESSED with that prefix (evaluate.py:910-911); nothing
  was reviewed. Also aspirin+clopidogrel DAPT moderate collapses to
  NO_NEW on eGFR/K+ labs that say nothing about bleeding (no Hb/platelet
  gate; antiplatelet not in never-collapse classes, evaluate.py:154-161).
  Fix: prefix only when baseline non-empty and reviewed; add
  antiplatelet+anticoagulant/antiplatelet bleed pairs to never-collapse
  or require bleed-relevant labs.
- **P1-4. Lab validation accepts NaN/inf/impossible values, NaN collapses.**
  evaluate.py:189-193 checks type only. eGFR NaN → 2 collapsed,
  "labs supplied (eGFR nan…)"; eGFR −5/1000, K+ 0, age −3 accepted
  silently. Fix: `math.isfinite` + plausible ranges, typed ValueError.
- **P1-5. Hypokalaemia severity deflation + conditional firing.**
  K+ 2.0/3.0 → moderate "amplifies digoxin/QT risk" even with neither
  present (diuretic alone triggers, evaluate.py:618); K+ <3.5 with no
  digoxin/QT/diuretic fires nothing. K+ ≤3.0 is major/urgent in its own
  right. Fix: unconditional lab alert <3.5, major <3.0, title not
  conditioned on absent drugs. (Hyperkalaemia side is correct:
  5.01 moderate on RAAS, >5.5 major unconditional.)
- **P1-6. Inherited DDInter minor grades understate NTI pairs.**
  warfarin+methotrexate → minor card; digoxin+spironolactone → minor.
  Overlay upgrades other pairs but not these. Fix: curated overlay rows
  or never-collapse-class severity floor (moderate) for NTI pairs.
- **P1-7. Pregnancy/age context silently ignored.** `pregnant: true`
  accepted and dropped (warfarin+MTX in pregnancy = minor card, no
  teratogenicity flag); age only adds a triple-whammy note, age 5 and
  110 produce identical output. Fix: reject/flag unsupported context
  keys as UNASSESSED-context, or state "pregnancy/paediatric not
  assessed" in disclaimer copy. Do not silently accept.

### P2

- **P2-1.** INR 4.1 with no anticoagulant still buried in provenance
  notes (evaluate.py:625-626), no lab flag. Abnormal result itself
  deserves "confirm result/indication" surfacing (audit-01 P2-1, unfixed).
- **P2-2.** Summary says "labs supplied" when INR missing on anticoagulant
  (evaluate.py:895-897 checks eGFR+K+ only); missing INR only in
  provenance. Include in labs phrase.
- **P2-3.** Duplicate card ids: Telma-H×2 → two `duplication` cards with
  identical `id` (_card evaluate.py:164-175); 20-drug regimen → two
  `bleed_antithrombotic` cards. UI key collision risk; suffix ids.
- **P2-4.** Provenance vocabulary inconsistent: `CURATED_OVERLAY_FILE`
  vs `CURATED_OVERLAY` vs grade_source `curated_overlay_rules` /
  `curated_pairs_json_cited`. One enum for Manasa to render.
- **P2-5.** ACTION_REQUIRED with 0 cards (metformin+lisinopril) and
  UNASSESSED with major cards are both correct-but-confusing; rendering
  order in copy section above resolves both. Engine should not change.
- **P2-6.** String baseline iterates characters (7 unknown_drug entries);
  freq 100/day and dose 100000mg accepted (duplication major, so safe
  direction). API-layer validation presumably covers; engine could
  type-check list inputs.
- **P2-7.** AYUSH inputs (ashwagandha, giloy) → unknown_drug UNASSESSED.
  Honest; deck must not claim AYUSH checking until Manasa's herb map
  lands. Etoricoxib/insulin/gliclazide resolve with classes but pair-gap
  UNASSESSED (etoricoxib+warfarin no card despite NSAID class — overlay
  is pair-listed, not class-general for bleed; consider class rule).

## What passed adversarially (new probes)

NTI sweep: carbamazepine/theophylline/tacrolimus/ciclosporin majors,
gentamicin+furosemide major, clopidogrel+omeprazole major,
simvastatin/atorvastatin+clarithromycin major, spironolactone+lisinopril
and trimethoprim+lisinopril major, linezolid serotonin major,
domperidone+ondansetron dual-QT card despite pair gap (class rule
rescues), insulin+metformin gap-UNASSESSED, FakeDrugX/empty/unknown
AYUSH all UNASSESSED, baseline_reviewed=False → 0 collapsed, INR
boundaries 3.0/3.01/4.0/4.01 exact, K+ 3.5/5.0 boundaries exact,
duplication dose-complete/lower-bound, disclaimer on cards, no
hard-coded demo counts anywhere in output paths probed.

## Bottom line

**GO for the Manikanta engine on the scripted demo**, with Manasa
rendering cards-first copy above and quoting static 5→10 (not 7/8).
**NO-GO for claiming open-sandbox generality** until P1-1/P1-2
vocabulary+brand-strength coverage lands; P1-3…P1-7 are one-session
fixes. No P0 remains.
