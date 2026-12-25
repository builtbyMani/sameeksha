"""DDInter bulk-pair store with a badged curated-overlay fallback.

Contract (docs/avishkaar-v2/EXECUTION.md):
    DDInterStore(db_path=None)
    .lookup(a, b) -> dict | None   {drug_a, drug_b, level, source, ...}
    .lookup_many(pairs) -> list    (aligned with input; None where absent)
    .stats() -> dict               {rows, unique_pairs, levels, provenance}

Honesty rules baked in:
- ``source`` is ``"ddinter"`` for rows ingested from the official DDInter
  bulk CSVs (CC BY-NC-SA 4.0, attribution in the provenance table) and
  ``"curated_overlay_clinician_review_pending"`` for hand-curated pairs in
  ``data/curated_pairs.json``. DDInter is always checked first; the overlay
  never masquerades as DDInter.
- Absence returns ``None``. Callers must surface that as UNASSESSED, never
  as "safe" (DDInter's own terms: absence of an interaction record does not
  mean no interaction exists).
- ``Unknown`` level is preserved as-is; it is unclassified, not Minor.
- A corrupt/unreadable DB is recorded on ``last_error`` and in
  ``stats()["db_error"]`` instead of silently downgrading evidence.

Performance (audit-02 P1-1): one process-shared read-only connection,
``lookup_many`` issues a single variant-set query, and ``stats()`` is
cached keyed by the DB file's (mtime, size) — the 235k-row COUNT/GROUP BY
scans run once per rebuild, not once per evaluation.

Concurrency (reaudit-02 P0-1): the shared connection is NOT safe for
concurrent ``execute()`` from multiple threads/instances — cursor state
interleaves and silently corrupts results (wrong static alert counts
under judge-phone load). Every execute+fetch on the shared connection
therefore runs under the single process-global ``_QUERY_LOCK``. Lookups
are sub-millisecond, so serialising them costs far less than the 15 ms
engine budget; correctness of the count wins.
"""
from __future__ import annotations

import copy
import json
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Iterable, Optional, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = _REPO_ROOT / "data" / "ddinter.db"
DEFAULT_CURATED_PATH = _REPO_ROOT / "data" / "curated_pairs.json"

OVERLAY_SOURCE = "curated_overlay_clinician_review_pending"
DDINTER_SOURCE = "ddinter"

# INN <-> USAN / naming variants. Lookup tries every variant combination so
# it works whichever spelling the loaded CSVs actually contain.
# DDInter vocabulary verified against the built DB (23 Dec 2026):
# "lithium carbonate" (no bare "lithium"), "glyburide" (no
# "glibenclamide"), "cyclosporine" (no "ciclosporin"), "valproic acid"
# (no "valproate"/"sodium valproate"), "acetylsalicylic acid" (no
# "aspirin"), "acetaminophen" (no "paracetamol").
_ALIAS_GROUPS = [
    {"aspirin", "acetylsalicylic acid"},
    {"paracetamol", "acetaminophen"},
    {"adrenaline", "epinephrine"},
    {"frusemide", "furosemide"},
    {"glyceryl trinitrate", "nitroglycerin"},
    {"lignocaine", "lidocaine"},
    {"salbutamol", "albuterol"},
    {"lithium", "lithium carbonate"},
    {"glibenclamide", "glyburide"},
    {"ciclosporin", "cyclosporine"},
    {"valproate", "sodium valproate", "valproic acid"},
]
_ALIASES: dict[str, set[str]] = {}
for _group in _ALIAS_GROUPS:
    for _name in _group:
        _ALIASES.setdefault(_name, set()).update(_group)

_WS = re.compile(r"\s+")

# Shared across instances: the engine constructs a fresh DDInterStore per
# evaluation, so per-instance caches would never hit. Keyed by DB file
# version so a rebuild (mtime/size change) transparently reopens.
_SHARED_LOCK = threading.Lock()
_SHARED_CONNS: dict[str, tuple[tuple, sqlite3.Connection]] = {}
_SHARED_STATS: dict[tuple, dict] = {}
# P0-1: ONE lock for every query on ANY shared connection, across all
# instances/threads. An instance lock is useless here because each
# evaluation constructs a new store around the same connection.
_QUERY_LOCK = threading.Lock()


def _default_db_path() -> Path:
    """Default DB path honouring the same env as src.config / health.

    reaudit-02 P1-5b: the engine constructs ``DDInterStore()`` with no
    path while health honours ``SAMEEKSHA_DDINTER_DB``/``DATA_DIR`` — the
    two could disagree (health degraded, engine serving full DDInter, or
    vice versa). Resolve env here, replicating src.config's DATA_DIR
    rules (incl. the legacy ``LADIP_DDINTER_DB`` fallback), so engine and
    health always read the same file.
    """
    env_db = (os.getenv("SAMEEKSHA_DDINTER_DB", "").strip()
              or os.getenv("LADIP_DDINTER_DB", "").strip())
    if env_db:
        return Path(env_db)
    data_env = os.getenv("DATA_DIR", "").strip()
    if data_env:
        candidate = Path(data_env)
        if candidate.is_absolute() and candidate.exists():
            return candidate / "ddinter.db"
        return _REPO_ROOT / data_env.lstrip("/") / "ddinter.db"
    return DEFAULT_DB_PATH


def normalize_drug(name: str) -> str:
    """Lowercase, trim, collapse whitespace. No fuzzy matching, ever."""
    return _WS.sub(" ", str(name).strip().lower())


def _variants(name: str) -> list[str]:
    norm = normalize_drug(name)
    return sorted(_ALIASES.get(norm, {norm}))


def _sorted_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


class DDInterStore:
    """Indexed SQLite lookup over DDInter bulk pairs + curated overlay."""

    def __init__(self, db_path=None, curated_path=None):
        self.db_path = Path(db_path) if db_path else _default_db_path()
        if curated_path is not None:
            self.curated_path = Path(curated_path)
        else:
            sibling = self.db_path.parent / "curated_pairs.json"
            self.curated_path = sibling if sibling.exists() else DEFAULT_CURATED_PATH
        self._overlay: dict[tuple[str, str], dict] = {}
        self._load_overlay()
        self._conn: Optional[sqlite3.Connection] = None
        self._stats_cache: Optional[tuple[tuple, dict]] = None
        self.last_error: Optional[str] = None

    def _load_overlay(self) -> None:
        try:
            raw = json.loads(self.curated_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        entries = raw.get("pairs", []) if isinstance(raw, dict) else raw
        for entry in entries or []:
            a = normalize_drug(entry.get("drug_a", ""))
            b = normalize_drug(entry.get("drug_b", ""))
            if not a or not b or a == b:
                continue
            record = {
                "drug_a": _sorted_pair(a, b)[0],
                "drug_b": _sorted_pair(a, b)[1],
                "level": entry.get("level", "Unknown"),
                "source": OVERLAY_SOURCE,
                "mechanism": entry.get("mechanism"),
                "action": entry.get("action"),
                "citation_url": entry.get("citation_url"),
            }
            for va in _variants(a):
                for vb in _variants(b):
                    self._overlay[_sorted_pair(va, vb)] = record

    def _connect(self) -> Optional[sqlite3.Connection]:
        """Return the process-shared connection.

        Caller MUST hold ``_QUERY_LOCK``: closing/replacing a stale
        cached connection while another thread is mid-query on it is
        the same corruption class as concurrent execute() (P0-1).
        """
        if not self.db_path.exists():
            return None
        version = self._db_version()
        key = str(self.db_path)
        with _SHARED_LOCK:
            cached = _SHARED_CONNS.get(key)
            if cached is not None and cached[0] == version:
                self._conn = cached[1]
                return self._conn
            if cached is not None:
                try:
                    cached[1].close()
                except sqlite3.Error:
                    pass
            # as_uri() percent-encodes '?'/'#' in env-supplied paths so
            # they cannot smuggle extra sqlite URI parameters (P2-3).
            uri = self.db_path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            _SHARED_CONNS[key] = (version, conn)
            self._conn = conn
            return conn

    def close(self) -> None:
        # Connection is process-shared; dropping the instance ref is enough.
        self._conn = None

    def _overlay_lookup(self, a: str, b: str) -> Optional[dict]:
        for va in _variants(a):
            for vb in _variants(b):
                hit = self._overlay.get(_sorted_pair(va, vb))
                if hit is not None:
                    return dict(hit)
        return None

    def lookup(self, a: str, b: str) -> Optional[dict]:
        return self.lookup_many([(a, b)])[0]

    def lookup_many(self, pairs: Iterable[Sequence[str]]) -> list:
        pairs = [(str(a), str(b)) for a, b in pairs]
        results: list[Optional[dict]] = [None] * len(pairs)
        wanted: dict[tuple[str, str], list[int]] = {}
        for idx, (a, b) in enumerate(pairs):
            if normalize_drug(a) == normalize_drug(b):
                continue
            for va in _variants(a):
                for vb in _variants(b):
                    wanted.setdefault(_sorted_pair(va, vb), []).append(idx)
        if wanted:
            # P0-1: global lock across ALL instances sharing the
            # connection; execute+fetchall is one atomic unit.
            with _QUERY_LOCK:
                conn = self._connect()
                if conn is not None:
                    try:
                        names = sorted({n for pair in wanted for n in pair})
                        placeholders = ",".join("?" * len(names))
                        rows = conn.execute(
                            "SELECT drug_a, drug_b, level FROM pairs "
                            f"WHERE drug_a IN ({placeholders}) "
                            f"AND drug_b IN ({placeholders})",
                            names + names,
                        ).fetchall()
                        self.last_error = None
                        for row in rows:
                            for idx in wanted.get((row["drug_a"], row["drug_b"]), []):
                                if results[idx] is None:
                                    results[idx] = {
                                        "drug_a": row["drug_a"],
                                        "drug_b": row["drug_b"],
                                        "level": row["level"],
                                        "source": DDINTER_SOURCE,
                                    }
                    except sqlite3.Error as exc:
                        self.last_error = f"ddinter lookup failed: {type(exc).__name__}"
        for idx, (a, b) in enumerate(pairs):
            if results[idx] is None and normalize_drug(a) != normalize_drug(b):
                results[idx] = self._overlay_lookup(a, b)
        return results

    def _db_version(self) -> tuple:
        try:
            st = self.db_path.stat()
            return (str(self.db_path), st.st_mtime_ns, st.st_size)
        except OSError:
            return (str(self.db_path), None, None)

    def stats(self) -> dict:
        version = self._db_version() + (str(self.curated_path),)
        if self._stats_cache is not None and self._stats_cache[0] == version:
            return copy.deepcopy(self._stats_cache[1])
        with _SHARED_LOCK:
            shared = _SHARED_STATS.get(version)
        if shared is not None:
            self._stats_cache = (version, copy.deepcopy(shared))
            return copy.deepcopy(shared)
        result = {
            "rows": 0,
            "unique_pairs": 0,
            "levels": {},
            "provenance": [],
            "curated_overlay_pairs": len(
                {(r["drug_a"], r["drug_b"]) for r in self._overlay.values()}
            ),
            "db_path": str(self.db_path),
            "db_present": self.db_path.exists(),
            "db_error": None,
        }
        # P0-1: same global lock; the three stats queries are one
        # snapshot, never interleaved with another thread's cursor.
        with _QUERY_LOCK:
            conn = self._connect()
            if conn is not None:
                try:
                    result["unique_pairs"] = conn.execute(
                        "SELECT COUNT(*) FROM pairs"
                    ).fetchone()[0]
                    result["levels"] = {
                        row[0]: row[1]
                        for row in conn.execute(
                            "SELECT level, COUNT(*) FROM pairs GROUP BY level"
                        )
                    }
                    try:
                        prov = [
                            dict(row)
                            for row in conn.execute(
                                "SELECT source, url, atc_group, fetched_at, rows, "
                                "bytes, sha256, licence, notes FROM provenance "
                                "ORDER BY atc_group"
                            )
                        ]
                    except sqlite3.Error:
                        prov = []
                    result["provenance"] = prov
                    raw_rows = sum(p.get("rows") or 0 for p in prov)
                    result["rows"] = raw_rows if raw_rows else result["unique_pairs"]
                    self.last_error = None
                except sqlite3.Error as exc:
                    result["db_error"] = f"ddinter stats failed: {type(exc).__name__}"
                    self.last_error = result["db_error"]
        self._stats_cache = (version, copy.deepcopy(result))
        with _SHARED_LOCK:
            _SHARED_STATS[version] = copy.deepcopy(result)
        return result
