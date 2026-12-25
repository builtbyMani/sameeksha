"""openFDA FAERS API lookup — Level 1 signal layer (signal-only).

Queries the public openFDA drug/event API for adverse-event reports that
mention BOTH drugs of a pair and returns the report count plus the most
frequently reported reactions.

Honesty locks (non-negotiable):
- This is a real-world reporting SIGNAL only. FAERS reports do not prove
  causation, have no denominator, and are subject to reporting bias.
- The result NEVER changes the DDInter interaction grade/severity and is
  never rendered as a safe/dangerous verdict.
- Any failure (timeout, network, HTTP error, malformed payload) returns
  status "unavailable" — never an exception into the evaluate path and
  never a fabricated zero presented as safety.

No API key is required (openFDA allows keyless use at lower rate limits);
an optional OPENFDA_API_KEY env var raises the limit. Results are cached
in memory with a TTL so repeated lookups do not hammer the API.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Callable, Optional

import requests

OPENFDA_EVENT_URL = "https://api.fda.gov/drug/event.json"
TIMEOUT_SECONDS = 2.5
CACHE_TTL_SECONDS = 6 * 60 * 60  # FAERS updates quarterly; 6h is plenty fresh
SIGNAL_LABEL = (
    "FAERS reports mentioning both drugs — real-world signal only, "
    "does not prove causation and does not change the interaction grade"
)

_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()

_SAFE_NAME = re.compile(r"[^A-Za-z0-9 \-]")


def _clean(name: str) -> str:
    """Generic name -> openFDA exact-match term (uppercase, sanitised)."""
    return _SAFE_NAME.sub("", str(name or "")).strip().upper()


def _search_query(drug_a: str, drug_b: str) -> str:
    return (
        f'patient.drug.openfda.generic_name.exact:"{drug_a}" AND '
        f'patient.drug.openfda.generic_name.exact:"{drug_b}"'
    )


def _unavailable(drug_a: str, drug_b: str, reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "drug_a": drug_a.lower(),
        "drug_b": drug_b.lower(),
        "pair_report_count": None,
        "top_reactions": [],
        "label": SIGNAL_LABEL,
        "source": "openFDA drug/event API (api.fda.gov)",
        "detail": f"signal unavailable ({reason}); absence of a signal "
                  "is not evidence of safety",
    }


def faers_signal(
    drug_a: str,
    drug_b: str,
    *,
    getter: Optional[Callable[..., Any]] = None,
    now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Return the FAERS pair signal; never raises."""
    a, b = _clean(drug_a), _clean(drug_b)
    if not a or not b or a == b:
        return _unavailable(a, b, "two distinct generic names required")
    key = tuple(sorted((a, b)))
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now() - hit[0] < CACHE_TTL_SECONDS:
            return dict(hit[1], cached=True)

    params: dict[str, Any] = {"search": _search_query(a, b), "limit": 1}
    api_key = os.environ.get("OPENFDA_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key
    try:
        get = getter or requests.get
        resp = get(OPENFDA_EVENT_URL, params=params,
                   timeout=TIMEOUT_SECONDS)
        if resp.status_code == 404:
            total = 0  # openFDA: 404 = no matching reports
            top: list[dict[str, Any]] = []
        elif resp.status_code != 200:
            return _unavailable(a, b, f"openFDA HTTP {resp.status_code}")
        else:
            total = int(resp.json()["meta"]["results"]["total"])
            top = []
            if total > 0:
                count_params = dict(
                    params,
                    count="patient.reaction.reactionmeddrapt.exact",
                    limit=5,
                )
                cresp = get(OPENFDA_EVENT_URL, params=count_params,
                            timeout=TIMEOUT_SECONDS)
                if cresp.status_code == 200:
                    top = [
                        {"term": str(r["term"]).title(),
                         "count": int(r["count"])}
                        for r in cresp.json().get("results", [])[:5]
                    ]
    except Exception as exc:  # timeout / network / malformed payload
        return _unavailable(a, b, type(exc).__name__)

    result = {
        "status": "ok",
        "drug_a": a.lower(),
        "drug_b": b.lower(),
        "pair_report_count": total,
        "top_reactions": top,
        "label": SIGNAL_LABEL,
        "source": "openFDA drug/event API (api.fda.gov)",
        "cached": False,
    }
    with _cache_lock:
        _cache[key] = (now(), result)
    return dict(result)


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
