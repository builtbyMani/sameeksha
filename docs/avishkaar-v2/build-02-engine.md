# Builder 2/6 — Engine core (Manikanta scope, local only, no commit)

## Files written (owned only)
- `src/engine/__init__.py`, `src/engine/evaluate.py`, `src/engine/rules.py`
- `src/normalization/fdc.py`
- `data/demo_fdc_seed.json` (12 plan demo brands only, fixture-labelled)
- `tests/test_engine_v2.py`

No other repo files touched by this builder; no git commit/push/deploy.

## Contract implemented
`evaluate_regimen(baseline, additions, labs, baseline_reviewed=True)` returns
salts[], static_alerts[], static_alert_count, grouped_cards[],
collapsed_baseline[], duplication_alerts[], lab_alerts[], unassessed[],
disclaimer, provenance{}, counts_are_computed=True — plus overall_status,
new_alert_card_count, baseline_alerts_not_collapsed, coverage{},
resolved_inputs, evaluated_in_ms. Optional kwargs `ddinter_store=` /
`data_dir=` for test injection. Inputs: brand/salt strings or dicts
{name, frequency_per_day, dose_mg}.

## Behaviour
- Salt resolution: `data/indian_fdc_map.json` if present (schema-tolerant
  loader for Manasa's map), else demo seed. INN<->USAN bridges
  paracetamol/acetaminophen, aspirin/acetylsalicylic acid (+ adrenaline,
  frusemide, GTN). Offline/deterministic; unknown => UNMAPPED, never
  fuzzy-renamed. Glycomet-GP 1 = glimepiride+metformin; Acitrom =
  acenocoumarol (not warfarin); Voveran = diclofenac; Meftal-Spas =
  mefenamic+dicyclomine (not ibuprofen).
- Static alerts computed from curated overlay pairs + DDInter rows when the
  store is built (provenance merged, highest severity wins); intra-FDC
  intended pairs excluded. **No hard-coded 7/0/2.** Measured with DDInter
  absent: Ramesh baseline static count = **5** (overlay only), +Zerodol-P
  = 8. Count will change when DDInter DB lands — deck/UI must display the
  computed number.
- Delta/lab-gated collapse: stable minor/moderate baseline pairs collapse
  only if baseline_reviewed and labs safe (eGFR>=45, K+ 3.5-5.0, INR<=3 on
  anticoagulant); collapsed = expandable + audit-logged + expires on any
  change. Never-collapse: Major, NTI/high-alert, anticoagulant, cumulative,
  lab-dependent, QT, serotonergic, hypoglycaemia classes — these stay in
  baseline_alerts_not_collapsed, and Major/NTI/anticoagulant ones also
  surface as grouped cards (baseline_never_collapsed). Baseline measured:
  2 collapsed, 3 not collapsed (hypoglycaemia/lab-dependent pairs).
- Triads (badged MECHANISTIC_CLASS_RULE): Triple Whammy, Triple Bleed,
  Serotonin (>=2 serotonergic), Dual QT (>=2 QT). GI-bleed card grouped;
  ibuprofen-only cardioprotection antagonism, not claimed for aceclofenac.
- Duplication: same-salt multi-brand with cumulative daily dose;
  paracetamol frequency-aware (seed TID assumptions flagged per source;
  >3g/day consideration cap, >4g major; 2g cap if weight<50kg);
  multi-NSAID class duplication major.
- Lab drift: metformin amber eGFR 30-44 / red <30 with Glycomet-GP FDC
  glimepiride-withdrawal warning; HCTZ "efficacy likely reduced, review
  diuretic choice" (CLICK-safe); ARB review <30; NSAID eGFR<45 major;
  sulfonylurea <30; K+ high/low; INR only modelled with an anticoagulant
  (INR on Ramesh => provenance note, no faked effect).
- UNASSESSED: unknown drug banner verbatim; DDInter absent/empty =>
  provenance ddinter_available=False and uncovered pairs listed as
  pair_coverage_gap unassessed. No fabricated pairs/statistics.
- Action cards: mechanism+source / safer alternative or cap / lab to
  order, clinician consider/review wording, disclaimer on every card and
  response. Banned-string grep over owned files: clean.

## Tests
`.venv/bin/python -m pytest tests/test_engine_v2.py -q` → **14 passed**.
Covers: Ramesh baseline computed count/salts/intra-FDC exclusion,
+Zerodol-P grouped Triple Whammy+GI bleed (no cardioprotection claim),
+Combiflam cardioprotection, +Dolo-650 duplication (TID 2925mg, QID
3900mg moderate, third source >4g major), eGFR 62->26 flip + amber/boundary
45/30, FakeDrugX UNASSESSED, Acitrom never collapsed, metformin+lisinopril
not claimed clean, fake DDInter Major provenance merge (digoxin+amiodarone),
serotonin/dual-QT/triple-bleed triads, INR-not-faked, unreviewed baseline
no collapse, brand decomposition/USAN bridge.

## Integration notes for orchestrator/auditor
- DDInter store module appeared in parallel during build; engine handles
  present-but-empty store (data/ddinter.db not yet built) without crashing.
  When DB lands, re-run demo scenarios: baseline static count and
  digoxin+amiodarone sandbox pair must be re-measured, not assumed.
- Overlay pair rules are clinician-review-pending and badged as such;
  they are not DDInter rows.
- Seed frequencies for Zerodol-P/Combiflam/Dolo-650/Meftal-Spas/Voveran are
  labelled assumptions; Acitrom/Voveran/Ecosprin-AV strengths unspecified
  (dose_mg null) pending strip verification.
