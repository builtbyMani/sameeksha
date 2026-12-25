"""Offline tests for DDInterStore using a tiny fixture DB in tmp_path.

No network, no dependence on the real data/ddinter.db build.
"""
import json
import sqlite3

import pytest

from src.ddinter.store import DDInterStore, normalize_drug


@pytest.fixture()
def fixture_store(tmp_path):
    db = tmp_path / "ddinter.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE pairs(
            drug_a TEXT NOT NULL, drug_b TEXT NOT NULL,
            level TEXT NOT NULL, ddinter_id_a TEXT, ddinter_id_b TEXT,
            PRIMARY KEY(drug_a, drug_b));
        CREATE TABLE provenance(
            source TEXT, url TEXT, atc_group TEXT, fetched_at TEXT,
            rows INTEGER, bytes INTEGER, sha256 TEXT, licence TEXT,
            notes TEXT);
        """
    )
    conn.executemany(
        "INSERT INTO pairs VALUES (?,?,?,?,?)",
        [
            ("acetylsalicylic acid", "warfarin", "Major", "DD1", "DD2"),
            ("ibuprofen", "telmisartan", "Moderate", "DD3", "DD4"),
            ("metformin", "mysterydrug", "Unknown", "DD5", "DD6"),
        ],
    )
    conn.execute(
        "INSERT INTO provenance VALUES (?,?,?,?,?,?,?,?,?)",
        ("ddinter_bulk_csv", "https://example.invalid/x.csv", "B",
         "2026-12-23T00:00:00+00:00", 10, 1234, "abc",
         "CC BY-NC-SA 4.0", "fixture"),
    )
    conn.commit()
    conn.close()

    curated = tmp_path / "curated_pairs.json"
    curated.write_text(json.dumps({"pairs": [
        {
            "drug_a": "digoxin", "drug_b": "amiodarone", "level": "Major",
            "mechanism": "fixture mechanism",
            "action": "Clinician to consider fixture action.",
            "citation_url": "https://example.invalid/label",
        },
        {   # overlaps a DDInter row: DDInter must win
            "drug_a": "warfarin", "drug_b": "acetylsalicylic acid",
            "level": "Minor", "mechanism": "must not surface",
            "action": "Clinician to consider nothing.",
            "citation_url": "https://example.invalid/overlap",
        },
    ]}), encoding="utf-8")
    return DDInterStore(db_path=db, curated_path=curated)


def test_lookup_ddinter_sorted_and_case_insensitive(fixture_store):
    hit = fixture_store.lookup("Warfarin", "ACETYLSALICYLIC ACID")
    assert hit == {
        "drug_a": "acetylsalicylic acid", "drug_b": "warfarin",
        "level": "Major", "source": "ddinter",
    }


def test_lookup_alias_aspirin(fixture_store):
    hit = fixture_store.lookup("aspirin", "warfarin")
    assert hit["level"] == "Major" and hit["source"] == "ddinter"


def test_unknown_level_preserved_not_minor(fixture_store):
    hit = fixture_store.lookup("metformin", "mysterydrug")
    assert hit["level"] == "Unknown"


def test_absent_pair_is_none_not_safe(fixture_store):
    assert fixture_store.lookup("fakex", "telma-h") is None
    assert fixture_store.lookup("digoxin", "digoxin") is None


def test_overlay_fallback_badged(fixture_store):
    hit = fixture_store.lookup("amiodarone", "digoxin")
    assert hit["level"] == "Major"
    assert hit["source"] == "curated_overlay_clinician_review_pending"
    assert hit["citation_url"] == "https://example.invalid/label"


def test_ddinter_wins_over_overlay(fixture_store):
    hit = fixture_store.lookup("warfarin", "aspirin")
    assert hit["source"] == "ddinter" and hit["level"] == "Major"


def test_lookup_many_aligned(fixture_store):
    results = fixture_store.lookup_many([
        ("warfarin", "aspirin"), ("nope", "alsonope"),
        ("digoxin", "amiodarone"),
    ])
    assert [r["level"] if r else None for r in results] == [
        "Major", None, "Major"]


def test_stats_contract(fixture_store):
    stats = fixture_store.stats()
    assert stats["rows"] == 10
    assert stats["unique_pairs"] == 3
    assert stats["levels"] == {"Major": 1, "Moderate": 1, "Unknown": 1}
    assert stats["provenance"][0]["licence"] == "CC BY-NC-SA 4.0"
    assert stats["curated_overlay_pairs"] == 2


def test_missing_db_still_serves_overlay_and_stats(tmp_path):
    curated = tmp_path / "curated_pairs.json"
    curated.write_text(json.dumps({"pairs": [{
        "drug_a": "digoxin", "drug_b": "amiodarone", "level": "Major",
        "citation_url": "https://example.invalid/label",
    }]}), encoding="utf-8")
    store = DDInterStore(db_path=tmp_path / "missing.db",
                         curated_path=curated)
    assert store.lookup("digoxin", "amiodarone")["source"].startswith(
        "curated_overlay")
    assert store.lookup("warfarin", "aspirin") is None
    stats = store.stats()
    assert stats["unique_pairs"] == 0 and stats["db_present"] is False


def test_normalize():
    assert normalize_drug("  Acetylsalicylic   Acid ") == \
        "acetylsalicylic acid"


def _alias_fixture(tmp_path):
    db = tmp_path / "ddinter.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE pairs(drug_a TEXT, drug_b TEXT, level TEXT,"
        " PRIMARY KEY(drug_a, drug_b));"
        "CREATE TABLE provenance(source TEXT, url TEXT, atc_group TEXT,"
        " fetched_at TEXT, rows INTEGER, bytes INTEGER, sha256 TEXT,"
        " licence TEXT, notes TEXT);"
    )
    # Actual DDInter vocabulary (verified in built DB): lithium carbonate,
    # glyburide, cyclosporine, valproic acid.
    conn.executemany("INSERT INTO pairs VALUES (?,?,?)", [
        ("lithium carbonate", "thiazidex", "Major"),
        ("glyburide", "thiazidex", "Moderate"),
        ("cyclosporine", "thiazidex", "Major"),
        ("thiazidex", "valproic acid", "Moderate"),
    ])
    conn.commit(); conn.close()
    curated = tmp_path / "curated_pairs.json"
    curated.write_text('{"pairs": []}', encoding="utf-8")
    return DDInterStore(db_path=db, curated_path=curated)


def test_vocabulary_aliases(tmp_path):
    store = _alias_fixture(tmp_path)
    assert store.lookup("lithium", "thiazidex")["drug_a"] == "lithium carbonate"
    assert store.lookup("glibenclamide", "thiazidex")["drug_a"] == "glyburide"
    assert store.lookup("ciclosporin", "thiazidex")["drug_a"] == "cyclosporine"
    assert store.lookup("valproate", "thiazidex")["drug_b"] == "valproic acid"
    assert store.lookup("sodium valproate", "thiazidex")["level"] == "Moderate"


def test_stats_cached_across_instances(tmp_path):
    store = _alias_fixture(tmp_path)
    first = store.stats()
    # Mutating the returned dict must not poison the cache.
    first["unique_pairs"] = 999999
    fresh = DDInterStore(db_path=tmp_path / "ddinter.db",
                         curated_path=tmp_path / "curated_pairs.json")
    assert fresh.stats()["unique_pairs"] == 4
    assert store.stats()["unique_pairs"] == 4


def test_corrupt_db_surfaces_error(tmp_path):
    db = tmp_path / "ddinter.db"
    db.write_bytes(b"not a sqlite database at all" * 10)
    curated = tmp_path / "curated_pairs.json"
    curated.write_text('{"pairs": []}', encoding="utf-8")
    store = DDInterStore(db_path=db, curated_path=curated)
    assert store.lookup("warfarin", "aspirin") is None
    assert store.last_error is not None
    assert store.stats()["db_error"] is not None


def test_concurrent_lookups_and_stats_never_corrupt(fixture_store):
    """reaudit-02 P0-1 regression: 16 threads x 25 lookup+stats across
    fresh instances sharing one connection. Before the global query
    lock this produced bad rows + IndexError/TypeError."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    db_path = fixture_store.db_path
    curated_path = fixture_store.curated_path
    errors = []
    bad = []
    barrier = threading.Barrier(16)

    def worker(_):
        try:
            barrier.wait(timeout=10)
            for _ in range(25):
                store = DDInterStore(db_path=db_path,
                                     curated_path=curated_path)
                hit = store.lookup("warfarin", "aspirin")
                if hit != {"drug_a": "acetylsalicylic acid",
                           "drug_b": "warfarin", "level": "Major",
                           "source": "ddinter"}:
                    bad.append(hit)
                if store.lookup("digoxin", "amiodarone")["level"] != "Major":
                    bad.append("overlay")
                if store.lookup("fakex", "telma-h") is not None:
                    bad.append("absent-not-none")
                stats = store.stats()
                if stats["unique_pairs"] != 3 or stats["rows"] != 10:
                    bad.append(stats)
        except Exception as exc:  # noqa: BLE001 - collected and asserted
            errors.append(repr(exc))

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(worker, range(16)))
    assert errors == []
    assert bad == []


def test_default_path_honours_ddinter_env(tmp_path, monkeypatch):
    """Engine DDInterStore() must read the same DB health does (P1-5b)."""
    store = _alias_fixture(tmp_path)
    monkeypatch.setenv("SAMEEKSHA_DDINTER_DB", str(tmp_path / "ddinter.db"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    fresh = DDInterStore()
    assert fresh.db_path == tmp_path / "ddinter.db"
    assert fresh.lookup("lithium", "thiazidex")["level"] == "Major"
    assert store.lookup("lithium", "thiazidex")["level"] == "Major"


def test_default_path_honours_data_dir_env(tmp_path, monkeypatch):
    _alias_fixture(tmp_path)
    monkeypatch.delenv("SAMEEKSHA_DDINTER_DB", raising=False)
    monkeypatch.delenv("LADIP_DDINTER_DB", raising=False)  # legacy fallback
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fresh = DDInterStore()
    assert fresh.db_path == tmp_path / "ddinter.db"
    assert fresh.lookup("ciclosporin", "thiazidex")["level"] == "Major"


def test_build_script_offline_cache_miss_fails_without_download(tmp_path):
    """--offline on cache miss: honest nonzero exit, no DB created,
    no network attempt (P1-5d)."""
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    out = tmp_path / "ddinter.db"
    proc = subprocess.run(
        [sys.executable, str(repo / "scripts" / "build_ddinter_db.py"),
         "--offline", "--codes", "A",
         "--cache-dir", str(tmp_path / "empty-cache"),
         "--out", str(out)],
        capture_output=True, text=True, timeout=60, cwd=repo)
    assert proc.returncode != 0
    assert "offline" in (proc.stdout + proc.stderr).lower()
    assert "refusing to download" in (proc.stdout + proc.stderr)
    assert not out.exists()


def test_build_script_invalid_codes_leave_existing_db_untouched(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    out = tmp_path / "ddinter.db"
    out.write_bytes(b"sentinel-good-db")
    proc = subprocess.run(
        [sys.executable, str(repo / "scripts" / "build_ddinter_db.py"),
         "--offline", "--codes", "XYZ",
         "--cache-dir", str(tmp_path), "--out", str(out)],
        capture_output=True, text=True, timeout=60, cwd=repo)
    assert proc.returncode != 0
    assert out.read_bytes() == b"sentinel-good-db"
