#!/usr/bin/env python3
"""Build data/ocr_lexicon.db from the Indian medicine dataset CSV.

Source: junioralive/Indian-Medicine-Dataset, DATA/indian_medicine_data.csv
(253,973 rows). Repository LICENSE is MIT (verified via GitHub API
2026-12-23); the underlying compilation mirrors the Kaggle A-Z Indian
medicines scrape whose upstream terms are not independently verified, so
the raw CSV and built DB are gitignored (data/ocr*) for local hackathon
demo use only, with attribution + caveat recorded in the provenance table.
Never commit the raw data.

Usage:
    python scripts/build_ocr_lexicon.py             # offline, cached CSV
    python scripts/build_ocr_lexicon.py --download  # fetch CSV, then build
    python scripts/build_ocr_lexicon.py --csv X --db Y
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ocr.lexicon import (  # noqa: E402
    DEFAULT_CSV, DEFAULT_DB, SOURCE_URL, Lexicon, build_lexicon,
    normalize_key,
)

# Top OTC/demo brands whose presence must be measured, not assumed.
OTC_CHECK_BRANDS = [
    "Dolo", "Crocin", "Combiflam", "Zerodol", "Voveran", "Meftal",
    "Allegra", "Cetirizine", "Pantop", "Digene", "Eno", "ORS", "Betadine",
    "Volini", "Moov", "Saridon", "Disprin", "Avil", "Benadryl", "Ascoril",
    "Augmentin", "Azithral", "Telma", "Ecosprin", "Glycomet", "Atorva",
]


def otc_coverage(lexicon: Lexicon) -> list[dict]:
    """Measured presence of each check brand: products whose brand base is
    the brand or a variant of it ("zerodol", "zerodol sp", ...)."""
    results = []
    for brand in OTC_CHECK_BRANDS:
        key = normalize_key(brand)
        rows = lexicon._conn.execute(
            "SELECT name, brand_base, discontinued FROM medicines "
            "WHERE brand_base_key=? OR brand_base_key LIKE ? "
            "ORDER BY discontinued, name LIMIT 6",
            (key, key + " %")).fetchall()
        count = lexicon._conn.execute(
            "SELECT COUNT(*) FROM medicines WHERE brand_base_key=? "
            "OR brand_base_key LIKE ?", (key, key + " %")).fetchone()[0]
        results.append({
            "brand": brand, "products": count,
            "examples": [r[0] for r in rows],
        })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", default=str(DEFAULT_CSV))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--download", action="store_true",
                        help="download the CSV from GitHub before building")
    args = parser.parse_args()

    csv_path = Path(args.csv)
    fetched_at = None
    if args.download or not csv_path.exists():
        if not args.download:
            print(f"cached CSV missing at {csv_path}; downloading "
                  f"{SOURCE_URL}", file=sys.stderr)
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(SOURCE_URL, csv_path)
        fetched_at = datetime.now(timezone.utc).isoformat()

    stats = build_lexicon(csv_path, args.db, fetched_at=fetched_at)
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    print("\nOTC/demo brand coverage (brand-base match, measured):")
    with Lexicon(args.db) as lexicon:
        for entry in otc_coverage(lexicon):
            mark = "OK " if entry["products"] else "MISS"
            print(f"  [{mark}] {entry['brand']:<12} "
                  f"{entry['products']:>4} products  "
                  f"{'; '.join(entry['examples'][:3])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
