"""Indian medicine lexicon for OCR strip matching (Avishkaar v2, local demo).

Built from junioralive/Indian-Medicine-Dataset (DATA/indian_medicine_data.csv,
253,973 rows; repository carries an MIT LICENSE file, verified 23 Dec 2026 via
GitHub API). The underlying compilation is a mirror of the Kaggle "A-Z Indian
medicines" scrape; its upstream provenance/terms are not independently
verified, so the raw CSV and the built DB stay gitignored (data/ocr*) and are
used for the local hackathon demo only, with attribution in the provenance
table. Do not commit or redistribute the raw data without re-checking terms.

The dataset has NO OTC/Rx flag and (in this file) every row is type=allopathy.
"otc_relevant" here therefore means only: allopathy AND not discontinued.
It is a coverage filter for OCR matching, never a claim that a product is
legally sold over the counter (Augmentin/Azithral are Schedule H, for example).

Rebuild:  python scripts/build_ocr_lexicon.py            (uses cached CSV)
          python scripts/build_ocr_lexicon.py --download (refresh CSV first)
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = REPO_ROOT / "data" / "ocr_lexicon.db"
DEFAULT_OVERLAY = REPO_ROOT / "data" / "ocr_curated_overlay.json"

# Honesty flags (ocr-audit-02-data P1-1/P1-3): the source dataset caps
# composition at short_composition1/2, so every product shows <=2 salts and
# 3+-salt FDCs silently lose actives. Known truncations are named; every
# other 2-salt FDC carries truncation *risk*, never a completeness claim.
DOSE_SUSPECT_THRESHOLD_MG = 5000.0  # single dose above this = source error
KNOWN_INCOMPLETE_COMPOSITIONS = {
    "zerodol sp": {
        "missing_salts": ["serratiopeptidase"],
        "reason": "Zerodol-SP is aceclofenac + paracetamol + "
                  "serratiopeptidase; source 2-salt cap drops the enzyme.",
    },
    "ascoril ls": {
        "missing_salts": ["guaifenesin"],
        "reason": "Ascoril LS syrup is ambroxol + levosalbutamol + "
                  "guaifenesin; source 2-salt cap drops guaifenesin.",
    },
    "livogen z": {
        "missing_salts": ["zinc sulfate"],
        "reason": "Livogen-Z is ferrous fumarate + folic acid + zinc "
                  "sulfate; see curated overlay.",
    },
    "shelcal xt": {
        "missing_salts": ["methylcobalamin", "l-methylfolate calcium",
                          "pyridoxal-5-phosphate"],
        "reason": "Shelcal XT has 5 components; see curated overlay.",
    },
    "neurobion forte": {
        "missing_salts": ["nicotinamide", "calcium pantothenate",
                          "cyanocobalamin"],
        "reason": "Neurobion Forte tablet has 6 B-vitamins; see overlay.",
    },
}
DEFAULT_CSV = REPO_ROOT / "data" / "ocr_indian_medicine_data.csv"
SOURCE_URL = (
    "https://raw.githubusercontent.com/junioralive/Indian-Medicine-Dataset"
    "/main/DATA/indian_medicine_data.csv"
)
LICENCE_NOTE = (
    "junioralive/Indian-Medicine-Dataset repository LICENSE is MIT "
    "(verified via GitHub API 2026-12-23); underlying data is a mirror of "
    "the Kaggle A-Z Indian medicines compilation whose upstream terms are "
    "not independently verified. Local hackathon demo use only; raw CSV and "
    "built DB are gitignored and must not be committed/redistributed "
    "without re-checking terms. Attribution: junioralive/Indian-Medicine-Dataset."
)

# ---------------------------------------------------------------------------
# Normalisation / brand-base extraction
# ---------------------------------------------------------------------------

_FORM_WORDS = {
    "tablet", "tablets", "tab", "capsule", "capsules", "cap", "softgel",
    "softgels", "syrup", "suspension", "injection", "inj", "cream",
    "ointment", "gel", "drops", "drop", "solution", "spray", "powder",
    "granules", "sachet", "sachets", "lotion", "shampoo", "soap",
    "inhaler", "respule", "respules", "vial", "ampoule", "liquid",
    "elixir", "emulsion", "paste", "mouthwash", "gargle", "lozenge",
    "lozenges", "liniment", "balm", "rub", "patch", "patches", "kit",
    "infusion", "concentrate", "dispersible", "effervescent", "chewable",
    "oral", "topical", "dusting", "eye", "ear", "nasal", "vaginal",
    "rectal", "suppository", "suppositories", "pessary", "foam", "aerosol",
    "preparation", "preparations",
}
# Release modifiers that do not distinguish composition for OCR purposes.
# NOTE: XL / MR / SP / GP / H / AM / LS / DR etc. are deliberately KEPT:
# they are variant markers that change composition (Zerodol-MR, Glycomet-GP,
# Telma-AM, Ascoril LS). SR/ER/PR/CR/DT are release forms of the same salts.
_RELEASE_WORDS = {"sr", "er", "pr", "cr", "dt", "od", "xr", "retard",
                  "sustained", "extended", "modified", "controlled",
                  "prolonged", "delayed", "enteric", "coated", "film"}
_PACK_WORDS = {"strip", "bottle", "pack", "box", "jar", "tube", "of",
               "pcs", "piece", "pieces", "unit", "units"}
_FLAVOUR_WORDS = {"mint", "vanilla", "raspberry", "strawberry", "orange",
                  "mango", "pineapple", "chocolate", "lemon", "honey",
                  "elaichi", "cardamom", "banana", "apple", "grape",
                  "blackcurrant", "tutti", "frutti", "flavour", "flavor",
                  "flavoured", "flavored"}
_UNIT_WORDS = {"mg", "mcg", "ml", "gm", "g", "iu", "kg", "l", "cc", "%"}
_STRENGTH_RE = re.compile(
    r"^\d+(?:\.\d+)?\s*(?:mg|mcg|ml|gm|g|iu|%|w/w|w/v)?"
    r"(?:\s*/\s*\d+(?:\.\d+)?\s*(?:mg|mcg|ml|gm|g|iu|%)?)*$"
)


def normalize_key(text: str) -> str:
    """Lowercase, accent-fold, punctuation -> space, collapse whitespace."""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = folded.lower().replace("'", "").replace("’", "")
    folded = re.sub(r"[^a-z0-9%]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def extract_brand_base(name: str) -> str:
    """Brand base: full product name minus form/strength/pack/flavour words.

    Variant markers are kept (they change composition):
      "Dolo 650 Tablet"          -> "Dolo"
      "Zerodol-SP Tablet"        -> "Zerodol SP"
      "Glycomet-GP 1 Tablet PR"  -> "Glycomet GP"
      "Telma H Tablet"           -> "Telma H"
      "Crocin Pain Relief Tablet"-> "Crocin Pain Relief"
      "Augmentin 625 Duo Tablet" -> "Augmentin Duo"
      "Betadine 10% Ointment"    -> "Betadine"
    Returns display casing; use normalize_key() for the search key.
    """
    cleaned = re.sub(r"\([^)]*\)", " ", name or "")
    cleaned = cleaned.replace("-", " ").replace("/", " / ")
    kept: list[str] = []
    for token in cleaned.split():
        low = token.lower().strip(".,")
        if not low or not re.search(r"[a-z0-9]", low):
            continue
        if low in _FORM_WORDS or low in _RELEASE_WORDS or low in _PACK_WORDS:
            continue
        if low in _FLAVOUR_WORDS or low in _UNIT_WORDS:
            continue
        if _STRENGTH_RE.match(low):
            continue
        kept.append(token.strip(".,"))
    # A name that is only form/strength words keeps its first token rather
    # than collapsing to empty (never silently drop a product).
    if not kept:
        tokens = [t for t in re.sub(r"[^A-Za-z0-9]+", " ", name or "").split()]
        kept = tokens[:1]
    return " ".join(kept)


# ---------------------------------------------------------------------------
# Composition parsing: "Amoxycillin (500mg)", "Ambroxol (30mg/5ml)",
# "Methylcobalamin (500mcg)", "Lidocaine (1.5% w/w)", "Adrenaline (NA)",
# "Vitamin B6 (Pyridoxine) (10mg)" (dose is the LAST parenthesised group).
# ---------------------------------------------------------------------------

_DOSE_RE = re.compile(
    r"^(?P<value>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>mg|mcg|gm|g|ml|iu|%|ppm|million\s+spores|billion\s+spores|"
    r"million\s+iu|million\s+cells|billion\s+cells|billion\s+cfu|units?|"
    r"au|lf|ccid|pfu|miu)?"
    r"(?:\s*(?P<basis>w/w|w/v|v/v))?"
    r"(?:\s*/\s*(?P<per_value>\d+(?:\.\d+)?)?\s*"
    r"(?P<per_unit>ml|gm|g|l))?$",
    re.IGNORECASE,
)
_LAST_PAREN_RE = re.compile(r"^(?P<name>.*?)\s*\((?P<dose>[^)]*)\)\s*$")


def parse_composition(raw: str) -> dict | None:
    """Parse one short_composition field into a salt dict, or None if empty.

    Keys: salt_name, salt_key, dose_value, dose_unit, dose_basis (w/w etc.),
    dose_per_value, dose_per_unit, dose_mg (plain mg-equivalent only when the
    dose is an absolute mass; None for concentrations/percent/NA), dose_raw,
    dose_parsed (False for "(NA)" / unrecognised dose text -- the salt name
    is still returned, never dropped).
    """
    text = (raw or "").strip()
    if not text:
        return None
    match = _LAST_PAREN_RE.match(text)
    if not match:
        return {
            "salt_name": text, "salt_key": normalize_key(text),
            "dose_value": None, "dose_unit": None, "dose_basis": None,
            "dose_per_value": None, "dose_per_unit": None, "dose_mg": None,
            "dose_raw": None, "dose_parsed": False, "dose_suspect": False,
        }
    salt_name = re.sub(r"\s+", " ", match.group("name")).strip(" ,")
    dose_raw = match.group("dose").strip()
    result = {
        "salt_name": salt_name, "salt_key": normalize_key(salt_name),
        "dose_value": None, "dose_unit": None, "dose_basis": None,
        "dose_per_value": None, "dose_per_unit": None, "dose_mg": None,
        "dose_raw": dose_raw, "dose_parsed": False, "dose_suspect": False,
    }
    if dose_raw.upper() in {"NA", "N/A", ""}:
        return result
    dose = _DOSE_RE.match(dose_raw)
    if not dose:
        return result
    value = float(dose.group("value"))
    unit = re.sub(r"\s+", " ", (dose.group("unit") or "").lower()) or None
    per_value = dose.group("per_value")
    per_unit = (dose.group("per_unit") or "").lower() or None
    result.update(
        dose_value=value, dose_unit=unit,
        dose_basis=(dose.group("basis") or "").lower() or None,
        dose_per_value=float(per_value) if per_value else (1.0 if per_unit else None),
        dose_per_unit=per_unit, dose_parsed=True,
    )
    if per_unit is None and unit in {"mg", "mcg", "gm", "g"}:
        result["dose_mg"] = value * {"mg": 1.0, "mcg": 0.001,
                                      "gm": 1000.0, "g": 1000.0}[unit]
    # Source-data sanity: e.g. "1250 gm" proanthocyanidin is mg mislabelled
    # gm upstream. Flag, never silently feed cumulative-dose logic.
    if result["dose_mg"] is not None:
        result["dose_suspect"] = result["dose_mg"] > DOSE_SUSPECT_THRESHOLD_MG
    return result


def parse_salts(row: dict) -> list[dict]:
    """All salts from short_composition1 + short_composition2 (FDC = 2 rows
    in this dataset; a field never carries more than one salt)."""
    salts = []
    for field in ("short_composition1", "short_composition2"):
        parsed = parse_composition(row.get(field, ""))
        if parsed and parsed["salt_key"]:
            salts.append(parsed)
    return salts


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE medicines(
    id INTEGER PRIMARY KEY,
    source_id TEXT,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    brand_base TEXT NOT NULL,
    brand_base_key TEXT NOT NULL,
    manufacturer TEXT,
    type TEXT,
    discontinued INTEGER NOT NULL DEFAULT 0,
    otc_relevant INTEGER NOT NULL DEFAULT 0,
    pack_size_label TEXT,
    price_inr REAL,
    composition_raw TEXT,
    salts_json TEXT NOT NULL
);
CREATE TABLE medicine_salts(
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    salt_name TEXT NOT NULL,
    salt_key TEXT NOT NULL,
    dose_value REAL, dose_unit TEXT, dose_basis TEXT,
    dose_per_value REAL, dose_per_unit TEXT, dose_mg REAL,
    dose_raw TEXT, dose_parsed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE provenance(
    source TEXT, url TEXT, fetched_at TEXT, rows INTEGER,
    bytes INTEGER, sha256 TEXT, licence TEXT, notes TEXT
);
"""


def build_lexicon(csv_path, db_path, source_url=SOURCE_URL,
                  fetched_at=None) -> dict:
    """Build the lexicon DB from a cached CSV (offline). Returns stats dict."""
    csv_path, db_path = Path(csv_path), Path(db_path)
    raw = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    if fetched_at is None:
        fetched_at = datetime.fromtimestamp(
            csv_path.stat().st_mtime, tz=timezone.utc).isoformat()
    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()
    conn = sqlite3.connect(tmp_db)
    try:
        # Throwaway build file: no journal/sync, indexes after bulk insert.
        conn.executescript(
            "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + _SCHEMA)
        med_rows, salt_rows = [], []
        comp_fields = comp_dose_parsed = comp_name_only = 0
        with open(csv_path, newline="", encoding="utf-8",
                  errors="replace") as handle:
            for row in csv.DictReader(handle):
                name = (row.get("name") or "").strip()
                if not name:
                    continue
                salts = parse_salts(row)
                for field in ("short_composition1", "short_composition2"):
                    if (row.get(field) or "").strip():
                        comp_fields += 1
                comp_dose_parsed += sum(1 for s in salts if s["dose_parsed"])
                comp_name_only += sum(1 for s in salts if not s["dose_parsed"])
                med_type = (row.get("type") or "").strip().lower()
                discontinued = str(row.get("Is_discontinued", "")
                                   ).strip().upper() == "TRUE"
                base = extract_brand_base(name)
                try:
                    price = float(row.get("price(₹)") or row.get("price") or "")
                except (TypeError, ValueError):
                    price = None
                med_id = len(med_rows) + 1
                med_rows.append((
                    med_id, (row.get("id") or "").strip(), name,
                    normalize_key(name), base, normalize_key(base),
                    (row.get("manufacturer_name") or "").strip() or None,
                    med_type or None, int(discontinued),
                    int(med_type == "allopathy" and not discontinued),
                    (row.get("pack_size_label") or "").strip() or None,
                    price,
                    " + ".join(filter(None, [
                        (row.get("short_composition1") or "").strip(),
                        (row.get("short_composition2") or "").strip()])),
                    json.dumps(salts),
                ))
                salt_rows.extend(
                    (med_id, s["salt_name"], s["salt_key"], s["dose_value"],
                     s["dose_unit"], s["dose_basis"], s["dose_per_value"],
                     s["dose_per_unit"], s["dose_mg"], s["dose_raw"],
                     int(s["dose_parsed"])) for s in salts)
        conn.executemany(
            "INSERT INTO medicines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            med_rows)
        conn.executemany(
            "INSERT INTO medicine_salts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            salt_rows)
        conn.executescript("""
            CREATE INDEX idx_med_brand_base_key ON medicines(brand_base_key);
            CREATE INDEX idx_med_name_key ON medicines(name_key);
            CREATE INDEX idx_med_otc ON medicines(otc_relevant);
            CREATE INDEX idx_salt_key ON medicine_salts(salt_key);
            CREATE INDEX idx_salt_med ON medicine_salts(medicine_id);
        """)
        conn.execute(
            "INSERT INTO provenance VALUES (?,?,?,?,?,?,?,?)",
            ("junioralive/Indian-Medicine-Dataset", source_url, fetched_at,
             len(med_rows), len(raw), sha256, LICENCE_NOTE,
             f"composition_fields={comp_fields} "
             f"dose_parsed={comp_dose_parsed} name_only={comp_name_only}"))
        conn.commit()
    finally:
        conn.close()
    os.replace(tmp_db, db_path)
    return Lexicon(db_path).stats()


# ---------------------------------------------------------------------------
# Read API
# ---------------------------------------------------------------------------

class Lexicon:
    """Read-only lexicon over data/ocr_lexicon.db (gitignored build artifact)."""

    def __init__(self, db_path=None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"OCR lexicon DB not found at {self.db_path}. Build it with: "
                "python scripts/build_ocr_lexicon.py")
        self._conn = sqlite3.connect(f"file:{self.db_path}?mode=ro",
                                     uri=True)
        self._conn.row_factory = sqlite3.Row
        self._brand_bases_cache: list[str] | None = None

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @staticmethod
    def _row_dict(row) -> dict:
        item = dict(row)
        item["salts"] = json.loads(item.pop("salts_json"))
        item["discontinued"] = bool(item["discontinued"])
        item["otc_relevant"] = bool(item["otc_relevant"])
        # Honesty flags: dose sanity + 2-salt truncation (audit P1-1/P1-3).
        for salt in item["salts"]:
            dose_mg = salt.get("dose_mg")
            salt["dose_suspect"] = bool(
                dose_mg is not None
                and dose_mg > DOSE_SUSPECT_THRESHOLD_MG)
        item["any_dose_suspect"] = any(
            s["dose_suspect"] for s in item["salts"])
        known = KNOWN_INCOMPLETE_COMPOSITIONS.get(item["brand_base_key"])
        item["composition_incomplete"] = known is not None
        item["composition_missing_salts"] = (
            list(known["missing_salts"]) if known else [])
        item["composition_incomplete_reason"] = (
            known["reason"] if known else None)
        # Heuristic: source caps at 2 salts, so any 2-salt FDC *may* be
        # truncated. UI copy: "as listed in source, verify strip".
        item["composition_truncation_risk"] = (
            "known" if known else
            "possible_2salt_cap" if len(item["salts"]) >= 2 else "none")
        return item

    def stats(self) -> dict:
        q = lambda sql: self._conn.execute(sql).fetchone()[0]  # noqa: E731
        total = q("SELECT COUNT(*) FROM medicines")
        comp_fields = q("SELECT COUNT(*) FROM medicine_salts")
        dose_parsed = q("SELECT COUNT(*) FROM medicine_salts "
                        "WHERE dose_parsed=1")
        provenance = [dict(r) for r in
                      self._conn.execute("SELECT * FROM provenance")]
        return {
            "total_medicines": total,
            "allopathy_active_otc_relevant": q(
                "SELECT COUNT(*) FROM medicines WHERE otc_relevant=1"),
            "discontinued": q("SELECT COUNT(*) FROM medicines "
                              "WHERE discontinued=1"),
            "unique_brand_bases": q("SELECT COUNT(DISTINCT brand_base_key) "
                                    "FROM medicines"),
            "unique_brand_bases_otc_relevant": q(
                "SELECT COUNT(DISTINCT brand_base_key) FROM medicines "
                "WHERE otc_relevant=1"),
            "unique_salts": q("SELECT COUNT(DISTINCT salt_key) "
                              "FROM medicine_salts"),
            "composition_fields": comp_fields,
            "composition_dose_parsed": dose_parsed,
            "composition_dose_parsed_pct": (
                round(100.0 * dose_parsed / comp_fields, 2)
                if comp_fields else 0.0),
            "fdc_medicines_2_salts": q(
                "SELECT COUNT(*) FROM (SELECT medicine_id FROM "
                "medicine_salts GROUP BY medicine_id HAVING COUNT(*)>=2)"),
            "types": {r[0]: r[1] for r in self._conn.execute(
                "SELECT type, COUNT(*) FROM medicines GROUP BY type")},
            "dose_suspect_salts": q(
                "SELECT COUNT(*) FROM medicine_salts WHERE dose_mg > "
                f"{DOSE_SUSPECT_THRESHOLD_MG}"),
            "known_incomplete_brand_bases": sorted(
                KNOWN_INCOMPLETE_COMPOSITIONS),
            "curated_overlay_entries": len(load_curated_overlay()),
            "provenance": provenance,
        }

    def lookup_brand_base(self, base: str) -> list[dict]:
        """All products whose brand base exactly matches (normalised)."""
        key = normalize_key(base)
        rows = self._conn.execute(
            "SELECT * FROM medicines WHERE brand_base_key=? "
            "ORDER BY discontinued, name", (key,))
        return [self._row_dict(r) for r in rows]

    def all_brand_bases(self) -> list[str]:
        """Cached sorted list of distinct normalised brand-base keys
        (OTC-relevant products only -- the OCR matching vocabulary)."""
        if self._brand_bases_cache is None:
            self._brand_bases_cache = [r[0] for r in self._conn.execute(
                "SELECT DISTINCT brand_base_key FROM medicines "
                "WHERE otc_relevant=1 ORDER BY brand_base_key")]
        return list(self._brand_bases_cache)

    def search_prefix(self, query: str, limit: int = 20) -> list[dict]:
        """Products whose brand base or full name starts with the query
        (normalised). OTC-relevant first, then alphabetical."""
        key = normalize_key(query)
        if not key:
            return []
        like = key.replace("\\", "\\\\").replace("%", "\\%") \
                  .replace("_", "\\_") + "%"
        rows = self._conn.execute(
            "SELECT * FROM medicines WHERE brand_base_key LIKE ? ESCAPE '\\' "
            "OR name_key LIKE ? ESCAPE '\\' "
            "ORDER BY otc_relevant DESC, brand_base_key, name LIMIT ?",
            (like, like, int(limit)))
        return [self._row_dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Curated OTC overlay (data/ocr_curated_overlay.json, committable, cited)
# ---------------------------------------------------------------------------

_OVERLAY_CACHE: dict = {}


def load_curated_overlay(path=None) -> list[dict]:
    """Load + validate the cited OTC overlay. Returns entry dicts.

    Raises ValueError on schema violations (missing citation, salts entry
    without inn, verify_always/systemic not bool) so a bad edit fails loud
    in tests instead of silently reaching the matcher.
    """
    overlay_path = Path(path) if path else DEFAULT_OVERLAY
    cache_key = str(overlay_path)
    if cache_key in _OVERLAY_CACHE:
        return _OVERLAY_CACHE[cache_key]
    if not overlay_path.exists():
        return []
    data = json.loads(overlay_path.read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("curated overlay: 'entries' must be a non-empty list")
    seen = set()
    for entry in entries:
        brand = entry.get("brand")
        if not brand or normalize_key(brand) in seen:
            raise ValueError(f"curated overlay: bad/duplicate brand {brand!r}")
        seen.add(normalize_key(brand))
        _validate_overlay_node(entry, brand)
        for variant in entry.get("variants") or []:
            if not variant.get("name"):
                raise ValueError(f"curated overlay {brand}: variant w/o name")
            _validate_overlay_node(variant, f"{brand}/{variant['name']}")
    _OVERLAY_CACHE[cache_key] = entries
    return entries


def _validate_overlay_node(node: dict, label: str) -> None:
    for field in ("form", "source"):
        if not node.get(field):
            raise ValueError(f"curated overlay {label}: missing {field}")
    for field in ("verify_always", "systemic"):
        if not isinstance(node.get(field), bool):
            raise ValueError(f"curated overlay {label}: {field} must be bool")
    salts = node.get("salts")
    if salts is None:
        if not node["verify_always"]:
            raise ValueError(
                f"curated overlay {label}: salts=null requires "
                "verify_always=true (unverified must never auto-accept)")
        return
    if not isinstance(salts, list) or not salts:
        raise ValueError(f"curated overlay {label}: salts must be list/null")
    for salt in salts:
        if not salt.get("inn") or not salt.get("note"):
            raise ValueError(
                f"curated overlay {label}: salt needs inn + note")
        if salt.get("dose_mg") is not None and not isinstance(
                salt["dose_mg"], (int, float)):
            raise ValueError(
                f"curated overlay {label}: dose_mg must be number/null")


def overlay_brand_bases(path=None) -> list[str]:
    """Normalised brand + alias keys covered by the overlay."""
    keys = []
    for entry in load_curated_overlay(path):
        keys.append(normalize_key(entry["brand"]))
        keys.extend(normalize_key(a) for a in entry.get("aliases") or [])
    return sorted(set(keys))


def lookup_overlay(query: str, path=None) -> list[dict]:
    """Overlay entries whose brand/alias/variant name matches the query
    (normalised exact or query-is-prefix-of-brand for bare-brand OCR)."""
    key = normalize_key(query)
    if not key:
        return []
    hits = []
    for entry in load_curated_overlay(path):
        names = [entry["brand"]] + list(entry.get("aliases") or []) + [
            v["name"] for v in entry.get("variants") or []]
        if any(normalize_key(n) == key or
               normalize_key(n).startswith(key + " ") for n in names):
            hits.append(entry)
    return hits
