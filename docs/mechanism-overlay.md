# Mechanism explanation overlay (Lane 2, 2026-12-25)

`data/mechanism_overlay.json` + `src/engine/mechanism_overlay.py`
explain pairs that DDInter 2.0 already grades. Bulk DDInter carries
severity only, no mechanism text, so these pairs previously showed
"severity row; bulk data carries no mechanism text".

Rules (enforced in code and tests):

- The overlay **never grades or re-grades** a pair: entries carry no
  `level`/`severity` field, and the loader drops any entry that does.
- The overlay is **not a DDInter record** and is never badged as one;
  provenance type is `MECHANISM_OVERLAY`, badge
  `clinician-review-pending`.
- Pairs **absent** from DDInter belong in `data/curated_pairs.json`,
  not here.
- Every entry is source-checked: source URL + accessed date
  (2026-12-25), `evidence_strength`, and a `caveat` stating limits
  (theoretical extrapolation, dose context, duration dependence).
  Entries without a source are not loaded; the engine falls back to
  honest severity-only boilerplate.
- `patient_line` is the patient-layer contract: plain language naming
  the added and regular medicine in plain words where verified, else
  a generic ask-for-review line. No DDInter/severity/mechanism/
  provenance/counts/UNASSESSED wording, no stop/start commands.
  Every `grouped_cards[]` entry carries `patient_line`; sub-alerts
  carry `mechanism_overlay` (mechanism, caveat, clinician action,
  sources, badge) for the doctor/pharmacist layer.

Pairs covered: potassium chloride+telmisartan (ORS),
atorvastatin+pantoprazole (theoretical — generic patient line),
hydrochlorothiazide+pantoprazole (duration-dependent magnesium),
aspirin+sodium citrate (large-dose context — generic patient line),
diphenhydramine+telmisartan (class effect, mechanism not
established).

Wording locks: unknown is never safe; intended/likely CDSCO Class B,
not yet licensed; supports documentation for NABH MOM.4.e
reconciliation (not "NABH-compliant"); DDInter 2.0 is CC BY-NC-SA
(non-commercial) — a commercial product needs its own licensed
knowledge base; overlay is clinician-review-pending.
