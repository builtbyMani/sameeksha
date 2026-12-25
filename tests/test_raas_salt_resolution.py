"""RAAS salt resolution: olmesartan / valsartan (ARB) and perindopril
(ACE inhibitor) must resolve as known salts, not unknown_drug UNASSESSED.

WP1 probe gap: these three were absent from KNOWN_SALTS while their
siblings (telmisartan/losartan, ramipril/enalapril/lisinopril) resolved.
Entries copy the sibling class list exactly; only name/ATC differ.
Salt-level only: no brand mappings are added here (Olmesar/Olmat/Valzaar/
Coversyl/Perigard are not in the engine brand map).

A fake empty DDInter store isolates resolution/lab logic from the real
DB on disk, matching tests/test_engine_v2.py.
"""
import pytest

from src.engine import evaluate_regimen
from src.normalization.fdc import KNOWN_SALTS

RAMESH = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS_62 = {"egfr": 62, "potassium": 4.2, "age": 68}


class FakeStore:
    def lookup(self, a, b):
        return None

    def lookup_many(self, pairs):
        return [None] * len(pairs)

    def stats(self):
        return {"rows": 0, "unique_pairs": 0}


EMPTY = FakeStore()

# (salt, atc, raas class, sibling whose class list must be copied exactly)
RAAS_SALTS = [
    ("olmesartan", "C09CA08", "arb", "telmisartan"),
    ("valsartan", "C09CA03", "arb", "losartan"),
    ("perindopril", "C09AA04", "ace_inhibitor", "ramipril"),
]


@pytest.mark.parametrize("salt,atc,raas_class,sibling", RAAS_SALTS)
def test_raas_salt_resolves_with_sibling_classes(salt, atc, raas_class,
                                                 sibling):
    assert KNOWN_SALTS[salt] == {
        "atc": atc, "classes": KNOWN_SALTS[sibling]["classes"]}
    r = evaluate_regimen([salt], [], LABS_62, ddinter_store=EMPTY)
    assert r["unassessed"] == []
    assert [s["inn"] for s in r["salts"]] == [salt]
    resolved = r["salts"][0]
    assert resolved["atc"] == atc
    assert raas_class in resolved["classes"]
    assert "antihypertensive" in resolved["classes"]
    assert resolved["classes_assessed"] is True


@pytest.mark.parametrize("salt,atc,raas_class,sibling", RAAS_SALTS)
def test_raas_salt_potassium_lab_alert(salt, atc, raas_class, sibling):
    # K+ 5.3: moderate hyperkalaemia lab alert with RAAS context named.
    r = evaluate_regimen([salt], [], {"egfr": 62, "potassium": 5.3},
                         ddinter_store=EMPTY)
    assert len(r["lab_alerts"]) == 1
    alert = r["lab_alerts"][0]
    assert alert["level"] == "moderate"
    assert alert["title"] == "Potassium above 5.0 on RAAS-active therapy"
    assert alert["salts"] == [salt]
    # K+ 4.2: no lab alert.
    r = evaluate_regimen([salt], [], {"egfr": 62, "potassium": 4.2},
                         ddinter_store=EMPTY)
    assert r["lab_alerts"] == []


def test_ramesh_golden_static_still_five():
    r = evaluate_regimen(RAMESH, [], LABS_62, ddinter_store=EMPTY)
    assert r["static_alert_count"] == 5
    assert r["static_alert_count"] == len(r["static_alerts"])
