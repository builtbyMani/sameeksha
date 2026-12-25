# Sameeksha peak demo script — Avishkaar judges (curl, each flow < 2 min)

**Verified live 25 Dec 2026** on branch `feat/peak-engine-upgrades` (HEAD `80bfabe`):
server booted on spare port 8765, every command below was run for real with
synthetic data, then the server was killed. Commands here use port **8000**
(the normal demo port) — same commands, port swapped. Repo was not modified.

## Say this first (plain, out loud)

> "Medscape checks one prescription. Sameeksha catches what happens when three
> Indian doctors don't talk. It unpacks Indian combination strips into their
> salts, compares a new medicine against the patient's reviewed baseline,
> wakes up when labs drift, and drafts the reconciliation note for the doctor
> to sign. It never tells anyone to start or stop a medicine — and if it
> doesn't know a drug, it says UNASSESSED, not 'safe'."

One line per flow is given under each heading — say that, run the curl, point
at the expected lines.

---

## 0. Prerequisites (night before, not in the hall)

> **SYNTHETIC DEMO ONLY — do not upload real patient documents or
> records** to scan-lab-slip / parse-discharge-pdf. This zero-login
> demo surface accepts synthetic/demo documents only; real patient
> documents require an authenticated deployment. (Every WP2/WP3
> response carries this warning as `synthetic_only_warning`.)

From the repo root on the demo laptop:

```bash
python3 -m venv .venv                 # Python 3.12 (rapidocr needs <3.13)
.venv/bin/pip install -r requirements.txt
# pypdf (WP3 discharge PDF) is in requirements.txt AND the slim
# requirements-v2.txt (tested 6.21.4); if the venv predates it, this
# one line is the exact fix:
.venv/bin/pip install "pypdf>=6.21,<7.0"
```

Windows (friend's laptop): `.venv\Scripts\pip install -r requirements.txt`,
`.venv\Scripts\python -m uvicorn ...`, and use `python` instead of `python3`
in the pipes below. Generate the demo assets (section 0.2) **before** the
hall and carry the three files — do not generate live.

### 0.1 Data files that must exist on the demo laptop (gitignored — a fresh clone does NOT have them)

| File | Why | If missing |
|---|---|---|
| `data/ddinter.db` (~28 MB here) | DDInter 234,981 pairs, the severity source | health = `degraded`, evaluate = `degraded: true`, counts are rules-only — **do not demo counts** |
| `data/ocr_lexicon.db` (~174 MB here) | strip/PDF medicine matching (253,973 lexicon entries here) | matcher falls back to `demo_seed_only`, scan-health = `degraded` |

Also, per README: **delete local `data/faers.db` / `data/faers_real.db` before
any demo** (quarantined invented 16-row legacy table; v2 paths don't use it).

No login, no API key, no env vars are needed for these demo endpoints.
Optional env (`.env.example`): `SAMEEKSHA_OCR_WARMUP=0` disables OCR prewarm
(don't — you want it warm); `SAMEEKSHA_DDINTER_DB=/path` overrides the DB
path; legacy `LADIP_*` names still work as fallback.

### 0.2 Generate the synthetic demo assets (once, ~5 seconds)

Pure Python + Pillow (already in requirements). Writes `/tmp/lab-slip.png`,
`/tmp/discharge.pdf`, `/tmp/discharge-scanned-empty.pdf`. On Windows replace
`/tmp/` with a folder you can find, and adjust the curl paths to match.

```bash
cat > /tmp/make_demo_assets.py <<'PY'
import io
from PIL import Image, ImageDraw, ImageFont

def font(size, bold=False):
    try:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)
    except Exception:
        return ImageFont.load_default(size=size)

lines = ["LABORATORY REPORT", "eGFR : 26 mL/min/1.73m2",
         "S. Creatinine 1.8 mg/dL", "Potassium (K+) 5.4 mEq/L",
         "PT-INR 2.4", "HbA1c 8.2 %"]
img = Image.new("RGB", (1400, 900), "white"); d = ImageDraw.Draw(img)
y = 60
for i, line in enumerate(lines):
    d.text((70, y), line, fill="black", font=font(54, bold=(i == 0))); y += 125
img.save("/tmp/lab-slip.png"); print("wrote /tmp/lab-slip.png")

def esc(t):
    return t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

def make_pdf(pages, path):
    objects = []
    def add(b): objects.append(b); return len(objects)
    font_id = 3 + 2 * len(pages)
    page_ids = [3 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{p} 0 R" for p in page_ids)
    add(b"<< /Type /Catalog /Pages 2 0 R >>")
    add(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    for i, ls in enumerate(pages):
        cid = 4 + 2 * i
        add((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             f"/Contents {cid} 0 R /Resources "
             f"<< /Font << /F1 {font_id} 0 R >> >> >>").encode())
        ops = ["BT /F1 12 Tf 72 720 Td"] + \
              [f"({esc(l)}) Tj 0 -18 Td" for l in ls] + ["ET"]
        s = "\n".join(ops).encode("latin-1")
        add(b"<< /Length " + str(len(s)).encode() + b" >>\nstream\n"
            + s + b"\nendstream")
    add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = io.BytesIO(); out.write(b"%PDF-1.4\n"); offsets = []
    for n, b in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{n} 0 obj\n".encode() + b + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for o in offsets:
        out.write(f"{o:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    open(path, "wb").write(out.getvalue()); print("wrote", path)

make_pdf([["Discharge Summary", "Discharge Medications:",
           "Tab. Telma-H 40mg OD", "Tab. Zerodol-P BD",
           "Volini Gel topical"]], "/tmp/discharge.pdf")
make_pdf([[]], "/tmp/discharge-scanned-empty.pdf")  # image-only stand-in
PY
.venv/bin/python /tmp/make_demo_assets.py
ls -lh /tmp/lab-slip.png /tmp/discharge.pdf /tmp/discharge-scanned-empty.pdf
```

Expected: three files (here: 48 KB PNG, 739 B PDF, 569 B empty PDF).

### 0.3 Start the backend + health check (do this before judges arrive)

```bash
# terminal 1 — leave running
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Wait for `Application startup complete` (here: health answered after ~5 s;
OCR warmup runs in the background and took **11.4 s** — let it finish before
the golden demo, it contends for CPU and makes the first evaluate slow).

```bash
# terminal 2 — paste this helper once; every evaluate below pipes into it
show_eval() { python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],'static',d['static_alert_count'],'degraded',d['degraded']);print(d['summary']);[print('CARD',c['syndrome'],c.get('severity'),'-',c['title']) for c in d['grouped_cards']];[print('LAB',a['code'],a['level'],'-',a['mechanism']) for a in d['lab_alerts']];print('FRESHNESS',d.get('lab_freshness',{}).get('status'),d.get('lab_freshness',{}).get('affected_salts'))"; }

curl -s http://127.0.0.1:8000/api/v1/health | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],d['readiness'],'ddinter pairs',d['components']['ddinter']['unique_pairs'],'licence',d['components']['ddinter']['licence'])"
curl -s http://127.0.0.1:8000/api/v1/demo/scan-health | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],'ocr',d['ocr_available'],'warmed',d['warmed'],'lexicon',d['lexicon_count'],'provenance',d['matcher_provenance'])"
```

Expected (actual, verified):

```
healthy ready ddinter pairs 234981 licence CC BY-NC-SA 4.0
ready ocr True warmed True lexicon 253973 provenance lexicon_db
```

If scan-health says `warming`, wait ~15 s and re-run. If health says
`degraded`, stop and fix `data/ddinter.db` first (troubleshooting table).

---

## 1. Golden: Ramesh baseline, then + Zerodol-P (static 5 → 10, 2 major cards)

> Say: "Ramesh, 68, discharge baseline — Telma-H, Glycomet-GP 1, Atorva 20,
> Ecosprin 75, labs fine. A static checker flags 5 pairs; we collapse the 2
> already-reviewed ones and keep the rest visible. Now an outside doctor adds
> Zerodol-P for knee pain — watch what wakes up."

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/demo/evaluate -H 'Content-Type: application/json' -d '{"baseline":["Telma-H","Glycomet-GP 1","Atorva 20","Ecosprin 75"],"additions":[],"labs":{"egfr":62,"potassium":4.2,"age":68}}' | show_eval

curl -s -X POST http://127.0.0.1:8000/api/v1/demo/evaluate -H 'Content-Type: application/json' -d '{"baseline":["Telma-H","Glycomet-GP 1","Atorva 20","Ecosprin 75"],"additions":["Zerodol-P"],"labs":{"egfr":62,"potassium":4.2,"age":68}}' | show_eval
```

Expected (actual, verified — potassium 4.2 is required for baseline collapse):

```
ACTION_REQUIRED static 5 degraded False
0 new delta/lab card(s); 0 baseline visible card(s); 3 baseline alert(s) remain visible (0 major); 2 collapsed (expandable, audit-logged); 8 unknown-severity pair(s); ...
FRESHNESS LAB_AGE_NOT_SUPPLIED []

ACTION_REQUIRED static 10 degraded False
2 new delta/lab card(s); 0 baseline visible card(s); 3 baseline alert(s) remain visible (0 major); 2 collapsed (expandable, audit-logged); 14 unknown-severity pair(s); 1 pair coverage gap(s) UNASSESSED; ...
CARD gi_bleed major - GI bleed risk (aspirin + oral NSAID)
CARD triple_whammy_aki major - Triple Whammy - acute kidney injury risk (ARB/ACE + diuretic + NSAID)
FRESHNESS LAB_AGE_NOT_SUPPLIED []
```

Honest framing if pressed: baseline is **not** "0 alerts / safe" — 3 baseline
alerts stay visible, 8 pairs are unknown-severity UNASSESSED. The delta story
is "0 new cards → 2 new major cards", and the static count is always quoted
with its regimen: "static 5 on the Ramesh baseline, static 10 after Zerodol-P".

## 2. WP1 — lab drift: potassium, INR, stale labs

> Say: "Same medicines, labs move — the alerts wake up on their own. And if
> the labs are old, we refuse to clear the baseline on stale numbers."

```bash
# 2a potassium 5.6 on Telma-H (telmisartan = ARB)
curl -s -X POST http://127.0.0.1:8000/api/v1/demo/evaluate -H 'Content-Type: application/json' -d '{"baseline":["Telma-H"],"labs":{"egfr":62,"potassium":5.6,"age":68}}' | show_eval

# 2b INR 4.8 on Acitrom (acenocoumarol) + Ecosprin (aspirin)
curl -s -X POST http://127.0.0.1:8000/api/v1/demo/evaluate -H 'Content-Type: application/json' -d '{"baseline":["Acitrom","Ecosprin 75"],"labs":{"egfr":70,"potassium":4.2,"inr":4.8,"age":68}}' | show_eval

# 2c Ramesh baseline but labs are 45 days old
curl -s -X POST http://127.0.0.1:8000/api/v1/demo/evaluate -H 'Content-Type: application/json' -d '{"baseline":["Telma-H","Glycomet-GP 1","Atorva 20","Ecosprin 75"],"labs":{"egfr":62,"potassium":4.2,"age":68,"lab_age_days":45}}' | show_eval
```

Expected key lines (actual, verified):

```
2a  ACTION_REQUIRED static 0 degraded False
    CARD lab_drift major - Hyperkalaemia - urgent clinician review
    LAB HYPERKALEMIA_DRIFT_RED major - Potassium 5.6 mmol/L requires urgent review in its own right; regimen includes RAAS/potassium-raising therapy (telmisartan) that may contribute.

2b  ACTION_REQUIRED static 1 degraded False
    CARD bleed_antithrombotic major - Major bleeding risk (antithrombotic combination)
    CARD lab_drift major - INR above 4 on coumarin anticoagulant - bleeding risk
    LAB INR_DRIFT_RED major - INR 4.8 on acenocoumarol: supratherapeutic for most indications; indication-specific target must be confirmed. Compounded by concurrent antiplatelet/NSAID therapy.

2c  ACTION_REQUIRED static 5 degraded False
    ... LAB_STALE_RECHECK: labs 45 days old (>30) with metformin in baseline - baseline safety clearance suspended until fresh labs are reviewed.
    FRESHNESS LAB_STALE_RECHECK ['metformin']
```

Threshold honesty (only if asked): we kept the **stricter** existing
thresholds, not the blueprint's looser ones — potassium moderate >5.0, major
≥5.5; INR moderate >3.0, major >4.0; the "compounded" sentence appears only
when INR >3.5 with an antiplatelet/NSAID aboard. All lab rules are
clinician-review-pending. Never quote the blueprint thresholds as ours.

## 3. WP2 — scan a printed lab slip (offline OCR)

> Say: "The lab slip is a photo, not data. Offline OCR on this laptop reads
> the five values we need — and nothing is applied until a clinician confirms
> every number against the printed report."

```bash
time curl -s -F file=@/tmp/lab-slip.png http://127.0.0.1:8000/api/v1/demo/scan-lab-slip | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],'confirm',d['requires_clinician_confirm'],'evaluation',d['evaluation']);[print(k,v['value'],v['unit'],'conf',v['confidence']) if v else print(k,None) for k,v in d['extracted_labs'].items()];print('elapsed_ms',d['provenance']['elapsed_ms'])"
```

Expected (actual, verified — **all 5 labs read correctly, ~2.3–3.1 s warm**;
confidences will vary slightly by machine):

```
EXTRACTED_REQUIRES_CONFIRMATION confirm True evaluation None
egfr 26.0 mL/min/1.73m2 conf 0.987
creatinine 1.8 mg/dL conf 0.9724
potassium 5.4 mEq/L conf 0.9756
inr 2.4 None conf 0.9887
hba1c 8.2 % conf 0.9967
elapsed_ms 2349.25
```

Point at `evaluation None` + `confirm True`: extracted values are a draft,
never auto-applied, never auto-evaluated; the full OCR text (name/phone on a
real slip) is never returned. A `null` lab means "not extracted", never
"normal".

**Fallback if OCR is unavailable/slow in the hall** (parser only, no image —
say so honestly: "this is the deterministic parser the OCR feeds"):

```bash
.venv/bin/python -c "from src.ocr.lab_parser import parse_lab_lines; print(parse_lab_lines(['eGFR : 26 mL/min/1.73m2','Potassium (K+) 5.4 mEq/L','PT-INR 2.4']))"
# {'extracted_labs': {'egfr': {'value': 26.0, ...}, 'potassium': {'value': 5.4, ...},
#  'inr': {'value': 2.4, ...}, 'creatinine': None, 'hba1c': None}, 'warnings': []}
```

## 4. WP3 — drop a discharge-summary PDF (printed text only)

> Say: "Hospitals already produce a discharge PDF. We read the printed
> medication lines, unpack the brands, flag the gel as topical — and again,
> nothing is evaluated until the clinician confirms the list."

```bash
curl -s -F file=@/tmp/discharge.pdf http://127.0.0.1:8000/api/v1/demo/parse-discharge-pdf | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],'confirm',d['requires_clinician_confirm'],'evaluation',d['evaluation'],'candidates',d['candidate_count']);[print('MENTION',m['brand'],m['tier'],'systemic',m['systemic']) for m in d['mentions']];[print('TOPICAL',t['brand'],t['status']) for t in d['topical_not_assessed']]"

# scanned / image-only PDF: honest refusal, not a guess
curl -s -F file=@/tmp/discharge-scanned-empty.pdf http://127.0.0.1:8000/api/v1/demo/parse-discharge-pdf | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],'candidates',d['candidates'],'confirm',d['requires_clinician_confirm']);print(d['detail'])"
```

Expected (actual, verified — PDF parse ~0.12 s):

```
ok confirm True evaluation None candidates 12
MENTION Volini Gel verify systemic False
MENTION Telma-H verify systemic True
MENTION Zerodol-P verify systemic True
TOPICAL Volini Gel TOPICAL_NOT_SYSTEMIC

SCANNED_PDF_UNSUPPORTED_USE_STRIP_SCAN candidates [] confirm True
no printed text could be extracted (scanned/image-only PDF); use strip scan instead — nothing was evaluated
```

Honest framing: `candidates 12` includes lookalikes (Telma-H 40/80, Zerodol-SP…)
— that is exactly why every mention here is `verify` tier and
`requires_clinician_confirm` is true. The clinician picks; we never auto-apply.
Raw PDF text/demographics are never echoed back.

## 5. WP4 — escalation draft (the sign-off note)

> Say: "And this is what the ward actually gets: a one-page draft that
> supports the NABH MOM.4.e reconciliation documentation, with the two major
> cards, the unassessed items stated plainly, and checkboxes for the doctor —
> Held, Modified, or Continued with Monitoring. The decision is the doctor's,
> never the software's."

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/demo/escalation-draft -H 'Content-Type: application/json' -d '{"baseline":["Telma-H","Glycomet-GP 1","Atorva 20","Ecosprin 75"],"additions":["Zerodol-P"],"labs":{"egfr":62,"potassium":4.2,"age":68}}' | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['evaluation_status'],d['draft']['draft_type'],d['draft']['counts']);print(d['draft']['plain_text'])"
```

Expected excerpt (actual, verified):

```
ACTION_REQUIRED NABH_MOM_4E_RECONCILIATION_DRAFT {'major_cards': 2, 'moderate_cards': 0, 'collapsed_baseline': 2, 'unassessed': 2}
DRAFT FOR CLINICIAN SIGN-OFF ONLY — Clinical decision support; does not replace physician judgment.

MEDICATION RECONCILIATION - CLINICIAN VERIFICATION NOTE
Supports NABH MOM.4.e documentation. Synthetic demo case; no patient identifiers recorded.
...
MAJOR ACTION CARDS FOR CLINICIAN REVIEW
  1. [MAJOR] GI bleed risk (aspirin + oral NSAID) (gi_bleed) - involved salts: aceclofenac + aspirin - level: major
  2. [MAJOR] Triple Whammy - acute kidney injury risk (ARB/ACE + diuretic + NSAID) (triple_whammy_aki) - ...
Counts: major cards 2, moderate cards 0 (not listed above), collapsed reviewed-baseline pairs 2, unassessed items 2.

RMO / TREATING DOCTOR SIGN-OFF
Reviewing Physician Name / Reg No.: ______________________________
Action Taken: [ ] Held  [ ] Modified  [ ] Continued with Monitoring
Timestamp / Signature: ______________________________
```

Deterministic template — same input, byte-identical draft, no LLM, no
timestamp generated, no directive wording ("stop/start" never appears).

---

## Troubleshooting

| Symptom | Meaning | Fix / what to say |
|---|---|---|
| health `degraded`, evaluate `degraded True` / `DEGRADED_DDINTER_UNAVAILABLE` | `data/ddinter.db` missing/empty on this laptop | Copy the built DB in (or `scripts/build_ddinter_db.py`, needs network first time). Until then: **do not quote static counts** — rules-only, say so |
| scan-health `warming` | OCR models/lexicon still loading (11.4 s measured) | Wait, re-run scan-health; don't start the golden demo during warmup (CPU contention made the first evaluate take ~1.2 s here) |
| scan-health `degraded`, `matcher_provenance: demo_seed_only` | `data/ocr_lexicon.db` missing | Copy the lexicon DB in; matching is seed-only until then — disclose it |
| `503 OCR_UNAVAILABLE` on scan-lab-slip / scan-strip | OCR pipeline missing/failed; **no result fabricated**, labs all `null` | Check rapidocr/opencv installed in the venv (`pip install -r requirements.txt`, Python 3.12); use the WP2 parser fallback and say it's parser-only |
| `503 PDF_PARSER_UNAVAILABLE` on parse-discharge-pdf | `pypdf` not installed in the demo venv (app still boots) | `.venv/bin/pip install "pypdf>=6.21,<7.0"`, restart backend |
| `NO_LABS_FOUND` | OCR ran, no recognised lab values | Bigger/cleaner print, straight-on photo; enter values manually — never claim "normal" |
| `SCANNED_PDF_UNSUPPORTED_USE_STRIP_SCAN` | Image-only PDF, no printed text | Expected honest refusal; use strip scan. Scanned PDFs are **not** supported |
| `422` on evaluate | Extra/PHI-shaped field, or bad lab value (extra fields are rejected by design) | Use exactly the payloads above; no patient identifiers in this endpoint, ever |
| `413` | Upload > 8 MiB | Compress/resize the image or PDF |
| Port 8000 already in use | Old backend still running | Kill it, or start on `--port 8765` and change every curl port to match |
| First evaluate feels slow | Cold caches + OCR warmup contention | Run flow 1 once before judges arrive; don't quote a latency number you didn't just measure on this laptop |

## Banned claims — never say these to judges

| Never claim | Say instead |
|---|---|
| "NABH-compliant" | "Supports documentation for NABH MOM.4.e reconciliation, as a draft for clinician sign-off" |
| "CDSCO licensed / approved" | "Intended/likely CDSCO Class B SaMD, subject to classification, not yet licensed" |
| "Real FAERS database" / any FAERS count from the legacy table | Legacy 16-row table is quarantined; openFDA legs are pre-cached reporting disproportionality only, not risk |
| "74/74 safety-checked" | "74/74 top brands resolve and are searchable; a single drug alone is UNASSESSED" |
| "Most OTC covered" | Only measured coverage numbers, with the denominator named |
| "Scanned PDFs supported" | "Printed-text PDFs only; scanned PDFs get an honest refusal + strip-scan route" |
| "OCR/PDF auto-applied / auto-evaluated" | "Draft behind `requires_clinician_confirm`; clinician confirms, then evaluation runs" |
| Blueprint K/INR thresholds as ours (K >5.2, INR >3.5/≥4.5) | Ours are stricter: K moderate >5.0, major ≥5.5; INR moderate >3.0, major >4.0; clinician-review-pending |
| "Commercial-ready DDInter" | "DDInter is CC BY-NC-SA — hackathon/research use with attribution; commercial product needs permission or our own knowledge base" |
| "Safe / compatible / lab-cleared" | "No new alerts assessed", "baseline reviewed (date/labs)", UNASSESSED = clinical judgment required |
| Any static count without its regimen | "Static 5 on Ramesh baseline; static 10 after adding Zerodol-P" |
| Any benchmark number | No benchmark result exists yet (frozen 30 cases pending) |

## Boot-verification evidence (this run, 25 Dec 2026)

- Boot: `PYTHONPATH=/tmp/peak-deps PYTHONDONTWRITEBYTECODE=1 ~/workspace/ladip-avishkaar-v2/.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765` from `~/workspace/sameeksha-peak` → `Application startup complete`, health 200 after ~5 s. (`/tmp/peak-deps` supplied `pypdf 6.21.4` in this sandbox; on the demo laptop pypdf comes from `requirements.txt`.)
- Health: `healthy / ready`, DDInter 507,655 rows → 234,981 unique pairs, CC BY-NC-SA 4.0; scan-health `ready`, lexicon 253,973, warmup 11,423.9 ms.
- Golden: static **5 → 10**, 2 major cards (`gi_bleed`, `triple_whammy_aki`), `degraded False`.
- WP1: `HYPERKALEMIA_DRIFT_RED` (K 5.6/Telma-H), `INR_DRIFT_RED` + compounding sentence (INR 4.8, Acitrom+Ecosprin), `LAB_STALE_RECHECK` affected `['metformin']` (45 days) — all live.
- WP2: real RapidOCR on the generated PNG — all 5 labs correct, 2.3–3.1 s warm, `EXTRACTED_REQUIRES_CONFIRMATION`, `evaluation None`.
- WP3: discharge PDF → `ok`, mentions Telma-H / Zerodol-P (verify, systemic) + Volini Gel `TOPICAL_NOT_SYSTEMIC`, `requires_clinician_confirm True`, `evaluation None`, ~0.12 s; empty PDF → `SCANNED_PDF_UNSUPPORTED_USE_STRIP_SCAN`.
- WP4: `NABH_MOM_4E_RECONCILIATION_DRAFT`, major_cards 2, collapsed 2, unassessed 2, plain_text as excerpted.
- **No endpoint failed live.** Server killed after verification; `git status` clean.
