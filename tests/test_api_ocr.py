"""Strip-scan OCR API tests (OCR builder 4/4, Manikanta scope).

Flow tests monkeypatch the two parallel-builder seams
(``src.api_ocr._extract_text`` / ``_match_medicines``) so they are
deterministic regardless of OCR model state, and run the REAL
``src.engine.evaluate_regimen`` for the clinical assertions. A separate
end-to-end test uses the real OCR engine + matcher on a synthetic PIL
strip image and is skipped (not faked) until those modules land.
"""
import importlib
import io
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

import src.api_ocr as api_ocr
from src.api_v2 import install_validation_handler, router

BASELINE = ["Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]
LABS = {"egfr": 62, "potassium": 4.2, "age": 68}
ZERODOL = {"brand": "Zerodol-P", "salts": ["aceclofenac", "paracetamol"],
           "score": 0.97, "tier": "auto_accept"}


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    return TestClient(app)


def strip_image(lines=("ZERODOL-P", "Aceclofenac 100mg + Paracetamol 325mg",
                       "10 Tablets")) -> bytes:
    """Synthetic medicine-strip image (no real product photo)."""
    img = Image.new("RGB", (1200, 420), "white")
    draw = ImageDraw.Draw(img)
    try:
        big = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 110)
        small = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 52)
    except OSError:  # pragma: no cover - font path differs by host
        big = small = ImageFont.load_default()
    draw.rectangle([10, 10, 1190, 410], outline="black", width=4)
    draw.text((60, 50), lines[0], fill="black", font=big)
    if len(lines) > 1:
        draw.text((60, 210), lines[1], fill="black", font=small)
    if len(lines) > 2:
        draw.text((60, 300), lines[2], fill="black", font=small)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def scan(client, image=None, **fields):
    data = {k: (v if isinstance(v, str) else json.dumps(v))
            for k, v in fields.items()}
    return client.post(
        "/api/v1/demo/scan-strip",
        files={"file": ("strip.png", image or strip_image(), "image/png")},
        data=data)


def fake_pipeline(monkeypatch, match_result, lines=None):
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"lines": lines or [
            {"text": "ZERODOL-P", "confidence": 0.98},
            {"text": "Aceclofenac 100mg + Paracetamol 325mg",
             "confidence": 0.95}],
            "full_text": "ZERODOL-P\nAceclofenac 100mg + Paracetamol 325mg",
            "engine": "fake-ocr-for-tests"})
    monkeypatch.setattr(api_ocr, "_match_medicines",
                        lambda ocr_lines: match_result)


def major_cards(evaluation):
    return [c for c in evaluation["grouped_cards"]
            if str(c.get("severity", "")).lower() == "major"]


# --------------------------------------------------------------------------
# Happy path: auto-accept -> real engine evaluation vs Ramesh baseline
# --------------------------------------------------------------------------
def test_auto_accept_zerodol_evaluates_two_major_cards(client, monkeypatch):
    fake_pipeline(monkeypatch, {"candidates": [dict(ZERODOL)],
                                "status": "auto_accept",
                                "requires_confirmation": False})
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "EVALUATED"
    assert body["requires_confirmation"] is False
    assert body["matched"]["brand"] == "Zerodol-P"
    assert body["matched"]["confirmed_by"] == "auto_accept"
    assert body["ocr"]["lines"][0]["text"] == "ZERODOL-P"
    assert body["ocr"]["lines"][0]["confidence"] == 0.98
    assert body["candidates"][0]["tier"] == "auto_accept"
    assert body["candidate_count"] == 1
    evaluation = body["evaluation"]
    assert evaluation is not None
    assert len(major_cards(evaluation)) == 2  # Triple Whammy + GI bleed
    assert body["counts_are_computed"] is True
    assert body["provenance"]["external_calls"] == "none"
    assert body["provenance"]["image_persisted"] is False
    assert body["provenance"]["elapsed_ms"] >= 0
    assert body["disclaimer"]


def test_unknown_brand_falls_back_to_matcher_salts(client, monkeypatch):
    # Lexicon brand the engine seed map does not know: salts must carry
    # the evaluation instead of a silent UNMAPPED dead-end.
    candidate = {"brand": "ZerodolP-GenericX",
                 "salts": ["aceclofenac", "paracetamol"],
                 "score": 0.96, "tier": "auto_accept"}
    fake_pipeline(monkeypatch, {"candidates": [candidate],
                                "status": "auto_accept",
                                "requires_confirmation": False})
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "EVALUATED"
    assert body["provenance"]["addition_mode"] == "salts"
    assert len(major_cards(body["evaluation"])) == 2


# --------------------------------------------------------------------------
# Verify tier: candidates only, NO evaluation until human confirms
# --------------------------------------------------------------------------
def test_verify_tier_no_evaluation_then_confirm_evaluates(client, monkeypatch):
    candidate = dict(ZERODOL, score=0.81, tier="verify")
    fake_pipeline(monkeypatch, {"candidates": [candidate],
                                "status": "verify",
                                "requires_confirmation": True})
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "REQUIRES_CONFIRMATION"
    assert body["requires_confirmation"] is True
    assert body["evaluation"] is None
    assert body["matched"] is None
    assert body["candidates"][0]["brand"] == "Zerodol-P"

    res = scan(client, baseline=BASELINE, labs=LABS,
               confirm_brand="zerodol-p")  # case-insensitive confirm
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "EVALUATED"
    assert body["matched"]["confirmed_by"] == "clinician_confirm_brand"
    assert len(major_cards(body["evaluation"])) == 2


def test_confirm_brand_mismatch_never_evaluates(client, monkeypatch):
    fake_pipeline(monkeypatch, {"candidates": [dict(ZERODOL)],
                                "status": "auto_accept",
                                "requires_confirmation": False})
    res = scan(client, baseline=BASELINE, labs=LABS,
               confirm_brand="Combiflam")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "REQUIRES_CONFIRMATION"
    assert body["requires_confirmation"] is True
    assert body["evaluation"] is None


# --------------------------------------------------------------------------
# Unassessed / unavailable: honest, never fabricated, never silent-safe
# --------------------------------------------------------------------------
def test_unknown_strip_unassessed_no_evaluation(client, monkeypatch):
    fake_pipeline(monkeypatch, {"candidates": [], "status": "unassessed",
                                "requires_confirmation": False},
                  lines=[{"text": "XYZZY HERBAL TONIC", "confidence": 0.9}])
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "UNASSESSED"
    assert "UNASSESSED" in body["banner"]
    assert body["evaluation"] is None
    assert body["candidates"] == []
    blob = json.dumps(body).lower()
    assert "compatible" not in blob and "safe" not in blob.replace(
        "not evidence of safety", "").replace("medication-safety", "")


def test_ocr_unavailable_is_honest_503(client, monkeypatch):
    def boom(data):
        raise api_ocr._OcrUnavailable("src.ocr.engine unavailable (test)")
    monkeypatch.setattr(api_ocr, "_extract_text", boom)
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 503, res.text
    body = res.json()
    assert body["status"] == "OCR_UNAVAILABLE"
    assert body["evaluation"] is None
    assert "UNASSESSED" in body["banner"]
    assert body["disclaimer"]


def test_scan_health_honest_shape(client):
    res = client.get("/api/v1/demo/scan-health")
    assert res.status_code == 200, res.text
    body = res.json()
    assert isinstance(body["ocr_available"], bool)
    assert isinstance(body["lexicon_loaded"], bool)
    # Count is a real int or null — never an invented number.
    assert body["lexicon_count"] is None or (
        isinstance(body["lexicon_count"], int) and body["lexicon_count"] >= 0)
    if not body["lexicon_loaded"]:
        assert body["lexicon_count"] is None
    assert body["external_calls"] == "none"
    assert body["disclaimer"]


# --------------------------------------------------------------------------
# Input validation: corrupt / oversized / malformed fields, no echo
# --------------------------------------------------------------------------
def test_corrupt_file_422(client):
    res = scan(client, image=b"this is not an image at all")
    assert res.status_code == 422, res.text
    assert res.json()["evaluation"] is None
    # PNG magic bytes but undecodable body.
    res = scan(client, image=b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    assert res.status_code == 422, res.text


def test_oversized_image_413(client):
    big = strip_image() + b"\x00" * (api_ocr.MAX_IMAGE_BYTES + 1)
    res = scan(client, image=big)
    assert res.status_code == 413, res.text


def test_malformed_baseline_422_without_echo(client, monkeypatch):
    fake_pipeline(monkeypatch, {"candidates": [dict(ZERODOL)],
                                "status": "auto_accept",
                                "requires_confirmation": False})
    secret = "PatientSecretName123"
    res = scan(client, baseline=f'["{secret}", 42]', labs=LABS)
    assert res.status_code == 422, res.text
    assert secret not in res.text
    res = scan(client, baseline=BASELINE, labs='{"egfr": {"nested": 1}}')
    assert res.status_code == 422, res.text


# --------------------------------------------------------------------------
# Real end-to-end: synthetic strip -> real OCR -> real matcher -> engine.
# Skipped (never faked) until the parallel OCR modules land.
# --------------------------------------------------------------------------
def _real_ocr_available() -> bool:
    try:
        engine = importlib.import_module("src.ocr.engine")
        matcher = importlib.import_module("src.ocr.matcher")
    except Exception:
        return False
    return callable(getattr(engine, "extract_text", None)) and \
        callable(getattr(matcher, "match_medicines", None))


@pytest.mark.skipif(not _real_ocr_available(),
                    reason="src.ocr engine/matcher not landed yet")
def test_real_ocr_zerodol_strip_end_to_end(client):
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ocr"]["lines"], "real OCR read no lines from synthetic strip"
    assert body["candidates"], f"no candidates matched: {body['ocr']}"
    if body["status"] == "REQUIRES_CONFIRMATION":
        assert body["evaluation"] is None
        top = body["candidates"][0]["brand"]
        res = scan(client, baseline=BASELINE, labs=LABS, confirm_brand=top)
        assert res.status_code == 200, res.text
        body = res.json()
    assert body["status"] == "EVALUATED", body
    assert "zerodol" in body["matched"]["brand"].lower()
    assert len(major_cards(body["evaluation"])) == 2


# --------------------------------------------------------------------------
# Audit-fix regressions (ocr-audit-01 P0-1/P0-2, ocr-audit-03 P0/P1)
# --------------------------------------------------------------------------
def test_allegra_m_salts_reach_engine_non_seed_brand(client, monkeypatch):
    # Lexicon brand absent from engine seed map: inn/salt_key + dose_mg
    # must pass through and truly evaluate (audit-01 P0-1).
    candidate = {"brand": "Allegra-M", "score": 100.0, "margin": 30.0,
                 "tier": "auto_accept", "source": "lexicon",
                 "matched_text": "Allegra-M",
                 "salts": [{"inn": "montelukast", "dose_mg": 10},
                           {"salt_key": "fexofenadine", "dose_mg": 120}]}
    fake_pipeline(monkeypatch, {"candidates": [candidate],
                                "status": "auto_accept",
                                "requires_confirmation": False,
                                "provenance": "lexicon_db",
                                "lexicon_size": 236658})
    res = scan(client, baseline=BASELINE, labs=LABS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "EVALUATED", body
    assert body["provenance"]["addition_mode"] == "salts"
    assert body["matched"]["salts"] == [
        {"inn": "montelukast", "dose_mg": 10.0},
        {"inn": "fexofenadine", "dose_mg": 120.0}]
    unknown = [u for u in body["evaluation"]["unassessed"]
               if u["type"] == "unknown_drug"]
    assert unknown == []
    resolved = json.dumps(body["evaluation"]["resolved_inputs"]).lower()
    assert "montelukast" in resolved and "fexofenadine" in resolved


def test_unknown_drug_result_is_unassessed_not_evaluated(client, monkeypatch):
    candidate = {"brand": "FakeBrandX", "score": 99.0, "margin": 40.0,
                 "tier": "auto_accept", "matched_text": "FakeBrandX",
                 "salts": [{"inn": "unknownium", "dose_mg": 5}]}
    fake_pipeline(monkeypatch, {"candidates": [candidate],
                                "status": "auto_accept",
                                "requires_confirmation": False})
    res = scan(client, baseline=BASELINE, labs=LABS)
    body = res.json()
    assert body["status"] == "UNASSESSED", body
    assert "UNASSESSED" in body["banner"]
    assert body["unchecked"] == ["FakeBrandX"]


def test_multi_mention_never_dropped_partial_confirm_blocked(
        client, monkeypatch):
    candidates = [
        {"brand": "Crocin Advance", "score": 100.0, "margin": 30.0,
         "tier": "auto_accept", "matched_text": "Crocin Advance",
         "salts": [{"inn": "paracetamol", "dose_mg": 500}]},
        {"brand": "Combiflam", "score": 100.0, "margin": 30.0,
         "tier": "auto_accept", "matched_text": "Combiflam",
         "salts": [{"inn": "ibuprofen", "dose_mg": 400},
                   {"inn": "paracetamol", "dose_mg": 325}]},
    ]
    fake_pipeline(monkeypatch, {"candidates": candidates,
                                "status": "auto_accept",
                                "requires_confirmation": False})
    body = scan(client, baseline=BASELINE, labs=LABS).json()
    assert body["status"] == "REQUIRES_CONFIRMATION"
    assert body["evaluation"] is None
    assert {m["brand"] for m in body["mentions"]} == {
        "Crocin Advance", "Combiflam"}
    # Partial confirmation must not evaluate/drop the other medicine.
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Crocin Advance").json()
    assert body["status"] == "REQUIRES_CONFIRMATION"
    assert body["evaluation"] is None
    confirmed = {m["brand"]: m["confirmed"] for m in body["mentions"]}
    assert confirmed == {"Crocin Advance": True, "Combiflam": False}
    # Full confirmed set evaluates both.
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Crocin Advance,Combiflam").json()
    assert body["status"] == "EVALUATED", body
    assert {m["brand"] for m in body["matched_all"]} == {
        "Crocin Advance", "Combiflam"}


def test_salt_candidate_confirm_rejected_when_brand_exists(
        client, monkeypatch):
    candidates = [
        {"brand": "Zerodol-P", "score": 88.0, "margin": 3.0,
         "tier": "verify", "matched_text": "Zerodol-P",
         "salts": [{"inn": "aceclofenac", "dose_mg": 100},
                   {"inn": "paracetamol", "dose_mg": 325}]},
        {"brand": "Paracetamol", "score": 100.0, "margin": 50.0,
         "tier": "auto_accept", "source": "salt_name",
         "matched_text": "Paracetamol 325mg",
         "salts": [{"inn": "paracetamol", "dose_mg": 325}]},
    ]
    fake_pipeline(monkeypatch, {"candidates": candidates,
                                "status": "verify",
                                "requires_confirmation": True})
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Paracetamol").json()
    assert body["status"] == "REQUIRES_CONFIRMATION"
    assert body["evaluation"] is None
    kinds = {c["brand"]: c["kind"] for c in body["candidates"]}
    assert kinds == {"Zerodol-P": "brand", "Paracetamol": "salt"}


def test_nan_and_string_labs_422_before_ocr(client, monkeypatch):
    calls = []
    monkeypatch.setattr(api_ocr, "_extract_text",
                        lambda data: calls.append(1) or {"lines": []})
    for labs in ('{"egfr": NaN}', '{"egfr": "62"}', '{"egfr": Infinity}'):
        res = scan(client, baseline=BASELINE, labs=labs)
        assert res.status_code == 422, res.text
    assert calls == []  # rejected before burning OCR


def test_response_caps_and_degraded_provenance(client, monkeypatch):
    candidates = [
        {"brand": f"Brand{i}", "score": 80.0, "margin": 1.0,
         "tier": "verify", "matched_text": f"Brand{i}",
         "salts": [{"inn": "paracetamol", "dose_mg": 500}]}
        for i in range(20)]
    lines = [{"text": f"line {i}", "confidence": 0.9} for i in range(300)]
    fake_pipeline(monkeypatch, {"candidates": candidates,
                                "status": "verify",
                                "requires_confirmation": True,
                                "provenance": "demo_seed_only",
                                "lexicon_size": 286}, lines=lines)
    body = scan(client, baseline=BASELINE, labs=LABS).json()
    assert len(body["ocr"]["lines"]) == api_ocr.MAX_OCR_LINES
    assert body["ocr"]["lines_truncated"] is True
    assert len(body["candidates"]) == api_ocr.MAX_CANDIDATES_OUT
    assert body["candidates_truncated"] is True
    assert body["provenance"]["matcher_provenance"] == "demo_seed_only"
    assert body["provenance"]["degraded"] is True
    assert "demo_seed_only" in body["provenance"]["degraded_label"]
    assert "temp spool" in body["provenance"]["image_persistence"]


def test_scan_health_cached_warming_degraded_ready(client, monkeypatch):
    import time as _time
    saved_state = dict(api_ocr._warm_state)
    saved_cache = dict(api_ocr._lexicon_cache)
    try:
        api_ocr._warm_state.update(
            status="warming", warmed=False, matcher_provenance=None,
            lexicon_size=None, elapsed_ms=None, detail=None)
        api_ocr._lexicon_cache.clear()
        started = _time.perf_counter()
        body = client.get("/api/v1/demo/scan-health").json()
        assert _time.perf_counter() - started < 0.5  # no per-call stats
        assert body["status"] == "warming"
        assert body["warmed"] is False
        api_ocr._warm_state.update(
            status="degraded", warmed=True,
            matcher_provenance="demo_seed_only", lexicon_size=286)
        body = client.get("/api/v1/demo/scan-health").json()
        assert body["status"] == "degraded"
        assert body["degraded"] is True
        api_ocr._warm_state.update(
            status="ready", matcher_provenance="lexicon_db",
            lexicon_size=236658)
        api_ocr._lexicon_cache.update(
            loaded=True, count=253973, source="cached-test")
        body = client.get("/api/v1/demo/scan-health").json()
        assert body["status"] == "ready"
        assert body["lexicon_count"] == 253973
    finally:
        api_ocr._warm_state.clear()
        api_ocr._warm_state.update(saved_state)
        api_ocr._lexicon_cache.clear()
        api_ocr._lexicon_cache.update(saved_cache)


def test_warmup_ocr_builds_state_with_fakes(monkeypatch):
    saved_state = dict(api_ocr._warm_state)
    try:
        api_ocr._warm_state.update(
            status="not_started", warmed=False, matcher_provenance=None,
            lexicon_size=None, elapsed_ms=None, detail=None)
        monkeypatch.setattr(
            api_ocr, "_load_callable",
            lambda m, a: ((lambda: {"warmed": True}), "fake.prewarm"))
        monkeypatch.setattr(
            api_ocr, "_match_medicines",
            lambda lines: {"provenance": "lexicon_db",
                           "lexicon_size": 236658})
        monkeypatch.setattr(
            api_ocr, "_compute_lexicon_info",
            lambda: api_ocr._lexicon_cache.update(
                loaded=True, count=253973, source="cached-test"))
        state = api_ocr.warmup_ocr()
        assert state["status"] == "ready"
        assert state["warmed"] is True
        assert state["lexicon_size"] == 236658
        assert api_ocr.warmup_ocr()["status"] == "ready"  # idempotent
    finally:
        api_ocr._warm_state.clear()
        api_ocr._warm_state.update(saved_state)


def test_health_not_blocked_during_scan(monkeypatch):
    """Real uvicorn, one worker: health must answer while a scan runs
    (sync handler in threadpool, audit-03 P0-2)."""
    import socket
    import threading
    import time as _time

    import httpx
    import uvicorn

    monkeypatch.setenv("SAMEEKSHA_OCR_WARMUP", "0")

    def slow_extract(data):
        _time.sleep(2.0)
        return {"lines": [{"text": "ZERODOL-P", "confidence": 0.98}],
                "engine": "slow-fake"}

    monkeypatch.setattr(api_ocr, "_extract_text", slow_extract)
    monkeypatch.setattr(api_ocr, "_match_medicines", lambda lines: {
        "candidates": [dict(ZERODOL, score=97.0, margin=30.0,
                            matched_text="Zerodol-P",
                            salts=[{"inn": "aceclofenac", "dose_mg": 100},
                                   {"inn": "paracetamol", "dose_mg": 325}])],
        "status": "auto_accept", "requires_confirmation": False})
    app = FastAPI()
    app.include_router(router)
    install_validation_handler(app)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            _time.sleep(0.05)
        result = {}

        def do_scan():
            with httpx.Client(timeout=30, trust_env=False) as http:
                result["res"] = http.post(
                    f"http://127.0.0.1:{port}/api/v1/demo/scan-strip",
                    files={"file": ("strip.png", strip_image(),
                                    "image/png")},
                    data={"baseline": json.dumps(BASELINE),
                          "labs": json.dumps(LABS)})

        scan_thread = threading.Thread(target=do_scan)
        scan_thread.start()
        _time.sleep(0.4)  # scan is inside slow OCR now
        started = _time.perf_counter()
        with httpx.Client(timeout=30, trust_env=False) as http:
            health = http.get(
                f"http://127.0.0.1:{port}/api/v1/demo/scan-health")
        health_s = _time.perf_counter() - started
        scan_thread.join(timeout=30)
        assert health.status_code == 200
        assert health_s < 1.0, f"health blocked {health_s:.2f}s during scan"
        assert result["res"].status_code == 200
        assert result["res"].json()["status"] == "EVALUATED"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_concurrent_cold_match_via_api_serialised():
    """Fresh process, 8 concurrent cold matches through the API seam:
    one index build, identical results, no 81s/1.7GB race."""
    import subprocess
    import sys
    import time as _time

    script = (
        "import threading, json\n"
        "from src.api_ocr import _match_medicines\n"
        "out=[]\n"
        "def run():\n"
        "    r=_match_medicines([{'text':'Zerodol-P'}])\n"
        "    out.append(r['candidates'][0]['brand'] if r['candidates'] else None)\n"
        "ts=[threading.Thread(target=run) for _ in range(8)]\n"
        "[t.start() for t in ts]; [t.join() for t in ts]\n"
        "print(json.dumps(out))\n")
    started = _time.perf_counter()
    proc = subprocess.run([sys.executable, "-c", script],
                          capture_output=True, text=True, timeout=120)
    wall = _time.perf_counter() - started
    assert proc.returncode == 0, proc.stderr[-2000:]
    tops = json.loads(proc.stdout.strip().splitlines()[-1])
    assert len(tops) == 8 and len(set(tops)) == 1 and tops[0]
    assert wall < 45, f"cold concurrent match took {wall:.1f}s"


def test_low_score_verify_noise_not_phantom_second_medicine(
        client, monkeypatch):
    candidates = [
        {"brand": "Zerodol-P", "score": 100.0, "margin": 5.9,
         "tier": "verify", "matched_text": "ZERODOL P",
         "salts": [{"inn": "aceclofenac", "dose_mg": 100},
                   {"inn": "paracetamol", "dose_mg": 325}]},
        {"brand": "Iso 20mg", "score": 83.3, "margin": 0.0,
         "tier": "verify", "matched_text": "1o0mg",
         "salts": [{"inn": "isoxsuprine", "dose_mg": 20}]},
    ]
    fake_pipeline(monkeypatch, {"candidates": candidates,
                                "status": "verify",
                                "requires_confirmation": True})
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Zerodol-P").json()
    assert body["status"] == "EVALUATED", body
    assert [m["brand"] for m in body["mentions"]] == ["Zerodol-P"]
    assert len(major_cards(body["evaluation"])) == 2


# --------------------------------------------------------------------------
# Final-fixer regressions (reaudit-01 P1-NEW-1, reaudit-02 P0/P1/P2)
# --------------------------------------------------------------------------
def test_match_seam_passes_ocr_confidences(monkeypatch):
    seen = {}

    def fake_match(payload):
        seen["payload"] = payload
        return {"candidates": [], "status": "unassessed"}

    monkeypatch.setattr(api_ocr, "_load_callable",
                        lambda m, a: (fake_match, "fake.match"))
    api_ocr._match_medicines([{"text": "Combiflam", "confidence": 0.40},
                              {"text": "Warfarin", "confidence": 0.95}])
    assert seen["payload"] == [
        {"text": "Combiflam", "confidence": 0.40},
        {"text": "Warfarin", "confidence": 0.95}]


@pytest.mark.parametrize("brand", ["Combiflam", "Crocin Advance", "Warfarin"])
def test_low_ocr_confidence_verify_via_api_real_matcher(
        client, monkeypatch, brand):
    # Real matcher, fake OCR extract at 0.40 confidence: the API seam
    # must not strip confidence and auto-evaluate (reaudit-02 P0).
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"lines": [{"text": brand, "confidence": 0.40}],
                      "full_text": brand, "engine": "fake-ocr"})
    body = scan(client, baseline=BASELINE, labs=LABS).json()
    assert body["status"] == "REQUIRES_CONFIRMATION", body
    assert body["requires_confirmation"] is True
    assert body["evaluation"] is None
    assert body["candidates"], body
    assert body["candidates"][0]["tier"] == "verify"
    assert "low_ocr_confidence" in body["candidates"][0]["flags"]


VOLINI = {"brand": "Volini Gel", "score": 100.0, "margin": 30.0,
          "tier": "verify", "matched_text": "Volini Gel",
          "systemic": False, "flags": ["topical_non_systemic"],
          "salts": [{"inn": "diclofenac", "dose_mg": 10}]}


def test_topical_only_never_evaluated_even_on_confirm(client, monkeypatch):
    fake_pipeline(monkeypatch, {"candidates": [dict(VOLINI)],
                                "status": "verify",
                                "requires_confirmation": True},
                  lines=[{"text": "Volini Gel", "confidence": 0.97}])
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Volini Gel").json()
    assert body["status"] == "TOPICAL_NOT_SYSTEMIC", body
    assert "TOPICAL_NOT_SYSTEMIC" in body["banner"]
    assert "not assessed for systemic" in body["banner"]
    assert body["evaluation"] is None
    assert body["matched"] is None and body["matched_all"] == []
    assert [t["brand"] for t in body["topical_not_assessed"]] == ["Volini Gel"]
    assert body["topical_not_assessed"][0]["systemic"] is False
    assert body["candidates"][0]["systemic"] is False
    assert body["mentions"][0]["systemic"] is False


def test_topical_auto_accept_still_not_evaluated(client, monkeypatch):
    # Flag alone (no systemic key) must also gate, even at auto tier.
    candidate = dict(VOLINI, tier="auto_accept")
    candidate.pop("systemic")
    fake_pipeline(monkeypatch, {"candidates": [candidate],
                                "status": "auto_accept",
                                "requires_confirmation": False},
                  lines=[{"text": "Volini Gel", "confidence": 0.97}])
    body = scan(client, baseline=BASELINE, labs=LABS).json()
    assert body["status"] == "TOPICAL_NOT_SYSTEMIC", body
    assert body["evaluation"] is None


def test_mixed_topical_and_systemic_evaluates_systemic_only(
        client, monkeypatch):
    combiflam = {"brand": "Combiflam", "score": 100.0, "margin": 30.0,
                 "tier": "verify", "matched_text": "Combiflam",
                 "systemic": True,
                 "salts": [{"inn": "ibuprofen", "dose_mg": 400},
                           {"inn": "paracetamol", "dose_mg": 325}]}
    fake_pipeline(monkeypatch,
                  {"candidates": [combiflam, dict(VOLINI)],
                   "status": "verify", "requires_confirmation": True},
                  lines=[{"text": "Combiflam", "confidence": 0.97},
                         {"text": "Volini Gel", "confidence": 0.97}])
    # Confirming only the systemic medicine is enough; the topical
    # mention is listed not-assessed, never fed to the engine.
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Combiflam").json()
    assert body["status"] == "EVALUATED", body
    assert [m["brand"] for m in body["matched_all"]] == ["Combiflam"]
    assert [t["brand"] for t in body["topical_not_assessed"]] == ["Volini Gel"]
    assert "topical" in body["detail"]
    assert len(major_cards(body["evaluation"])) == 2
    resolved = json.dumps(body["evaluation"]["resolved_inputs"]).lower()
    assert "diclofenac" not in resolved


def _reset_warm(monkeypatch=None):
    saved_state = dict(api_ocr._warm_state)
    saved_cache = dict(api_ocr._lexicon_cache)
    api_ocr._warm_state.update(
        status="not_started", warmed=False, matcher_provenance=None,
        lexicon_size=None, elapsed_ms=None, detail=None)
    return saved_state, saved_cache


def _restore_warm(saved):
    saved_state, saved_cache = saved
    api_ocr._warm_state.clear()
    api_ocr._warm_state.update(saved_state)
    api_ocr._lexicon_cache.clear()
    api_ocr._lexicon_cache.update(saved_cache)


def test_prewarm_failure_health_never_ready(client, monkeypatch):
    saved = _reset_warm()
    try:
        monkeypatch.setattr(
            api_ocr, "_load_callable",
            lambda m, a: ((lambda: {"warmed": False,
                                    "error": "boom-model-missing"}),
                          "fake.prewarm"))
        monkeypatch.setattr(
            api_ocr, "_match_medicines",
            lambda lines: {"provenance": "lexicon_db",
                           "lexicon_size": 236658})
        monkeypatch.setattr(
            api_ocr, "_compute_lexicon_info",
            lambda: api_ocr._lexicon_cache.update(
                loaded=True, count=253973, source="cached-test"))
        state = api_ocr.warmup_ocr()
        assert state["status"] == "unavailable"
        assert state["warmed"] is False
        assert "boom-model-missing" in state["detail"]
        body = client.get("/api/v1/demo/scan-health").json()
        assert body["status"] == "unavailable"
        assert body["status"] != "ready"
        assert body["warmed"] is False
        assert "boom-model-missing" in body["warmup_detail"]
    finally:
        _restore_warm(saved)


def test_warmup_disabled_health_honest_not_warming(client, monkeypatch):
    saved = _reset_warm()
    try:
        monkeypatch.setenv("SAMEEKSHA_OCR_WARMUP", "0")
        # Even before the startup hook runs, health is honest.
        body = client.get("/api/v1/demo/scan-health").json()
        assert body["warmup_status"] == "disabled"
        assert body["status"] == "degraded"
        assert body["warmed"] is False
        assert "SAMEEKSHA_OCR_WARMUP=0" in body["warmup_detail"]
        api_ocr.start_warmup_background()
        assert api_ocr._warm_state["status"] == "disabled"
        body = client.get("/api/v1/demo/scan-health").json()
        assert body["status"] == "degraded"
        assert body["warmup_status"] == "disabled"
    finally:
        _restore_warm(saved)


def test_concurrent_warmup_runs_once(monkeypatch):
    import threading
    import time as _time

    saved = _reset_warm()
    calls = {"prewarm": 0, "match": 0}
    try:
        def slow_prewarm():
            calls["prewarm"] += 1
            _time.sleep(0.3)
            return {"warmed": True}

        def fake_match(lines):
            calls["match"] += 1
            return {"provenance": "lexicon_db", "lexicon_size": 236658}

        monkeypatch.setattr(api_ocr, "_load_callable",
                            lambda m, a: (slow_prewarm, "fake.prewarm"))
        monkeypatch.setattr(api_ocr, "_match_medicines", fake_match)
        monkeypatch.setattr(
            api_ocr, "_compute_lexicon_info",
            lambda: api_ocr._lexicon_cache.update(
                loaded=True, count=253973, source="cached-test"))
        results = []
        threads = [threading.Thread(
            target=lambda: results.append(api_ocr.warmup_ocr()))
            for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert calls == {"prewarm": 1, "match": 1}
        assert len(results) == 4
        assert all(r["status"] == "ready" for r in results)
    finally:
        _restore_warm(saved)


# ----------------------------------------------------------------------
# Fix-07: topical composition-line inheritance (exact probe lines)
# ----------------------------------------------------------------------
VOLINI_PROBE_LINES = [{"text": "Volini Gel", "confidence": 0.97},
                      {"text": "Diclofenac Diethylamine 1.16%",
                       "confidence": 0.96}]
DICLO_SALT_SYSTEMIC = {"brand": "Diclofenac", "kind": "salt",
                       "score": 100.0, "margin": 40.0,
                       "tier": "auto_accept", "matched_text": "Diclofenac",
                       "systemic": True, "flags": [],
                       "salts": [{"inn": "diclofenac", "dose_mg": None}]}


def test_topical_composition_salt_not_evaluated_fake_matcher(
        client, monkeypatch):
    # Defence-in-depth: even if the matcher labels the composition
    # salt systemic/auto, the API must inherit topical context.
    fake_pipeline(monkeypatch,
                  {"candidates": [dict(VOLINI), dict(DICLO_SALT_SYSTEMIC)],
                   "status": "verify", "requires_confirmation": True},
                  lines=VOLINI_PROBE_LINES)
    body = scan(client, baseline=BASELINE, labs=LABS).json()
    assert body["status"] == "REQUIRES_CONFIRMATION", body
    assert body["evaluation"] is None
    diclo = next(c for c in body["candidates"]
                 if c["brand"] == "Diclofenac")
    assert diclo["systemic"] is False and diclo["tier"] == "verify"
    assert "topical_inherited_from_brand" in diclo["flags"]
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Volini Gel").json()
    assert body["status"] == "TOPICAL_NOT_SYSTEMIC", body
    assert body["evaluation"] is None and body["matched"] is None
    assert {t["brand"] for t in body["topical_not_assessed"]} == \
        {"Volini Gel", "Diclofenac"}


def test_topical_composition_probe_real_matcher(client, monkeypatch):
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"lines": VOLINI_PROBE_LINES,
                      "full_text": "Volini Gel\n"
                                   "Diclofenac Diethylamine 1.16%",
                      "engine": "fake-ocr"})
    body = scan(client, baseline=BASELINE, labs=LABS).json()
    assert body["status"] == "REQUIRES_CONFIRMATION", body
    assert body["evaluation"] is None
    diclo = next(c for c in body["candidates"]
                 if c["brand"] == "Diclofenac")
    assert diclo["systemic"] is False and diclo["tier"] == "verify"
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Volini Gel").json()
    assert body["status"] == "TOPICAL_NOT_SYSTEMIC", body
    assert body["evaluation"] is None
    assert "Diclofenac" in [t["brand"]
                            for t in body["topical_not_assessed"]]


def test_mixed_topical_composition_evaluates_systemic_only_real_matcher(
        client, monkeypatch):
    lines = [{"text": "Volini Gel", "confidence": 0.97},
             {"text": "Combiflam", "confidence": 0.97},
             {"text": "Diclofenac Diethylamine 1.16%",
              "confidence": 0.96}]
    monkeypatch.setattr(
        api_ocr, "_extract_text",
        lambda data: {"lines": lines,
                      "full_text": "\n".join(l["text"] for l in lines),
                      "engine": "fake-ocr"})
    body = scan(client, baseline=BASELINE, labs=LABS,
                confirm_brand="Combiflam").json()
    assert body["status"] == "EVALUATED", body
    assert [m["brand"] for m in body["matched_all"]] == ["Combiflam"]
    assert "Diclofenac" in [t["brand"]
                            for t in body["topical_not_assessed"]]
    resolved = json.dumps(body["evaluation"]["resolved_inputs"]).lower()
    assert "diclofenac" not in resolved


@pytest.mark.skipif(not _real_ocr_available(),
                    reason="src.ocr engine/matcher not landed yet")
def test_real_ocr_volini_gel_composition_image_e2e(client):
    image = strip_image(("VOLINI GEL", "Diclofenac Diethylamine 1.16%",
                         "For external use only"))
    body = scan(client, image=image, baseline=BASELINE, labs=LABS).json()
    assert body["status"] != "EVALUATED", body
    assert body["evaluation"] is None
    body = scan(client, image=image, baseline=BASELINE, labs=LABS,
                confirm_brand="Volini Gel").json()
    assert body["status"] == "TOPICAL_NOT_SYSTEMIC", body
    assert body["evaluation"] is None
    assert any("volini" in t["brand"].lower()
               for t in body["topical_not_assessed"])
