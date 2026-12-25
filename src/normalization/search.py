"""Drug search over brand map + known salts + generic aliases (Lane B).

Search NEVER resolves a fuzzy hit into a salt: exact/alias/salt hits are
confirmable selections, prefix/substring/fuzzy hits are suggestions the
user must confirm (confirm_required=True). This is the fix for a common
medicine search showing nothing - a garbled query such as
"bennett railway" (possibly Benadryl) must surface candidates, labelled
as unconfirmed, instead of an empty result.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from src.normalization.fdc import (
    GENERIC_ALIASES, KNOWN_SALTS, _key, _strip_form_words, canonical_salt,
    load_brand_map,
)


def _candidates(brand_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for entry in brand_map.values():
        name = entry["brand"]
        seen.setdefault(_key(name), {
            "name": name, "kind": "brand",
            "salts": [s["inn"] for s in entry["salts"]],
            "aliases": entry.get("aliases") or [],
            "confirm_required": bool(entry.get("confirm_required")),
            "note": entry.get("note"),
            "composition_source": entry.get("composition_source"),
        })
    for inn in KNOWN_SALTS:
        seen.setdefault(_key(inn), {
            "name": inn, "kind": "salt", "salts": [inn], "aliases": [],
            "confirm_required": False, "note": None,
            "composition_source": None,
        })
    for alias, spec in GENERIC_ALIASES.items():
        seen.setdefault(_key(alias), {
            "name": alias, "kind": "alias", "salts": [spec["inn"]],
            "aliases": [], "confirm_required": True, "note": spec["note"],
            "composition_source": None,
        })
    return list(seen.values())


def _skeleton(key: str) -> str:
    """Consonant skeleton: vowels dropped, repeats collapsed.

    Vowel garble is the common Indian-English spelling error for drug
    names ('citrizen' for cetirizine): both share skeleton 'ctrzn',
    while dangerous neighbours do not (citric acid 'ctrcd',
    citalopram 'ctlprm', cisplatin 'cspltn'). An exact skeleton match
    is therefore a strong did-you-mean signal - still confirm-required,
    never an auto-resolution.
    """
    out = []
    for ch in key:
        if ch in "aeiou":
            continue
        if out and out[-1] == ch:
            continue
        out.append(ch)
    return "".join(out)


def _fuzzy_score(query_key: str, query_tokens: list[str], cand_key: str) -> float:
    """Best token-level similarity; rewards a shared 3-letter onset so
    speech/typing garble ('bennett' for Benadryl) still surfaces."""
    best = SequenceMatcher(None, query_key, cand_key).ratio()
    q_skel, c_skel = _skeleton(query_key), _skeleton(cand_key)
    if len(q_skel) >= 4 and q_skel == c_skel:
        # Exact consonant skeleton ('citrizen' -> cetirizine) must rank
        # clearly above prefix neighbours ('citric acid'); capped at
        # the fuzzy ceiling by the caller, confirm-required always.
        best = max(best, 0.92)
    elif len(q_skel) >= 4 and len(c_skel) >= 4:
        best = max(best, 0.85 * SequenceMatcher(None, q_skel, c_skel).ratio())
    for tok in query_tokens:
        if len(tok) < 3:
            continue
        score = SequenceMatcher(None, tok, cand_key).ratio()
        if cand_key.startswith(tok[:3]):
            score += 0.25
        # Subsequence (dropped letters): b-e-n-a-d-r-y-l style garble.
        it = iter(cand_key)
        if all(ch in it for ch in tok):
            score += 0.1
        best = max(best, score)
    return best


def search_drugs(query: str, *, brand_map: dict[str, dict[str, Any]] | None = None,
                 limit: int = 10) -> list[dict[str, Any]]:
    """Ranked search hits: exact > alias > salt > prefix > substring > fuzzy.

    Each hit: {name, kind, match_type, score, salts, confirm_required,
    note, composition_source}. Fuzzy/prefix/substring hits always carry
    confirm_required=True - selecting one is a user confirmation, not
    an automatic resolution.
    """
    q = str(query or "").strip()
    if not q:
        return []
    if brand_map is None:
        brand_map, _ = load_brand_map()
    # Exact full-name match wins over form-word stripping: "Volini Gel"
    # must surface Volini Gel, not bare Volini (variants differ).
    _cand_keys = {_key(c["name"]) for c in _candidates(brand_map)}
    q_key = _key(q) if _key(q) in _cand_keys else _key(_strip_form_words(q))
    q_tokens = [t for t in re.split(r"[^a-z0-9]+", q.lower()) if t]
    canonical_q = _key(canonical_salt(q))

    hits: list[dict[str, Any]] = []
    for cand in _candidates(brand_map):
        c_key = _key(cand["name"])
        alias_keys = {_key(a) for a in cand["aliases"]}
        if q_key == c_key:
            match, score = ("salt" if cand["kind"] == "salt" else
                            "alias" if cand["kind"] == "alias" else "exact"), 1.0
        elif q_key in alias_keys or canonical_q == c_key:
            match, score = "alias", 0.98
        elif len(q_key) >= 3 and c_key.startswith(q_key):
            match, score = "prefix", 0.9
        elif len(q_key) >= 3 and q_key in c_key:
            match, score = "substring", 0.8
        else:
            score = _fuzzy_score(q_key, q_tokens, c_key)
            # 0.55 floor: garble like "bennett"->Benadryl (0.65) surfaces,
            # gibberish like FakeDrugX (best 0.50) returns no suggestion
            # rather than a misleading near-miss medicine.
            if score < 0.55:
                continue
            match = "fuzzy"
        hits.append({
            "name": cand["name"], "kind": cand["kind"],
            "match_type": match,
            "skeleton_match": bool(
                match == "fuzzy" and len(_skeleton(q_key)) >= 4
                and _skeleton(q_key) == _skeleton(c_key)),
            "score": round(min(score, 0.89 if match == "fuzzy" else 1.0), 3),
            "salts": cand["salts"],
            "confirm_required": bool(
                cand["confirm_required"]
                or match in ("prefix", "substring", "fuzzy")),
            "note": cand["note"],
            "composition_source": cand["composition_source"],
        })
    rank = {"exact": 0, "alias": 1, "salt": 1, "prefix": 2,
            "substring": 3, "fuzzy": 4}
    hits.sort(key=lambda h: (rank[h["match_type"]],
                             not h.get("skeleton_match"),
                             -h["score"], h["name"]))
    # An exact/alias hit makes weak fuzzy neighbours noise (Benadryl ->
    # fentanyl); keep only strong fuzzy suggestions alongside it.
    if any(h["match_type"] in ("exact", "alias", "salt") for h in hits):
        hits = [h for h in hits
                if h["match_type"] != "fuzzy" or h["score"] >= 0.7]
    return hits[:limit]
