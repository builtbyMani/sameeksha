"""openFDA FAERS API lookup (Level 1 signal layer) — mocked HTTP only.

Locks: signal-only label, failure -> unavailable (never safe, never
raise), cache hit avoids a second call, evaluate grade/counts unchanged.
"""
import requests
import pytest

from src.faers import api_lookup
from src.faers.api_lookup import SIGNAL_LABEL, faers_signal


@pytest.fixture(autouse=True)
def _clear():
    api_lookup.clear_cache()
    yield
    api_lookup.clear_cache()


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _ok_getter(url, params=None, timeout=None):
    if params and "count" in params:
        return _Resp(200, {"results": [
            {"term": "HAEMORRHAGE", "count": 42},
            {"term": "NAUSEA", "count": 10},
        ]})
    return _Resp(200, {"meta": {"results": {"total": 1234}},
                       "results": [{}]})


def test_ok_count_reactions_and_label():
    out = faers_signal("warfarin", "aspirin", getter=_ok_getter)
    assert out["status"] == "ok"
    assert out["pair_report_count"] == 1234
    assert out["top_reactions"][0] == {"term": "Haemorrhage", "count": 42}
    assert out["label"] == SIGNAL_LABEL
    assert "does not prove causation" in out["label"]
    assert "does not change the interaction grade" in out["label"]


def test_cache_hit_avoids_second_call():
    calls = {"n": 0}

    def getter(url, params=None, timeout=None):
        calls["n"] += 1
        return _ok_getter(url, params=params, timeout=timeout)

    faers_signal("aspirin", "warfarin", getter=getter)  # reversed order
    second = faers_signal("warfarin", "aspirin", getter=getter)
    assert second["cached"] is True
    assert calls["n"] == 2  # total + count from first lookup only


def test_timeout_is_unavailable_never_safe():
    def getter(url, params=None, timeout=None):
        raise requests.ReadTimeout("slow")

    out = faers_signal("warfarin", "aspirin", getter=getter)
    assert out["status"] == "unavailable"
    assert out["pair_report_count"] is None
    assert "not evidence of safety" in out["detail"]


def test_http_error_and_404():
    out = faers_signal("a-drug", "b-drug",
                       getter=lambda *a, **k: _Resp(500, {}))
    assert out["status"] == "unavailable"

    api_lookup.clear_cache()
    out = faers_signal("a-drug", "b-drug",
                       getter=lambda *a, **k: _Resp(404, {}))
    assert out["status"] == "ok" and out["pair_report_count"] == 0


def test_same_or_blank_drug_unavailable():
    assert faers_signal("aspirin", "aspirin")["status"] == "unavailable"
    assert faers_signal("", "aspirin")["status"] == "unavailable"


def test_endpoint_and_evaluate_grade_unchanged(monkeypatch):
    from fastapi.testclient import TestClient

    from src.api import app

    real = api_lookup.faers_signal
    monkeypatch.setattr(
        api_lookup, "faers_signal",
        lambda a, b: real(a, b, getter=_ok_getter))
    client = TestClient(app)
    r = client.get("/api/v1/demo/faers-signal",
                   params={"drug_a": "warfarin", "drug_b": "aspirin"})
    assert r.status_code == 200
    assert r.json()["faers_signal"]["pair_report_count"] == 1234

    # Golden path untouched by the signal layer.
    base = client.post("/api/v1/demo/evaluate", json={
        "case_id": "ramesh", "baseline": ["Telma-H", "Glycomet-GP 1", "Atorva 20",
        "Ecosprin 75"], "additions": [],
        "labs": {"egfr": 62, "potassium": 4.2, "age": 68}, "baseline_reviewed": True}).json()
    assert base["static_alert_count"] == 5
    added = client.post("/api/v1/demo/evaluate", json={
        "case_id": "ramesh", "baseline": ["Telma-H", "Glycomet-GP 1", "Atorva 20",
        "Ecosprin 75"],
        "additions": ["Zerodol-P"],
        "labs": {"egfr": 62, "potassium": 4.2, "age": 68},
        "baseline_reviewed": True}).json()
    assert added["static_alert_count"] == 10
    majors = [c for c in added["grouped_cards"]
              if c.get("severity") == "major"]
    assert len(majors) == 2
