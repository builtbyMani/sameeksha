# Builder 4/6 — openFDA signals + Omega legs

**Scope:** Manikanta-only, local only, no push/deploy, no git commit (orchestrator commits).
**Owned files only:** `scripts/build_openfda_signals.py`, `src/faers/openfda_signals.py`,
`tests/test_openfda_signals.py`, `data/openfda_signals.json` (generated).
Read first: `docs/avishkaar-v2/EXECUTION.md`, `02-ddinter-openfda.md` (audit Agent B).

## What was built

- **Totals-only client** (`OpenFDATotalsClient`): `limit=1`, reads `meta.results.total`;
  HTTP 404 = 0 matches (recorded with `status_code: 404`); 429/5xx exponential backoff
  honouring `Retry-After`, then raises `OpenFDAError`; malformed payloads raise.
  Throttle default 0.35 s/request (under the 240/min openFDA limit).
  API key from `OPENFDA_API_KEY` env only; sent as a request param, **never** stored
  in cache/output/URLs (grep of generated JSON for `api_key`: 0 hits; unit-tested).
- **Cache with timestamps:** the generated JSON embeds every query
  (`search`, `total`, keyless `url`, `fetched_at`, `faers_last_updated`, `status_code`).
  Re-running the script reuses totals younger than `--max-age-days` (default 7);
  `--refresh` forces re-query. Verified: refresh run = 51 unique HTTP queries
  (+38 intra-run deduped repeats); immediate re-run = **0 queries made, 89 from cache**.
- **PRR/ROR/chi2-Yates/Evans** from 2×2 marginals, log-scale 95% CIs.
  **a=0 absurd-ROR fix:** Haldane–Anscombe +0.5 correction is applied and flagged
  (`continuity_correction`) on any zero cell, but when `a == 0`, `ror` is `null`,
  `interpretable: false`, and the corrected value is exposed only as
  `ror_haldane_corrected` — it must never be displayed as an ROR.
  (Regression test: `a=b=c=0, d=1,000,000` previously implied ROR ≈ 2,000,001.)
- **Omega shrinkage, 2-drug + named MedDRA PT only** (Norén et al. 2008,
  doi:10.1002/sim.3247; eq. 16 additive-baseline odds with `max()` guards,
  eq. 20 Gamma(shape=n111+0.5, rate=E111+0.5) credibility interval;
  formula cross-checked against the PVomega reference docs).
  No 3-drug Omega claim anywhere. Empty stratum / baseline rate = 1 =>
  explicit `omega: null` + `undefined_reason`.
  Gamma quantiles implemented in-module (incomplete-gamma bisection),
  unit-tested against scipy to 1e-9 — no scipy runtime dependency.
- **Salt-variant exposure clauses** (measured necessity): `generic_name.exact`
  splits salts — AMIODARONE = 0 but AMIODARONE HYDROCHLORIDE = 11,370;
  DICLOFENAC / DICLOFENAC SODIUM / DICLOFENAC POTASSIUM and NAPROXEN /
  NAPROXEN SODIUM are separate. Each exposure ORs its variants and records
  them in the output. NSAID class proxy = ibuprofen + diclofenac (3 salt
  forms) + naproxen (2 forms), badged `class_proxy` in every output row.
- **Honest failure:** any network/API/marginal-inconsistency failure makes the
  script write `status: "unavailable"` with **no signal numbers** and exit 2.
  A mid-build FAERS refresh (N changing) also aborts rather than mixing snapshots.
- **Offline tests:** 24 passed (`tests/test_openfda_signals.py`), fake transport +
  stub client, hand-derived expected values (PRR 18.0 / ROR 22.25 / Yates 103.9519;
  Omega example g11=0.039602, E111=3.9602, Omega=1.2352, Omega_025=0.2051).
- **Offline check:** `scripts/build_openfda_signals.py --check` =>
  `CHECK OK … legs=10 pairwise=22 presence=8` (cells sum to N, a+b+c+d = N,
  a=0 => ror null, no api_key in URLs).

## Measured build (2026-12-23 ~00:57 IST)

FAERS snapshot: **N = 21,054,159 reports, `last_updated` 2026-10-28**.
51 unique totals-only queries. File: `data/openfda_signals.json` (131 KB).

### Omega legs (signal = Omega_025 > 0)

| Leg | PT | n111 | n11. | E111 | Omega | Omega_025 | Signal |
|---|---|---:|---:|---:|---:|---:|---|
| Telmisartan + NSAID proxy **[class]** | Acute kidney injury | 86 | 1,180 | 58.95 | 0.541 | **0.220** | ✅ |
| Hydrochlorothiazide + NSAID proxy **[class]** | Acute kidney injury | 1,177 | 14,234 | 606.78 | 0.955 | **0.872** | ✅ |
| Telmisartan + ibuprofen | Acute kidney injury | 55 | 612 | 33.68 | 0.699 | **0.293** | ✅ |
| Hydrochlorothiazide + ibuprofen | Acute kidney injury | 713 | 7,225 | 352.04 | 1.017 | **0.909** | ✅ |
| Aspirin + NSAID proxy **[class]** | Gastrointestinal haemorrhage | 849 | 41,845 | 1,272.27 | −0.583 | −0.682 | ❌ |
| Aspirin + ibuprofen | Gastrointestinal haemorrhage | 426 | 22,483 | 693.93 | −0.703 | −0.844 | ❌ |
| Digoxin + amiodarone | Bradycardia | 51 | 755 | 39.23 | 0.374 | −0.049 | ❌ |
| Digoxin + amiodarone | Drug interaction | 44 | 755 | 54.15 | −0.296 | −0.754 | ❌ |
| Warfarin + aspirin (acetylsalicylic acid) | Gastrointestinal haemorrhage | 618 | 13,562 | 594.34 | 0.056 | −0.060 | ❌ |
| Warfarin + NSAID proxy **[class]** | Gastrointestinal haemorrhage | 158 | 3,734 | 113.00 | 0.482 | **0.248** | ✅ |

**Stage-critical honesty:** both Triple Whammy legs corroborate (Omega_025 > 0,
class-proxy and exact-ibuprofen versions). But aspirin+NSAID, digoxin+amiodarone
and warfarin+aspirin do **not** show an Omega interaction signal — their combined
reporting rate does not exceed the additive baseline of two individually
high-reporting drugs. Never print "Omega_025 > 0" on the GI-bleed or sandbox
cards. Their pairwise combined-exposure PRR/ROR are strong (below); that is a
different claim (disproportionality of the combination vs all other reports),
and the clinical severity claim must rest on DDInter/overlay + mechanistic rules.

### Pairwise PRR/ROR highlights (all 22 in JSON; Evans = a≥3, PRR≥2, chi2≥4)

| Exposure -> PT | a | PRR | ROR | Evans |
|---|---:|---:|---:|---|
| Telmisartan + NSAID proxy -> AKI | 86 | 10.02 | 10.73 | ✅ |
| HCTZ + NSAID proxy -> AKI | 1,177 | 11.45 | 12.39 | ✅ |
| Telmisartan + ibuprofen -> AKI | 55 | 12.36 | 13.48 | ✅ |
| HCTZ + ibuprofen -> AKI | 713 | 13.62 | 15.00 | ✅ |
| Aspirin + NSAID proxy -> GI haemorrhage | 849 | 5.15 | 5.23 | ✅ |
| Aspirin + ibuprofen -> GI haemorrhage | 426 | 4.79 | 4.86 | ✅ |
| Digoxin + amiodarone -> Bradycardia | 51 | 26.82 | 28.69 | ✅ |
| Digoxin + amiodarone -> Drug interaction | 44 | 7.73 | 8.15 | ✅ |
| Warfarin + aspirin -> GI haemorrhage | 618 | 11.54 | 12.05 | ✅ |
| Warfarin + NSAID proxy -> GI haemorrhage | 158 | 10.67 | 11.09 | ✅ |

Single-drug rows (telmisartan/HCTZ/NSAID/ibuprofen -> AKI; aspirin/NSAID/ibuprofen/
warfarin -> GI haemorrhage; digoxin/amiodarone -> Bradycardia/Drug interaction)
are also stored with full a/b/c/d, CIs, chi2-Yates and query URLs. All 22
pairwise rows met Evans criteria in this snapshot — that is a property of
these selected high-reporting pairs, not a validation claim.

### Presence measurements (actual counts; 404 = 0, measured not assumed)

| Term | Field | Total | HTTP |
|---|---|---:|---:|
| ACECLOFENAC | generic_name.exact | **0** | 404 |
| ACECLOFENAC | medicinalproduct.exact | **1,018** | 200 |
| ACENOCOUMAROL | generic_name.exact | **0** | 404 |
| ACENOCOUMAROL | medicinalproduct.exact | **3,797** | 200 |
| ACETYLSALICYLIC ACID | generic_name.exact | **0** | 404 |
| ASPIRIN | generic_name.exact | 542,012 | 200 |
| PARACETAMOL | generic_name.exact | **0** | 404 |
| ACETAMINOPHEN | generic_name.exact | 453,638 | 200 |

Pitch-safe wording: aceclofenac/acenocoumarol have **no harmonized
generic_name presence** in FAERS and only sparse as-reported foreign-report
presence (1,018 / 3,797 of 21.05M) — exact-molecule FAERS is the wrong
instrument for India's formulary; LADIP uses DDInter exact pairs + badged
US class-level FAERS corroboration. INN/USAN gaps measured: paracetamol 0
vs acetaminophen 453,638; acetylsalicylic acid 0 vs aspirin 542,012.

## Caveats for downstream builders / deck

1. Every number above is reporting disproportionality, not risk/causality;
   the JSON carries the FDA disclaimer on the document and every signal row.
2. Class-proxy legs must stay badged class-level (aceclofenac itself is not
   in the proxy; it cannot be, it has no generic_name presence).
3. Counts are a snapshot (`last_updated` 2026-10-28, fetched 2026-12-23);
   re-run `--refresh` after a FAERS quarterly update, never hand-edit numbers.
4. No API key was used for this build (51 queries, well inside no-key limits);
   if `OPENFDA_API_KEY` is set later it is used but never persisted.
5. `src/faers/__init__.py` was not touched (not owned); consumers import
   `src.faers.openfda_signals` directly.
