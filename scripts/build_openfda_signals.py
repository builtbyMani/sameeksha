#!/usr/bin/env python3
"""Build data/openfda_signals.json from totals-only openFDA queries.

Manikanta scope, Avishkaar v2 (docs/avishkaar-v2/EXECUTION.md):
- Pre-caches pairwise Omega legs (2-drug + named MedDRA PT) for the
  Triple Whammy / GI-bleed / sandbox pairs, pairwise PRR/ROR signals,
  and aceclofenac/acenocoumarol presence measurements.
- API key from OPENFDA_API_KEY env only; never written to disk.
- Reuses still-fresh cached totals from the existing output file
  (--max-age-days, default 7) so re-runs do not burn the daily quota;
  --refresh forces every query.
- On any network/API failure: writes a status="unavailable" document
  with no signal numbers and exits non-zero. Never invents a signal.

Usage:
    .venv/bin/python scripts/build_openfda_signals.py
    .venv/bin/python scripts/build_openfda_signals.py --refresh
    .venv/bin/python scripts/build_openfda_signals.py --check   # offline schema check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.faers.openfda_signals import (  # noqa: E402
    OpenFDAError,
    OpenFDATotalsClient,
    build_signals,
    cache_from_document,
    unavailable_document,
)

DEFAULT_OUT = REPO_ROOT / "data" / "openfda_signals.json"


def _fmt(value, digits=3):
    if value is None:
        return "null"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def print_summary(doc: dict) -> None:
    print(f"status={doc['status']} generated_at={doc['generated_at']}")
    if doc["status"] != "ok":
        print(f"ERROR: {doc.get('error')}")
        print("No signal numbers written. Do not quote Omega/PRR/ROR.")
        return
    print(f"FAERS total N={doc['faers_total_reports']} last_updated={doc['faers_last_updated']} "
          f"queries_made={doc['queries_made_this_run']} from_cache={doc['queries_from_cache']}")
    print("\nOmega legs (2-drug + event; Omega_025 > 0 = signal):")
    for leg in doc["omega_legs"]:
        cells = leg["cells"]
        print(f"  {leg['id']}: {leg['drug1']['label']} + {leg['drug2']['label']} -> {leg['event_pt']}"
              f"{' [CLASS PROXY]' if leg['class_proxy_involved'] else ''}")
        print(f"    n111={cells['n111']} strata n11.={leg['strata']['n11_']} "
              f"f11={_fmt(leg['f11'], 5)} f10={_fmt(leg['f10'], 5)} f01={_fmt(leg['f01'], 5)} "
              f"f00={_fmt(leg['f00'], 5)} g11={_fmt(leg['g11'], 5)} E111={_fmt(leg['expected_n111'], 2)}")
        print(f"    Omega={_fmt(leg['omega'])} Omega_025={_fmt(leg['omega_025'])} "
              f"Omega_975={_fmt(leg['omega_975'])} signal={leg['omega_signal']}"
              + (f" undefined: {leg['undefined_reason']}" if leg["undefined_reason"] else ""))
    print("\nPairwise PRR/ROR (Evans: a>=3, PRR>=2, chi2>=4):")
    for sig in doc["pairwise_signals"]:
        print(f"  {sig['exposure']} -> {sig['event_pt']}: a={sig['a']} b={sig['b']} c={sig['c']} d={sig['d']} "
              f"PRR={_fmt(sig['prr'], 2)} ROR={_fmt(sig['ror'], 2)} chi2Y={_fmt(sig['chi2_yates'], 1)} "
              f"Evans={sig['evans_signal']}"
              + (" [continuity correction]" if sig["continuity_correction"] else "")
              + (" [NOT INTERPRETABLE]" if not sig["interpretable"] else ""))
    print("\nPresence measurements (actual counts, 404 = 0):")
    for probe in doc["presence_measurements"]:
        print(f"  {probe['term']} [{probe['field']}] total={probe['total']} http={probe['status_code']}")


def check_document(path: Path) -> int:
    """Offline structural check; no network. Returns process exit code."""
    if not path.exists():
        print(f"CHECK FAIL: {path} does not exist")
        return 2
    doc = json.loads(path.read_text(encoding="utf-8"))
    problems = []
    if doc.get("status") not in ("ok", "unavailable"):
        problems.append(f"status={doc.get('status')!r}")
    if doc.get("status") == "ok":
        if not isinstance(doc.get("faers_total_reports"), int) or doc["faers_total_reports"] <= 0:
            problems.append("faers_total_reports missing/not positive")
        for leg in doc.get("omega_legs", []):
            if set(leg.get("cells", {})) != {"n111", "n110", "n101", "n100", "n011", "n010", "n001", "n000"}:
                problems.append(f"leg {leg.get('id')}: cells incomplete")
            if sum(leg["cells"].values()) != doc["faers_total_reports"]:
                problems.append(f"leg {leg.get('id')}: cells do not sum to N")
            if not leg.get("query_urls") or any("api_key" in u for u in leg["query_urls"]):
                problems.append(f"leg {leg.get('id')}: query_urls missing or leak api_key")
        for sig in doc.get("pairwise_signals", []):
            if sig["a"] + sig["b"] + sig["c"] + sig["d"] != doc["faers_total_reports"]:
                problems.append(f"pairwise {sig.get('exposure')}: a+b+c+d != N")
            if sig["a"] == 0 and sig["ror"] is not None:
                problems.append(f"pairwise {sig.get('exposure')}: a=0 but ror is not null")
        for probe in doc.get("presence_measurements", []):
            if not isinstance(probe.get("total"), int):
                problems.append(f"presence {probe.get('id')}: total not measured")
    if problems:
        print("CHECK FAIL:")
        for problem in problems:
            print(f"  - {problem}")
        return 2
    print(f"CHECK OK: {path} status={doc.get('status')} "
          f"legs={len(doc.get('omega_legs', []))} pairwise={len(doc.get('pairwise_signals', []))} "
          f"presence={len(doc.get('presence_measurements', []))}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--refresh", action="store_true", help="ignore cached totals, re-query everything")
    parser.add_argument("--max-age-days", type=float, default=7.0,
                        help="reuse cached query totals younger than this (default 7)")
    parser.add_argument("--min-interval", type=float, default=0.35,
                        help="seconds between openFDA requests (default 0.35, under 240/min)")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--check", action="store_true", help="offline structural check of --out, no network")
    args = parser.parse_args(argv)

    if args.check:
        return check_document(args.out)

    cache = {}
    if not args.refresh and args.out.exists():
        try:
            cache = cache_from_document(json.loads(args.out.read_text(encoding="utf-8")), args.max_age_days)
        except Exception as exc:
            print(f"warning: ignoring unreadable existing cache ({exc!r})", file=sys.stderr)
            cache = {}

    client = OpenFDATotalsClient(min_interval=args.min_interval, timeout=args.timeout, cache=cache)
    try:
        doc = build_signals(client)
    except (OpenFDAError, ValueError) as exc:
        doc = unavailable_document(str(exc), client)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print_summary(doc)
        print(f"wrote {args.out} (unavailable)", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print_summary(doc)
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
