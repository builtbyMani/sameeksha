# Fixer G2 — Engine vocabulary / clinical P1s (reaudit-01)

Repo `~/workspace/ladip-avishkaar-v2` @ d4547fc + uncommitted G2 edits.
No commit/push/deploy. Owned files only: `src/engine/evaluate.py`,
`src/engine/rules.py`, `src/normalization/fdc.py`,
`data/demo_fdc_seed.json`, `tests/test_engine_v2.py`.
(Other modified files in `git status` belong to concurrent fixers.)

## Result

`tests/test_engine_v2.py`: **41 passed** (30 pre-existing + 11 new G2
regression tests), real DDInter store on disk.

**Hero demo numbers unchanged** (real store, measured after fixes):
baseline static **5** (4 moderate + 1 minor), unknown-severity 8,
collapsed 2, visible baseline 3, 0 cards; **+Zerodol-P static 10**
(9 moderate + 1 minor), **2 major cards** (GI bleed + triple whammy),
unknown 14, gap 1; **eGFR 62→26 = 1 major lab-drift card**, collapse
revoked 0/5. Asserted in `test_g2_hero_demo_numbers_unchanged_real_store`.

## Fixes by reaudit-01 finding

### P1-1 Salt vocabulary
`KNOWN_SALTS` expanded by ~170 salts with classes. Every added name was
verified present in the loaded DDInter vocabulary (1,971 names /
234,981 pairs, queried directly from `data/ddinter.db`), including
fluconazole, meropenem, verapamil, propranolol, ketoconazole,
phenelzine/tranylcypromine/isocarboxazid/selegiline/rasagiline/
safinamide (MAOI classes), lamotrigine, methadone, hydroxychloroquine,
apomorphine, gabapentin/pregabalin, bisoprolol, plus antiarrhythmics,
antiepileptics, antipsychotics, anti-infectives, immunosuppressants/
cytotoxics, DOACs/heparins/antiplatelets, statins/fibrates, DPP4/SGLT2/
GLP-1, corticosteroids, opioids, antiparkinsonians, inhalers, NSAIDs.
Exceptions, explicitly: `serratiopeptidase` (needed to keep Zerodol-SP
distinct; no DDInter row, so its pairs surface as UNASSESSED gaps) and
combination/iron names below.

Measured after fix (all now fire cards, none unknown_drug):
glibenclamide+fluconazole Major, valproate+meropenem Major,
digoxin+verapamil Moderate, salbutamol+propranolol Major,
phenytoin+fluconazole Major, levothyroxine+ferrous sulfate Moderate,
phenelzine+sertraline Major serotonin-syndrome card,
hydroxychloroquine+azithromycin Major dual-QT, lamotrigine+valproate
Major, methadone+fluconazole Major, gabapentin+morphine Major,
bisoprolol+verapamil Major.
- Ferrous sulfate: DDInter loaded name is `ferrous sulfate anhydrous`;
  bridge added (canonical `ferrous sulfate` ↔ DDInter name), plus
  ferrous fumarate/gluconate/iron salts with chelation class.
- Cotrimoxazole: no DDInter row under that name; decomposes to
  trimethoprim + sulfamethoxazole (`COMBINATION_GENERICS`, also
  co-trimoxazole / trimethoprim-sulfamethoxazole spellings).
  warfarin+cotrimoxazole → Major + Moderate static alerts, card fires.
- Domperidone+ketoconazole: pair absent from DDInter bulk (measured);
  cited-status-pending overlay Major (CYP3A4 + QT) + dual-QT card.
- Etoricoxib added to NSAID+coumarin overlay (was pair-gap; reaudit P2-7).

### P1-2 Brand+strength parsing
Generic strip in `resolve_input`: only a trailing numeric strength
(`40`, `40mg`, `75/10`) is stripped and the brand retried; letter
suffixes are never stripped, so **Zerodol-SP ≠ Zerodol-P** (explicit
seed entries: SP = aceclofenac+paracetamol+serratiopeptidase 15mg;
plain Zerodol = aceclofenac alone).
- Explicit seed variants: `Telma-H 40`, `Telma-H 80` (80/12.5),
  `Ecosprin-AV 75` (aspirin 75, atorvastatin strength left null +
  verify-strip note — not assumed 10mg).
- Single-salt base-brand index: `Atorva 40` → atorvastatin 40mg,
  `Ecosprin 150` → aspirin 150mg, `Acitrom 2` → acenocoumarol 2mg,
  `Voveran 50` → diclofenac 50mg; bare `Atorva` resolves with dose
  null (unverified), never borrowed from another strength.
- Safety guard: multi-salt FDC strength is never misapplied to one
  salt; `Glycomet-GP 2` (no explicit entry) stays UNMAPPED rather
  than silently reusing Glycomet-GP 1 doses. Manasa-map brands get
  the same parsing automatically when her map lands.

### P1-3 "0 new" prefix + DAPT collapse
- Prefix `0 new alerts — baseline reviewed` now requires a non-empty
  resolved baseline **and** `baseline_reviewed=True`. Empty baseline
  reads "No baseline regimen supplied - delta framing not applicable".
- Antithrombotic combinations (DAPT, anticoagulant+antiplatelet,
  bleed syndromes) are never-collapse: eGFR/K+ do not clear bleeding
  risk; reason string names the bleeding-relevant review required
  (indication/duration, Hb, platelets). Aspirin+clopidogrel baseline
  → 0 collapsed, 1 visible moderate card, ACTION_REQUIRED.
  Targeted (not blanket antiplatelet) so hero collapse 2/5 is unchanged.
- Syndrome-card floors narrowed to GI-bleed/lithium only, so a
  Moderate DAPT/floor pair is no longer headlined as a Major card.

### P1-4 Lab validation
Finite + plausible-range checks, typed `ValueError`: eGFR [0,200],
INR [0.5,20], potassium [1.0,10.0], age [0,120], weight [2,500].
NaN/inf eGFR/potassium/weight, eGFR −5/1000, K+ 0, age −3/150, INR 0
all rejected; nothing reaches the collapse gate. Frequency NaN/inf
also rejected in `resolve_input`; string baseline/additions rejected
instead of iterating characters.

### P1-5 Potassium context-aware, never silent
- K+ <3.0: **major** urgent lab alert in its own right (was moderate,
  conditional). K+ 3.0–3.49: moderate always; "amplifies digoxin/QT"
  wording only when digoxin/QT drug actually present, otherwise
  "lab flag, confirm result/cause" with no invented amplification
  (diuretic/RAAS contribution noted when present).
- K+ >5.0 without RAAS context now also flags moderate (was silent);
  >5.5 major unconditional, wording context-aware.

### P1-6 Severity floors with citations
`SEVERITY_FLOORS` in `rules.py`, applied upward only in evaluate,
labelled `CURATED_OVERLAY_SEVERITY_FLOOR` with superseded level,
basis and citation — never badged as DDInter:
- warfarin+methotrexate: DDInter Minor → **Moderate** floor
  (cited interaction guidance grades it major; floor conservative).
  Citation: patient.info warfarin/methotrexate interaction guide.
- digoxin+spironolactone: DDInter Minor → **Moderate** floor.
  Citation: DailyMed spironolactone label (increased digoxin
  half-life/levels, assay interference, dose/monitoring advice).
Cards take the floored pair grade (Moderate), not an inflated Major.

### P1-7 Pregnancy / age extremes / unsupported context
`pregnant/pregnancy/trimester/breastfeeding/lactation/dialysis/
hepatic_impairment/liver_failure/child_pugh` (truthy), age <18,
age >100, and any unmodelled context/lab key (e.g. `hba1c`) produce
an `unsupported_context` UNASSESSED entry naming the context;
overall status becomes UNASSESSED_PRESENT. Disclaimer now states
pregnancy/breastfeeding/paediatric/AYUSH contexts are not assessed.
Warfarin+methotrexate in pregnancy: moderate floored card **plus**
unsupported-context flag (teratogenicity not silently dropped).

### AYUSH (reaudit P2-7, task-required)
Ashwagandha/giloy and ~40 other AYUSH/herbal names resolve to
`AYUSH_NOT_ASSESSED` → `ayush_not_assessed` unassessed entry:
"labelled NOT ASSESSED… no AYUSH checking is claimed." Never a salt,
never silent, status UNASSESSED_PRESENT. Deck must not claim AYUSH
checking until a curated herb map with provenance lands.

### Bonus (in-scope, from reaudit P2-2/P2-6)
Summary labs phrase now includes "INR missing on anticoagulant -
collapse blocked" when applicable; string regimen input rejected.

## Residual risks / not claimed
- Vocabulary is broader, not complete: salts outside KNOWN_SALTS +
  brand map still return unknown_drug UNASSESSED (honest). Dabigatran,
  moclobemide, tranexamic acid etc. are absent from loaded DDInter
  vocabulary and were **not** added as extras (per task constraint);
  they will shrug UNASSESSED until data/map covers them.
- Brand coverage is still demo-seed only (17 entries); Crocin/Pan/
  Lasix/Stamlo/Cardace-type brands await Manasa's map — the generic
  strength-strip parser will handle their strength variants then.
- Overlay classes/floors remain clinician-review-pending; citations
  for the two floors are interaction-guide/label level, not a
  clinician sign-off.
- Unmodelled lab keys (e.g. hba1c, creatinine) now flag
  unsupported_context; API layer should only pass modelled labs or
  surface that flag honestly.
- Full-suite run not done here (concurrent fixers editing other
  files); engine suite 41/41 green. Parent should re-run all tests
  after merging fixer branches.
