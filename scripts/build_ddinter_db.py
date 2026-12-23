#!/usr/bin/env python3
"""Download official DDInter bulk CSVs and build indexed SQLite data/ddinter.db.

Facts this script is built around (audit 02-ddinter-openfda.md):
- Bulk CSVs are 5 columns (DDInterID_A, Drug_A, DDInterID_B, Drug_B, Level);
  no mechanism/management text. Unique pairs loaded will be far below the
  302,516 records of the full DDInter 2.0 web database -- report measured
  numbers only.
- The download page links 8 ATC files (A,B,D,H,L,P,R,V). The other 6
  (C,G,J,M,N,S) exist unlinked on the same official host; this script
  HEAD-verifies every code and records linked vs unlinked in provenance.
- Licence: CC BY-NC-SA 4.0 (https://ddinter2.scbdd.com/terms/). Hackathon /
  non-commercial use with attribution; commercial use needs permission.
- Dedupe on sorted normalized pair, keep highest severity
  (Major > Moderate > Minor > Unknown). Unknown is unclassified, not Minor.

Usage:
    .venv/bin/python scripts/build_ddinter_db.py [--codes ABCD...] [--offline]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from src.ddinter.store import normalize_drug  # noqa: E402

URL_TEMPLATE = (
    "https://ddinter2.scbdd.com/static/media/download/"
    "ddinter_downloads_code_{code}.csv"
)
LINKED_CODES = set("ABDH LPRV".replace(" ", ""))
ALL_CODES = list("ABCDGHJLMNPRSV")
LICENCE = "CC BY-NC-SA 4.0"
EXPECTED_HEADER = ["DDInterID_A", "Drug_A", "DDInterID_B", "Drug_B", "Level"]
LEVEL_RANK = {"Major": 3, "Moderate": 2, "Minor": 1, "Unknown": 0}

DEMO_PAIRS = [
    ("digoxin", "amiodarone"),
    ("telmisartan", "hydrochlorothiazide"),
    ("telmisartan", "aceclofenac"),
    ("telmisartan", "ibuprofen"),
    ("hydrochlorothiazide", "aceclofenac"),
    ("hydrochlorothiazide", "ibuprofen"),
    ("acetylsalicylic acid", "ibuprofen"),
    ("acetylsalicylic acid", "aceclofenac"),
    ("aspirin", "ibuprofen"),
    ("metformin", "lisinopril"),
    ("acenocoumarol", "acetylsalicylic acid"),
    ("acenocoumarol", "ibuprofen"),
    ("acenocoumarol", "aceclofenac"),
    ("acenocoumarol", "paracetamol"),
    ("warfarin", "acetylsalicylic acid"),
    ("clarithromycin", "simvastatin"),
]


def head_verify(codes):
    results = {}
    for code in codes:
        url = URL_TEMPLATE.format(code=code)
        try:
            r = requests.head(url, timeout=30, allow_redirects=True)
            results[code] = {
                "url": url,
                "status": r.status_code,
                "content_type": r.headers.get("Content-Type"),
                "content_length": r.headers.get("Content-Length"),
                "last_modified": r.headers.get("Last-Modified"),
                "linked_on_download_page": code in LINKED_CODES,
            }
        except requests.RequestException as exc:
            results[code] = {"url": url, "status": None, "error": str(exc),
                             "linked_on_download_page": code in LINKED_CODES}
        print(f"HEAD {code}: {results[code]['status']} "
              f"len={results[code].get('content_length')} "
              f"linked={code in LINKED_CODES}", flush=True)
    return results


def download(code, cache_dir, offline=False):
    url = URL_TEMPLATE.format(code=code)
    cache_path = cache_dir / f"ddinter_downloads_code_{code}.csv"
    if offline:
        # --offline means NO network (reaudit-02 P1-5d): a cache miss is
        # an honest, immediate failure — never a silent download. In an
        # air-gapped venue this must say so, not hang on requests.get.
        if not cache_path.exists():
            raise FileNotFoundError(
                f"--offline: cached CSV missing for ATC code {code} "
                f"({cache_path}); refusing to download. Run once online "
                f"to populate the cache, or drop --offline.")
        return cache_path.read_bytes(), url, "cache (offline)"
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(r.content)
    return r.content, url, "downloaded"


def parse_csv(content: bytes, code: str):
    text = content.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if header != EXPECTED_HEADER:
        raise ValueError(f"code {code}: unexpected header {header!r}")
    rows = []
    skipped = 0
    for row in reader:
        if len(row) != 5:
            skipped += 1
            continue
        id_a, drug_a, id_b, drug_b, level = [c.strip() for c in row]
        a, b = normalize_drug(drug_a), normalize_drug(drug_b)
        level = level.capitalize() if level else "Unknown"
        if level not in LEVEL_RANK:
            level = "Unknown"
        if not a or not b or a == b:
            skipped += 1
            continue
        if a > b:
            a, b, id_a, id_b = b, a, id_b, id_a
        rows.append((a, b, level, id_a, id_b))
    return rows, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="".join(ALL_CODES))
    ap.add_argument("--out", default=str(REPO_ROOT / "data" / "ddinter.db"))
    ap.add_argument("--cache-dir", default=str(REPO_ROOT / "data" / "ddinter_csv"))
    ap.add_argument("--offline", action="store_true",
                    help="use cached CSVs, no network")
    args = ap.parse_args()
    codes = [c for c in args.codes.upper() if c in ALL_CODES]
    if not codes:
        # Never build/replace a DB from zero valid codes (P1-5d).
        ap.error(f"--codes {args.codes!r} contains no valid ATC code "
                 f"(valid: {''.join(ALL_CODES)}); existing DB untouched")
    cache_dir = Path(args.cache_dir)
    fetched_at = datetime.now(timezone.utc).isoformat()

    head_results = {} if args.offline else head_verify(codes)

    best: dict[tuple[str, str], tuple] = {}
    conflicts = 0
    provenance = []
    total_raw = 0
    for code in codes:
        if not args.offline and head_results.get(code, {}).get("status") != 200:
            print(f"SKIP {code}: HEAD not 200", flush=True)
            continue
        content, url, how = download(code, cache_dir, offline=args.offline)
        rows, skipped = parse_csv(content, code)
        total_raw += len(rows)
        for a, b, level, id_a, id_b in rows:
            key = (a, b)
            existing = best.get(key)
            if existing is None:
                best[key] = (a, b, level, id_a, id_b)
            elif LEVEL_RANK[level] > LEVEL_RANK[existing[2]]:
                if existing[2] != level:
                    conflicts += 1
                best[key] = (a, b, level, id_a, id_b)
            elif level != existing[2]:
                conflicts += 1
        provenance.append({
            "source": "ddinter_bulk_csv",
            "url": url,
            "atc_group": code,
            "fetched_at": fetched_at,
            "rows": len(rows),
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "licence": LICENCE,
            "notes": (
                f"{how}; linked_on_download_page={code in LINKED_CODES}; "
                f"skipped_rows={skipped}; head={head_results.get(code)}; "
                "attribution: DDInter 2.0 (Tian et al., Nucleic Acids Res "
                "2025;53(D1):D1356-D1362, doi:10.1093/nar/gkae726), "
                "https://ddinter2.scbdd.com/terms/ ; changes: name "
                "normalization, sorted-pair dedupe keeping highest severity"
            ),
        })
        print(f"{code}: {len(rows)} rows, {len(content)} bytes ({how})",
              flush=True)

    if not provenance or not best:
        # Empty build must never replace a good DB (P1-5d).
        raise SystemExit(
            "ERROR: no DDInter rows loaded (all codes skipped/empty); "
            "existing DB left untouched.")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Atomic build: write a temp DB beside the target, os.replace only
    # after a complete successful build. A crash mid-build can never
    # leave a truncated ddinter.db where a good one stood.
    tmp_out = out.with_name(out.name + ".tmp-build")
    if tmp_out.exists():
        tmp_out.unlink()
    conn = sqlite3.connect(tmp_out)
    conn.executescript(
        """
        CREATE TABLE pairs(
            drug_a TEXT NOT NULL,
            drug_b TEXT NOT NULL,
            level TEXT NOT NULL CHECK(level IN
                ('Major','Moderate','Minor','Unknown')),
            ddinter_id_a TEXT,
            ddinter_id_b TEXT,
            PRIMARY KEY(drug_a, drug_b)
        );
        CREATE INDEX idx_pairs_level ON pairs(level);
        CREATE TABLE provenance(
            source TEXT, url TEXT, atc_group TEXT, fetched_at TEXT,
            rows INTEGER, bytes INTEGER, sha256 TEXT, licence TEXT,
            notes TEXT
        );
        """
    )
    conn.executemany(
        "INSERT INTO pairs VALUES (?,?,?,?,?)", sorted(best.values()))
    conn.executemany(
        "INSERT INTO provenance VALUES "
        "(:source,:url,:atc_group,:fetched_at,:rows,:bytes,:sha256,"
        ":licence,:notes)", provenance)
    conn.commit()

    levels = dict(conn.execute(
        "SELECT level, COUNT(*) FROM pairs GROUP BY level"))
    drugs = conn.execute(
        "SELECT COUNT(*) FROM (SELECT drug_a AS d FROM pairs "
        "UNION SELECT drug_b FROM pairs)").fetchone()[0]
    conn.close()
    os.replace(tmp_out, out)

    # Demo-pair presence + latency, measured through the real store.
    from src.ddinter.store import DDInterStore
    store = DDInterStore(db_path=out)
    demo = {}
    for a, b in DEMO_PAIRS:
        hit = store.lookup(a, b)
        demo[f"{a} + {b}"] = hit["level"] + f" ({hit['source']})" if hit else "ABSENT"
    acenocoumarol_pairs = None
    conn = sqlite3.connect(f"file:{out}?mode=ro", uri=True)
    acenocoumarol_pairs = conn.execute(
        "SELECT COUNT(*) FROM pairs WHERE drug_a='acenocoumarol' "
        "OR drug_b='acenocoumarol'").fetchone()[0]
    aceclofenac_pairs = conn.execute(
        "SELECT COUNT(*) FROM pairs WHERE drug_a='aceclofenac' "
        "OR drug_b='aceclofenac'").fetchone()[0]
    conn.close()

    probes = DEMO_PAIRS * 50
    t0 = time.perf_counter()
    for a, b in probes:
        store.lookup(a, b)
    latency_ms = (time.perf_counter() - t0) / len(probes) * 1000

    summary = {
        "fetched_at": fetched_at,
        "codes_loaded": [p["atc_group"] for p in provenance],
        "head_verify": head_results,
        "raw_rows": total_raw,
        "unique_pairs": len(best),
        "distinct_drugs": drugs,
        "levels": levels,
        "level_conflicts_seen": conflicts,
        "acenocoumarol_pairs": acenocoumarol_pairs,
        "aceclofenac_pairs": aceclofenac_pairs,
        "demo_pairs": demo,
        "lookup_latency_ms_mean": round(latency_ms, 3),
        "db_path": str(out),
        "db_bytes": out.stat().st_size,
        "licence": LICENCE,
    }
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    main()
