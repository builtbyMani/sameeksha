"""Build a REAL FAERS-backed signal database via the openFDA API.

Replaces the invented contingency tables in build_signal_db.py with genuine
2x2 counts pulled from FDA FAERS (openFDA drug/event API):

    a     = reports with drug combo AND adverse reaction
    a + b = reports with drug combo (any reaction)
    a + c = reports with adverse reaction (any drugs)
    N     = total FAERS reports in openFDA

PRR / ROR / chi2 / IC are then computed by DisproportionalityEngine exactly
as before -- only the inputs change from hand-typed to real.

Writes to data/faers_real.db (never touches data/faers.db) plus a
signal_provenance table recording query date, counts and the openFDA
corpus size, so any claim about "N FAERS reports" is auditable.

Usage:
    python3 scripts/build_real_signal_db.py
"""
import sys
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from src.faers.bulk_loader import FAERSDatabase
from src.faers.client import OpenFDAClient
from src.analysis.disproportionality import DisproportionalityEngine
from src.normalization.rxnorm import normalize_drug_name

# Same 16 benchmark combos/events as build_signal_db.py; only the
# drug_combo + adverse_event + severity_tier fields are used. The a/b/c/d
# counts in that file are IGNORED here (they were hand-typed).
from scripts.build_signal_db import BENCHMARK_SIGNALS

REAL_DB_PATH = BASE_DIR / "data" / "faers_real.db"

PROVENANCE_SQL = """
CREATE TABLE IF NOT EXISTS signal_provenance (
    drug_combo TEXT,
    adverse_event TEXT,
    source TEXT,
    query_date TEXT,
    faers_total_reports INTEGER,
    combo_reports INTEGER,
    reaction_reports INTEGER,
    matched_pt_term TEXT,
    notes TEXT,
    PRIMARY KEY (drug_combo, adverse_event)
);
"""

# openFDA uses MedDRA preferred terms (British spelling). Map our event
# labels to the PT we will accept from the reaction distribution.
PT_ALIASES = {
    "gastrointestinal hemorrhage": {"gastrointestinal haemorrhage"},
    "rhabdomyolysis": {"rhabdomyolysis"},
    "pancytopenia": {"pancytopenia"},
    "myocardial infarction": {"myocardial infarction"},
    "acute kidney injury": {"acute kidney injury"},
    "torsades de pointes": {"torsade de pointes", "torsades de pointes"},
}


def match_pt(event_label: str, distribution):
    """Find the MedDRA PT in an openFDA reaction distribution matching our event."""
    aliases = PT_ALIASES.get(event_label.lower(), {event_label.lower()})
    for row in distribution:
        term = (row.get("term") or "").lower()
        if term in aliases:
            return row.get("term"), int(row.get("count") or 0)
    return None, 0


def main():
    client = OpenFDAClient()
    engine = DisproportionalityEngine()

    if REAL_DB_PATH.exists():
        REAL_DB_PATH.unlink()
    db = FAERSDatabase(REAL_DB_PATH)
    with db.get_connection() as conn:
        conn.executescript(PROVENANCE_SQL)
        conn.commit()

    # Total FAERS corpus size (the N for every 2x2 table)
    total = client.query(search_query="", limit=1)
    N = int(total.get("meta", {}).get("results", {}).get("total") or 0)
    print(f"openFDA FAERS corpus: {N:,} reports")
    assert N > 1_000_000, f"FAERS total looks wrong: {N}"

    today = date.today().isoformat()
    inserted = 0
    combo_reports_total = 0

    for entry in BENCHMARK_SIGNALS:
        combo = entry["drug_combo"]
        event = entry["adverse_event"]
        norm = [normalize_drug_name(d)["normalized"].upper() for d in combo]
        and_q = " AND ".join(f'patient.drug.medicinalproduct:"{d}"' for d in norm)

        # a + b: reports mentioning the full combo
        combo_resp = client.query(search_query=and_q, limit=1)
        combo_reports = int(combo_resp.get("meta", {}).get("results", {}).get("total") or 0)

        # reaction distribution within the combo -> a + matched PT
        dist_resp = client.query(
            search_query=and_q,
            count_field="patient.reaction.reactionmeddrapt.exact",
            limit=100,
        )
        pt_term, a = match_pt(event, dist_resp.get("results", []))

        # a + c: reports with the reaction across all drugs
        if pt_term:
            reac_resp = client.query(
                search_query=f'patient.reaction.reactionmeddrapt:"{pt_term}"', limit=1
            )
            reaction_reports = int(reac_resp.get("meta", {}).get("results", {}).get("total") or 0)
        else:
            reaction_reports = 0

        b = max(0, combo_reports - a)
        c = max(0, reaction_reports - a)
        d = max(0, N - a - b - c)

        stats_res = engine.compute_stats(a=a, b=b, c=c, d=d)

        # Severity tier follows the EVIDENCE, not the prior belief: keep the
        # clinically reasoned per-combo tier only when the real data actually
        # supports a signal (Evans' criteria). A CRITICAL badge on zero cases
        # would be the same fabrication we are removing. The original clinical
        # tier is preserved in the provenance notes.
        if stats_res.evans_signal:
            tier_str = entry.get("severity_tier") or "MODERATE"
            tier_note = None
        else:
            tier_str = "LOW"
            tier_note = f"no FAERS signal (a={a}); clinical tier was {entry.get('severity_tier')}"

        db.insert_signal(
            {
                "drug_combo": combo,
                "adverse_event": event,
                "case_count": a,
                "prr": stats_res.prr,
                "prr_ci_lower": stats_res.prr_ci_lower,
                "prr_ci_upper": stats_res.prr_ci_upper,
                "ror": stats_res.ror,
                "chi_squared": stats_res.chi_squared,
                "ic": stats_res.ic,
                "severity_tier": tier_str,
                "signal_strength": stats_res.signal_strength,
            }
        )

        combo_key = "|".join(sorted([normalize_drug_name(x)["normalized"] for x in combo]))
        notes = []
        if a < 3:
            notes.append(f"low case count (a={a}); below Evans N>=3")
        if not pt_term:
            notes.append("no MedDRA PT match in combo reaction distribution")
        if tier_note:
            notes.append(tier_note)
        with db.get_connection() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO signal_provenance
                   (drug_combo, adverse_event, source, query_date, faers_total_reports,
                    combo_reports, reaction_reports, matched_pt_term, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    combo_key,
                    event.lower().strip(),
                    "openFDA drug/event API (api.fda.gov)",
                    today,
                    N,
                    combo_reports,
                    reaction_reports,
                    pt_term,
                    "; ".join(notes),
                ),
            )
            conn.commit()

        combo_reports_total += combo_reports
        inserted += 1
        print(
            f"[{inserted:2d}/16] {'+'.join(combo):45s} -> {event[:28]:28s} "
            f"a={a:5d} PRR={stats_res.prr:7.2f} chi2={stats_res.chi_squared:9.1f} "
            f"{stats_res.signal_strength:8s} {tier_str}"
        )

    print(f"\nInserted {inserted} real-data signals into {REAL_DB_PATH}")
    print(f"FAERS corpus: {N:,} reports | combo reports touched: {combo_reports_total:,}")
    print("Provenance recorded in signal_provenance table.")


if __name__ == "__main__":
    main()
