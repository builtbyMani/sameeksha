# Build 01 — DDInter ingestion (Builder 1/6, Manikanta scope, local only)

Date: 23 Dec 2026 (IST). Repo: `~/workspace/ladip-avishkaar-v2`. No commit, no push, no deploy.
Owned files only: `scripts/build_ddinter_db.py`, `src/ddinter/__init__.py`, `src/ddinter/store.py`,
`tests/test_ddinter.py`, `data/curated_pairs.json`, `.gitignore` (appended `data/ddinter*`).

## HEAD verification (all 14 ATC codes, official host)

URL pattern: `https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_{CODE}.csv`

| Code | HEAD | Bytes (Content-Length) | Last-Modified (GMT) | Linked on download page |
|---|---|---|---|---|
| A | 200 | 3,343,434 | Tue, 21 May 2024 12:36:31 | yes |
| B | 200 | 867,726 | Tue, 21 May 2024 12:36:36 | yes |
| C | 200 | 3,453,462 | Tue, 21 May 2024 12:36:51 | **no (unlinked, exists)** |
| D | 200 | 1,520,704 | Tue, 21 May 2024 12:36:59 | yes |
| G | 200 | 1,994,473 | Tue, 21 May 2024 12:37:05 | **no (unlinked, exists)** |
| H | 200 | 705,088 | Tue, 21 May 2024 12:37:04 | yes |
| J | 200 | 2,554,201 | Tue, 21 May 2024 12:37:13 | **no (unlinked, exists)** |
| L | 200 | 3,885,702 | Tue, 21 May 2024 12:37:18 | yes |
| M | 200 | 1,271,889 | Tue, 21 May 2024 12:37:19 | **no (unlinked, exists)** |
| N | 200 | 5,218,194 | Tue, 21 May 2024 12:37:31 | **no (unlinked, exists)** |
| P | 200 | 317,460 | Tue, 21 May 2024 12:37:21 | yes |
| R | 200 | 1,793,766 | Tue, 21 May 2024 12:37:29 | yes |
| S | 200 | 1,932,541 | Tue, 21 May 2024 12:37:35 | **no (unlinked, exists)** |
| V | 200 | 700,777 | Tue, 21 May 2024 12:37:39 | yes |

All 14 downloaded. CSVs cached in `data/ddinter_csv/` (gitignored via `data/ddinter*`).
Header verified per file: `DDInterID_A,Drug_A,DDInterID_B,Drug_B,Level` (5 columns, no mechanism text).

## Measured build (`data/ddinter.db`, gitignored, 28,745,728 bytes)

- Raw rows ingested (sum of 14 files): **507,655**
- Unique sorted pairs after dedupe: **234,981**
- Distinct drugs: **1,971**
- Level distribution: Major **39,082** · Moderate **143,748** · Minor **9,736** · Unknown **42,415**
  (Unknown preserved as unclassified, never treated as Minor)
- Level conflicts across files during dedupe: **0** observed
- Provenance table: one row per file (source, URL, ATC group, fetched_at UTC, rows, bytes,
  sha256, licence `CC BY-NC-SA 4.0`, notes incl. linked-vs-unlinked + attribution + changes)
- Offline rebuild from cache reproduced identical counts (507,655 / 234,981 / same levels)
- **Not 302k.** Honest claim: "234,981 unique severity-graded pairs loaded from DDInter bulk CSVs."
  Full DDInter 2.0 web DB (302,516 records) is not what is indexed locally.
- Licence: CC BY-NC-SA 4.0 — hackathon/non-commercial with attribution OK; commercial product
  needs DDInter permission or a licensed KB swap. Derived DB + raw CSVs are gitignored.

## Lookup latency (measured, this machine, through DDInterStore)

- Build script probe (800 lookups): mean **0.359 ms**; offline rebuild probe: mean **0.219 ms**
- Independent probe (n=1,000, mixed hit/miss): mean **0.299 ms**, median **0.222 ms**, p95 **0.308 ms**
  (one 26.8 ms outlier = first-connection warm-up; each lookup opens a read-only connection)

## Demo-pair presence (measured against loaded DB; overlay shown separately)

| Pair | Result |
|---|---|
| digoxin + amiodarone | **Major (ddinter)** — sandbox proof pair is real |
| telmisartan + hydrochlorothiazide | Unknown (ddinter) — intra-FDC intended pair |
| telmisartan + aceclofenac | ABSENT in DDInter → Moderate (curated overlay) |
| telmisartan + ibuprofen | Moderate (ddinter) |
| hydrochlorothiazide + aceclofenac | ABSENT in DDInter → Moderate (curated overlay) |
| hydrochlorothiazide + ibuprofen | Moderate (ddinter) |
| acetylsalicylic acid + ibuprofen | Major (ddinter); `aspirin` alias resolves to same |
| acetylsalicylic acid + aceclofenac | ABSENT in DDInter → Moderate (curated overlay) |
| metformin + lisinopril | **Moderate (ddinter)** — not a clean zero-alert negative control |
| acenocoumarol + acetylsalicylic acid | Unknown (ddinter) |
| acenocoumarol + ibuprofen | Unknown (ddinter) |
| acenocoumarol + aceclofenac | ABSENT in DDInter → Moderate (curated overlay) |
| acenocoumarol + paracetamol | Unknown (ddinter, via acetaminophen alias) |
| warfarin + acetylsalicylic acid | Major (ddinter) |
| clarithromycin + simvastatin | Major (ddinter) |

Vocabulary counts: aceclofenac **0 pairs (absent from bulk vocabulary entirely)** ·
acenocoumarol 116 · paracetamol 0 (stored as **acetaminophen**, 625 pairs; alias handles it) ·
telmisartan 479 · hydrochlorothiazide 689 · digoxin 685 · amiodarone 747 · glimepiride 599.

## Ramesh baseline pairs, computed (6 salts, 15 pairs, DDInter only)

Moderate (5): telmisartan+acetylsalicylic acid, hydrochlorothiazide+metformin,
hydrochlorothiazide+glimepiride, metformin+glimepiride (intra-FDC), glimepiride+acetylsalicylic acid.
Unknown (10): all other pairs, incl. telmisartan+hydrochlorothiazide (intra-FDC). Major/Minor: 0.
Excluding the 2 intra-FDC intended pairs: 13 cross-brand pairs = **4 Moderate + 9 Unknown**.
**No threshold on this data yields "7 static alerts"** — engine/UI/deck must use the computed
count at a stated threshold (e.g. 4 Moderate cross-brand, Unknown shown as unclassified).

Zerodol-P delta salts vs baseline: aceclofenac pairs all ABSENT in DDInter (3 demo-critical
covered by overlay below; metformin/glimepiride/atorvastatin+aceclofenac remain ABSENT =
UNASSESSED, deliberately not overlaid). Paracetamol (=acetaminophen) vs all 6 baseline salts: Unknown.
Combiflam delta: ibuprofen vs baseline = Moderate ×4 (telmisartan, HCTZ, metformin, glimepiride),
Major ×1 (acetylsalicylic acid), Unknown ×1 (atorvastatin).

## Curated overlay (`data/curated_pairs.json`, 4 pairs, badged, clinician-review-pending)

Only for measured-absent demo-critical aceclofenac pairs. Each has mechanism, clinician
consider/review action (no patient stop/start commands), and a citable source URL:
telmisartan+aceclofenac, hydrochlorothiazide+aceclofenac, acenocoumarol+aceclofenac
(Torrent aceclofenac label: https://www.torrentpharma.com/assets/Acyclosure_TH_0433d78dc0.pdf),
acetylsalicylic acid+aceclofenac (Zerodol CR SPC:
https://products.pharmacyboardkenya.org/uploads/ZERODOL_CR_200MG_TABLETS.pdf).
All graded Moderate (conservative class-analogue; rationale in the JSON metadata).
`DDInterStore.lookup` checks DDInter first, then overlay, and `source` says which:
`ddinter` vs `curated_overlay_clinician_review_pending`. Absent everywhere → `None`
(caller must render UNASSESSED, never "safe").

## Store contract implemented

`DDInterStore(db_path=None)`, `.lookup(a,b)->dict|None {drug_a,drug_b,level,source[,mechanism,action,citation_url]}`,
`.lookup_many(pairs)->list` (input-aligned, None for absent),
`.stats()->{rows,unique_pairs,levels,provenance,...}`. Alias variants tried both ways
(aspirin↔acetylsalicylic acid, paracetamol↔acetaminophen, etc.). Missing DB degrades to
overlay-only + empty stats instead of crashing.

## Tests

`tests/test_ddinter.py`: **10 passed** (offline, tiny fixture DB + fixture overlay in tmp_path):
sorted/case-insensitive lookup, aspirin alias, Unknown preserved, absent→None, overlay badge,
DDInter-wins-over-overlay, lookup_many alignment, stats contract, missing-DB behaviour, normalize.
Command: `.venv/bin/python -m pytest tests/test_ddinter.py -q` → `10 passed in 0.06s`.
Full suite not run (other builders editing in parallel; orchestrator gate).

## Rebuild

`.venv/bin/python scripts/build_ddinter_db.py` (HEAD-verify + download + build + print summary JSON)
or `--offline` to rebuild from `data/ddinter_csv/` cache with no network.
