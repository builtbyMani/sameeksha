# Fix 01/4 — Engine P0/P1 (audit-01 + audit-02 engine parts)

Scope: owned files only (`src/engine/evaluate.py`, `src/engine/rules.py`,
`src/normalization/fdc.py`, `data/curated_pairs.json`,
`tests/test_engine_v2.py`; `data/demo_fdc_seed.json` needed no change).
No commit/push/deploy. Store (`src/ddinter/store.py`) not edited.

## Before → after demo numbers (real DDInter store on disk)

Before = audit-01 measured table. After = re-run post-fix.
Labs now include potassium 4.2 where collapse is expected (P0-7).

| Scenario | Status after | Static after | Unknown-sev | Gaps | Cards after | Collapsed/not |
|---|---|---|---|---|---|---|
| baseline eGFR62 K4.2 | UNASSESSED_PRESENT (was NO_NEW) | 5 (4M+1m; src ddinter 4, rules 1) | 8 | 0 | [] | 2/3 |
| baseline labs={} | UNASSESSED_PRESENT | 5 | 8 | 0 | [] | **0/5** (was 2/3) |
| +Zerodol-P | UNASSESSED_PRESENT (cards fire) | **10** (0Maj+9M+1m; cited 3, rules 3, ddinter 4; was 8, 1Maj) | 14 | **1** (aceclofenac+atorvastatin; was 0) | gi_bleed major + triple_whammy major | 2/3 |
| +Combiflam | UNASSESSED_PRESENT (cards fire) | 10 (1Maj+8M+1m) | 15 | 0 | **2 cards** (was 3; ddinter_pair folded) | 2/3 |
| eGFR26 | UNASSESSED_PRESENT | 5 | 8 | 0 | **1 grouped lab_drift major** (was 4 cards) | 0/5 |
| lithium+ibuprofen | **ACTION_REQUIRED** (was NO_NEW, 0 alerts) | 1 major (ddinter, via lithium-carbonate bridge) | 0 | 0 | lithium_toxicity major | 0/0 |
| Acitrom+Ecosprin | ACTION_REQUIRED | 1 major | 0 | 0 | bleed major baseline_never_collapsed | 0/1 |

Status semantics now: `UNASSESSED_PRESENT` if any unknown input / pair
coverage gap / unknown-severity pair / classless salt / empty regimen
(cards still fire and are counted in summary); else `ACTION_REQUIRED`
if cards or visible baseline alerts; `NO_NEW_ALERTS_ASSESSED` only when
none of those. Summary always enumerates new cards, baseline visible
cards, visible baseline alerts (major count), collapsed, unknown-severity
pairs, coverage gaps, unassessed inputs, and labs phrase. No bare
"0 new alerts" over visible/major/unknown/gap findings.

Note static count rose 8→10 for +Zerodol-P: NSAID+glimepiride and
NSAID+metformin are now syndrome-mapped overlay pairs (audit P1-2)
instead of vanishing/boilerplate; aceclofenac+aspirin dropped Major→
Moderate pair grade (cited grade wins), GI-bleed **card** stays Major
via syndrome rule. Deck/script must quote computed 10 with grade-source
split, not the old 8.

## P0 fixes

1. **Absent pair = UNASSESSED gap** (`pair_coverage_gap`, grouped, banner,
   `coverage.pairs_unassessed/pairs_coverage_gap/pairs_total_cross_brand`).
   Alias bridges in `fdc.py`: lithium↔lithium carbonate,
   glibenclamide↔glyburide, ciclosporin↔cyclosporine,
   valproate↔valproic acid (+lignocaine, salbutamol), canonicalisation
   both ways. Lithium overlay pairs added (NSAID/thiazide Major,
   ACE/ARB Moderate, `lithium_toxicity` syndrome).
2. **Provenance typed by actual source**: `DDINTER_2_0` only for ddinter
   rows; curated file = `CURATED_OVERLAY_FILE` with citation_url/mechanism/
   action passed through; unrecognised source never labelled DDInter.
3. **Single overlay grade source**: cited `curated_pairs.json` >
   DDInter graded > rules overlay; no max-merge. Curated+rules = one
   provenance entry, `superseded_rules_level` + `grade_reconciliation`
   recorded; documented in `rules.py` header and curated metadata.
   Aceclofenac+aspirin pair Moderate (cited), GI card Major (syndrome).
   Same aceclofenac+acenocoumarol. Counts split:
   `static_alert_counts_by_grade_source`, per-alert `grade_source`.
4. **Summary/status honesty** as above; `baseline_visible_card_count`,
   `visible_card_count`, `has_unassessed_gaps`, `summary` alias added.
5. **Baseline surfacing**: triple-whammy/triple-bleed/serotonin/QT triads
   and duplications emit `baseline_visible` cards when in reviewed
   baseline; baseline GI-bleed/lithium/digoxin/MTX syndrome pairs and
   Major/NTI/anticoagulant/QT/serotonergic pairs surface as cards.
   Verified: Ramesh+Zerodol as baseline → both cards baseline_visible;
   QT/serotonin/dual-NSAID baselines → cards, never NO_NEW.
6. **Unknown-severity visible**: grouped `unknown_severity_pairs`
   UNASSESSED entry + summary + `coverage.pairs_unknown_severity`;
   status never NO_NEW with unknowns present.
7. **Collapse requires labs**: eGFR + potassium supplied and safe
   (+INR if anticoagulant); `labs={}` → 0 collapsed, summary says labs
   NOT supplied, no labs-reviewed claim; `missing_labs_for_collapse`
   in provenance.

## P1 fixes

- Combiflam: boilerplate `ddinter_pair`/hypoglycaemia/glycaemic delta
  flags fold into triple-whammy card as `additional_pair_flags` +
  sub_alerts with provenance retained → exactly 2 grouped cards.
  NSAID+sulfonylurea / NSAID+metformin overlay-mapped with mechanism.
- eGFR<30: one grouped `lab_drift` card (sub-findings retained);
  sulfonylurea card deduped into metformin/Glycomet-GP FDC card.
- Serotonin/QT: constituent pair alerts absorbed as triad sub_alerts
  (1 card per pair); QT Moderate for 2 agents, Major only ≥3 agents
  or K+<3.5 (rule stated on card); serotonin Major only MAOI/≥3 or
  constituent Major.
- `OPENFDA_CLASS_CORROBORATION` badge removed. Real
  `data/openfda_signals.json` Omega legs attached as
  `OPENFDA_OMEGA_LEGS` with omega/omega_025/signal/class-proxy/
  generated_at/disclaimer (incl. negative GI-bleed and digoxin legs
  shown as non-signal); absent file → no badge.
- Duplication: null-dose → `dose_complete=false`,
  `total_is_lower_bound=true`, headline "Total incomplete: at least
  Xmg/day… verify strip strength"; assumed frequency in headline +
  `frequency_assumed`; paracetamol escalates Major >3.5g or
  >cap×1.25 (QID+QID 3900mg now Major, test updated); negative/zero
  frequency and non-numeric labs raise `ValueError`.
- mcg/µg/ug parsing: digoxin 250mcg = 0.25mg (also brand dose strings).
- `indian_fdc_map.json` merges over seed (Manasa wins per-brand, seed
  fills gaps, `brand_map_source` per brand + merged label); known-salt
  classes unioned into classless map entries; truly classless salts →
  `class_unassessed` UNASSESSED entry + `classes_assessed=false`.
- Rules-overlay provenance carries explicit
  `citation_status=no_pair_citation_class_rule_clinician_review_pending`
  (no invented citations); cited file citations reach output.
- Empty regimen → UNASSESSED (audit P2-2).

## Tests

- `tests/test_engine_v2.py`: **30 passed** (14 existing updated for new
  semantics + 16 audit regression tests, one per P0 and P1 cluster).
- Full suite: **137 passed**, 1 warning (httpx deprecation), run while
  other fixers' changes were also in tree.
- Existing-test changes: `LABS_62` now includes potassium (collapse
  gate); QID paracetamol level moderate→major (escalation);
  metformin+lisinopril empty-store now expects UNASSESSED gap.

## Residual / for other fixers

- API status derivation (`src/api_v2.py`) already maps non-empty
  `unassessed` → UNASSESSED, consistent with engine precedence;
  Fixer 2 should confirm UI renders cards + summary under
  UNASSESSED_PRESENT (hero demo now has that status with 2 major cards,
  14 unknown-severity pairs, 1 gap — that is the honest headline).
- Baseline demo copy must change: not "0 new alerts", but summary
  enumeration (5 graded, 8 unknown-severity, 3 visible, 2 collapsed).
- Benchmark coverage semantics changed as audit-02 predicted: absent
  pairs and unknown-severity pairs now count as UNASSESSED; re-run
  benchmark expectations (Fixer 3/4 scope).
