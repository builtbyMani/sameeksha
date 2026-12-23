"""Offline tests for src/faers/openfda_signals.py (Builder 4/6).

No network: transport is a fake session, build_signals runs against a
stub client with fabricated-but-consistent marginals. Expected values
below are hand-derived from the published formulas, not copied from
the implementation's output blindly:
- PRR/ROR example: a=20,b=80,c=10,d=890 ->
  PRR = (20/100)/(10/900) = 18.0; ROR = (20*890)/(80*10) = 22.25;
  Yates chi2 = 1000*(|17800-800|-500)^2/(100*900*30*970) = 103.9519.
- Omega example: f00=0.01, f10=0.02, f01=0.03 ->
  o00=0.010101, o10=0.020408, o01=0.030928;
  g11 = 1 - 1/(0.020408+0.030928-0.010101+1) = 0.039602;
  E111 = 3.9602 (n11.=100); Omega = log2(10.5/4.4602) = 1.2352.
"""
import math
from datetime import datetime, timedelta, timezone

import pytest

from src.faers.openfda_signals import (
    DEFAULT_LEGS,
    EXPOSURES,
    OpenFDAError,
    OpenFDATotalsClient,
    QueryResult,
    build_signals,
    cache_from_document,
    canonical_url,
    cells_from_marginals,
    contingency_from_marginals,
    drug_clause,
    event_clause,
    gamma_ppf,
    omega_from_cells,
    omega_from_marginals,
    prr_ror,
    unavailable_document,
)

CELLS = {"n111": 10, "n110": 90, "n101": 20, "n100": 980,
         "n011": 30, "n010": 970, "n001": 100, "n000": 9900}


# ---------------------------------------------------------------- PRR/ROR
def test_prr_ror_known_values():
    r = prr_ror(20, 80, 10, 890)
    assert r["prr"] == pytest.approx(18.0)
    assert r["ror"] == pytest.approx(22.25)
    assert r["chi2_yates"] == pytest.approx(103.95189003436425)
    assert r["evans_signal"] is True
    assert r["continuity_correction"] is False
    assert r["interpretable"] is True
    assert r["prr_ci_lower"] < r["prr"] < r["prr_ci_upper"]
    assert r["ror_ci_lower"] < r["ror"] < r["ror_ci_upper"]


def test_prr_ror_no_signal_when_rates_equal():
    # a/(a+b) == c/(c+d) == 0.1 -> PRR = ROR = 1, chi2 = 0 after Yates.
    r = prr_ror(10, 90, 100, 900)
    assert r["prr"] == pytest.approx(1.0)
    assert r["ror"] == pytest.approx(1.0)
    assert r["chi2_yates"] == pytest.approx(0.0)
    assert r["evans_signal"] is False


def test_a_zero_absurd_ror_is_null_and_flagged():
    # The old failure mode: a=0 with tiny b/c and huge d produced an
    # enormous "ROR" from the +0.5 correction alone.
    r = prr_ror(0, 0, 0, 1_000_000)
    assert r["prr"] == 0.0
    assert r["ror"] is None
    assert r["ror_ci_lower"] is None and r["ror_ci_upper"] is None
    assert r["ror_haldane_corrected"] > 1_000_000  # exposed only as corrected
    assert r["continuity_correction"] is True
    assert r["interpretable"] is False
    assert r["evans_signal"] is False


def test_zero_cell_with_cases_uses_flagged_correction():
    r = prr_ror(5, 0, 10, 1000)
    assert r["continuity_correction"] is True
    assert r["interpretable"] is True
    assert math.isfinite(r["prr"]) and math.isfinite(r["ror"])
    assert r["ror_haldane_corrected"] == pytest.approx(r["ror"])


def test_negative_cell_rejected():
    with pytest.raises(ValueError):
        prr_ror(-1, 10, 10, 10)


def test_contingency_from_marginals_and_inconsistency():
    assert contingency_from_marginals(1000, 100, 30, 20) == {
        "a": 20, "b": 80, "c": 10, "d": 890, "n": 1000}
    with pytest.raises(ValueError):
        contingency_from_marginals(100, 10, 10, 50)  # a > n_drug


# ------------------------------------------------------------------- Omega
def test_omega_known_values():
    r = omega_from_cells(CELLS)
    assert r["f11"] == pytest.approx(0.10)
    assert r["f10"] == pytest.approx(0.02)
    assert r["f01"] == pytest.approx(0.03)
    assert r["f00"] == pytest.approx(0.01)
    assert r["g11"] == pytest.approx(0.03960200020410254)
    assert r["expected_n111"] == pytest.approx(3.960200020410254)
    assert r["omega"] == pytest.approx(1.235209012636916)
    assert r["omega_025"] == pytest.approx(0.20506656672463575, abs=1e-9)
    assert r["omega_975"] == pytest.approx(1.9917799855084104, abs=1e-9)
    assert r["omega_signal"] is True
    assert r["n_total"] == 12100


def test_omega_g11_equals_f01_when_f10_zero():
    # PVomega worked-example identity: f10=0, f01>f00 -> g11 == f01.
    cells = {"n111": 10, "n110": 13, "n101": 0, "n100": 1000,
             "n011": 30, "n010": 970, "n001": 100, "n000": 9900}
    r = omega_from_cells(cells)
    assert r["g11"] == pytest.approx(r["f01"])
    assert r["expected_n111"] == pytest.approx(23 * 0.03)


def test_omega_zero_baseline_shrinkage():
    cells = {"n111": 7, "n110": 93, "n101": 0, "n100": 1000,
             "n011": 0, "n010": 1000, "n001": 0, "n000": 10000}
    r = omega_from_cells(cells)
    assert r["g11"] == 0.0 and r["expected_n111"] == 0.0
    assert r["omega"] == pytest.approx(math.log2(15.0))  # (7+.5)/(.5)


def test_omega_no_interaction_near_zero():
    # f11 set to the additive expectation g11=0.039602 of 10000 -> 396.
    cells = {"n111": 396, "n110": 9604, "n101": 20, "n100": 980,
             "n011": 30, "n010": 970, "n001": 100, "n000": 9900}
    r = omega_from_cells(cells)
    assert abs(r["omega"]) < 0.01
    assert r["omega_025"] < 0 < r["omega_975"]
    assert r["omega_signal"] is False


def test_omega_undefined_empty_stratum():
    cells = dict(CELLS, n101=0, n100=0)  # D1 never reported alone
    r = omega_from_cells(cells)
    assert r["omega"] is None and r["omega_025"] is None
    assert r["omega_signal"] is None
    assert "empty exposure stratum" in r["undefined_reason"]


def test_cells_from_marginals_roundtrip():
    n = sum(CELLS.values())
    marginals = dict(
        n_total=n,
        n1=CELLS["n111"] + CELLS["n110"] + CELLS["n101"] + CELLS["n100"],
        n2=CELLS["n111"] + CELLS["n110"] + CELLS["n011"] + CELLS["n010"],
        n_event=CELLS["n111"] + CELLS["n101"] + CELLS["n011"] + CELLS["n001"],
        n12=CELLS["n111"] + CELLS["n110"],
        n1_event=CELLS["n111"] + CELLS["n101"],
        n2_event=CELLS["n111"] + CELLS["n011"],
        n12_event=CELLS["n111"],
    )
    assert cells_from_marginals(**marginals) == CELLS
    r = omega_from_marginals(**marginals)
    assert r["omega"] == pytest.approx(1.235209012636916)
    assert r["marginals"]["n_total"] == n
    with pytest.raises(ValueError):
        cells_from_marginals(100, 10, 10, 10, 50, 5, 5, 5)


def test_gamma_ppf_matches_scipy():
    scipy_stats = pytest.importorskip("scipy.stats")
    for p, shape, rate in [(0.025, 10.5, 4.461), (0.975, 10.5, 4.461),
                           (0.025, 0.5, 0.5), (0.5, 3.0, 2.0)]:
        assert gamma_ppf(p, shape, rate) == pytest.approx(
            scipy_stats.gamma.ppf(p, a=shape, scale=1.0 / rate), rel=1e-9)


# ------------------------------------------------------------- query build
def test_clauses_parenthesize_or_and_use_exact_fields():
    nsaid = drug_clause("nsaid_class_proxy")
    assert nsaid.startswith("(") and nsaid.endswith(")")
    assert nsaid.count(" OR ") == len(EXPOSURES["nsaid_class_proxy"]["generic_names"]) - 1
    assert "generic_name.exact" in nsaid
    assert drug_clause("telmisartan") == 'patient.drug.openfda.generic_name.exact:"TELMISARTAN"'
    assert event_clause("Acute kidney injury") == \
        'patient.reaction.reactionmeddrapt.exact:"Acute kidney injury"'
    # Amiodarone salt variant must be present (generic AMIODARONE alone = 0).
    assert "AMIODARONE HYDROCHLORIDE" in drug_clause("amiodarone")


def test_canonical_url_is_totals_only_and_keyless():
    url = canonical_url('patient.drug.openfda.generic_name.exact:"ASPIRIN"')
    assert "limit=1" in url and "api_key" not in url
    assert canonical_url(None).endswith("?limit=1")


def test_default_legs_are_pairwise_with_named_pts():
    ids = [leg["id"] for leg in DEFAULT_LEGS]
    assert "triple_whammy_arb_leg" in ids and "triple_whammy_diuretic_leg" in ids
    assert "warfarin_aspirin_gi_haemorrhage" in ids
    for leg in DEFAULT_LEGS:
        assert leg["drug1"] in EXPOSURES and leg["drug2"] in EXPOSURES
        assert leg["event_pt"]  # named MedDRA PT, never a bare triad


# ------------------------------------------------------------------ client
class FakeResponse:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {}), timeout))
        return self.responses.pop(0)


def _ok(total, last_updated="2026-07-30"):
    return FakeResponse(200, {"meta": {"last_updated": last_updated,
                                       "results": {"skip": 0, "limit": 1, "total": total}}})


def test_client_404_means_zero():
    session = FakeSession([FakeResponse(404, {"error": {"code": "NOT_FOUND"}})])
    client = OpenFDATotalsClient(session=session, api_key=None, min_interval=0)
    result = client.total('patient.drug.openfda.generic_name.exact:"ACECLOFENAC"')
    assert result.total == 0 and result.status_code == 404
    assert session.calls[0][1]["limit"] == "1"


def test_client_retries_429_then_succeeds_and_never_stores_key():
    session = FakeSession([FakeResponse(429, {}, {"Retry-After": "0"}), _ok(42)])
    sleeps = []
    client = OpenFDATotalsClient(session=session, api_key="SECRET-KEY",
                                 min_interval=0, sleep=sleeps.append)
    result = client.total("some search")
    assert result.total == 42 and result.last_updated == "2026-07-30"
    assert session.calls[0][1]["api_key"] == "SECRET-KEY"  # sent...
    assert "SECRET-KEY" not in result.url                   # ...never stored
    assert "SECRET-KEY" not in str(client.cache)


def test_client_raises_after_exhausting_5xx():
    session = FakeSession([FakeResponse(503)] * 3)
    client = OpenFDATotalsClient(session=session, api_key=None, min_interval=0,
                                 max_retries=2, sleep=lambda s: None)
    with pytest.raises(OpenFDAError):
        client.total("x")


def test_client_malformed_response_raises():
    session = FakeSession([FakeResponse(200, {"meta": {}})])
    client = OpenFDATotalsClient(session=session, api_key=None, min_interval=0)
    with pytest.raises(OpenFDAError):
        client.total("x")


def test_client_cache_reuse():
    session = FakeSession([_ok(7)])
    client = OpenFDATotalsClient(session=session, api_key=None, min_interval=0)
    assert client.total("s").total == 7
    second = client.total("s")
    assert second.total == 7 and second.cached is True
    assert len(session.calls) == 1
    assert client.queries_made == 1 and client.queries_from_cache == 1


def test_cache_from_document_freshness():
    now = datetime.now(timezone.utc)
    doc = {"queries": {
        "a": {"search": "fresh", "total": 1, "url": "u",
              "fetched_at": now.isoformat(), "faers_last_updated": None, "status_code": 200},
        "b": {"search": "stale", "total": 2, "url": "u",
              "fetched_at": (now - timedelta(days=30)).isoformat(),
              "faers_last_updated": None, "status_code": 200},
    }}
    cache = cache_from_document(doc, max_age_days=7)
    assert set(cache) == {"fresh"}


# ------------------------------------------------------------ build (stub)
class StubClient:
    """Consistent fabricated marginals for one leg; no network."""

    def __init__(self, totals):
        self.totals = totals
        self.cache = {}
        self.queries_made = 0
        self.queries_from_cache = 0

    def total(self, search=None):
        total = self.totals[search or ""]
        result = QueryResult(search=search, total=total, url=canonical_url(search),
                             fetched_at="2026-12-23T00:00:00+00:00",
                             last_updated="2026-07-30", status_code=200)
        self.cache[search or ""] = result.to_dict()
        self.queries_made += 1
        return result


def test_build_signals_provenance_and_counts():
    from src.faers.openfda_signals import and_clause, field_clause, GENERIC_FIELD
    c1, c2 = drug_clause("telmisartan"), drug_clause("ibuprofen")
    ce = event_clause("Acute kidney injury")
    # Marginals consistent with CELLS (N=12100).
    totals = {
        "": 12100, c1: 1100, c2: 1100, ce: 160,
        and_clause(c1, c2): 100, and_clause(c1, ce): 30,
        and_clause(c2, ce): 40, and_clause(c1, c2, ce): 10,
        field_clause(GENERIC_FIELD, "ACECLOFENAC"): 0,
    }
    leg = {"id": "test_leg", "drug1": "telmisartan", "drug2": "ibuprofen",
           "event_pt": "Acute kidney injury", "context": "test"}
    probe = {"id": "ace", "field": GENERIC_FIELD, "term": "ACECLOFENAC", "context": "test"}
    doc = build_signals(StubClient(totals), legs=[leg], presence_probes=[probe])
    assert doc["status"] == "ok" and doc["faers_total_reports"] == 12100
    (built_leg,) = doc["omega_legs"]
    assert built_leg["cells"] == CELLS
    assert sum(built_leg["cells"].values()) == 12100
    assert built_leg["omega"] == pytest.approx(1.235209012636916)
    assert all("api_key" not in u for u in built_leg["query_urls"])
    assert built_leg["class_proxy_involved"] is False
    # Pairwise: telmisartan, ibuprofen, combined.
    assert len(doc["pairwise_signals"]) == 3
    for sig in doc["pairwise_signals"]:
        assert sig["a"] + sig["b"] + sig["c"] + sig["d"] == 12100
        assert sig["disclaimer"]
    assert doc["presence_measurements"][0]["total"] == 0
    assert doc["queries"]  # provenance cache embedded


def test_unavailable_document_has_no_numbers():
    doc = unavailable_document("network down")
    assert doc["status"] == "unavailable"
    assert doc["omega_legs"] == [] and doc["pairwise_signals"] == []
    assert doc["presence_measurements"] == []
