#!/usr/bin/env python3
"""Synthetic top-brand strip recognition benchmark (full pipeline).

Renders foil/box-like strip images for the 26 most-used Indian brands
(user complaint list, 25 Dec 2026) under varied fonts/sizes/rotation/
glare/noise/backgrounds, runs src.ocr.extract_text + matcher
match_medicines, and measures per image: OCR text, top candidate brand,
tier (auto_accept/verify/unassessed), correct/incorrect, and the
critical failure class wrong_auto_accept (auto-accepted wrong medicine).

HONESTY: synthetic PIL images are NOT real foil photography; numbers are
an upper-bound sanity check, never a real-world accuracy claim. Images
and JSON go to /tmp only. The raw lexicon DB/CSV are gitignored and
licence-unverified; this benchmark runs against whatever lexicon the
matcher loads by default (provenance recorded in the report).

Usage (from repo root):
    python scripts/ocr_top_brands_benchmark.py [--out /tmp/x.json]
        [--conditions clean,foil,glare] [--budget 12]
"""
from __future__ import annotations

import argparse
import io
import json
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ocr_benchmark import render  # noqa: E402  (shared strip renderer)
from src.ocr import extract_text  # noqa: E402
from src.ocr.matcher import match_medicines  # noqa: E402

# (brand as printed, subline as printed, acceptable top-candidate brands)
TOP_BRANDS = [
    ("Dolo 650", "Paracetamol Tablets IP 650 mg", {"Dolo-650"}),
    ("Paracetamol", "Paracetamol Tablets IP 500 mg", {"Paracetamol"}),
    ("Crocin", "Paracetamol Tablets IP 500 mg", {"Crocin"}),
    ("Combiflam", "Ibuprofen + Paracetamol Tablets", {"Combiflam"}),
    ("Zerodol-P", "Aceclofenac + Paracetamol Tablets", {"Zerodol-P"}),
    ("Telma-H", "Telmisartan + Hydrochlorothiazide Tablets", {"Telma-H"}),
    ("Glycomet-GP 1", "Glimepiride + Metformin Tablets", {"Glycomet-GP 1"}),
    ("Ecosprin 75", "Aspirin Gastro-resistant Tablets 75 mg", {"Ecosprin 75"}),
    ("Atorva 20", "Atorvastatin Tablets IP 20 mg", {"Atorva 20"}),
    ("Pan-D", "Pantoprazole + Domperidone Capsules", {"Pan-D"}),
    ("Augmentin 625", "Amoxicillin + Clavulanic Acid Tablets", {"Augmentin 625"}),
    ("Azithral 500", "Azithromycin Tablets IP 500 mg", {"Azithral 500"}),
    ("Allegra", "Fexofenadine Hydrochloride Tablets 120 mg", {"Allegra", "Allegra 120"}),
    ("Cetirizine", "Cetirizine Hydrochloride Tablets 10 mg", {"Cetirizine"}),
    ("Benadryl", "Diphenhydramine Cough Formula", {"Benadryl"}),
    ("Saridon", "Paracetamol + Propyphenazone + Caffeine", {"Saridon"}),
    ("Voveran", "Diclofenac Sodium Tablets 50 mg", {"Voveran"}),
    ("Brufen", "Ibuprofen Tablets IP 400 mg", {"Brufen"}),
    ("Rantac", "Ranitidine Tablets IP 150 mg", {"Rantac"}),
    ("Thyronorm", "Thyroxine Sodium Tablets 50 mcg", {"Thyronorm"}),
    ("Lasix", "Furosemide Tablets IP 40 mg", {"Lasix"}),
    ("Acitrom", "Acenocoumarol Tablets 2 mg", {"Acitrom"}),
    ("Asthalin", "Salbutamol Tablets IP 4 mg", {"Asthalin"}),
    ("Sinarest", "Paracetamol + Phenylephrine + Chlorpheniramine", {"Sinarest"}),
    ("Montair-LC", "Montelukast + Levocetirizine Tablets", {"Montair-LC"}),
    ("Shelcal", "Calcium + Vitamin D3 Tablets", {"Shelcal", "Shelcal-500"}),
]

CONDITIONS = ["clean", "foil", "blur", "glare", "low_contrast",
              "rotated90", "rotated180", "small"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="/tmp/ocr_top_brands.json")
    parser.add_argument("--conditions", default=",".join(CONDITIONS))
    parser.add_argument("--budget", type=float, default=12.0)
    args = parser.parse_args()
    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]

    rows = []
    wall = time.perf_counter()
    for condition in conditions:
        for idx, (brand, subline, acceptable) in enumerate(TOP_BRANDS):
            img = render(brand, subline, condition, idx)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            ocr = extract_text(buf.getvalue(), time_budget_s=args.budget)
            match = match_medicines(ocr["lines"])
            top = match["candidates"][0] if match["candidates"] else None
            top_brand = top["brand"] if top else None
            correct = top_brand in acceptable
            # Mention-top correctness: brand recognised anywhere as a
            # mention top (composition salt line may outrank in list).
            mention_brands = [m["brand"] for m in match.get("mentions", [])]
            recognised = correct or any(b in acceptable for b in mention_brands)
            wrong_auto = bool(top and top["tier"] == "auto_accept" and not correct)
            rows.append({
                "brand_printed": brand, "condition": condition,
                "ocr_text": ocr["full_text"].replace("\n", " | "),
                "ocr_status": ocr["status"],
                "top_brand": top_brand,
                "top_tier": top["tier"] if top else "unassessed",
                "top_score": top["score"] if top else None,
                "status": match["status"], "correct_top": correct,
                "recognised": recognised, "wrong_auto_accept": wrong_auto,
                "provenance": match["provenance"],
                "elapsed_ms": ocr["elapsed_ms"],
            })
            print(f"{condition:13s} {brand:16s} top={str(top_brand):18s} "
                  f"tier={rows[-1]['top_tier']:12s} "
                  f"{'OK ' if correct else ('rec' if recognised else 'MISS')}"
                  f"{' WRONG-AUTO!' if wrong_auto else ''}", flush=True)

    def summ(sub):
        n = len(sub) or 1
        return {
            "n": len(sub),
            "correct_top": sum(r["correct_top"] for r in sub),
            "recognised": sum(r["recognised"] for r in sub),
            "auto_accept_correct": sum(r["correct_top"] and r["top_tier"] == "auto_accept" for r in sub),
            "verify_correct": sum(r["correct_top"] and r["top_tier"] == "verify" for r in sub),
            "unassessed_or_miss": sum(not r["recognised"] for r in sub),
            "wrong_auto_accept": sum(r["wrong_auto_accept"] for r in sub),
            "correct_top_rate": round(sum(r["correct_top"] for r in sub) / n, 4),
        }

    by_condition = {c: summ([r for r in rows if r["condition"] == c]) for c in conditions}
    by_brand = {b: summ([r for r in rows if r["brand_printed"] == b]) for b, _, _ in TOP_BRANDS}
    report = {
        "benchmark": "synthetic PIL strips, full OCR+matcher pipeline (NOT real foil)",
        "conditions": conditions, "wall_seconds": round(time.perf_counter() - wall, 1),
        "overall": summ(rows), "by_condition": by_condition,
        "by_brand": by_brand, "rows": rows,
    }
    Path(args.out).write_text(json.dumps(report, indent=2))
    print("\n=== SUMMARY ===")
    for c, s in by_condition.items():
        print(f"{c:13s} n={s['n']} correct_top={s['correct_top']} recognised={s['recognised']} "
              f"auto_ok={s['auto_accept_correct']} verify_ok={s['verify_correct']} "
              f"miss={s['unassessed_or_miss']} wrong_auto={s['wrong_auto_accept']}")
    o = report["overall"]
    print(f"{'OVERALL':13s} n={o['n']} correct_top={o['correct_top']} ({o['correct_top_rate']:.1%}) "
          f"recognised={o['recognised']} auto_ok={o['auto_accept_correct']} "
          f"verify_ok={o['verify_correct']} miss={o['unassessed_or_miss']} "
          f"wrong_auto={o['wrong_auto_accept']}")
    print("per-brand correct_top/n:", {b: f"{s['correct_top']}/{s['n']}" for b, s in by_brand.items()})
    print(f"JSON: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
