#!/usr/bin/env python3
"""Synthetic OCR benchmark: PIL-generated Indian OTC strip/box images.

Generates foil/box-like images for 30 common Indian OTC/demo brands under
several conditions (clean, foil, blur, glare, low contrast, rotation,
small), runs src.ocr.extract_text on each, and measures exact brand-token
recall + latency per condition.

HONESTY: synthetic PIL images are NOT real foil photography. Numbers here
are an upper-bound sanity check for the pipeline, never a claim about
real-world strip photos. Images are written to /tmp only.

Usage (from repo root):
    .venv/bin/python scripts/ocr_benchmark.py [--out /tmp/ocr_bench.json]
        [--conditions clean,foil,blur] [--limit-brands N] [--budget 25]
"""
from __future__ import annotations

import argparse
import io
import json
import random
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

from src.ocr import extract_text  # noqa: E402

# (brand as printed, generic/form subline as printed)
BRANDS = [
    ("Zerodol-P", "Aceclofenac + Paracetamol Tablets"),
    ("Combiflam", "Ibuprofen + Paracetamol Tablets"),
    ("Dolo-650", "Paracetamol Tablets IP 650 mg"),
    ("Crocin", "Paracetamol Tablets"),
    ("Telma-H", "Telmisartan + Hydrochlorothiazide"),
    ("Ecosprin 75", "Aspirin Gastro-resistant Tablets"),
    ("Glycomet-GP 1", "Glimepiride + Metformin Tablets"),
    ("Atorva 20", "Atorvastatin Tablets IP"),
    ("Voveran", "Diclofenac Sodium Tablets"),
    ("Meftal-Spas", "Mefenamic Acid + Dicycloverine"),
    ("Allegra 120", "Fexofenadine Hydrochloride Tablets"),
    ("Cetirizine", "Cetirizine Hydrochloride Tablets"),
    ("Pantop 40", "Pantoprazole Gastro-resistant Tablets"),
    ("Digene", "Antacid Gel"),
    ("Volini", "Diclofenac Diethylamine Gel"),
    ("Saridon", "Paracetamol + Propyphenazone + Caffeine"),
    ("Disprin", "Aspirin Dispersible Tablets"),
    ("Avil 25", "Pheniramine Maleate Tablets"),
    ("Benadryl", "Diphenhydramine Cough Formula"),
    ("Ascoril LS", "Ambroxol + Levosalbutamol + Guaifenesin"),
    ("Augmentin 625", "Amoxicillin + Clavulanic Acid"),
    ("Azithral 500", "Azithromycin Tablets IP"),
    ("Shelcal-500", "Calcium + Vitamin D3 Tablets"),
    ("Acitrom", "Acenocoumarol Tablets"),
    ("Betadine", "Povidone-Iodine Solution"),
    ("ORS", "Oral Rehydration Salts"),
    ("Eno", "Fruit Salt Antacid"),
    ("Moov", "Pain Relief Cream"),
    ("Brufen", "Ibuprofen Tablets"),
    ("Calpol", "Paracetamol Tablets"),
]

CONDITIONS = [
    "clean", "foil", "blur", "glare",
    "low_contrast", "rotated90", "rotated180", "small",
]

FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
]
REGULAR_FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
]
INK_COLOURS = [(18, 18, 120), (150, 20, 20), (10, 90, 40), (30, 30, 30), (90, 20, 110)]
W, H = 880, 340


def _font(paths, idx, size):
    for path in [paths[idx % len(paths)]] + paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_font(draw, text, paths, idx, start_size, max_width):
    size = start_size
    while size > 18:
        font = _font(paths, idx, size)
        if draw.textlength(text, font=font) <= max_width:
            return font
        size -= 4
    return _font(paths, idx, size)


def _foil_background(rng):
    """Silver gradient + speckle noise + blister-circle grid."""
    img = Image.new("RGB", (W, H), (205, 210, 215))
    px = img.load()
    for y in range(H):
        shade = int(185 + 55 * (y / H))
        for x in range(0, W, 4):  # coarse columns; noise hides banding
            jitter = rng.randint(-9, 9)
            for dx in range(4):
                if x + dx < W:
                    px[x + dx, y] = (shade + jitter, shade + 4 + jitter, shade + 9 + jitter)
    draw = ImageDraw.Draw(img, "RGBA")
    for row in range(2):
        for col in range(5):
            cx, cy, r = 95 + col * 172, 88 + row * 165, 66
            draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                         outline=(150, 155, 160, 200), width=3)
            draw.ellipse([cx - r + 9, cy - r + 9, cx + r - 9, cy + r - 9],
                         outline=(235, 238, 240, 160), width=2)
    return img


def render(brand: str, subline: str, condition: str, idx: int) -> Image.Image:
    rng = random.Random(f"{brand}|{condition}|{idx}")
    ink = INK_COLOURS[idx % len(INK_COLOURS)]
    if condition in ("foil", "blur", "glare"):
        img = _foil_background(rng)
    elif condition == "low_contrast":
        img = Image.new("RGB", (W, H), (228, 228, 228))
        ink = (168, 168, 175)
    else:  # clean box: white with a coloured top band
        img = Image.new("RGB", (W, H), (250, 250, 248))
        band = ImageDraw.Draw(img)
        band.rectangle([0, 0, W, 46], fill=ink)
    draw = ImageDraw.Draw(img)
    brand_font = _fit_font(draw, brand, FONTS, idx, 76, W - 110)
    draw.text((55, 78), brand, fill=ink, font=brand_font)
    sub_font = _fit_font(draw, subline, REGULAR_FONTS, idx, 34, W - 110)
    sub_ink = ink if condition == "low_contrast" else (55, 55, 55)
    draw.text((57, 185), subline, fill=sub_ink, font=sub_font)
    small_font = _font(REGULAR_FONTS, idx, 26)
    draw.text((57, 252), "10 Tablets  |  Rx  |  Batch No. B2417", fill=sub_ink, font=small_font)
    # Strips repeat the brand in small print along the foil.
    repeat_font = _font(FONTS, idx, 24)
    draw.text((57, 298), f"{brand}  {brand}", fill=sub_ink, font=repeat_font)

    if condition == "blur":
        img = img.filter(ImageFilter.GaussianBlur(radius=2.0))
    elif condition == "glare":
        overlay = Image.new("L", (W, H), 0)
        opx = overlay.load()
        for x in range(W):  # diagonal white glare wedge
            alpha = max(0, int(215 - abs(x - W * 0.62) * 0.85))
            for y in range(H):
                opx[x, y] = alpha
        img = Image.composite(Image.new("RGB", (W, H), (255, 255, 255)), img, overlay)
    elif condition == "rotated90":
        img = img.rotate(-90, expand=True)  # clockwise: text reads top-to-bottom
    elif condition == "rotated180":
        img = img.rotate(180, expand=True)
    elif condition == "small":
        img = img.resize((W // 2, H // 2), Image.LANCZOS)
    return img


def _norm(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def brand_recall(brand: str, ocr_text: str) -> dict:
    """Exact token recall: core brand token, and full brand string."""
    norm_text = _norm(ocr_text)
    tokens = re.findall(r"[A-Za-z]+", brand)
    core = tokens[0].upper() if tokens else ""
    return {
        "core_token": core,
        "core_found": bool(core) and core in norm_text,
        "full_found": _norm(brand) in norm_text,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="/tmp/ocr_benchmark.json")
    parser.add_argument("--image-dir", default="/tmp/ocr_benchmark_images")
    parser.add_argument("--conditions", default=",".join(CONDITIONS))
    parser.add_argument("--limit-brands", type=int, default=len(BRANDS))
    parser.add_argument("--budget", type=float, default=25.0,
                        help="per-image OCR fallback time budget (s)")
    args = parser.parse_args()

    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    unknown = set(conditions) - set(CONDITIONS)
    if unknown:
        parser.error(f"unknown conditions: {sorted(unknown)}")
    brands = BRANDS[: args.limit_brands]
    image_dir = Path(args.image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    wall_started = time.perf_counter()
    for condition in conditions:
        for idx, (brand, subline) in enumerate(brands):
            img = render(brand, subline, condition, idx)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            slug = re.sub(r"[^a-z0-9]+", "-", brand.lower()).strip("-")
            img.save(image_dir / f"{condition}__{slug}.png")
            result = extract_text(buf.getvalue(), time_budget_s=args.budget)
            recall = brand_recall(brand, result["full_text"])
            rows.append({
                "brand": brand, "condition": condition,
                "status": result["status"],
                "core_found": recall["core_found"],
                "full_found": recall["full_found"],
                "elapsed_ms": result["elapsed_ms"],
                "attempts": len(result["variants_tried"]),
                "variants_tried": result["variants_tried"],
                "ocr_text": result["full_text"],
            })
            print(f"{condition:13s} {brand:16s} core={'Y' if recall['core_found'] else 'n'} "
                  f"full={'Y' if recall['full_found'] else 'n'} "
                  f"{result['elapsed_ms']:7.0f}ms attempts={len(result['variants_tried'])}",
                  flush=True)

    def summarise(subset):
        if not subset:
            return {}
        lat = sorted(r["elapsed_ms"] for r in subset)
        return {
            "n": len(subset),
            "core_recall": round(sum(r["core_found"] for r in subset) / len(subset), 4),
            "full_recall": round(sum(r["full_found"] for r in subset) / len(subset), 4),
            "latency_ms_mean": round(statistics.mean(lat), 1),
            "latency_ms_median": round(statistics.median(lat), 1),
            "latency_ms_p95": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 1),
            "latency_ms_max": round(lat[-1], 1),
        }

    summary = {c: summarise([r for r in rows if r["condition"] == c]) for c in conditions}
    overall = summarise(rows)
    report = {
        "benchmark": "synthetic PIL strip/box images (NOT real foil photography)",
        "brands": [b for b, _ in brands],
        "conditions": conditions,
        "first_call_ms_includes_model_load": rows[0]["elapsed_ms"] if rows else None,
        "wall_seconds": round(time.perf_counter() - wall_started, 1),
        "summary_by_condition": summary,
        "overall": overall,
        "rows": rows,
    }
    Path(args.out).write_text(json.dumps(report, indent=2))
    print("\n=== SUMMARY (synthetic images; not real-foil accuracy) ===")
    for condition in conditions:
        s = summary[condition]
        print(f"{condition:13s} n={s['n']:3d} core_recall={s['core_recall']:.1%} "
              f"full_recall={s['full_recall']:.1%} median={s['latency_ms_median']:.0f}ms "
              f"p95={s['latency_ms_p95']:.0f}ms max={s['latency_ms_max']:.0f}ms")
    print(f"{'OVERALL':13s} n={overall['n']:3d} core_recall={overall['core_recall']:.1%} "
          f"full_recall={overall['full_recall']:.1%} median={overall['latency_ms_median']:.0f}ms "
          f"p95={overall['latency_ms_p95']:.0f}ms")
    print(f"JSON: {args.out}  images: {image_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
