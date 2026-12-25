"""Fuzzy OCR brand/salt matcher for LADIP (Avishkaar v2 OCR wave).

Safety contract (never silently pick the wrong medicine):
  * auto_accept  ONLY when score >= 92 AND margin >= 8 over the next
    distinct brand competing for the SAME text span AND salts resolved
    AND no variant-token (suffix/strength) ambiguity -- including a
    dropped variant suffix (bare Glycomet vs Glycomet-GP 1 sibling),
    an extra variant token beside the span (Combiflam Plus), a
    verify-always curated-overlay brand, an absurd source dose, or a
    low-confidence (<0.70) OCR line.
  * mentions     EVERY distinct medicine found is returned (duplicates
    merged, composition-line salts grouped into one salt_group);
    >1 distinct medicine forces verify/confirm-all, never a subset.
  * verify       score 75-92, or low margin, or variant ambiguity
    (missing/mismatched suffix or strength), or unresolved salts, or
    a topical/ambiguous dosage-form token beside the span (gel/cream/
    ointment/spray/lotion/eye-ear drops/dusting powder -> candidate
    systemic=False + topical_form; bare drops/solution ->
    ambiguous_form; oral tablet/capsule/syrup unaffected). A
    composition/salt line adjacent to a topical brand line inherits
    that topical context (systemic=False, composition_of the brand):
    "Volini Gel" / "Diclofenac Diethylamine 1.16%" is one topical
    product, never an oral diclofenac auto-accept. An explicit oral
    form on the salt line, or the salt belonging to an adjacent
    systemic brand's composition, blocks inheritance.
    Lookalike families (Zerodol-P/SP, Ecosprin/AV, Glycomet-GP 1/2,
    Telma/Telma-H, Dolo 650/MF) surface BOTH candidates as verify.
  * unassessed   best score < 75. Absence of a match is never safety.

OCR confusion model (folded symmetrically on OCR text and lexicon, so a
confused glyph scores as identity while distinct brands that differ only
by a confusable glyph collapse to margin ~0 and force verify):
  0/O, 1/l/I, 5/S, 8/B, rn/m, cl/d, hyphen/space, case.
Strength tokens are preserved (digits are only folded when embedded in
an alphabetic token, e.g. "C0mbiflam"; a standalone "650" stays "650")
so variant disambiguation keeps working.

Lexicon source order:
  1. explicit ``lexicon`` argument (list/dict/object/index), else
  2. ``src.ocr.lexicon`` (parallel builder: all_brand_bases() +
     lookup_brand_base(base)) when importable and non-empty, else
  3. fallback: data/demo_fdc_seed.json brands + KNOWN_SALTS salt names,
     provenance labelled "demo_seed_only".
Demo-seed brands are always merged in (demo_seed_priority) so the demo
strips resolve salts even against a bare brand-base lexicon; priority is
a tie-break only and never manufactures margin. The curated overlay
(data/ocr_curated_overlay.json) and the hand-curated top-brand table
(src/ocr/top_brands.py: the 26 most-used brands + their strength/
variant siblings) merge the same way, so top brands resolve even when
the gitignored lexicon DB is absent. An exact full-name match with
margin >= 8 auto-accepts even when strength siblings exist; curated
lookalike families, dropped/mismatched variant tokens, and close
rivals (margin < 8) still force verify.

Performance: trigram inverted index + first-token family index; matching
against 250k brand bases is <500 ms warm (index build is separate --
see build_index()). No network, no LLM, deterministic.
"""
from __future__ import annotations

import json
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from rapidfuzz import fuzz, process

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"

AUTO_SCORE = 92.0
AUTO_MARGIN = 8.0
VERIFY_SCORE = 75.0
# A line OCR itself is unsure about (<0.70) can never auto-accept, even
# when the garble happens to spell a brand exactly (audit-01 P1-2).
MIN_AUTO_OCR_CONFIDENCE = 0.70
# Lexicon source doses are sometimes absurd (mg mislabelled gm upstream,
# audit-02 P1-3): a single-salt dose above this forces verify.
MAX_AUTO_DOSE_MG = 5000.0
OVERLAY_PATH = DATA_DIR / "ocr_curated_overlay.json"
_CANDIDATE_CUTOFF = 60.0     # keep runner-ups visible below verify floor
_MAX_INDEX_CANDIDATES = 400  # trigram-block shortlist fed to rapidfuzz
_MAX_CANDIDATES_OUT = 12

# --------------------------------------------------------------------------
# Normalisation / OCR confusion folding
# --------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_FOLD_TABLE = str.maketrans({"0": "o", "1": "l", "5": "s", "8": "b", "i": "l"})


def _fold_token(tok: str) -> str:
    """Fold one lowercase alphanumeric token through the confusion model.

    Pure-numeric tokens (strengths: 650, 75, 1, 2) are preserved verbatim.
    Digits embedded in an alphabetic token fold to their letter twin.
    i/l/1 collapse to 'l'; rn->m and cl->d applied after digit folding.
    """
    if tok.isdigit():
        return tok
    s = tok.translate(_FOLD_TABLE)
    if "rn" in s:
        s = s.replace("rn", "m")
    if "cl" in s:
        s = s.replace("cl", "d")
    return s


_GLUED_STRENGTH_RE = re.compile(r"^([A-Za-z]{2,})(\d{2,})$")
_GLUED_VARIANT_DIGIT_RE = re.compile(r"^([A-Za-z]{2,3})(\d)$")
_GLUED_CONFUSED_STRENGTH_RE = re.compile(r"^([A-Za-z]{2,})(\d{1,3}[OoIlSB]+)$")
_CONFUSED_DIGIT_RE = re.compile(r"^\d[\dOoIlSB]*[OoIlSB]$")
_CONFUSED_DIGIT_MAP = str.maketrans(
    {"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8"})


def _tokens(text: str) -> list[str]:
    """Split on hyphen/space/punctuation, lowercase. Strength kept.

    Foil print glues brand+strength ("DOLO650", "Ecosprin75", "GP1")
    and OCR confuses strength glyphs ("Dolo 65O", "Atorva 2O"): split
    a trailing strength off a >=2-letter head and map confusable
    letters inside a mostly-digit token back to digits, so the span
    carries the same variant tokens as the spaced printing. A digit
    embedded BETWEEN letters ("C0mbiflam", "Combif1am") is NOT split:
    it folds to its letter twin in _fold_token.
    """
    return [tok for _display, tok in _token_pairs(text)]


def _token_pairs(text: str) -> list[tuple[str, str]]:
    """(display, normalised token) pairs; display keeps OCR casing."""
    out: list[tuple[str, str]] = []
    for chunk in _TOKEN_RE.findall(str(text)):
        if _CONFUSED_DIGIT_RE.match(chunk):
            out.append((chunk, chunk.translate(_CONFUSED_DIGIT_MAP)))
            continue
        m = _GLUED_CONFUSED_STRENGTH_RE.match(chunk) \
            or _GLUED_STRENGTH_RE.match(chunk) \
            or _GLUED_VARIANT_DIGIT_RE.match(chunk)
        if m:
            out.append((m.group(1), m.group(1).lower()))
            out.append((m.group(2),
                        m.group(2).translate(_CONFUSED_DIGIT_MAP)))
            continue
        out.append((chunk, chunk.lower()))
    return out


def _folded_compact(text: str) -> str:
    return "".join(_fold_token(t) for t in _tokens(text))


# Tokens that are pack/manufacturer boilerplate, never a medicine name.
STOPWORDS = {
    "tablet", "tablets", "capsule", "capsules", "cap", "caps", "tab", "tabs",
    "mg", "ml", "g", "mcg", "iu", "strip", "strips", "pack", "batch", "bno",
    "exp", "expiry", "mfg", "mfd", "mrp", "rs", "inr", "price", "inclusive",
    "taxes", "manufactured", "marketed", "distributed", "by", "ltd", "limited",
    "pvt", "private", "pharma", "pharmaceuticals", "pharmaceutical",
    "laboratories", "laboratory", "labs", "india", "ip", "bp", "usp", "each",
    "contains", "composition", "dosage", "keep", "out", "reach", "children",
    "store", "below", "above", "protect", "light", "moisture", "prescription",
    "schedule", "warning", "for", "oral", "use", "only", "film", "coated",
    "uncoated", "extended", "modified", "sustained", "controlled", "release",
    "enteric", "chewable", "dispersible", "effervescent", "syrup", "suspension",
    "injection", "cream", "ointment", "gel", "drops", "solution", "powder",
    "read", "leaflet", "before", "doctor", "physician", "directed", "as",
    "the", "and", "with", "per", "nos", "no", "units", "unit", "in", "on",
    "external", "antiseptic", "pain", "relief",
}
# 'h'/'p' etc. are variant suffixes; they must not start an n-gram alone but
# DO belong inside one ("telma h"). They are filtered as n-gram heads only.
_VARIANT_HEAD_BLOCK = {"h", "p", "sp", "av", "mf", "gp", "ds", "sr", "er",
                       "xl", "xr", "cr", "od", "dt", "forte", "plus", "max",
                       "strong", "trio", "duo", "ultra", "extra", "junior",
                       "night", "spas", "cold"}

MANUFACTURERS = {
    "cipla", "lupin", "mankind", "intas", "torrent", "zydus", "abbott",
    "glenmark", "macleods", "alkem", "aristo", "ipca", "hetero", "sun",
    "reddy", "reddys", "wockhardt", "emcure", "ajanta", "fdc", "usv",
    "gsk", "pfizer", "sanofi", "novartis", "merck", "micro", "cadila",
    "alembic", "jagsonpal", "walter", "bushnell",
    "medley", "systopic", "leeford", "akums", "windlas", "psycorem",
}

# Suffix words that mark a distinct variant of the same base brand.
_VARIANT_WORDS = _VARIANT_HEAD_BLOCK | {
    "spas", "cold", "advance", "advanced", "active", "extra", "ultra",
    "junior", "paediatric", "pediatric", "kid", "kids", "baby", "night",
    "day", "total", "complete", "care", "relief", "rapid", "express",
    "trio", "duo", "forte", "plus", "max", "m", "v", "a", "strong",
}

# Pure dose tokens ("100mg", "325mg", "5mg", "0.5ml") must never head an
# n-gram: they fuzzy-match junk short brands (100mg -> "Iso 20mg") and
# spawn spurious verify candidates (audit-01 P1-3).
_DOSE_TOKEN_RE = re.compile(r"^\d+(?:\.\d+)?(?:mg|mcg|g|gm|ml|iu|%)$")


def _is_dose_token(tok: str) -> bool:
    return bool(_DOSE_TOKEN_RE.match(tok)) or tok.isdigit()


def _is_variant_token(tok: str) -> bool:
    return tok.isdigit() or len(tok) <= 3 or tok in _VARIANT_WORDS


def _brand_parts(brand: str) -> tuple[str, tuple[str, ...]]:
    """(base_token, variant_tokens) for a brand display name.

    'Zerodol-P' -> ('zerodol', ('p',)); 'Glycomet-GP 1' -> ('glycomet',
    ('gp', '1')); 'Dolo-650' -> ('dolo', ('650',)); 'Combiflam' ->
    ('combiflam', ()). Multi-word name brands keep later long words as
    part of the name, not variants ('Meftal-Spas' -> variant 'spas' is
    still a distinguishing suffix, so it counts).
    """
    toks = _tokens(brand)
    if not toks:
        return "", ()
    variants = tuple(t for t in toks[1:] if _is_variant_token(t))
    return toks[0], variants


# --------------------------------------------------------------------------
# Lexicon entries + index
# --------------------------------------------------------------------------

@dataclass(slots=True)
class _Entry:
    brand: str
    brand_base: str
    composition: str
    salts: Any  # tuple[dict, ...] or raw salts_json str (lazy-parsed)
    source: str
    folded: str = ""
    first_token: str = ""
    variant_tokens: tuple[str, ...] = ()
    kind: str = "brand"          # "brand" | "salt"
    verify_always: bool = False  # curated-overlay variant traps
    systemic: bool = True        # False = topical, never oral-equivalent

    def __post_init__(self) -> None:
        if self.folded:  # precomputed by bulk loader
            return
        toks = _tokens(self.brand)
        folded_toks = [_fold_token(t) for t in toks]
        self.folded = "".join(folded_toks)
        self.first_token = folded_toks[0] if folded_toks else ""
        self.variant_tokens = tuple(
            ft for t, ft in zip(toks[1:], folded_toks[1:])
            if _is_variant_token(t))


def _composition_of(salts: Iterable[dict[str, Any]]) -> str:
    parts = []
    for s in salts:
        inn = s.get("inn") or s.get("name") or ""
        if not inn:
            continue
        dose = s.get("dose_mg")
        parts.append(f"{inn} {dose:g} mg" if isinstance(dose, (int, float))
                      else str(inn))
    return " + ".join(parts)


_SALT_KEY_RE = re.compile(r'"salt_key"\s*:\s*"([^"]+)"')


def _entry_salts(entry: "_Entry") -> list[dict[str, Any]]:
    """Materialise salts (bulk-lexicon entries carry raw JSON)."""
    raw = entry.salts
    if isinstance(raw, str):
        if not raw or raw == "[]":
            return []
        try:
            return [dict(x) for x in _norm_salts(json.loads(raw))]
        except Exception:
            return []
    return [dict(x) for x in (raw or ())]


def _inn_set(entry: "_Entry") -> set[str]:
    raw = entry.salts
    if isinstance(raw, str):
        return set(_SALT_KEY_RE.findall(raw))
    return {str(x.get("inn")) for x in (raw or ()) if x.get("inn")}


def _norm_salts(raw: Any) -> tuple[dict[str, Any], ...]:
    """Normalise the many shapes a lexicon may use for salts."""
    out: list[dict[str, Any]] = []
    if not raw:
        return ()
    if isinstance(raw, str):
        raw = [p.strip() for p in re.split(r"[+;,]", raw) if p.strip()]
    for item in raw:  # type: ignore[union-attr]
        if isinstance(item, str):
            m = re.match(r"(.+?)\s+(\d+(?:\.\d+)?)\s*(?:mg|mcg|g)?$", item, re.I)
            if m and not m.group(1).strip().isdigit():
                out.append({"inn": m.group(1).strip().lower(),
                            "dose_mg": float(m.group(2))})
            else:
                out.append({"inn": item.strip().lower(), "dose_mg": None})
        elif isinstance(item, dict):
            inn = (item.get("inn") or item.get("name") or item.get("salt")
                   or item.get("salt_name") or item.get("salt_key") or "")
            if inn:
                d = dict(item)
                # Contract: salts ALWAYS carry inn + dose_mg keys (dose
                # may be None when the source does not state it), so API
                # consumers never guess key names (audit-01 P0-1).
                d["inn"] = str(inn).lower()
                dose = item.get("dose_mg", item.get("strength_mg"))
                d["dose_mg"] = float(dose) if isinstance(dose, (int, float)) \
                    else None
                out.append(d)
    return tuple(out)


def _entry_from_any(item: Any, source: str) -> list[_Entry]:
    """Adapt one lexicon item (str / dict / variant-list) to entries."""
    if item is None:
        return []
    if isinstance(item, str):
        base, _ = _brand_parts(item)
        return [_Entry(item, base, "", (), source)]
    if isinstance(item, (list, tuple)):
        out: list[_Entry] = []
        for sub in item:
            out.extend(_entry_from_any(sub, source))
        return out
    if isinstance(item, dict):
        # A base record carrying variants: {brand_base/base/name, variants:[...]}
        variants = item.get("variants") or item.get("products")
        brand = (item.get("brand") or item.get("name") or item.get("brand_name")
                 or item.get("brand_base") or item.get("base") or "")
        if variants and isinstance(variants, (list, tuple)):
            out = []
            # Bare family parent ("Saridon", "Digene", "Moov") as its
            # own entry: OCR dropping the variant suffix must match the
            # family exactly and verify with variants shown, never
            # fuzzy-match a different brand (Starlon for Saridon).
            if brand:
                parent = {**item}
                parent.pop("variants", None)
                parent.pop("aliases", None)
                out.extend(_entry_from_any(parent, source))
            for v in variants:
                if isinstance(v, str):
                    v = {"brand": v}
                if isinstance(v, dict):
                    merged = {**item, **v}
                    merged.pop("variants", None)
                    merged.pop("products", None)
                    merged.pop("aliases", None)
                    # Variant's own name wins over the family brand
                    # (overlay schema: variants[{name: "Digene Gel"}]).
                    vname = v.get("brand") or v.get("name") \
                        or v.get("brand_name")
                    if vname:
                        merged["brand"] = vname
                    elif not (merged.get("brand") or merged.get("name")):
                        suffix = v.get("suffix") or v.get("variant") or ""
                        merged["brand"] = f"{brand}-{suffix}" if suffix else brand
                    out.extend(_entry_from_any(merged, source))
            # Aliases that are not already a variant name get their own
            # entry carrying the parent salts/flags (e.g. "Eno Fruit
            # Salt"); alias == variant name is deduped downstream.
            for alias in item.get("aliases") or []:
                if isinstance(alias, str) and alias.strip():
                    rec = {**item, "brand": alias}
                    rec.pop("variants", None)
                    rec.pop("aliases", None)
                    out.extend(_entry_from_any(rec, source))
            if out:
                return out
        if not brand:
            return []
        salts = _norm_salts(item.get("salts") or item.get("composition_salts")
                            or item.get("ingredients"))
        composition = item.get("composition") or ""
        if not salts and composition:
            salts = _norm_salts(composition)
        if not composition:
            composition = _composition_of(salts)
        base = item.get("brand_base") or item.get("base") or _brand_parts(str(brand))[0]
        verify_always = bool(
            item.get("verify_always") or item.get("verify")
            or item.get("always_verify") or item.get("variant_trap"))
        kind = "salt" if item.get("kind") == "salt" else "brand"
        systemic = item.get("systemic", True) is not False
        entries = [_Entry(str(brand), str(base), str(composition), salts,
                          item.get("source") or source,
                          kind=kind, verify_always=verify_always,
                          systemic=systemic)]
        for alias in item.get("aliases") or []:
            if isinstance(alias, str) and alias.strip() \
                    and _folded_compact(alias) != _folded_compact(str(brand)):
                abase, _ = _brand_parts(alias)
                entries.append(_Entry(
                    alias, abase, str(composition), salts,
                    item.get("source") or source,
                    kind=kind, verify_always=verify_always,
                    systemic=systemic))
        return entries
    return []


class LexiconIndex:
    """Blocked index over brand/salt entries. Build once, reuse.

    Primary block: (first folded char, length) buckets fed to rapidfuzz's
    C++ extract -- a 250k lexicon pool per query is a few thousand names.
    Fallback/rival block: 4-gram (3-gram for short names) inverted index,
    rarest grams first, used when the primary block finds nothing at
    verify grade (first-letter OCR damage) and to check auto-accept
    candidates for rivals hiding under a different first letter, so
    margin is never inflated by blocking.
    """

    __slots__ = ("entries", "provenance", "_grams", "_by_first",
                 "_by_first_char_len", "_exact", "_folded_list",
                 "_overlay_by_token")

    def __init__(self, entries: list[_Entry], provenance: str):
        # Dedupe by folded brand: prefer the entry with resolved salts,
        # then demo-seed priority (already ordered by caller).
        seen: dict[str, _Entry] = {}
        for e in entries:
            if not e.folded:
                continue
            prev = seen.get(e.folded)
            if prev is None:
                seen[e.folded] = e
            elif not prev.salts and e.salts:
                e.verify_always = e.verify_always or prev.verify_always
                seen[e.folded] = e
            elif prev.salts and e.salts and \
                    _inn_set(prev) != _inn_set(e) \
                    and prev.source not in ("demo_seed", "curated_overlay",
                                            "curated_top_brands"):
                # Same brand name, different compositions in the lexicon
                # (different makers): never silently keep one. Demo-seed
                # and cited curated-overlay entries are authoritative
                # for their brand and win instead.
                seen[e.folded] = _Entry(
                    prev.brand, prev.brand_base,
                    "multiple compositions in lexicon - verify strip",
                    (), prev.source,
                    kind=prev.kind, verify_always=prev.verify_always)
            elif e.verify_always and not prev.verify_always:
                prev.verify_always = True
        self.entries = list(seen.values())
        self.provenance = provenance
        self._folded_list = [e.folded for e in self.entries]
        self._exact = {e.folded: i for i, e in enumerate(self.entries)}
        self._grams: dict[str, list[int]] = defaultdict(list)
        self._by_first: dict[str, list[int]] = defaultdict(list)
        self._by_first_char_len: dict[tuple[str, int], list[int]] = defaultdict(list)
        grams, by_first, by_fcl = self._grams, self._by_first, \
            self._by_first_char_len
        # Curated-overlay family lookup by ANY brand token, so bare
        # "Saridon" surfaces "New Saridon" too (first token differs).
        self._overlay_by_token: dict[str, list[int]] = defaultdict(list)
        for i, e in enumerate(self.entries):
            if e.source == "curated_overlay":
                for tok in {_fold_token(t) for t in _tokens(e.brand)}:
                    self._overlay_by_token[tok].append(i)
            by_first[e.first_token].append(i)
            f = e.folded
            by_fcl[(f[0], len(f))].append(i)
            gram = 4 if len(f) >= 7 else 3
            if len(f) <= gram:
                grams[f].append(i)
            else:
                for j in range(len(f) - gram + 1):
                    grams[f[j:j + gram]].append(i)

    def __len__(self) -> int:
        return len(self.entries)

    def _extract(self, q: str, idxs: list[int],
                 limit: int) -> list[tuple[int, float]]:
        if not idxs:
            return []
        choices = [self._folded_list[i] for i in idxs]
        hits = process.extract(q, choices, scorer=fuzz.ratio,
                               score_cutoff=_CANDIDATE_CUTOFF, limit=limit)
        return [(idxs[pos], float(score)) for _c, score, pos in hits]

    def query(self, folded_query: str, limit: int = 12) -> list[tuple[int, float]]:
        """[(entry_index, score)] best-first for one folded n-gram."""
        q = folded_query
        if len(q) < 3:
            return self._extract(q, list(self._by_first.get(q, ())), limit)
        lo = max(3, int(len(q) * 0.55))
        hi = int(len(q) * 1.8) + 2
        pool: list[int] = []
        for length in range(lo, hi + 1):
            pool.extend(self._by_first_char_len.get((q[0], length), ()))
        hits = self._extract(q, pool, limit)
        if not hits or hits[0][1] < VERIFY_SCORE:
            # First-letter damage / unusual spelling: gram fallback.
            merged = dict(hits)
            for i, s in self.rival_query(q, limit):
                if s > merged.get(i, 0.0):
                    merged[i] = s
            hits = sorted(merged.items(), key=lambda kv: -kv[1])[:limit]
        return hits

    def rival_query(self, folded_query: str,
                    limit: int = 12) -> list[tuple[int, float]]:
        """Gram-blocked search across ALL first letters (rival check)."""
        q = folded_query
        gram = 4 if len(q) >= 7 else 3
        if len(q) <= gram:
            grams = [q]
        else:
            grams = [q[j:j + gram] for j in range(len(q) - gram + 1)]
        # Rarest grams carry the signal and the smallest posting lists.
        grams.sort(key=lambda g: len(self._grams.get(g, ())))
        counts: Counter[int] = Counter()
        for g in grams[:3]:
            for i in self._grams.get(g, ()):
                counts[i] += 1
        if not counts:
            return []
        lo, hi = len(q) * 0.45, len(q) * 2.2 + 3
        shortlist = [i for i, _ in counts.most_common(_MAX_INDEX_CANDIDATES * 2)
                     if lo <= len(self.entries[i].folded) <= hi]
        return self._extract(q, shortlist[:_MAX_INDEX_CANDIDATES], limit)

    def family(self, first_token_folded: str) -> list[int]:
        return list(self._by_first.get(first_token_folded, ()))


def build_index(lexicon: Any = None, demo_seed_priority: bool = True,
                overlay_path: Any = None) -> LexiconIndex:
    """Build (or pass through) a LexiconIndex. Pre-build for 250k lexicons
    so match_medicines() itself stays inside the latency budget."""
    if isinstance(lexicon, LexiconIndex):
        return lexicon
    entries, provenance = _load_entries(lexicon, demo_seed_priority,
                                        overlay_path)
    return LexiconIndex(entries, provenance)


# --------------------------------------------------------------------------
# Lexicon loading (defensive: parallel builder may land at any time)
# --------------------------------------------------------------------------

def _demo_seed_entries() -> list[_Entry]:
    try:
        data = json.loads((DATA_DIR / "demo_fdc_seed.json").read_text())
        brands = data.get("brands", {})
    except Exception:
        return []
    out = []
    for brand, rec in brands.items():
        salts = _norm_salts(rec.get("salts") if isinstance(rec, dict) else None)
        base, _ = _brand_parts(brand)
        out.append(_Entry(brand, base, _composition_of(salts), salts, "demo_seed"))
    return out


def _salt_entries() -> list[_Entry]:
    try:
        from src.normalization.fdc import KNOWN_SALTS
    except Exception:
        return []
    out = []
    for inn, meta in KNOWN_SALTS.items():
        salt = {"inn": inn, "dose_mg": None}
        if isinstance(meta, dict):
            if meta.get("atc"):
                salt["atc"] = meta["atc"]
            if meta.get("classes"):
                salt["classes"] = list(meta["classes"])
        out.append(_Entry(inn.title(), inn, inn, (salt,), "salt_name",
                          kind="salt"))
    return out


# Dosage-form words in lexicon product names ("Dolo 650 Tablet") are not
# part of the brand a strip shows in large print; strip them for matching.
# Release suffixes (SR/ER/PR/CR/XL) DO distinguish variants and stay.
_FORM_WORDS = {
    "tablet", "tablets", "capsule", "capsules", "syrup", "suspension",
    "injection", "cream", "ointment", "gel", "drops", "solution",
    "powder", "infusion", "oral", "dispersible", "effervescent",
    "chewable", "dt", "tab", "cap", "caps", "tabs", "liquid", "spray",
    "lotion", "soap", "shampoo", "inhaler", "respules", "vial", "ampoule",
}
_FORM_RANK = {"tablet": 0, "tablets": 0, "capsule": 1, "capsules": 1}


def _clean_product_name(name: str) -> tuple[str, int]:
    """(brand display without form words, form rank for dedupe order)."""
    text = str(name).strip()
    rank = 2
    # Fast path: form word at the end, optionally before a release
    # suffix ("Dolo 650 Tablet", "Glycomet-GP 1 Tablet PR").
    for _ in range(2):
        head, sep, last = text.rpartition(" ")
        if not sep:
            break
        low = last.lower().strip("-")
        if low in _FORM_WORDS:
            rank = min(rank, _FORM_RANK.get(low, 2))
            text = head.strip(" -")
        elif low in ("sr", "er", "pr", "cr", "xl", "xr"):
            head2, sep2, prev = head.rpartition(" ")
            if sep2 and prev.lower() in _FORM_WORDS:
                rank = min(rank, _FORM_RANK.get(prev.lower(), 2))
                text = f"{head2.strip(' -')} {last}"
            break
        else:
            break
    if set(text.lower().split()) & _FORM_WORDS:
        toks = [t for t in _TOKEN_RE.findall(text)
                if t.lower() not in _FORM_WORDS]
        if toks:
            text = " ".join(toks)
    return (text or str(name)), rank


def _entries_bulk_db(db_path: Any) -> list[_Entry]:
    """One bulk read of the lexicon SQLite DB (246k OTC products).

    Per-base lookup_brand_base() calls would take ~80 s at 179k bases;
    a single SELECT plus lazy salt parsing is a few seconds. Salts stay
    as raw JSON until a candidate actually surfaces. Schema-tolerant:
    any failure returns [] and the caller falls back, labelled.
    """
    import sqlite3
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT name, brand_base, salts_json FROM medicines "
                "WHERE otc_relevant=1 AND discontinued=0").fetchall()
        finally:
            conn.close()
    except Exception:
        return []
    ranked: list[tuple[int, _Entry]] = []
    for name, brand_base, salts_json in rows:
        if not name:
            continue
        brand, rank = _clean_product_name(name)
        toks = _tokens(brand)
        folded_toks = [_fold_token(t) for t in toks]
        entry = _Entry(
            brand, brand_base or (toks[0] if toks else ""), "",
            salts_json or (), "lexicon",
            folded="".join(folded_toks),
            first_token=folded_toks[0] if folded_toks else "",
            variant_tokens=tuple(
                ft for t, ft in zip(toks[1:], folded_toks[1:])
                if _is_variant_token(t)))
        ranked.append((rank, entry))
    ranked.sort(key=lambda x: x[0])  # tablet/capsule forms win dedupe
    return [e for _rank, e in ranked]


def _entries_from_lexicon_obj(obj: Any) -> list[_Entry]:
    """Adapt a lexicon object: bulk DB if it exposes db_path, else the
    all_brand_bases()/lookup_brand_base() contract."""
    db_path = getattr(obj, "db_path", None)
    if db_path is not None:
        entries = _entries_bulk_db(db_path)
        if entries:
            return entries
    all_bases = getattr(obj, "all_brand_bases", None)
    if not callable(all_bases):
        return []
    try:
        bases = all_bases()
    except Exception:
        return []
    lookup = getattr(obj, "lookup_brand_base", None)
    out: list[_Entry] = []
    for base in bases or []:
        record: Any = None
        if callable(lookup):
            try:
                record = lookup(base if isinstance(base, str)
                                else (base.get("brand_base") or base.get("base")
                                      or base.get("brand") or base.get("name")))
            except Exception:
                record = None
        if record:
            entries = _entry_from_any(record, "lexicon")
            out.extend(entries if entries else _entry_from_any(base, "lexicon"))
        else:
            out.extend(_entry_from_any(base, "lexicon"))
    return out


def _entries_from_lexicon_module() -> list[_Entry]:
    """src.ocr.lexicon: module functions (contract) or Lexicon class
    over data/ocr_lexicon.db (as built by the parallel builder)."""
    try:
        from src.ocr import lexicon as lex_mod  # type: ignore
    except Exception:
        return []
    if callable(getattr(lex_mod, "all_brand_bases", None)):
        return _entries_from_lexicon_obj(lex_mod)
    lex_cls = getattr(lex_mod, "Lexicon", None)
    if lex_cls is None:
        return []
    try:
        obj = lex_cls()
    except Exception:
        return []  # DB absent -> caller falls back, labelled demo_seed_only
    try:
        return _entries_from_lexicon_obj(obj)
    finally:
        close = getattr(obj, "close", None)
        if callable(close):
            close()


def _overlay_entries(overlay_path: Any = None) -> list[_Entry]:
    """Cited curated overlay (data/ocr_curated_overlay.json) for common
    OTC brands the bulk dataset misses / variant traps (Saridon,
    Disprin, Digene...). Written by a parallel fixer, so the schema is
    parsed defensively: {brands: {name: rec} | [rec]}, {overlay: [...]},
    or a bare list/dict. Records carry salts + variants + verify flags;
    verify-always brands NEVER auto-accept. Absent/corrupt file -> []
    (honest degraded mode, never fabricated brands)."""
    path = Path(overlay_path) if overlay_path else OVERLAY_PATH
    try:
        data = json.loads(path.read_text())
    except Exception:
        return []
    records: list[Any] = []
    if isinstance(data, dict):
        container = None
        for key in ("brands", "overlay", "entries", "medicines"):
            if isinstance(data.get(key), (dict, list)):
                container = data[key]
                break
        if container is None:
            container = {k: v for k, v in data.items()
                         if isinstance(v, dict) and not k.startswith("_")}
        if isinstance(container, dict):
            for name, rec in container.items():
                if isinstance(rec, dict):
                    rec = dict(rec)
                    rec.setdefault("brand", name)
                    records.append(rec)
                elif isinstance(rec, (list, tuple)):
                    records.append({"brand": name, "variants": list(rec)})
        else:
            records = list(container)
    elif isinstance(data, list):
        records = list(data)
    out: list[_Entry] = []
    for rec in records:
        for entry in _entry_from_any(rec, "curated_overlay"):
            entry.source = "curated_overlay"
            out.append(entry)
    return out


def _load_entries(lexicon: Any, demo_seed_priority: bool,
                  overlay_path: Any = None) -> tuple[list[_Entry], str]:
    entries: list[_Entry] = []
    provenance = "demo_seed_only"
    if lexicon is not None:
        if isinstance(lexicon, dict):
            for base, rec in lexicon.items():
                if isinstance(rec, dict) and not (rec.get("brand") or rec.get("name")):
                    rec = {**rec, "brand_base": base,
                           "brand": rec.get("brand") or base}
                entries.extend(_entry_from_any(rec, "lexicon"))
        elif isinstance(lexicon, (list, tuple)):
            for item in lexicon:
                entries.extend(_entry_from_any(item, "lexicon"))
        elif hasattr(lexicon, "all_brand_bases") or hasattr(lexicon, "db_path"):
            try:
                entries = _entries_from_lexicon_obj(lexicon)
            except Exception:
                entries = []
        if entries:
            provenance = "provided_lexicon"
    else:
        entries = _entries_from_lexicon_module()
        if entries:
            provenance = "lexicon_db"
    if not entries:
        provenance = "demo_seed_only"
    # Demo seed + salt names always merged: demo strips must resolve salts
    # even against a bare brand-base lexicon, and composition lines on a
    # strip ("Aceclofenac 100 mg") must match as salt candidates.
    seed = _demo_seed_entries()
    salts = _salt_entries()
    overlay = _overlay_entries(overlay_path)
    top = _top_brand_entries()
    # Overlay + curated top brands after demo seed, before bulk
    # lexicon: cited compositions win dedupe over scrape rows for the
    # same folded brand, and the 26 most-used brands resolve even when
    # the gitignored lexicon DB is absent (demo_seed_only mode).
    # Salt-name entries before bulk lexicon: a composition line
    # ("Paracetamol 325mg") must surface as kind="salt", not as a
    # lexicon brand product that happens to share the salt's name.
    if demo_seed_priority:
        merged = seed + overlay + top + salts + entries
    else:
        merged = entries + seed + overlay + top + salts
    return merged, provenance


def _top_brand_entries() -> list[_Entry]:
    """Hand-curated top-brand table (src/ocr/top_brands.py)."""
    try:
        from src.ocr.top_brands import TOP_BRAND_ENTRIES
    except Exception:
        return []
    out: list[_Entry] = []
    for rec in TOP_BRAND_ENTRIES:
        for entry in _entry_from_any(rec, "curated_top_brands"):
            entry.source = "curated_top_brands"
            out.append(entry)
    return out


# Index cache: default lexicon (invalidated when lexicon.py / seed /
# overlay mtime changes, since a parallel builder may land it
# mid-session) and the most recent caller-supplied lexicon (identity +
# size + endpoints). Double-checked locking: cold concurrent scans must
# build the 236k index ONCE -- unlocked, 8 threads built 8 indexes
# (81 s / 1.68 GB RSS, audit-03 P0-1).
_index_cache: dict[Any, LexiconIndex] = {}
_index_lock = threading.Lock()


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except Exception:
        return 0.0


def _default_index(demo_seed_priority: bool,
                   overlay_path: Any = None) -> LexiconIndex:
    key = ("default", demo_seed_priority, str(overlay_path or ""),
           _mtime(BASE_DIR / "src" / "ocr" / "lexicon.py"),
           _mtime(DATA_DIR / "ocr_lexicon.db"),
           _mtime(DATA_DIR / "demo_fdc_seed.json"),
           _mtime(Path(overlay_path) if overlay_path else OVERLAY_PATH))
    idx = _index_cache.get(key)
    if idx is not None:
        return idx
    with _index_lock:
        idx = _index_cache.get(key)  # re-check: another thread built it
        if idx is None:
            _index_cache.clear()
            idx = build_index(None, demo_seed_priority, overlay_path)
            _index_cache[key] = idx
    return idx


def _index_for(lexicon: Any, demo_seed_priority: bool,
               overlay_path: Any = None) -> LexiconIndex:
    if isinstance(lexicon, LexiconIndex):
        return lexicon
    if lexicon is None:
        return _default_index(demo_seed_priority, overlay_path)
    try:
        n = len(lexicon)  # type: ignore[arg-type]
        first = repr(lexicon[0])[:64] if n and isinstance(lexicon, (list, tuple)) else ""
        last = repr(lexicon[-1])[:64] if n and isinstance(lexicon, (list, tuple)) else ""
    except Exception:
        n, first, last = -1, "", ""
    key = (id(lexicon), n, first, last, demo_seed_priority,
           str(overlay_path or ""),
           _mtime(Path(overlay_path) if overlay_path else OVERLAY_PATH))
    idx = _index_cache.get(key)
    if idx is not None:
        return idx
    with _index_lock:
        idx = _index_cache.get(key)  # re-check under lock
        if idx is None:
            if len(_index_cache) > 3:
                _index_cache.clear()
            idx = build_index(lexicon, demo_seed_priority, overlay_path)
            _index_cache[key] = idx
    return idx


# --------------------------------------------------------------------------
# OCR line tokenisation / n-grams
# --------------------------------------------------------------------------

@dataclass(slots=True)
class _Span:
    line: int
    start: int          # token index within line
    end: int            # exclusive
    text: str           # original OCR text of the span
    tokens: list[str]   # lowercase tokens
    folded: str
    confidence: float | None = None  # OCR line confidence, if supplied


def _parse_lines(ocr_lines: Any) -> tuple[list[str], list[float | None]]:
    """Accept line strings, {text, confidence} dicts (engine contract),
    or (text, confidence) tuples. Confidence gates auto-accept."""
    if isinstance(ocr_lines, str):
        ocr_lines = ocr_lines.splitlines()
    texts: list[str] = []
    confidences: list[float | None] = []
    for line in ocr_lines or []:
        conf: float | None = None
        if isinstance(line, dict):
            text = line.get("text") or line.get("line") or \
                line.get("content") or ""
            raw_conf = line.get("confidence", line.get("conf",
                                                       line.get("score")))
            if isinstance(raw_conf, (int, float)):
                conf = float(raw_conf)
        elif isinstance(line, (list, tuple)) and line:
            text = line[0]
            if len(line) > 1 and isinstance(line[1], (int, float)):
                conf = float(line[1])
        else:
            text = line
        texts.append(str(text))
        confidences.append(conf)
    return texts, confidences


def _spans(ocr_lines: Iterable[str],
           confidences: list[float | None] | None = None) -> list[_Span]:
    spans: list[_Span] = []
    seen: set[tuple[int, int, int]] = set()
    for li, line in enumerate(ocr_lines):
        pairs = _token_pairs(str(line))
        raw_tokens = [d for d, _t in pairs]
        toks = [t for _d, t in pairs]
        conf = confidences[li] if confidences and li < len(confidences) \
            else None
        for start in range(len(toks)):
            head = toks[start]
            if head in STOPWORDS or head in MANUFACTURERS \
                    or head in _VARIANT_HEAD_BLOCK or head.isdigit() \
                    or _is_dose_token(head):
                continue
            if len(head) < 3:
                continue
            # Batch/expiry gibberish: long token mixing letters+digits.
            if len(head) >= 7 and any(c.isdigit() for c in head) \
                    and sum(c.isdigit() for c in head) >= 3:
                continue
            for n in (1, 2, 3):
                end = start + n
                if end > len(toks):
                    break
                window = toks[start:end]
                # Form words distinguish overlay variants (Digene Gel
                # vs Tablet, Moov Cream vs Spray): allow spans into
                # them; other boilerplate extensions are duplicates.
                form_tokens = {"gel", "cream", "ointment", "spray",
                               "liquid", "tablet", "tablets", "capsule",
                               "capsules", "syrup", "suspension", "drops",
                               "powder", "lotion", "balm", "rub"}
                if n > 1 and all(t in STOPWORDS or t in MANUFACTURERS
                                 for t in window[1:]) \
                        and not any(t in form_tokens for t in window[1:]):
                    continue
                key = (li, start, end)
                if key in seen:
                    continue
                seen.add(key)
                spans.append(_Span(
                    line=li, start=start, end=end,
                    text=" ".join(raw_tokens[start:end]),
                    tokens=window,
                    folded="".join(_fold_token(t) for t in window),
                    confidence=conf,
                ))
    # Cross-line variant join: foil layout + OCR line splitting puts
    # the strength/suffix on its own line ("Dolo" / "650", measured
    # 25 Dec 2026: bare "Dolo" topped at Dolo MF, the wrong variant).
    # Join a line-final brand token with a next-line-initial variant
    # token (digit strength or short suffix) as one span anchored on
    # the brand line, so span-overlap logic still treats it as the
    # same mention. Confidence is the weaker of the two lines.
    lines_list = list(ocr_lines)
    for li in range(len(lines_list) - 1):
        cur = _token_pairs(str(lines_list[li]))
        nxt = _token_pairs(str(lines_list[li + 1]))
        if not cur or not nxt:
            continue
        head_display, head = cur[-1]
        tail_display, tail = nxt[0]
        if len(head) < 3 or not head.isalpha() \
                or head in STOPWORDS or head in MANUFACTURERS \
                or head in _VARIANT_HEAD_BLOCK:
            continue
        if not (tail.isdigit() or tail in _VARIANT_HEAD_BLOCK):
            continue
        confs = [c for c in (
            confidences[li] if confidences and li < len(confidences)
            else None,
            confidences[li + 1]
            if confidences and li + 1 < len(confidences) else None)
            if c is not None]
        window = [head, tail]
        spans.append(_Span(
            line=li, start=len(cur) - 1, end=len(cur),
            text=f"{head_display} {tail_display}",
            tokens=window,
            folded="".join(_fold_token(t) for t in window),
            confidence=min(confs) if confs else None,
        ))
    return spans


# --------------------------------------------------------------------------
# Variant-ambiguity analysis
# --------------------------------------------------------------------------

def _variant_flags(entry: _Entry, span: _Span) -> list[str]:
    """Reasons this match cannot auto-accept on variant grounds."""
    flags: list[str] = []
    span_folded_tokens = [_fold_token(t) for t in span.tokens]
    span_variants = [t for t in span_folded_tokens[1:] if _is_variant_token(t)]
    brand_variants = list(entry.variant_tokens)
    # Glued printing ("Pand", "MontairLC", "ZerodolP"): the variant
    # token is inside the single span token, not beside it. Exact
    # folded-compact equality proves every variant glyph is present.
    exact_compact = span.folded == entry.folded
    missing = [] if exact_compact else [
        v for v in brand_variants if v not in span_folded_tokens]
    if missing:
        flags.append(f"variant_missing:{','.join(missing)}")
    for v in span_variants:
        if v in brand_variants:
            continue
        if v.isdigit():
            # A dose ("Combiflam 400") is fine; a different strength
            # variant ("Glycomet-GP 2" vs GP 1) is not.
            if any(bv.isdigit() for bv in brand_variants):
                flags.append(f"strength_mismatch:{v}")
            continue
        flags.append(f"variant_mismatch:{v}")
    return flags


def _adjacent_variant_flags(line_tokens: list[list[str]], span: _Span,
                            entry: _Entry) -> list[str]:
    """Variant token immediately beside the accepted span but outside it
    ("Combiflam Plus" matching bare Combiflam) means the winning span
    ignored the very token that distinguishes the variant -- verify
    (audit-01 P0-3b). Dose tokens beside the span are fine."""
    if span.line >= len(line_tokens):
        return []
    toks = line_tokens[span.line]
    neighbours: list[str] = []
    if span.start > 0:
        neighbours.append(toks[span.start - 1])
    if span.end < len(toks):
        neighbours.append(toks[span.end])
        # "Combiflam 400 Plus": variant hiding behind a dose token.
        if _is_dose_token(toks[span.end]) and span.end + 1 < len(toks):
            neighbours.append(toks[span.end + 1])
    flags: list[str] = []
    for tok in neighbours:
        if tok in STOPWORDS or tok in MANUFACTURERS or _is_dose_token(tok):
            continue
        if _fold_token(tok) in entry.variant_tokens:
            continue
        if tok in _VARIANT_WORDS or tok in _VARIANT_HEAD_BLOCK \
                or len(tok) == 1:
            flags.append(f"variant_mismatch_adjacent:{tok}")
    return flags


# --------------------------------------------------------------------------
# Dosage-form context (reaudit-01 P1-NEW-1: topical != oral systemic)
# --------------------------------------------------------------------------
# A form token beside the matched span decides route: "Diclofenac Gel"
# must never auto-accept (or evaluate) as oral diclofenac, however exact
# the salt match. Topical/ambiguous form -> systemic=False, verify max,
# flag topical_form / ambiguous_form. Oral forms (tablet/capsule/syrup)
# are unaffected. Powder alone is NOT topical (ORS/Eno oral powders);
# only dusting/topical/external powder is. Drops alone are ambiguous
# (oral vitamin drops vs eye drops); eye/ear/nasal drops are local.
_TOPICAL_FORM_TOKENS = {"gel", "cream", "ointment", "spray", "lotion",
                        "balm", "liniment"}
_LOCAL_DROP_SITES = {"eye", "ear", "nasal", "otic", "ophthalmic"}
_AMBIGUOUS_FORM_TOKENS = {"drops", "drop", "solution"}
# Tokens that may sit between the medicine name and its form token:
# "Diclofenac Sodium Gel", "Diclofenac 1% w/w Gel", "Betadine 10%
# Ointment". Skipped while scanning right of the span.
_FORM_SKIP_TOKENS = {
    "sodium", "potassium", "hydrochloride", "hcl", "diethylamine",
    "methyl", "salicylate", "w", "v", "ip", "bp", "usp", "mg", "ml",
    "g", "gm", "mcg", "iu", "percent", "pain", "relief", "antiseptic",
}
# Oral antacid gels: "gel" is the oral dosage form, not topical.
# Digene Gel is cited systemic in the curated overlay; Gelusil MPS
# liquid/gel likewise. A blanket gel->topical rule would mislabel them.
_ORAL_GEL_BRANDS = {"digene", "gelusil"}


def _form_context(line_tokens: list[list[str]],
                  span: _Span) -> tuple[str | None, str | None]:
    """(kind, form_token) for a span: kind topical|ambiguous|None.

    Scans the span itself, the tokens immediately around it (skipping
    dose/salt-suffix tokens to the right), an "external use" phrase on
    the same/adjacent line, and a short adjacent line that is just the
    form ("Volini" / "Pain Relief Gel"). Exact token match only, so
    "Gelusil" never reads as gel.
    """
    if span.line >= len(line_tokens):
        return None, None
    toks = line_tokens[span.line]
    # Right of span, skipping dose/suffix tokens; left neighbour too.
    # Right scan stops at the first foreign token: "Combiflam Volini
    # Gel" must not topicalize Combiflam. Form/site/variant tokens
    # continue the scan ("Eye Drops", "Dusting Powder", "Plus Gel").
    right: list[str] = []
    for tok in toks[span.end:span.end + 6]:
        if tok in _FORM_SKIP_TOKENS or _is_dose_token(tok):
            continue
        if tok in _TOPICAL_FORM_TOKENS or tok in _LOCAL_DROP_SITES \
                or tok in _AMBIGUOUS_FORM_TOKENS \
                or tok in {"dusting", "topical", "powder", "external",
                           "skin", "oral", "antacid"} \
                or tok in _VARIANT_WORDS:
            right.append(tok)
            continue
        break
    left = toks[span.start - 1] if span.start > 0 else None
    window = list(span.tokens) + right + ([left] if left else [])
    # Adjacent lines: "for external use only" boilerplate, or a pure
    # form-only line under/over the brand line ("Pain Relief Gel").
    # A neighbouring medicine line ("Diclofenac Gel" above a tablet
    # line) is NOT a form line for this span.
    _form_line_tokens = _TOPICAL_FORM_TOKENS | _LOCAL_DROP_SITES | {
        "pain", "relief", "for", "external", "use", "only", "topical",
        "skin", "drops", "drop", "powder", "dusting", "antiseptic",
        "solution"}
    adjacent: list[str] = []
    for li in (span.line - 1, span.line + 1):
        if 0 <= li < len(line_tokens):
            lt = line_tokens[li]
            if "external" in lt and len(lt) <= 6:
                return "topical", "external"
            if lt and len(lt) <= 4 \
                    and all(t in _form_line_tokens for t in lt):
                adjacent.extend(lt)
    if "external" in toks:
        return "topical", "external"
    # Oral gel explicitly stated ("oral gel", "antacid gel") is systemic.
    if "gel" in window and ("oral" in window or "antacid" in window):
        return None, None
    for tok in window:
        if tok in _TOPICAL_FORM_TOKENS:
            return "topical", tok
    # Eye/ear/nasal drops (either order) are local, not systemic.
    if ("drops" in window or "drop" in window) \
            and any(t in _LOCAL_DROP_SITES for t in window):
        return "topical", "drops"
    # Dusting/topical/external/skin powder only; bare powder is oral
    # as often as not (ORS, Eno) and stays unflagged.
    if "powder" in window and any(
            t in {"dusting", "topical", "external", "skin"}
            for t in window):
        return "topical", "powder"
    for tok in adjacent:
        if tok in _TOPICAL_FORM_TOKENS:
            return "topical", tok
    for tok in window:
        if tok in _AMBIGUOUS_FORM_TOKENS:
            return "ambiguous", tok
    return None, None


def _form_applies(kind: str | None, form_token: str | None,
                  entry: _Entry) -> bool:
    """Curated systemic entries whose own name carries the form token
    (Digene Gel, oral) and known oral-gel brands are exempt from the
    topical gate; every other entry obeys the form token on the pack,
    whatever form the lexicon row happened to describe."""
    if not kind:
        return False
    if kind == "topical" and form_token == "gel":
        if entry.brand_base.lower() in _ORAL_GEL_BRANDS:
            return False
        if entry.source == "curated_overlay" and entry.systemic \
                and "gel" in _tokens(entry.brand):
            return False
    return True


# Explicit oral form on a salt/composition line blocks topical
# inheritance: "Volini Gel" beside "Diclofenac 50mg Tablet" is two
# formulations, and the tablet salt stays systemic.
_ORAL_FORM_TOKENS = {"tablet", "tablets", "capsule", "capsules",
                     "syrup", "suspension", "oral"}


def _composition_like(line_tokens: list[list[str]], span: _Span,
                      salt_spans: list[_Span]) -> bool:
    """True when the salt's line reads as a composition line rather
    than a separate medicine mention: every token outside the span is
    a dose, a salt suffix (diethylamine/sodium/...), pack boilerplate,
    a form word, or part of another salt span on the same line
    ("Diclofenac Diethylamine 1.16%", "Aceclofenac 100mg +
    Paracetamol 325mg")."""
    if span.line >= len(line_tokens):
        return False
    covered: set[int] = set()
    for other in salt_spans:
        if other.line == span.line:
            covered.update(range(other.start, other.end))
    for i, tok in enumerate(line_tokens[span.line]):
        if span.start <= i < span.end or i in covered:
            continue
        if _is_dose_token(tok) or tok in _FORM_SKIP_TOKENS \
                or tok in STOPWORDS or tok in MANUFACTURERS \
                or tok in _TOPICAL_FORM_TOKENS \
                or tok in _AMBIGUOUS_FORM_TOKENS \
                or tok in _VARIANT_WORDS or len(tok) == 1:
            continue
        return False
    return True


# Known Indian lookalike families (task-specified). Even when the sibling
# is absent from the loaded lexicon (demo-seed-only mode), the top match
# must not auto-accept: the sibling exists in the real market and OCR
# suffix/strength loss is exactly how the wrong strip gets picked. The
# absent sibling surfaces as a verify candidate with unresolved salts --
# its existence is asserted, its composition is not invented.
_KNOWN_LOOKALIKE_FAMILIES: tuple[tuple[str, ...], ...] = (
    ("Zerodol-P", "Zerodol-SP"),
    ("Ecosprin", "Ecosprin-AV"),
    ("Ecosprin 75", "Ecosprin-AV 75"),
    ("Telma 40", "Telma-H 40"),
    ("Glycomet-GP 1", "Glycomet-GP 2"),
    ("Telma", "Telma-H"),
    ("Dolo-650", "Dolo MF"),
)


def _known_siblings(brand: str) -> list[str]:
    folded = _folded_compact(brand)
    for fam in _KNOWN_LOOKALIKE_FAMILIES:
        if folded in {_folded_compact(b) for b in fam}:
            return [b for b in fam if _folded_compact(b) != folded]
    return []


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------

def match_medicines(ocr_lines: Any,
                    lexicon: Any = None,
                    demo_seed_priority: bool = True,
                    overlay_path: Any = None) -> dict[str, Any]:
    """Match OCR lines to medicine candidates. See module docstring.

    ``ocr_lines``: strings, or {text, confidence} dicts from the OCR
    engine (confidence <0.70 blocks auto-accept). Returns {status,
    candidates, mentions, distinct_medicine_count, multiple_medicines,
    requires_confirmation, unassessed_reason, provenance, lexicon_size}.
    Each candidate: {brand, brand_base, kind (brand|salt), composition,
    salts (always inn + dose_mg keys), score, margin, tier,
    matched_text, source, flags, ocr_confidence}. Margin is vs the
    next distinct brand for the same span. ``mentions`` lists EVERY
    distinct medicine found (composition-line salts grouped, duplicates
    merged) so callers confirm-all instead of evaluating a subset.
    """
    lines, confidences = _parse_lines(ocr_lines)
    line_tokens = [_tokens(l) for l in lines]
    index = _index_for(lexicon, demo_seed_priority, overlay_path)

    # Per-span ranked matches: span_key -> [(entry_idx, score, span)]
    span_matches: dict[tuple[int, int, int], list[tuple[int, float]]] = {}
    span_by_key: dict[tuple[int, int, int], _Span] = {}
    best_below: list[tuple[float, int, _Span]] = []

    for span in _spans(lines, confidences):
        hits = index.query(span.folded)
        if hits and hits[0][1] >= AUTO_SCORE:
            # Auto-accept margin must be vs the next distinct brand in
            # the WHOLE lexicon, not just the first-letter block.
            merged = dict(hits)
            for i, s in index.rival_query(span.folded):
                if s > merged.get(i, 0.0):
                    merged[i] = s
            hits = sorted(merged.items(), key=lambda kv: -kv[1])[:12]
        # Family expansion: same first token, variant siblings must be
        # visible even when fuzzy score alone would bury them
        # ("Zerodol" -> P/SP; "Ecosprin" -> 75/AV; "Telma" -> Telma-H).
        hit_idx = {i for i, _ in hits}
        family_idxs = index.family(_fold_token(span.tokens[0]))
        family_idxs += index._overlay_by_token.get(
            _fold_token(span.tokens[0]), [])
        for i in family_idxs:
            if i not in hit_idx:
                score = float(fuzz.ratio(span.folded, index.entries[i].folded))
                cutoff = 40.0 if index.entries[i].source == \
                    "curated_overlay" else _CANDIDATE_CUTOFF
                if score >= cutoff:
                    hits.append((i, score))
                    hit_idx.add(i)
        if not hits:
            continue
        hits.sort(key=lambda x: -x[1])
        key = (span.line, span.start, span.end)
        span_matches[key] = hits
        span_by_key[key] = span
        if hits[0][1] < VERIFY_SCORE:
            best_below.append((hits[0][1], hits[0][0], span))

    # Greedy span selection: strongest span first, longer span wins ties
    # ("zerodol p" must beat bare "zerodol" at equal score, or the plain
    # brand silently swallows the variant). Overlapping spans are the
    # same medicine mention; non-overlapping strong spans are separate
    # mentions (brand line + composition salts, two strips...).
    def _span_order(kv: Any) -> tuple[float, int, int]:
        span = span_by_key[kv[0]]
        # Variant-token coverage bonus: "glycomet gp 2" (90.9 vs GP 1)
        # must beat bare "glycomet gp" (95.2), or the strength token --
        # the very thing that distinguishes the variant -- is dropped.
        # Alpha suffixes (MF/SP/AV/H/GP) weigh more than numeric tokens,
        # which are often just a dose ("Aceclofenac 100").
        variant_bonus = sum(
            6.0 if t.isdigit() else 12.0
            for t in span.tokens[1:] if _is_variant_token(t))
        return (-(kv[1][0][1] + variant_bonus),
                -len(span.tokens), -len(span.folded))

    ordered = sorted(span_matches.items(), key=_span_order)
    accepted: list[tuple[_Span, list[tuple[int, float]]]] = []
    occupied: list[tuple[int, int, int]] = []  # (line, start, end)
    for key, hits in ordered:
        span = span_by_key[key]
        # Exact brand-base token with variant siblings ("Dolo" alone,
        # "Dolo MF" when only Dolo-650 is loaded) is verify-grade
        # evidence even when the fuzzy score sits below the floor:
        # the base is certain, the variant is not.
        family_base_exact = any(
            index.entries[i].first_token == _fold_token(span.tokens[0])
            and index.entries[i].variant_tokens
            for i, _ in hits)
        if hits[0][1] < VERIFY_SCORE and not family_base_exact:
            continue
        if any(span.line == l and span.start < e and s < span.end
               for l, s, e in occupied):
            continue
        occupied.append((span.line, span.start, span.end))
        accepted.append((span, hits))

    candidates: list[dict[str, Any]] = []
    mention_spans: list[dict[str, Any]] = []  # one per accepted span
    for span, hits in accepted:
        top_idx, top_score = hits[0]
        second_score = hits[1][1] if len(hits) > 1 else 0.0
        top_entry = index.entries[top_idx]
        # A known sibling absent from the lexicon still counts against
        # margin: GP 1 vs absent GP 2 margin is 9.1, not 100.
        absent_siblings = [
            s for s in _known_siblings(top_entry.brand)
            if _folded_compact(s) not in index._exact]
        sib_best = max(
            (float(fuzz.ratio(span.folded, _folded_compact(s)))
             for s in absent_siblings), default=0.0)
        second_score = max(second_score, sib_best)
        margin = top_score - second_score
        top_flags = _variant_flags(top_entry, span)
        # Extra variant token beside the span ("Combiflam Plus" ->
        # bare Combiflam): the ignored token distinguishes a variant.
        top_flags += _adjacent_variant_flags(line_tokens, span, top_entry)
        # Lookalike-family ambiguity: a task-known sibling (GP 1 vs
        # GP 2, Telma vs Telma-H, Dolo-650 vs Dolo MF) forces verify
        # regardless of margin. A generic same-family rival only
        # blocks when it is actually close (margin < AUTO_MARGIN,
        # e.g. Zerodol-P vs -SP at 5.9): an exact full-name match
        # (Atorva 20, Augmentin 625, Montair-LC) with margin >= 8
        # auto-accepts, or no strength brand could ever auto-accept
        # once its siblings are in the lexicon (Lane C, 25 Dec 2026).
        siblings = _known_siblings(top_entry.brand)
        family_rival = margin < AUTO_MARGIN and any(
            index.entries[i].first_token == top_entry.first_token
            and score >= 85.0
            for i, score in hits[1:])
        if family_rival or siblings:
            top_flags = top_flags + ["lookalike_family"]
        # Dropped variant suffix (audit-01 P0-3a): bare base matched
        # exactly, but a same-family sibling WITH variant tokens and a
        # different salt set exists -- OCR may have dropped "-GP 1"
        # (Glycomet -> metformin only, glimepiride silently lost;
        # sibling scored 84.2, under the old 85 family threshold).
        # Any such sibling at/above the candidate cutoff forces verify
        # with the siblings shown.
        span_has_variant = any(_is_variant_token(t) for t in span.tokens[1:])
        if top_entry.kind == "brand" and not span_has_variant \
                and not top_entry.variant_tokens:
            top_inns = _inn_set(top_entry)
            dropped = [
                index.entries[i] for i, score in hits[1:]
                if index.entries[i].first_token == top_entry.first_token
                and index.entries[i].variant_tokens
                and score >= _CANDIDATE_CUTOFF
                and _inn_set(index.entries[i])
                and _inn_set(index.entries[i]) != top_inns]
            if dropped:
                top_flags += ["possible_dropped_variant_suffix",
                              "lookalike_family"]
        # Low OCR confidence on the matched line blocks auto-accept.
        if span.confidence is not None \
                and span.confidence < MIN_AUTO_OCR_CONFIDENCE:
            top_flags.append("low_ocr_confidence")
        if top_entry.verify_always:
            top_flags.append("verify_always_overlay")
        # Dosage-form gate (reaudit-01 P1-NEW-1): topical/ambiguous
        # form token beside the span -> verify max, systemic=False,
        # never evaluated as the oral drug. Applies to salt and brand
        # spans alike ("Diclofenac Gel", "Volini Gel").
        form_kind, form_token = _form_context(line_tokens, span)
        if _form_applies(form_kind, form_token, top_entry):
            top_flags.append("topical_form" if form_kind == "topical"
                             else "ambiguous_form")
        top_flags = list(dict.fromkeys(top_flags))
        ambiguous = margin < AUTO_MARGIN or bool(top_flags)
        # Surface runner-ups when ambiguous (lookalikes) or close behind.
        # Noise below the verify floor only surfaces if it is family.
        show = [(top_idx, top_score)]
        # Family/overlay siblings first: they are the confirm choices
        # that matter; unrelated fuzzy noise must not cap them out.
        runner_ups = sorted(
            hits[1:],
            key=lambda kv: (
                not (index.entries[kv[0]].first_token
                     == top_entry.first_token
                     or index.entries[kv[0]].source == "curated_overlay"),
                -kv[1]))
        for idx, score in runner_ups:
            if len(show) >= 5:
                break
            same_family = index.entries[idx].first_token == top_entry.first_token \
                or index.entries[idx].source == "curated_overlay"
            if ambiguous and (score >= VERIFY_SCORE or same_family):
                show.append((idx, score))
            elif score >= top_score - AUTO_MARGIN and score >= VERIFY_SCORE:
                show.append((idx, score))
        for rank, (idx, score) in enumerate(show):
            entry = index.entries[idx]
            flags = _variant_flags(entry, span)
            if rank == 0:
                flags = list(dict.fromkeys(flags + top_flags))
            cand_margin = (score - second_score) if rank == 0 else (score - top_score)
            salts = _entry_salts(entry)
            # Salts contract: every salt dict carries inn + dose_mg.
            for s in salts:
                s.setdefault("inn", "")
                s.setdefault("dose_mg", None)
            if any(isinstance(s.get("dose_mg"), (int, float))
                   and s["dose_mg"] > MAX_AUTO_DOSE_MG for s in salts):
                flags = flags + ["dose_sanity_verify"]
            if entry.verify_always and "verify_always_overlay" not in flags:
                flags = flags + ["verify_always_overlay"]
            # Form gate per candidate: the pack's form token overrides
            # whatever form the lexicon row described (lexicon Volini
            # is a tablet row; "Volini Gel" on the tube is topical).
            form_applies = _form_applies(form_kind, form_token, entry)
            cand_systemic = entry.systemic and not form_applies
            if form_applies:
                flags = flags + ["topical_form" if form_kind == "topical"
                                 else "ambiguous_form"]
            if not cand_systemic:
                flags = flags + ["topical_non_systemic"]
            if span.confidence is not None \
                    and span.confidence < MIN_AUTO_OCR_CONFIDENCE \
                    and "low_ocr_confidence" not in flags:
                flags = flags + ["low_ocr_confidence"]
            flags = list(dict.fromkeys(flags))
            if rank == 0 and score >= AUTO_SCORE and margin >= AUTO_MARGIN \
                    and salts and not flags:
                tier = "auto_accept"
            elif score >= VERIFY_SCORE or ambiguous:
                tier = "verify"
                if not salts:
                    flags = flags + ["salts_unresolved"]
            else:
                tier = "unassessed"
            dose = _dose_after(lines, span)
            if entry.kind == "salt" and dose is not None and salts:
                salts[0]["dose_mg"] = dose
            candidates.append({
                "brand": entry.brand,
                "brand_base": entry.brand_base,
                "kind": entry.kind,
                "systemic": cand_systemic,
                "form": form_token if form_applies else None,
                "composition": entry.composition or _composition_of(salts),
                "salts": salts,
                "score": round(score, 1),
                "margin": round(cand_margin, 1),
                "tier": tier,
                "matched_text": span.text,
                "source": entry.source,
                "flags": flags,
                "ocr_confidence": span.confidence,
                "stated_strength_mg": dose,
                "_synthetic": False,
                "_mention_top": rank == 0,
                "_span_key": (span.line, span.start, span.end),
            })
        # Known sibling absent from the loaded lexicon: surface it as a
        # verify candidate with unresolved salts (existence asserted,
        # composition never invented).
        shown_folded = {index.entries[i].folded for i, _ in show}
        for sibling in siblings:
            sib_folded = _folded_compact(sibling)
            if sib_folded in shown_folded or sib_folded in index._exact:
                continue
            sib_score = float(fuzz.ratio(span.folded, sib_folded))
            base, _ = _brand_parts(sibling)
            candidates.append({
                "brand": sibling,
                "brand_base": base,
                "kind": "brand",
                "systemic": not _form_applies(form_kind, form_token,
                                              top_entry),
                "form": form_token if _form_applies(
                    form_kind, form_token, top_entry) else None,
                "composition": "",
                "salts": [],
                "score": round(sib_score, 1),
                "margin": round(sib_score - top_score, 1),
                "tier": "verify",
                "matched_text": span.text,
                "source": "known_lookalike",
                "flags": ["known_lookalike_not_in_lexicon", "salts_unresolved"],
                "ocr_confidence": span.confidence,
                "stated_strength_mg": None,
                "_synthetic": True,
                "_mention_top": False,
                "_span_key": (span.line, span.start, span.end),
            })
        mention_spans.append({
            "span": span, "top_entry": top_entry, "top_score": top_score,
            "show_brands": [index.entries[i].brand for i, _ in show],
            "systemic": top_entry.systemic and not _form_applies(
                form_kind, form_token, top_entry),
            "form": form_token if _form_applies(
                form_kind, form_token, top_entry) else None,
            "form_kind": form_kind if _form_applies(
                form_kind, form_token, top_entry) else None,
        })

    # ---- Topical composition-line inheritance (fix-07) -------------
    # A salt/composition line next to a topical brand line is that
    # product's composition, not a separate systemic medicine:
    # "Volini Gel" / "Diclofenac Diethylamine 1.16%" must not
    # auto-accept oral diclofenac. Inherit systemic=False when the
    # salt is adjacent (<=1 line, composition-like or a subset of the
    # topical brand's salts) or within 2 lines as a subset of the
    # brand's salts (manufacturer line in between). Blocked by an
    # explicit oral form on the salt line ("Diclofenac 50mg Tablet"
    # beside the gel stays systemic) and by the salt belonging to an
    # adjacent systemic brand's composition (oral FDC line beside a
    # topical neighbour stays systemic). Oral-gel brands (Digene)
    # are systemic brand mentions, so they never trigger this.
    _topical_brands = [ms for ms in mention_spans
                       if ms["top_entry"].kind == "brand"
                       and not ms["systemic"]
                       and ms["form_kind"] == "topical"]
    if _topical_brands:
        _systemic_brands = [ms for ms in mention_spans
                            if ms["top_entry"].kind == "brand"
                            and ms["systemic"]]
        _salt_spans = [ms["span"] for ms in mention_spans
                       if ms["top_entry"].kind == "salt"]
        for ms in mention_spans:
            entry, span = ms["top_entry"], ms["span"]
            if entry.kind != "salt" or not ms["systemic"]:
                continue
            salt_inns = _inn_set(entry)
            toks = line_tokens[span.line] if span.line < len(line_tokens) \
                else []
            if any(t in _ORAL_FORM_TOKENS for t in toks):
                continue
            if salt_inns and any(
                    abs(span.line - b["span"].line) <= 2
                    and salt_inns <= _inn_set(b["top_entry"])
                    for b in _systemic_brands):
                continue  # oral brand's composition line
            best = None
            for b in _topical_brands:
                dist = abs(span.line - b["span"].line)
                subset = bool(salt_inns) and \
                    salt_inns <= _inn_set(b["top_entry"])
                if (dist <= 1 and (subset or _composition_like(
                        line_tokens, span, _salt_spans))) \
                        or (dist <= 2 and subset):
                    rank = (dist, not subset)
                    if best is None or rank < best[0]:
                        best = (rank, b)
            if best is None:
                continue
            brand_ms = best[1]
            ms["systemic"] = False
            ms["form"] = brand_ms["form"]
            ms["form_kind"] = "topical"
            ms["inherited_topical_from"] = brand_ms["top_entry"].brand
            span_key = (span.line, span.start, span.end)
            for c in candidates:
                if c.get("_span_key") != span_key:
                    continue
                c["systemic"] = False
                c["form"] = brand_ms["form"]
                if c["tier"] == "auto_accept":
                    c["tier"] = "verify"
                c["flags"] = list(dict.fromkeys(c["flags"] + [
                    "topical_form", "topical_non_systemic",
                    "topical_inherited_from_brand"]))

    # Dedupe identical brands across spans (same strip read twice):
    # keep the strongest occurrence (audit-01 P0-2 duplicate mentions).
    # Key includes systemic: "Diclofenac Gel" + "Diclofenac Tablet" in
    # one photo are two formulations; the topical verify candidate must
    # not be swallowed by the oral auto-accept (or vice versa).
    deduped: dict[tuple[str, bool], dict[str, Any]] = {}
    for c in candidates:
        c.pop("_span_key", None)
        key = (_folded_compact(c["brand"]), bool(c.get("systemic", True)))
        prev = deduped.get(key)
        if prev is None or (c["_mention_top"], c["score"]) > \
                (prev["_mention_top"], prev["score"]):
            deduped[key] = c
    candidates = list(deduped.values())
    # Actionable candidates first, mention tops before runner-ups (a
    # second strip's top must never be capped out by first-strip
    # lookalikes), synthetic placeholders last. Brand mentions rank
    # above composition-line salt mentions at equal standing: the
    # strip's brand is the recognised medicine, its salt line is
    # supporting evidence (before this, "Acitrom / Acenocoumarol 2mg"
    # topped at the salt and the brand looked unrecognised).
    candidates.sort(key=lambda c: (c.pop("_synthetic", False),
                                   not c.pop("_mention_top", False),
                                   0 if c["kind"] == "brand" else 1,
                                   -c["score"]))
    candidates = candidates[:_MAX_CANDIDATES_OUT]
    cand_by_brand = {(_folded_compact(c["brand"]),
                      bool(c.get("systemic", True))): c for c in candidates}

    # ---- Mentions: every distinct medicine found -------------------
    # Brand mentions merge duplicates; composition-line salt mentions
    # group into one salt_group (an FDC's salts are one medicine, not
    # two), and a salt group fully inside a brand mention's salts is
    # that brand's composition line, not a second medicine. Anything
    # else distinct is a separate medicine the caller must confirm --
    # never silently dropped (audit-01 P0-2).
    mentions: list[dict[str, Any]] = []
    brand_mentions: dict[tuple[str, bool], dict[str, Any]] = {}
    salt_mentions: list[dict[str, Any]] = []
    for ms in mention_spans:
        span, entry = ms["span"], ms["top_entry"]
        top_cand = cand_by_brand.get(
            (_folded_compact(entry.brand), ms["systemic"]))
        if entry.kind == "salt":
            salt_mentions.append(ms)
            continue
        # Same brand, different route (gel vs tablet) = two mentions.
        key = (_folded_compact(entry.brand), ms["systemic"])
        if key in brand_mentions:
            brand_mentions[key]["occurrences"] += 1
            brand_mentions[key]["matched_texts"].append(span.text)
            continue
        mention = {
            "mention_id": f"m{len(mentions) + 1}",
            "kind": "brand",
            "brand": entry.brand,
            "brand_base": entry.brand_base,
            "candidates": ms["show_brands"],
            "systemic": ms["systemic"],
            "form": ms["form"],
            "flags": top_cand["flags"] if top_cand else [],
            "salts": top_cand["salts"] if top_cand else _entry_salts(entry),
            "tier": top_cand["tier"] if top_cand else "verify",
            "score": round(ms["top_score"], 1),
            "matched_text": span.text,
            "matched_texts": [span.text],
            "line": span.line,
            "occurrences": 1,
            "distinct_medicine": True,
            "composition_of": None,
            "requires_confirmation": not top_cand
                or top_cand["tier"] != "auto_accept",
        }
        brand_mentions[key] = mention
        mentions.append(mention)
    if salt_mentions:
        group_salts: list[dict[str, Any]] = []
        seen_inn: set[str] = set()
        for ms in salt_mentions:
            cand = cand_by_brand.get((_folded_compact(ms["top_entry"].brand), ms["systemic"]))
            for s in (cand["salts"] if cand else []):
                if s.get("inn") and s["inn"] not in seen_inn:
                    seen_inn.add(s["inn"])
                    group_salts.append(s)
        group_systemic = all(ms["systemic"] for ms in salt_mentions)
        group_form = next((ms["form"] for ms in salt_mentions
                           if ms["form"]), None)
        # Inherited topical composition line: composition_of the
        # topical brand even when its salts are unresolved in the
        # lexicon (subset check below cannot prove it then).
        composition_of = next(
            (ms["inherited_topical_from"] for ms in salt_mentions
             if ms.get("inherited_topical_from")), None)
        for bm in brand_mentions.values():
            if composition_of is not None:
                break
            brand_inns = {s.get("inn") for s in bm["salts"]}
            # Route must match too: a topical salt line is not the
            # composition line of the oral brand (or vice versa).
            if seen_inn and seen_inn <= brand_inns \
                    and bm["systemic"] == group_systemic:
                composition_of = bm["brand"]
                break
        salt_tiers = []
        for ms in salt_mentions:
            cand = cand_by_brand.get((_folded_compact(ms["top_entry"].brand), ms["systemic"]))
            salt_tiers.append(cand["tier"] if cand else "verify")
        group_tier = "auto_accept" if salt_tiers and \
            all(t == "auto_accept" for t in salt_tiers) else "verify"
        mentions.append({
            "mention_id": f"m{len(mentions) + 1}",
            "kind": "salt_group",
            "brand": " + ".join(
                ms["top_entry"].brand for ms in salt_mentions),
            "brand_base": None,
            "candidates": [ms["top_entry"].brand for ms in salt_mentions],
            "systemic": group_systemic,
            "form": group_form,
            "flags": (["topical_form", "topical_non_systemic"]
                      + (["topical_inherited_from_brand"] if any(
                          ms.get("inherited_topical_from")
                          for ms in salt_mentions) else [])
                      if not group_systemic and any(
                          ms["form_kind"] == "topical"
                          for ms in salt_mentions)
                      else ["ambiguous_form", "topical_non_systemic"]
                      if not group_systemic else []),
            "salts": group_salts,
            "tier": group_tier,
            "score": round(min(ms["top_score"] for ms in salt_mentions), 1),
            "matched_text": " + ".join(
                ms["span"].text for ms in salt_mentions),
            "matched_texts": [ms["span"].text for ms in salt_mentions],
            "line": salt_mentions[0]["span"].line,
            "occurrences": len(salt_mentions),
            "distinct_medicine": composition_of is None,
            "composition_of": composition_of,
            "requires_confirmation": group_tier != "auto_accept",
        })
    distinct_count = sum(1 for m in mentions if m["distinct_medicine"])
    multiple = distinct_count > 1
    if multiple:
        for m in mentions:
            if m["distinct_medicine"]:
                m["requires_confirmation"] = True

    if not candidates:
        # Nothing at/above the verify floor: UNASSESSED, with the best
        # below-threshold guesses labelled as such (never as a match).
        below: list[dict[str, Any]] = []
        seen_brand: set[str] = set()
        for score, idx, span in sorted(best_below, key=lambda x: -x[0]):
            entry = index.entries[idx]
            if entry.brand in seen_brand:
                continue
            seen_brand.add(entry.brand)
            fk, ft = _form_context(line_tokens, span)
            applies = _form_applies(fk, ft, entry)
            below.append({
                "brand": entry.brand, "brand_base": entry.brand_base,
                "kind": entry.kind,
                "systemic": entry.systemic and not applies,
                "form": ft if applies else None,
                "composition": entry.composition
                or _composition_of(_entry_salts(entry)),
                "salts": _entry_salts(entry),
                "score": round(score, 1), "margin": 0.0,
                "tier": "unassessed", "matched_text": span.text,
                "source": entry.source,
                "flags": ["below_verify_threshold"]
                + (["topical_form", "topical_non_systemic"]
                   if applies and fk == "topical"
                   else ["ambiguous_form", "topical_non_systemic"]
                   if applies else []),
                "ocr_confidence": span.confidence,
                "stated_strength_mg": None,
            })
            if len(below) >= 3:
                break
        return {
            "status": "unassessed",
            "candidates": below,
            "mentions": [],
            "distinct_medicine_count": 0,
            "multiple_medicines": False,
            "flags": [],
            "requires_confirmation": True,
            "unassessed_reason": (
                "UNASSESSED — no medicine matched at or above the verify "
                f"threshold ({VERIFY_SCORE:.0f}); OCR text may be a medicine "
                "outside the lexicon. Clinical judgment required; absence "
                "of a match is not evidence of safety."
            ),
            "provenance": index.provenance,
            "lexicon_size": len(index),
        }

    tiers = {c["tier"] for c in candidates}
    result_flags: list[str] = []
    if multiple:
        # >1 distinct medicine: confirm-all, never evaluate a subset.
        status, requires = "verify", True
        result_flags.append("multiple_medicines_detected")
    elif tiers == {"auto_accept"}:
        status, requires = "auto_accept", False
    elif "verify" in tiers or "auto_accept" in tiers:
        status, requires = "verify", True
    else:
        status, requires = "unassessed", True
    return {
        "status": status,
        "candidates": candidates,
        "mentions": mentions,
        "distinct_medicine_count": distinct_count,
        "multiple_medicines": multiple,
        "flags": result_flags,
        "requires_confirmation": requires,
        "unassessed_reason": None if status != "unassessed" else
            "UNASSESSED — candidates below the verify threshold.",
        "provenance": index.provenance,
        "lexicon_size": len(index),
    }


_DOSE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mg|mcg)\b", re.I)


def _dose_after(lines: list[str], span: _Span) -> float | None:
    """Strength stated right after the matched span on the same line."""
    if span.line >= len(lines):
        return None
    tail = " ".join(_tokens(lines[span.line])[span.end:span.end + 3])
    m = _DOSE_RE.search(tail + " mg") if tail else None
    if m and re.match(r"\d", tail):
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None
