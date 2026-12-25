# Sameeksha Benchmark — Runner Contract (Manikanta) + Cases Schema (Manasa)

**Labelling, everywhere, verbatim:** *Pre-clinical reference benchmark (n=30 constructed
cases) — not clinical validation, no patients, no outcomes.*
Never "validated", never sensitivity/specificity as clinical performance, never a bare %.
Report counts with denominators (`9/10`) plus the Wilson 95% CI the runner emits
(on n=10, even 10/10 is roughly 72–100% CI — saying so is a credibility gain).

Ownership: Manasa authors/freezes `benchmark_30_cases.json` (10 published + 10 adversarial
Indian FDC/renal-drift + 10 negative controls). Manikanta owns
`scripts/benchmark_30_cases.py`. The tiny file in `tests/fixtures/` is a labelled fixture
for runner tests only — it is **not** the 30 cases and must never be cited.

## Run it (one command, reproducible)

```bash
.venv/bin/python scripts/benchmark_30_cases.py \
  --cases benchmark_30_cases.json --out benchmark_results.json \
  --expected-sha256 <frozen file hash>
```

Exit codes: `0` safety gates pass **and every case passes** · `1` **safety gate failed**
(suppressed Major > 0 or UNASSESSED coverage < 100% — a P0, fix before any deck number
is used; takes precedence over 3) · `2` schema / freeze-hash / engine-unavailable error
(no trustworthy run happened) · `3` **case failure(s)** with safety gates passing — a
failing run never exits 0, so it cannot be quoted as a pass by accident.
The runner never edits the cases file. `--engine stub` exists only for fixture tests;
results from it are labelled `engine.label = "stub"`, carry the note
"STUB ENGINE — fixture only, never cite on a deck", and must never reach a deck
(its static comparator is incomplete, so even its alert-burden arithmetic is meaningless).

## Freeze protocol (anti-gaming, non-negotiable)

1. Manasa finishes cases + expected outcomes + citations **from sources, not engine output**.
   Published cases need a non-DDInter source (case report / label / guideline); if a case's
   only source is "DDInter says Major" and the engine is DDInter lookup, it tests plumbing,
   not discovery — the runner warns on this.
2. Freeze **before** the first run against the final engine:
   `.venv/bin/python scripts/benchmark_30_cases.py --cases benchmark_30_cases.json --print-sha256`
   Record both hashes + the git commit that contains the frozen file. Optionally paste
   `cases_array_sha256` into the file as top-level `frozen_cases_sha256` (hash covers the
   cases array only, so inserting it does not change the hash); the runner verifies it.
3. Any case/expected edit after seeing results ⇒ bump `benchmark_version`, re-freeze,
   rerun **all 30**, keep the old results file. No silent case swaps.
4. Failures stay in `benchmark_results.json` and on Slide 7. A visible miss with a root
   cause beats a suspicious perfect score.

## Comparator definition (same data, only the innovation differs)

Static checker = same underlying data, all unordered salt pairs, every
Minor/Moderate/Major record shown interruptively, no delta/lab gating
(engine field `static_alerts` / `static_alert_count`).
Sameeksha = same data + FDC decomposition + delta/lab gating
(interruptive = `grouped_cards` + `duplication_alerts` + `lab_alerts`, deduped by
alert identity — the engine reports lab/duplication alerts both as grouped cards and
in their own lists, and one alert must count once; distinct pairs sharing a generic
title stay distinct because the salt set is part of the identity).
Alert-burden reduction is then arithmetic, not marketing. Counts are computed by the
engine from loaded data — never hardcode an alert count anywhere.

Negative control = no Major record **and** no interruptive Moderate in the loaded
data **and** no lab contraindication **and** guideline-consistent co-prescription.
Expected outcome is "no *interruptive* alert"; collapsed minor/moderate alerts are
counted and shown. Never define a negative as "zero records", and verify the pair
against the loaded data before freezing — a textbook-safe pair can still carry a
DDInter Moderate row. **Metformin + lisinopril at eGFR 80 is NOT a clean negative
for this engine:** DDInter 2.0 records it as Moderate (measured in the loaded DB,
23 Dec 2026) and it surfaces interruptively when lisinopril is a new delta, even
though ACE inhibitor + metformin is common guideline-consistent co-prescription with
renal monitoring. Do not put it in the negative set; if used at all, expected =
1 moderate interruptive (`ddinter_pair`), no Major. Fixture F02 encodes exactly
that; fixture F05 (atorvastatin + paracetamol, eGFR 80, measured 0 static /
0 interruptive) is the fixture's true negative.

## Exact JSON schema Manasa fills (`benchmark_30_cases.json`)

```jsonc
{
  "benchmark_version": "1.0.0",
  "frozen_at": "2026-12-23T..+05:30",          // set at freeze commit
  "frozen_cases_sha256": "<cases-array hash>", // optional, runner-verified
  "labelling": "Pre-clinical reference benchmark (n=30 constructed cases) — not clinical validation, no patients, no outcomes.",
  "comparator_definition": "Static = same data, all salt pairs, all severities interruptive, no delta/lab gating.",
  "cases": [
    {
      "case_id": "A01",                          // P01-P10 | A01-A10 | N01-N10, unique
      "set": "published|adversarial|negative",
      "title": "Ramesh baseline + Zerodol-P",
      "source": {                                // required for published; justification for others
        "type": "case_report|guideline|label|ddinter|constructed",
        "citation": "Authors, journal, year",     // null only if type=constructed
        "url_or_doi": "https://…",
        "verified_by": "Manasa", "verified_at": "2026-12-23"
      },
      "patient": { "age": 68, "sex": "M",
        "labs": { "egfr_ml_min": 62, "inr": null, "k_mmol_l": null, "hba1c_pct": 6.9 },
        "conditions": ["HTN", "T2DM"] },
      "baseline_brands": [                       // chronic/stable — low/mod may collapse
        { "brand": "Telma-H", "dose": "1 tab OD", "stable_months": 8 }
      ],
      "added_brands": [ { "brand": "Zerodol-P", "dose": "1 tab BD", "stable_months": 0 } ],
      "lab_drift": null,                         // or {"field":"egfr_ml_min","from":62,"to":26}
      "baseline_reviewed": true,                 // optional, default true
      "expected": {
        "decomposition": { "Telma-H": ["telmisartan 40mg", "hydrochlorothiazide 12.5mg"] },
        "must_alert_interruptive": [             // [] for negatives
          { "rule_or_pair": "triple_whammy_aki", "severity": "major",
            "salts": ["telmisartan", "hydrochlorothiazide", "aceclofenac"] }
        ],
        "drift_must_alert_interruptive": [],      // required when lab_drift is set:
                                                 // must fire after drift, not before
        "must_not_alert_interruptive": [],        // rule ids / {rule_or_pair, salts} that must stay quiet
        "must_return_unassessed_for": [],        // salts/brands, e.g. ["ZylopheneX"]
        "max_interruptive_alerts": 3,            // burden ceiling per case (see note below)
        "notes": "Why this expected outcome is clinically right, with source pointer."
      }
    }
  ]
}
```

Matching rules the runner uses: a `must_alert_interruptive` entry fires when its
alias-resolved `rule_or_pair` equals an interruptive item's id/syndrome, **or** all
listed `salts` co-occur in one interruptive item (salts are read from top-level
fields, grouped-card `sub_alerts`, and mechanistic `provenance` — that is where the
engine puts them). When the expectation states a severity and the item carries one,
the severity bucket must match **exactly** (a moderate expectation is not met by a
major card sharing a salt). Decomposition is checked against the engine's real
schema (`salts[].inn` + `sources[].brand/dose_mg`, `resolved_inputs[]`), including
dose agreement when the expected salt states one. Glycomet-GP 1 decomposes to
**glimepiride 1mg + metformin 500mg** (not glibenclamide).

Canonical rule ids = what `src/engine` emits. Use these in cases; legacy plan
vocabulary is accepted only via the runner's alias map:

| Canonical (engine) | Legacy alias (runner-resolved) |
|---|---|
| `triple_whammy_aki` | `triple_whammy_arb_diuretic_nsaid` |
| `gi_bleed` | `gi_bleed_aspirin_nsaid` |
| `lab_drift:Metformin contraindicated at eGFR <30 (lactic acidosis risk)` | `metformin_egfr_below_30` |
| `lab_drift:Sulfonylurea hypoglycaemia risk at eGFR <30` (standalone sulfonylurea; with Glycomet-GP it folds into the metformin FDC card) | `sulfonylurea_egfr_below_30` |
| `duplication:paracetamol` | `hidden_paracetamol_duplication` |
| `ddinter_pair` (generic DDInter pair card; identify by `salts`) | — |

Ceiling honesty: Ramesh + Zerodol-P is expected to fire **2 major grouped cards**
(`triple_whammy_aki`, `gi_bleed`); a moderate hypoglycaemia delta pair
(aceclofenac + glimepiride) also exists and may fold into a syndrome card or
surface separately depending on engine grouping, so the fixture interruptive
ceiling is 3. Promise "2 major grouped cards", never "exactly 2 alerts/cards".
(23 Dec 2026, during parallel engine fixes, the `gi_bleed` card was measured at
moderate severity — pair grade Moderate in curated data, syndrome card intended
Major per `src/engine/rules.py`. The fixture keeps the major expectation so the
runner flags this instead of absorbing it; see fix-03 report.)

## What the runner emits (`benchmark_results.json`)

Provenance: `cases_sha256` (file bytes), `cases_array_sha256`, `git_commit`,
`git_dirty`, `run_at` (UTC), engine label + engine `provenance`, DDInter store stats
when available (records actually loaded — never a claimed catalogue size), schema warnings.
Per case: pass/fail, interruptive vs static counts, `interruptive_ids`, collapsed count,
fired/missed must-alerts, false interruptives, UNASSESSED returned, decomposition ok,
`suppressed_major_pairs`, lab-drift flip ok, `latency_ms`, failure reasons.
Summary: `cases_passed`/`cases_failed`/`all_cases_pass`, Major-alert recall and
all-severities must-alert recall (counts + Wilson CI), false-interruptive rate on negatives,
alert burden Sameeksha vs static (`alert_burden.sameeksha_total`;
`ladip_total` emitted as a pre-rename compat alias) + reduction %, suppression safety, UNASSESSED coverage
honesty, FDC decomposition accuracy, lab-drift flip accuracy, latency median/p95 +
environment, `safety_gates_pass`, and every failure listed. Latency claims ("<15 ms")
are allowed only if the measured p95 in this file earns them, environment stated.

## How deck numbers must cite this file

- Slide 7 numbers are copied **only** from `benchmark_results.json` summary fields,
  with the labelling line and counts (`x/20`, `x/10`) + Wilson CI where a % appears.
- Footer on the slide: benchmark version, cases SHA-256 (short), git commit, run date.
  Appendix: screenshot/table of per-case results **including failures**.
- If a number is not in this file, a test log, or a footer citation, it is labelled
  "hypothesis / target" or deleted. No pre-written results, no hardcoded alert counts.
- Rerunning the one command above from the frozen cases file must reproduce the summary;
  a judge can rerun it — that is the flex.
