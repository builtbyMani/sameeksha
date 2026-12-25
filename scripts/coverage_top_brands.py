#!/usr/bin/env python3
"""Coverage measurement for top Indian brands/generics (Lane B, 2026-12-25).

For each query, measures three independent things:
  resolved   - resolve_input() maps it to >=1 salt (brand or bare salt)
  search_hit - search_drugs() returns it as an exact/alias hit (not fuzzy-only)
  evaluated  - evaluate_regimen([], [query]) returns a non-empty verdict:
               a graded card/alert OR an explicit UNASSESSED entry with a
               reason. A bare NO_NEW_ALERTS_ASSESSED with zero cards/alerts
               for a single drug is an EMPTY verdict and does NOT count.
  unassessed - the verdict contains >=1 UNASSESSED entry (subset of evaluated
               when the reason is explicit; overlaps graded by design, since a
               regimen can have both a graded pair and a coverage gap).

Usage: python3 scripts/coverage_top_brands.py [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.engine.evaluate import evaluate_regimen  # noqa: E402
from src.normalization.fdc import load_brand_map, resolve_input  # noqa: E402

try:
    from src.normalization.search import search_drugs
except Exception:  # search module not present yet (pre-fix baseline)
    search_drugs = None

QUERIES = [
    "Dolo 650", "Paracetamol", "Crocin", "Benadryl", "Combiflam",
    "Zerodol-P", "Telma-H", "Glycomet-GP 1", "Ecosprin 75", "Atorva 20",
    "Pan-D", "Augmentin 625", "Azithral 500", "Allegra 120", "Cetirizine",
    "Levocetirizine", "Montair-LC", "Shelcal", "Becosules", "ORS",
    "Gelusil", "Digene", "Voveran", "Brufen", "Meftal-Spas", "Rantac",
    "Omeprazole", "Pantoprazole", "Metformin", "Glimepiride", "Amlodipine",
    "Losartan", "Telmisartan", "Rosuvastatin", "Clopidogrel", "Warfarin",
    "Acitrom", "Digoxin", "Furosemide", "Lasix", "Spironolactone",
    "Levothyroxine", "Thyronorm", "Insulin", "Salbutamol", "Asthalin",
    "Budesonide", "Prednisolone", "Amoxicillin", "Ciprofloxacin", "Norflox",
    "Metronidazole", "Albendazole", "Vitamin D", "Cholecalciferol", "Iron",
    "Ferrous", "Folic acid", "Calcium", "Zincovit", "Limcee", "Saridon",
    "Disprin", "Anacin", "Corex", "Ascoril", "Mucolite", "Ambroxol",
    "Bromhexine", "Phenylephrine", "Sinarest", "Wikoryl", "Cheston Cold",
    "D'Cold Total",
]


def measure(queries=QUERIES) -> dict:
    brand_map, _ = load_brand_map()
    rows = []
    for q in queries:
        r = resolve_input(q, brand_map)
        resolved = r["mapping_status"] in ("MAPPED", "MAPPED_SALT") and bool(r["salts"])
        search_hit = False
        if search_drugs is not None:
            hits = search_drugs(q, brand_map=brand_map)
            search_hit = bool(hits) and hits[0]["match_type"] in ("exact", "alias", "salt")
        ev = evaluate_regimen([], [q], {})
        graded = bool(ev["grouped_cards"] or ev["static_alerts"]
                      or ev["lab_alerts"] or ev["duplication_alerts"])
        unassessed = bool(ev["unassessed"])
        evaluated = graded or unassessed
        rows.append({
            "query": q, "resolved": resolved,
            "mapping_status": r["mapping_status"],
            "salts": [s["inn"] for s in r["salts"]],
            "confirm_required": bool(r.get("confirm_required")),
            "search_hit": search_hit,
            "evaluated": evaluated, "graded": graded,
            "unassessed": unassessed,
            "overall_status": ev["overall_status"],
        })
    n = len(rows)
    def pct(key):
        c = sum(1 for x in rows if x[key])
        return {"count": c, "pct": round(100 * c / n, 1) if n else 0.0}
    return {
        "n": n, "resolved": pct("resolved"), "search_hit": pct("search_hit"),
        "evaluated": pct("evaluated"), "graded": pct("graded"),
        "unassessed": pct("unassessed"),
        "confirm_required": pct("confirm_required"),
        "rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    result = measure()
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    for row in result["rows"]:
        print(f"{row['query']:<18} resolved={row['resolved']!s:<5} "
              f"search={row['search_hit']!s:<5} evaluated={row['evaluated']!s:<5} "
              f"unassessed={row['unassessed']!s:<5} "
              f"confirm={row['confirm_required']!s:<5} salts={','.join(row['salts']) or '-'}")
    print()
    for key in ("resolved", "search_hit", "evaluated", "graded",
                "unassessed", "confirm_required"):
        v = result[key]
        print(f"{key:<18} {v['count']}/{result['n']} = {v['pct']}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
