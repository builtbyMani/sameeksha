# Agent B Audit — DDInter / openFDA Data Provenance

**Date:** 23 Dec 2026 · **Scope:** read-only web research against Master Plan v2.0. No datasets downloaded, no files edited except this audit.
**Plan audited:** `~/workspace/user/files/LADIP_Avishkaar_S4_Winning_Master_Plan_0_ty7b.md`

## 0. Verdict first — 5 things that will break the demo if built as written

1. **The bulk download is NOT the 302,516-record DDInter 2.0 database, and it has no mechanism/management text.** The downloadable CSVs are 5 columns only (`DDInterID_A, Drug_A, DDInterID_B, Drug_B, Level`). A Dec-2026 measured load of the 8 linked files gave **222,383 rows → 160,235 unique unordered pairs** (Major 26,914 / Moderate 96,675 / Minor 6,833 / **Unknown 29,813**), not 302,516. Source: https://www.hivebook.wiki/wiki/drug-drug-interactions-cyp-strength-classes-severity-levels-and-open-data . A second build that also fetched 6 unlinked files reports **234,981 unique pairs / 1,971 drugs**, which matches the DDInter **1.0** paper (236,834 / 1,972), not 2.0 (302,516 / 2,310), and explicitly notes "The bulk files have no mechanism or event text": https://huggingface.co/datasets/shwetanshu2211/pharmguard-public-build . **Consequence:** Slide 6 / README must not claim "indexed DDInter 2.0 (~302k curated records) with mechanism + management" for the local SQLite. Honest label: *"DDInter bulk-download pairs (N unique pairs actually loaded, severity-graded) + curated mechanistic overlay; full DDInter 2.0 web database = 302,516 records."* Mechanism/action text in Action Cards must come from your own overlay/rules, badged as such — it cannot be quoted from the CSVs.
2. **Cardiovascular (C) pairs are missing from the 8 linked download files — this hits the hero demo directly.** Only ATC groups **A, B, D, H, L, P, R, V** are linked for download; there are no linked C, G, J, M, N, S files. A pair is in the bulk only if **at least one** drug carries an ATC code in an offered group. Digoxin (C01AA05) + amiodarone (C01BD01) = C+C → **absent**. Telmisartan (C09CA07) + HCTZ (C03AA03) = C+C → absent. Telmisartan/HCTZ + NSAID (aceclofenac M01AB16 / ibuprofen M01AB01) = C+M → absent. So the plan's Checkpoint #1 test ("Digoxin + Amiodarone returns Major") and the "7 static baseline alerts" count **will fail / not reproduce** from the 8-file bulk alone. One secondary source claims the other 6 ATC files exist unlinked in the same directory (see §2.3) — **unverified, conflicting sources; builder must HEAD-verify before relying on them.**
3. **Licence is verified CC BY-NC-SA 4.0 — fine for a non-commercial hackathon demo with attribution, NOT fine for the ₹4,999/month product.** Official terms: "The DDInter data is made available under a Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International license… you may print or download content… for your own personal, non-commercial, informational or scholarly use": https://ddinter2.scbdd.com/terms/ . Charging hospitals, or embedding the derived DB in a commercial SaaS, is outside NC. ShareAlike also means a redistributed adapted database (e.g. committed `ddinter.db` in a public repo) must itself be CC BY-NC-SA 4.0 with attribution + change notice. Commercial path needs written permission from DDInter team or a commercially-licensed DDI source — say this proactively in Q&A; CEOs will respect it more than discovering it.
4. **Metformin + lisinopril is not a clean negative control in DDInter.** It is ATC-eligible for the bulk (metformin A10BA02 ∈ A-file; lisinopril C09AA03) and a published DDInter-based study describes the pair as **moderate** severity in DDInter: https://www.proceedings.com/content/075/075280-1043open.pdf . "10/10 negative controls clean incl. metformin+lisinopril at eGFR 80" will fail if "clean" = zero alerts. Redefine clean = *no Major / no new delta alert* (moderate collapsed in baseline), or pick a genuinely unrecorded pair — and verify against the loaded DB, not by assumption.
5. **Ω-shrinkage is a 2-drug + 1-event measure. It cannot directly score the 3-drug Triple Whammy.** Norén Ω needs a named MedDRA event and the 2×2×2 strata for D1, D2, event. For Triple Whammy you can compute Ω(telmisartan, NSAID-proxy → Acute kidney injury) and Ω(HCTZ, NSAID-proxy → AKI) as corroboration, but the triad alert itself must be badged **Mechanistic Class-Triad Rule**, exactly as the plan's fallback says. Do not print "Ω₀₂₅ > 0" on the Triple Whammy card unless that exact D1/D2/event computation was run and cached.

Also note: DDInter's own terms warn it is "still incomplete… absence of an interaction does not necessarily mean no interactions exist" (https://ddinter2.scbdd.com/terms/) — this is your licence to keep `NOT_ASSESSED`, and a judge-proof quote.

---

## 1. DDInter 2.0 — what the official sources actually say

| Claim in plan | Verified fact | Source |
|---|---|---|
| ~302k curated DDIs | **302,516 DDI records, 2,310 approved drug entries, 2,122 distinct drugs, 8,398 mechanism/management descriptions**; + 857 DFI, 8,359 DDSI, 6,033 therapeutic-duplication records. Last update **2024-05-14**. (Homepage inconsistently says "302,516 DDI associations connecting 2,290 approved drugs" — use 2,310/2,122 from Statistics/paper.) | https://ddinter2.scbdd.com/statistics/ · https://ddinter2.scbdd.com/ · paper abstract https://pubmed.ncbi.nlm.nih.gov:443/39180399/ |
| Freely accessible | Yes, web UI at https://ddinter2.scbdd.com (paper: *Nucleic Acids Res* 2025;53(D1):D1356–D1362, doi:10.1093/nar/gkae726) | https://pubmed.ncbi.nlm.nih.gov:443/39180399/ |
| CC BY-NC-SA (memory claim) | **Confirmed verbatim** on official terms page (see §0.3) | https://ddinter2.scbdd.com/terms/ |
| Bulk CSVs = full DB with mechanism | **False.** Bulk = IDs + names + Level only; 160,235 unique pairs (8 files) / 234,981 (14 files, one source) | §0.1 sources |
| Severity levels | Major / Moderate / Minor / **Unknown** (Unknown = imported record without mechanism description — *not* low risk; surface as "unclassified", never drop, never treat as Minor) | https://www.hivebook.wiki/wiki/drug-drug-interactions-cyp-strength-classes-severity-levels-and-open-data |

## 2. Exact download routes

### 2.1 Linked official files (8 ATC groups) — the only sanctioned bulk route found

URL template (verbatim from a measured loader): `https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_{}.csv` — https://www.hivebook.wiki/wiki/drug-drug-interactions-cyp-strength-classes-severity-levels-and-open-data

Expanded, for ATC ∈ {A, B, D, H, L, P, R, V}:

```
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_A.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_B.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_D.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_H.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_L.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_P.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_R.csv
https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_V.csv
```

The same 8 filenames are listed on the DDInter download page (v1 host) with contents/sizes (A 3.3MB, B 867.7KB, D 1.5MB, H 705.1KB, L 3.9MB, P 317.5KB, R 1.8MB, V 700.8KB — sizes from that page, may differ on the ddinter2 host): https://ddinter.scbdd.com/download/

Format: CSV, UTF-8, header `DDInterID_A,Drug_A,DDInterID_B,Drug_B,Level`. Names are INN-style — **`acetylsalicylic acid`, not `aspirin`** (measured: `warfarin + aspirin` → not in download; `warfarin + acetylsalicylic acid` → Major). Same pair repeats across ATC files in either order → de-duplicate on unordered normalized name/ID pair; no conflicting levels were observed in the measured load, but log conflicts anyway and keep most severe.

### 2.2 What is NOT a bulk route

- The DDInter 2.0 web checker / interaction pages (e.g. https://ddinter2.scbdd.com/server/interact/160438/) show mechanism, management, references, alternatives — but there is **no official bulk export of that text**. Scraping it wholesale to reconstruct 302k records would be slow, fragile, and licence-hostile. Manual lookup of a handful of demo pairs for verification/citation is reasonable; bulk scraping is not the plan.
- Third-party mirrors/derived sets (Hugging Face etc.) exist but inherit CC BY-NC-SA and add their own filtering (e.g. only 169,673/234,981 pairs kept after RxNorm mapping). Prefer the official CSVs + your own provenance log.

### 2.3 The unlinked-6 question (C, G, J, M, N, S) — CONFLICTING, must verify at build time

- Hivebook (measured 2026-12-03): "Only ATC groups A, B, D, H, L, P, R and V are offered; there are no C (cardiovascular), G, J, M, N or S files."
- PharmGuard build (2026-09-25): "the 14 ATC-group CSVs from ddinter2.scbdd.com, files dated 2024-05-21 (the download page links 8; the other 6 are in the same directory with the same date)" → 234,981 unique pairs.

Both cannot be describing the linked page; the second claims the files exist at the same pattern unlinked. **Builder instruction (first 5 minutes, before any large download):** HEAD-request (or range-request first bytes of) the 6 pattern URLs `…/ddinter_downloads_code_{C,G,J,M,N,S}.csv`; record status, content-type, content-length, Last-Modified. If 200 + CSV header matches → download all 14, and the C/M/N demo pairs become *possible* (still row-existence-dependent, §3). If 404/HTML → 8-file reality, use fallback §5. Either way, log the result in provenance; do not silently use unlinked files without noting they are unlinked-but-official-host in the README (licence is identical).

## 3. Demo-pair presence in bulk — ATC-eligibility analysis

Rule: pair can only be in the 8-file bulk if ≥1 drug's ATC ∈ {A,B,D,H,L,P,R,V} **and** DDInter recorded the pair **and** both names are in its vocabulary under the names you query. Eligibility ≠ guaranteed row. ATC codes below are standard WHO ATC (aceclofenac M01AB16, acenocoumarol B01AA07, telmisartan C09CA07, digoxin C01AA05, amiodarone C01BD01, acetylsalicylic acid B01AC06 — e.g. https://ijpp.org.in/archive/volume/13/issue/3/article/27951).

| Pair (plan use) | ATC | In 8-file bulk? | Notes / required name |
|---|---|---|---|
| Digoxin + amiodarone (sandbox proof) | C01AA05 + C01BD01 | **NO** (C+C) | Clinically Major (FDA label: amiodarone ↑ digoxin conc. ~70%, reduce dose 30–50%) but **DDInter level unverified** — do not badge "DDInter Major" until C-file or web lookup confirms. Swap sandbox proof to a measured pair (below) or overlay-source it. |
| Telmisartan + HCTZ (baseline) | C09CA07 + C03AA03 | **NO** (C+C) | Baseline alert count will not reproduce. |
| Telmisartan + aceclofenac/ibuprofen (Triple Whammy leg) | C + M01AB16/M01AB01 | **NO** (C+M) | Triad must be mechanistic-rule badged anyway (§0.5). |
| HCTZ + NSAID (Triple Whammy leg) | C03AA03 + M | **NO** | As above. |
| Aspirin + ibuprofen/aceclofenac (GI bleed / cardioprotection) | B01AC06 (+N02BA01) + M | **Eligible via B-file** | Query `acetylsalicylic acid`, never `aspirin`. Row/level for aceclofenac specifically unverified (vocabulary presence unknown); ibuprofen pair more likely. Verify at load; if aceclofenac absent, card provenance = class rule + aspirin–NSAID class evidence, not exact-pair DDInter. |
| Metformin + lisinopril (negative control) | A10BA02 + C09AA03 | **Eligible via A-file; reported Moderate in DDInter** | Not clean — see §0.4. |
| Acenocoumarol pairs (Acitrom) | B01AA07 + X | **Eligible via B-file** | Good news: DDInter (non-US-curated) likely covers acenocoumarol even though FAERS doesn't. Verify vocabulary spelling (`acenocoumarol`). |
| Atorvastatin + metformin/glimepiride/aspirin | C10AA05 + A/B | Eligible via partner's file | Atorvastatin + telmisartan/HCTZ (C+C) absent. |
| Glimepiride/metformin + aspirin | A10 + B | Eligible | Baseline partially reproducible. |
| Paracetamol pairs (Dolo-650 duplication) | N02BE01 + X | Only if partner ∈ A/B/D/H/L/P/R/V | Duplication detection is your own FDC logic anyway — fine. DDInter name may be `paracetamol` or `acetaminophen`; alias both and check which exists at load. |
| **Measured-present sandbox pairs** | — | **YES, Major** | `warfarin + acetylsalicylic acid` = Major; `clarithromycin + simvastatin` = Major (both measured in 8-file load). Use one of these as the guaranteed sandbox hit if C-file verification fails. `ciprofloxacin + tizanidine` measured **absent** (J+M) — a good honest "coverage gap" example, never a demo hit. |

**Acceptance gate for builder:** after load, print row/level (or ABSENT) for every pair in this table + all 15 Ramesh baseline pairs + Zerodol-P/Combiflam delta pairs, and paste into benchmark/provenance. Recompute the static-alert baseline count from the loaded DB; **delete the hardcoded "7" if the DB says otherwise** — judges re-running the sandbox will find the discrepancy.

## 4. openFDA / FAERS — limits and exact query method

### 4.1 Limits & terms

- Official: **no key: 240 req/min/IP, 1,000/day/IP; free key: 240/min/key, 120,000/day/key**; key passed as `api_key` param (before `search`) or Basic-auth username; HTTPS only: https://open.fda.gov/apis/authentication . (Page also says "An API key is required" while listing no-key limits — just get the free key; **never commit it or ship it in frontend code** — cache results server-side/locally.)
- Campus/NAT warning: 1,000/day is per **IP** — a shared venue IP can be exhausted by others. Pre-cache everything; zero live openFDA calls on stage.
- `limit` ≤ 1,000 (use `limit=1` for totals), `skip` ≤ 25,000 — irrelevant if you only fetch `meta.results.total`.
- **404 = zero matches**, not an error to retry. Also 404s on misspelled field names — validate fields first.
- Data: FAERS reports 2004→, quarterly refresh, **lags ≥3 months**; voluntary reporting; multi-drug/multi-reaction reports do not establish which drug caused which reaction; causal relationship cannot be established; not for incidence estimation: https://open.fda.gov/apis/drug/event/ . Public-domain/CC0 data, but carry FDA's disclaimer in UI/README.
- Fields: drug = `patient.drug.openfda.generic_name.exact` (harmonized; preferred) with fallback `patient.drug.medicinalproduct.exact` (as-reported, **not normalized**, misspellings/combo products — https://open.fda.gov/fields/drugevent_reference.pdf); reaction = `patient.reaction.reactionmeddrapt.exact` (MedDRA PT, British spelling). `.exact` is mandatory for phrase counting. Parenthesize every OR group.

### 4.2 Pairwise PRR/ROR (drug–event) — 4 totals, derive the 2×2

Fetch totals only (`limit=1`, read `meta.results.total`, 404→0):
`N` (all reports, cache once per `meta.last_updated`), `nD` (drug), `nE` (event PT), `nDE` (drug AND event). Then a=nDE, b=nD−a, c=nE−a, d=N−a−b−c.
PRR = [a/(a+b)]/[c/(c+d)]; ROR = (a·d)/(b·c) with 95% CI; χ²-Yates; Evans signal = a≥3 ∧ PRR≥2 ∧ χ²≥4. Always display a and N next to any ratio; label "reporting disproportionality, not risk/causality."

### 4.3 Ω-shrinkage (drug–drug–event) — 7 new totals per triad, derive 8 cells

Norén et al. 2008 (doi:10.1002/sim.3247): Ω = log₂[(n₁₁₁+0.5)/(E₁₁₁+0.5)], E₁₁₁ = g₁₁·n₁₁·, g₁₁ from f₀₀,f₁₀,f₀₁ via the additive-baseline odds formula; Ω₀₂₅ = 2.5% quantile of log₂ Gamma(shape=n₁₁₁+0.5, rate=E₁₁₁+0.5); signal if Ω₀₂₅>0; undefined if any exposure stratum is empty. Reference implementation/notation: https://cran.rstudio.com/web/packages/PVomega/refman/PVomega.html and https://cran.rstudio.com/web/packages/PVomega/vignettes/omega.html .

Do **not** issue NOT-queries. Fetch marginals and derive cells algebraically:
totals needed = `n...`(N, cached), `n1..`(D1), `n.1.`(D2), `n..1`(E), `n11.`(D1∧D2), `n1.1`(D1∧E), `n.11`(D2∧E), `n111`(D1∧D2∧E) → 7 new queries/triad. Top-10 triads ≈ 70 queries + pairwise sets — trivially inside even the no-key 1,000/day if throttled well under 240/min, **provided** results are cached with query URL, timestamp, and `meta.last_updated` (FAERS refresh invalidates cache).

Each triad must name its event PT, e.g. AKI = `Acute kidney injury`, GI bleed = `Gastrointestinal haemorrhage` (British MedDRA spelling — verify exact PT string via a `count=patient.reaction.reactionmeddrapt.exact` probe before locking). Class proxies (NSAID, VKA) = parenthesized OR of representative US-marketed molecules (ibuprofen/diclofenac/naproxen; warfarin) — a report listing two class members still counts once in the total, which is correct; badge as **class-level corroboration**, never exact-molecule.

### 4.4 Aceclofenac / acenocoumarol US-FAERS gap — verified, with a nuance

- Aceclofenac: **not FDA-approved, not marketed in the US** (only an export-only DailyMed label): https://veritleaf.com/food-lifestyle/aceclofenac-with-paracetamol-uses-dose-spacing-and-side-effects · https://answers.canadapharmacy.com/6984331/Why-is-Aceclofenac-not-available-in-the-USA
- Acenocoumarol: **not FDA-approved in the US** (warfarin is the US VKA; available in Canada/Europe/Asia): https://www.thefreelibrary.com/Acenocoumarol%2c+an+Anticoagulant+Drug%2c+Prevents+Melanogenesis+in...-a0747467996 · https://neonatology.app/Lactation/acenocoumarol/
- Nuance: FAERS accepts foreign reports, so exact-molecule counts may be **small-but-nonzero**, not guaranteed 0. Builder must measure `ACE CLOFENAC`/`ACENOCOUMAROL` totals (generic_name.exact + medicinalproduct.exact) and print them; pitch line becomes *"sparse/non-US reporting — exact-molecule FAERS is the wrong instrument for India's formulary; we use DDInter exact pair + US class-level FAERS corroboration"* — which is stronger and unfalsifiable. Never claim Ω₀₂₅>0 for the exact Indian molecule unless measured.

## 5. Fallback if bulk misses pairs (expected for C/M pairs)

Layered, provenance-badged — never silently backfill as "DDInter":

1. **Verify unlinked C/G/J/M/N/S files first** (§2.3). If present, most gaps close; still row-verify.
2. **Curated overlay table** (`overlay_pairs`) for the ≤30 demo/benchmark pairs missing from bulk: severity + mechanism + action authored by team, each row citing a checkable source (FDA label via openFDA `drug/label.json` / DailyMed, DDInter web interaction page URL + access date, KDIGO/Beers as applicable) and badged `CURATED_OVERLAY` in UI/API. Digoxin–amiodarone, telmisartan/HCTZ–NSAID legs live here if needed.
3. **Mechanistic class-triad rules** remain primary for Triple Whammy / Triple Bleed / serotonin / dual-QT (pairwise DBs cannot prove triads anyway).
4. **Sandbox swap:** guaranteed-hit pair = warfarin + acetylsalicylic acid (Major, measured) if digoxin–amiodarone isn't in the loaded DB; keep fake-drug → `NOT_ASSESSED`.
5. **Honest coverage statement** in app/README: files loaded, unique pairs, ATC groups covered, overlay count. Absence → `NOT_ASSESSED`, never "safe" (DDInter terms themselves say absence ≠ no interaction).

## 6. Ingestion schema / index plan (builder-ready)

```sql
-- provenance: one row per source file / API cache batch
CREATE TABLE source_files(
  id INTEGER PRIMARY KEY, source TEXT,           -- 'DDINTER_BULK'|'OVERLAY'|'OPENFDA_CACHE'
  url TEXT, atc_group TEXT, downloaded_at TEXT,  -- ISO8601 IST
  sha256 TEXT, bytes INTEGER, raw_rows INTEGER,
  licence TEXT,                                  -- 'CC BY-NC-SA 4.0' etc.
  notes TEXT);                                   -- incl. linked vs unlinked verification result

CREATE TABLE drugs(
  drug_norm TEXT PRIMARY KEY,                    -- lowercased canonical INN
  display_name TEXT, ddinter_id TEXT, atc_code TEXT, atc_group TEXT);
CREATE TABLE drug_aliases(
  alias_norm TEXT PRIMARY KEY,                   -- aspirin, acetaminophen, brand salts…
  drug_norm TEXT REFERENCES drugs(drug_norm), alias_kind TEXT); -- INN|USAN|BRAND_SALT|SPELLING

CREATE TABLE ddi_pairs(
  drug_a_norm TEXT, drug_b_norm TEXT,            -- stored sorted: a < b
  level TEXT CHECK(level IN ('Major','Moderate','Minor','Unknown')),
  provenance TEXT,                               -- 'DDINTER_BULK'|'CURATED_OVERLAY'
  source_file_id INTEGER REFERENCES source_files(id),
  mechanism TEXT, action TEXT, citation_url TEXT, -- overlay rows only; NULL for bulk
  PRIMARY KEY(drug_a_norm, drug_b_norm, provenance));
CREATE INDEX idx_ddi_pair ON ddi_pairs(drug_a_norm, drug_b_norm);
CREATE INDEX idx_ddi_level ON ddi_pairs(level);

CREATE TABLE faers_cache(
  cache_key TEXT PRIMARY KEY,                    -- sha256 of canonical query URL (no api_key)
  kind TEXT,                                     -- 'PRR_ROR'|'OMEGA'
  d1 TEXT, d2 TEXT, event_pt TEXT, class_proxy INTEGER,
  counts_json TEXT,                              -- all marginals + derived cells
  prr REAL, ror REAL, chi2_yates REAL, omega REAL, omega_025 REAL,
  query_urls_json TEXT, fetched_at TEXT, faers_last_updated TEXT);
```

Ingestion rules: normalize = trim/lowercase/collapse whitespace + alias map (aspirin→acetylsalicylic acid; paracetamol↔acetaminophen resolved to whichever DDInter actually contains — check both at load); sort pair; dedupe across files keeping most severe (Major>Moderate>Minor>Unknown) and logging conflicts; preserve `Unknown`; reject rows failing the 5-column header check; record per-file sha256/rows; acceptance printout = §3 table + baseline pairs + level histogram + unique-pair count, compared against 160,235 (8-file) / 234,981 (14-file) reference numbers — investigate any large deviation before proceeding. Lookup = single indexed PK query on sorted pair (sub-ms locally; claim "<15ms" only after measuring on the demo laptop).

## 7. Licence caveat — hackathon vs commercial (put this in README + Slide 6 footnote)

- **Avishkaar demo (non-commercial, scholarly):** permitted under CC BY-NC-SA 4.0 with attribution to DDInter 2.0 (Tian et al., *NAR* 2025, doi:10.1093/nar/gkae726), link to licence, indication of changes (normalization/dedup), and ShareAlike on any redistributed adapted data. Keep the derived DB out of any repo that claims a permissive licence for the data; code licence ≠ data licence.
- **Prize/commercial-adjacent ambiguity:** NC = "not primarily intended for or directed towards commercial advantage or monetary compensation." A student hackathon demo is the intended scholarly use; using the same DB to sell pilots is not. Flag it, don't hide it.
- **Paid hospital product (₹4,999–12,999/mo):** DDInter bulk data cannot be the embedded knowledge base without separate written permission. Roadmap answer: *"DDInter for research/demo; commercial deployment swaps in a licensed DDI knowledge base (or DDInter commercial permission) behind the same pair-lookup interface — schema is source-agnostic, overlay/rules/FDC layer are ours."* That is a credible CEO answer.
- openFDA/FAERS: public domain (CC0) with FDA disclaimer; no NC restriction — the commercial constraint is DDInter only.

## 8. Builder checklist (in order)

1. HEAD-verify unlinked C/G/J/M/N/S pattern URLs; log result (§2.3).
2. Download linked 8 (+ verified unlinked) CSVs; sha256 + row counts into `source_files`.
3. Load per §6; print acceptance table (§3) + histogram; reconcile vs 160,235 / 234,981.
4. Recompute Ramesh static-alert count from loaded DB; fix plan/deck number if ≠7. Fix metformin+lisinopril control definition (§0.4).
5. Build overlay for missing demo pairs with citations; badge provenance everywhere.
6. Get free openFDA key (env var only); measure aceclofenac/acenocoumarol exact totals; cache PRR/ROR + top-10 Ω (named event PTs, class proxies badged) with timestamps/`last_updated`.
7. README/Slide 6: honest counts, ATC coverage, licence + attribution, FAERS disclaimer, `NOT_ASSESSED` semantics.
