"""Avishkaar v2 demo API contract tests (Manikanta scope).

Assertions are written to pass with either the real engine
(src.engine.evaluate_regimen, parallel builder) or the clearly-badged
deterministic fallback — but never with fabricated statistics or a
silent-safe unknown drug.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_v2 import install_validation_handler, router

BASELINE = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    return TestClient(app)


def evaluate(client, **payload):
    res = client.post("/api/v1/demo/evaluate", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def components_ddinter(data):
    return data["components"]["ddinter"]


def blob(data) -> str:
    return json.dumps(data).lower()


def test_health_honest_components(client):
    for path in ("/health", "/api/v1/health"):
        res = client.get(path)
        assert res.status_code == 200
        data = res.json()
        assert data["status"] in ("healthy", "degraded")
        assert data["readiness"] in ("ready", "degraded")
        # Degraded evidence layer must not read healthy (audit-02 P1-7).
        assert (data["status"] == "healthy") == (data["readiness"] == "ready")
        # No absolute paths / full provenance on public health (P2).
        assert "path" not in components_ddinter(data)
        assert "provenance" not in components_ddinter(data)
        assert data["engine_version"]
        components = data["components"]
        assert "loaded" in components["engine"]
        assert "loaded" in components["ddinter"]
        assert "rows" in components["ddinter"]  # may be None; never invented
        if not components["ddinter"]["loaded"]:
            assert data["readiness"] == "degraded"
        assert data["disclaimer"]


def test_baseline_no_login_disclaimer_computed_counts(client):
    data = evaluate(client, case_id="ramesh_rao_68m", baseline=BASELINE,
                    labs={"egfr": 62, "age": 68})
    assert data["disclaimer"]
    assert data["source"] in ("backend_engine", "backend_fallback")
    if data["source"] == "backend_engine":
        assert data["counts_are_computed"] is True
        assert data["static_alert_count"] == len(data["static_alerts"])
    else:  # fallback: no numeric zero may be rendered
        assert data["counts_are_computed"] is False
        assert data["static_alert_count"] is None
    text = blob(data)
    for salt in ("telmisartan", "metformin", "glimepiride", "aspirin"):
        assert salt in text
    salt_names = blob(data["salts"])
    assert '"inn": "glibenclamide"' not in salt_names
    assert '"name": "glibenclamide"' not in salt_names
    assert "low_risk_compatible" not in text
    # No new-drug trigger and labs fine: no grouped/lab action cards.
    assert data["grouped_cards"] == []
    assert data["lab_alerts"] == []


def test_zerodol_trigger_grouped_cards(client):
    data = evaluate(client, baseline=BASELINE, additions=["Zerodol-P"],
                    labs={"egfr": 62, "age": 68})
    text = blob(data)
    assert "aceclofenac" in text and "paracetamol" in text
    assert data["grouped_cards"], data
    assert "triple whammy" in text
    assert "gi bleed" in text or "gastrointestinal" in text
    # Aceclofenac must not carry the ibuprofen cardioprotection-block
    # claim (an explicit negation of that claim is acceptable wording).
    assert "interfere with aspirin" not in text
    assert "cardioprotection-block claim is made for aceclofenac" not in text.replace(
        "no cardioprotection-block claim is made for aceclofenac", "")
    assert data["disclaimer"]


def test_combiflam_ibuprofen_cardioprotection_note(client):
    data = evaluate(client, baseline=BASELINE, additions=["Combiflam"],
                    labs={"egfr": 62, "age": 68})
    text = blob(data)
    assert "ibuprofen" in text
    assert data["grouped_cards"]
    if data["source"] == "backend_fallback":
        assert "antiplatelet" in text


def test_paracetamol_duplication(client):
    data = evaluate(client, baseline=BASELINE,
                    additions=["Zerodol-P", "Dolo-650"],
                    labs={"egfr": 62, "age": 68})
    text = blob(data)
    assert "paracetamol" in text
    assert data["duplication_alerts"] or "duplication" in text


def test_egfr_flip_zero_new_drugs(client):
    ok = evaluate(client, baseline=BASELINE, labs={"egfr": 62, "age": 68})
    low = evaluate(client, baseline=BASELINE, labs={"egfr": 26, "age": 68})
    assert ok["lab_alerts"] == []
    assert low["lab_alerts"] or low["grouped_cards"]
    text = blob(low)
    assert "metformin" in text
    assert "egfr" in text
    assert low["disclaimer"]


def test_fake_drug_unassessed_never_safe(client):
    data = evaluate(client, drugs=["FakeDrugX", "Telma-H"], labs={"age": 68})
    assert data["unassessed"], data
    assert "UNASSESSED" in json.dumps(data)
    assert data["status"] == "UNASSESSED"
    text = blob(data)
    assert "low_risk_compatible" not in text
    assert '"safe"' not in text


def test_no_auth_required_and_validation(client):
    # No Authorization header anywhere in this module: demo is public.
    res = client.post("/api/v1/demo/evaluate", json={"baseline": BASELINE})
    assert res.status_code == 200
    # Empty regimen, out-of-range lab, and PHI-shaped extra fields rejected.
    assert client.post("/api/v1/demo/evaluate", json={}).status_code == 422
    assert client.post("/api/v1/demo/evaluate",
                       json={"baseline": BASELINE, "labs": {"egfr": 999}}).status_code == 422
    assert client.post("/api/v1/demo/evaluate",
                       json={"baseline": BASELINE, "patient_name": "x"}).status_code == 422
    assert client.post("/api/v1/demo/evaluate",
                       json={"baseline": [""]}).status_code == 422


def test_inr_not_faked_for_ramesh(client):
    data = evaluate(client, baseline=BASELINE,
                    labs={"egfr": 62, "inr": 4.5, "age": 68})
    # No anticoagulant in baseline: no INR action card may be invented.
    assert "inr above" not in blob(data["lab_alerts"])


def test_main_app_mount():
    from src.api import app

    main_client = TestClient(app)
    health = main_client.get("/health")
    assert health.status_code == 200
    assert health.json()["components"]["ddinter"]["loaded"] in (True, False)
    assert main_client.get("/api/v1/health").json()["status"] in ("healthy", "degraded")
    res = main_client.post("/api/v1/demo/evaluate",
                           json={"baseline": BASELINE, "additions": ["Zerodol-P"],
                                 "labs": {"egfr": 62, "age": 68}})
    assert res.status_code == 200
    assert res.json()["disclaimer"]


def test_422_never_echoes_submitted_values(client):
    secret = "PHI-SECRET-VALUE-12345"
    res = client.post("/api/v1/demo/evaluate",
                      json={"baseline": BASELINE, "patient_name": secret})
    assert res.status_code == 422
    assert secret not in res.text
    assert "\"input\":" not in res.text
    res = client.post("/api/v1/demo/evaluate",
                      json={"baseline": BASELINE, "labs": {"egfr": 99999}})
    assert res.status_code == 422 and "99999" not in res.text


def test_case_id_synthetic_pattern(client):
    for bad in ("MRN-12345", "1234567890", "has space", "x" * 33, "a/b"):
        res = client.post("/api/v1/demo/evaluate",
                          json={"baseline": BASELINE, "case_id": bad})
        assert res.status_code == 422, bad
        assert bad not in res.text
    ok = evaluate(client, baseline=BASELINE, case_id="RAMESH-68M_01")
    assert ok["case_id"] == "RAMESH-68M_01"


def test_openfda_omega_wired_honestly(client):
    data = evaluate(client, baseline=BASELINE, additions=["Zerodol-P"],
                    labs={"egfr": 62, "age": 68})
    prov = data["provenance"]["openfda"]
    assert prov["loaded"] is True and prov["legs_attached"]
    legs = [p for c in data["grouped_cards"] for p in c.get("provenance", [])
            if isinstance(p, dict) and p.get("type") == "OPENFDA_OMEGA_LEG"]
    assert legs, data["grouped_cards"]
    for leg in legs:
        if leg["omega_signal"]:
            assert leg["omega_025"] > 0
            assert "corroboration only" in leg["interpretation"]
        else:
            # Negative Omega = non-signal, explicitly no Omega claim.
            assert leg["omega_025"] <= 0
            assert "NO Omega signal" in leg["interpretation"]
            assert "not evidence of safety" in leg["interpretation"]
    # GI-bleed aspirin+NSAID leg is a known non-signal and must say so.
    gi = [l for l in legs if l["leg_id"] == "aspirin_nsaid_gi_haemorrhage"]
    assert gi and gi[0]["omega_signal"] is False


def test_digoxin_amiodarone_negative_omega_not_claimed(client):
    data = evaluate(client, drugs=["Digoxin", "Amiodarone"], labs={"age": 68})
    legs = [p for c in data["grouped_cards"] for p in c.get("provenance", [])
            if isinstance(p, dict) and p.get("type") == "OPENFDA_OMEGA_LEG"]
    assert legs
    assert all(l["omega_signal"] is False for l in legs)
    assert all("NO Omega signal" in l["interpretation"] for l in legs)


def test_cors_allowlist_no_wildcard_credentials():
    from src.api import app as main_app
    main_client = TestClient(main_app)
    evil = main_client.options(
        "/api/v1/demo/evaluate",
        headers={"Origin": "https://evil.example",
                 "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "content-type"})
    assert evil.headers.get("access-control-allow-origin") != "https://evil.example"
    good = main_client.options(
        "/api/v1/demo/evaluate",
        headers={"Origin": "http://localhost:3000",
                 "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "content-type"})
    assert good.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_legacy_absent_db_503_and_demo_still_works(tmp_path, monkeypatch):
    import src.api as api_module
    absent = tmp_path / "faers.db"
    monkeypatch.setattr(api_module, "DB_PATH", absent)
    api_module._reset_legacy_cache()
    try:
        main_client = TestClient(api_module.app, raise_server_exceptions=False)
        res = main_client.post("/api/v1/simulate",
                               json={"drugs": ["Warfarin", "Aspirin"]})
        assert res.status_code == 503, res.text
        assert "LEGACY_FAERS_QUARANTINED" in res.text
        assert "UNASSESSED" in res.text
        # Importing/serving must not resurrect the invented DB file.
        assert not absent.exists()
        demo = main_client.post(
            "/api/v1/demo/evaluate",
            json={"baseline": BASELINE, "additions": ["Zerodol-P"],
                  "labs": {"egfr": 62, "age": 68}})
        assert demo.status_code == 200 and demo.json()["disclaimer"]
        assert main_client.get("/health").status_code == 200
    finally:
        api_module._reset_legacy_cache()


def test_legacy_present_db_responses_badged():
    from src.api import app as main_app
    main_client = TestClient(main_app)
    res = main_client.post("/api/v1/simulate",
                           json={"drugs": ["Warfarin", "Aspirin", "Ibuprofen"]})
    if res.status_code == 503:
        pytest.skip("legacy DB absent in this environment (quarantined)")
    assert res.status_code == 200
    data = res.json()
    assert data["legacy_quarantined"] is True
    assert "LEGACY QUARANTINED" in data["legacy_data_warning"]


def test_sandbox_graded_alert_never_masked_by_status(client):
    """reaudit-02 P1-2: metformin+lisinopril Moderate must surface as
    ACTION_REQUIRED, never NO_NEW_ALERTS_ASSESSED."""
    data = evaluate(client, drugs=["Metformin", "Lisinopril"],
                    labs={"egfr": 80, "age": 68})
    if data["source"] != "backend_engine":
        pytest.skip("real engine unavailable in this environment")
    assert data["static_alert_count"] >= 1, data
    assert data["status"] == "ACTION_REQUIRED", data
    assert data.get("overall_status") == "ACTION_REQUIRED"


def test_concurrent_engine_static_count_stable_10():
    """reaudit-02 P0-1 at engine level: 16 threads evaluating
    Ramesh+Zerodol-P must all return static_alert_count == 10."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from src.engine import evaluate_regimen

    labs = {"egfr": 62, "potassium": 4.2, "age": 68}
    sequential = evaluate_regimen(BASELINE, ["Zerodol-P"], labs)
    if not sequential.get("provenance", {}).get("ddinter_available"):
        pytest.skip("DDInter DB not built in this environment")
    assert sequential["static_alert_count"] == 10, sequential
    barrier = threading.Barrier(16)
    errors = []

    def worker(_):
        try:
            barrier.wait(timeout=10)
            return [evaluate_regimen(BASELINE, ["Zerodol-P"], labs)
                    ["static_alert_count"] for _ in range(5)]
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))
            return []

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = [c for batch in pool.map(worker, range(16)) for c in batch]
    assert errors == []
    assert len(results) == 80
    assert set(results) == {10}


def test_body_cap_and_total_name_cap(client):
    # 20 KB junk body: 413 from middleware before parsing (P1-3).
    res = client.post(
        "/api/v1/demo/evaluate",
        content=b'{"baseline":["Telma-H"],"junk":"' + b"x" * 20000 + b'"}',
        headers={"Content-Type": "application/json"})
    assert res.status_code == 413, res.text
    # Total-name cap: 13 + 12 = 25 > 24 even though each list is <= 20.
    res = client.post("/api/v1/demo/evaluate", json={
        "baseline": ["Telma-H"] * 13, "additions": ["Dolo-650"] * 12})
    assert res.status_code == 422, res.text


def test_degraded_badge_prominent_when_ddinter_unavailable(
        client, tmp_path, monkeypatch):
    """P1-5c: env-pointed absent DDInter DB -> top-level degraded flag,
    evidence_status and warning; engine honours SAMEEKSHA_DDINTER_DB."""
    monkeypatch.setenv("SAMEEKSHA_DDINTER_DB", str(tmp_path / "absent.db"))
    data = evaluate(client, baseline=BASELINE, additions=["Zerodol-P"],
                    labs={"egfr": 62, "age": 68})
    assert data["degraded"] is True, data
    assert data["evidence_status"] == "DEGRADED_DDINTER_UNAVAILABLE"
    assert "DEGRADED" in data["degraded_warning"]
    assert data["provenance"]["ddinter_available"] is False
    # Degraded must not mask the grouped action cards either.
    assert data["status"] == "ACTION_REQUIRED"


def _login_headers(main_client):
    res = main_client.post("/api/v1/auth/login", json={
        "username": "ramesh", "password": "ramesh1234"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_legacy_quarantine_never_persists_profile(tmp_path, monkeypatch):
    """P1-1: with legacy DB absent, extract/scan return 503 and write
    NOTHING to the patient store."""
    from pathlib import Path

    import src.api as api_module

    absent = tmp_path / "faers.db"
    monkeypatch.setattr(api_module, "DB_PATH", absent)
    api_module._reset_legacy_cache()
    patient_file = (Path(__file__).resolve().parent.parent
                    / "data" / "patients" / "PT_REAUDIT_FIX_999.json")
    assert not patient_file.exists()
    try:
        main_client = TestClient(api_module.app, raise_server_exceptions=False)
        headers = _login_headers(main_client)
        note = ("Patient Name: Quarantine Probe\n"
                "Patient ID: PT_REAUDIT_FIX_999\n"
                "Medications:\n- Warfarin 5 mg QD\n"
                "Symptoms:\nAdmitted for bleeding.")
        res = main_client.post("/api/v1/patients/extract-timeline",
                               data={"raw_text": note}, headers=headers)
        assert res.status_code == 503, res.text
        assert not patient_file.exists(), "quarantined route persisted PHI"
        res = main_client.post(
            "/api/v1/patients/PT_BLEED_001/scan-report",
            data={"raw_text": note}, headers=headers)
        assert res.status_code == 503, res.text
        res = main_client.post(
            "/api/v1/patients/PT_BLEED_001/scan-base64",
            json={"image_base64": "aGVsbG8="}, headers=headers)
        assert res.status_code == 503, res.text
        assert not absent.exists()
    finally:
        api_module._reset_legacy_cache()
        if patient_file.exists():
            patient_file.unlink()


def test_legacy_auth_flag_disables_legacy_keeps_v2(monkeypatch):
    """P1-4 deploy gate: flag off -> login/patients/simulate 503,
    health + v2 demo still 200."""
    import src.api as api_module

    monkeypatch.setattr(api_module, "ENABLE_LEGACY_DEMO_AUTH", False)
    main_client = TestClient(api_module.app, raise_server_exceptions=False)
    res = main_client.post("/api/v1/auth/login", json={
        "username": "ramesh", "password": "ramesh1234"})
    assert res.status_code == 503, res.text
    assert "LEGACY_DEMO_AUTH_DISABLED" in res.text
    assert main_client.get("/api/v1/patients").status_code == 503
    assert main_client.post("/api/v1/simulate", json={
        "drugs": ["Warfarin", "Aspirin"]}).status_code == 503
    assert main_client.get("/health").status_code == 200
    demo = main_client.post("/api/v1/demo/evaluate", json={
        "baseline": BASELINE, "additions": ["Zerodol-P"],
        "labs": {"egfr": 62, "age": 68}})
    assert demo.status_code == 200 and demo.json()["disclaimer"]


def test_login_rate_limit_after_repeated_failures():
    """P1-4: 10 failures for one (IP, username) -> 429. Unique username
    so no other test is poisoned; unknown user also exercises the
    dummy-PBKDF2 timing path."""
    from src.api import app as main_app

    main_client = TestClient(main_app, raise_server_exceptions=False)
    statuses = []
    for _ in range(11):
        res = main_client.post("/api/v1/auth/login", json={
            "username": "rate-limit-probe-user", "password": "wrongpass"})
        statuses.append(res.status_code)
    assert statuses[:10] == [401] * 10, statuses
    assert statuses[10] == 429, statuses


def test_legacy_payload_caps():
    """P1-3: simulate list cap + oversized upload body cap."""
    from src.api import app as main_app

    main_client = TestClient(main_app, raise_server_exceptions=False)
    res = main_client.post("/api/v1/simulate",
                           json={"drugs": ["Warfarin"] * 21})
    assert res.status_code == 422, res.text
    headers = _login_headers(main_client)
    res = main_client.post(
        "/api/v1/patients/extract-timeline",
        files={"file": ("big.txt", b"x" * 8_100_000, "text/plain")},
        headers=headers)
    assert res.status_code == 413, res.text[:200]
