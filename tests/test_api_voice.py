import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_voice import router
from src.voice import providers

app = FastAPI()
app.include_router(router)
client = TestClient(app, raise_server_exceptions=False)

REGIMEN = [
    {"brand": "Telma-H", "frequency_label": "once daily",
     "timing_slot": "morning", "with_food": "with or without food",
     "duration_label": "ongoing chronic"},
    {"brand": "Glycomet-GP 1", "frequency_label": None,
     "timing_slot": None, "with_food": None, "duration_label": None},
    {"brand": "Atorva 20"},
    {"brand": "Ecosprin 75"},
]
LABS = {"egfr": 62, "potassium": 4.2}


def query(transcript, scan=None, **kw):
    body = {"transcript": transcript, "language": "en-IN",
            "regimen": REGIMEN, "labs": LABS, **kw}
    if scan is not None:
        body["last_scan"] = scan
    return client.post("/api/v1/demo/voice-query", json=body)


def test_safety_major_recomputed_ignoring_client_cards():
    r = query("Is this scanned medicine safe for me?",
              {"status": "confirmed", "tier": "auto_accept",
               "brand": "Zerodol-P"},
              last_evaluation={"major_cards": []})
    assert r.status_code == 200
    j = r.json()
    assert j["intent"] == "CHECK_SCANNED_SAFETY"
    assert j["safety_gate"] == "MAJOR_CONFLICT"
    assert "Do not start" in j["spoken_text"]
    assert j["evaluation_source"] == "server_recomputed"


def test_client_fake_major_cannot_invent_warning():
    r = query("Is this safe?",
              {"status": "confirmed", "brand": "Atorva 20"},
              last_evaluation={"major_cards": [{"title": "fake"}]})
    assert r.json()["safety_gate"] != "MAJOR_CONFLICT"


def test_verify_gate_blocks():
    r = query("Is this safe?", {"status": "pending", "tier": "verify",
                                "brand": "Zerodol-P"})
    j = r.json()
    assert j["safety_gate"] == "VERIFY_REQUIRED"
    assert j["requires_screen_confirm"] is True


def test_topical_gate():
    r = query("Is this safe?", {"status": "confirmed", "brand": "Volini Gel",
                                "topical_gate": True})
    assert r.json()["safety_gate"] == "TOPICAL_NOT_SYSTEMIC"


def test_unassessed_unknown():
    r = query("Is this safe?", {"status": "confirmed", "brand": "FakeDrugX"})
    assert r.json()["safety_gate"] == "UNASSESSED"


def test_no_scan_and_list_and_schedule_null_and_out_of_scope():
    assert query("Is this safe?").json()["safety_gate"] == "NO_SCAN"
    j = query("What are my current medicines?").json()
    assert j["intent"] == "LIST_CURRENT_MEDS" and "Telma-H" in j["spoken_text"]
    j = query("When should I take Telma-H?").json()
    assert "once daily" in j["spoken_text"]
    # schedule is server-derived: client null fields cannot erase it
    j = query("How long should I take Glycomet-GP 1?").json()
    assert "once daily" in j["spoken_text"]
    j = query("Should I stop everything, I have chest pain?").json()
    assert j["intent"] == "OUT_OF_SCOPE_GUARD"


def test_phi_field_rejected_no_echo():
    r = client.post("/api/v1/demo/voice-query", json={
        "transcript": "list my medicines", "regimen": REGIMEN,
        "patient_name": "SecretPerson", "ward": "4B"})
    assert r.status_code == 422
    assert "SecretPerson" not in r.text


def test_tts_phi_pattern_rejected(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    r = client.post("/api/v1/demo/voice-tts",
                    json={"text": "Ramesh Rao in ward 4 take this"})
    assert r.status_code == 422 and "Ramesh" not in r.text


def test_no_key_503_fallbacks(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    r = client.post("/api/v1/demo/voice-tts", json={"text": "Hello"})
    assert r.status_code == 503
    assert r.json()["fallback"] == "browser_web_speech"
    wav = b"RIFF" + b"\x00" * 100
    r = client.post("/api/v1/demo/voice-stt",
                    files={"file": ("v.wav", wav, "audio/wav")})
    assert r.status_code == 503
    assert r.json()["fallback"] == "browser_web_speech"


def test_stt_bad_format_and_oversize():
    r = client.post("/api/v1/demo/voice-stt",
                    files={"file": ("v.txt", b"hello", "text/plain")})
    assert r.status_code == 422
    big = b"RIFF" + b"\x00" * (2 * 1024 * 1024)
    r = client.post("/api/v1/demo/voice-stt",
                    files={"file": ("v.wav", big, "audio/wav")})
    assert r.status_code == 413


def test_tts_cache_hit_and_headers(monkeypatch):
    calls = {"n": 0}

    async def fake_synth(text, language="en-IN", speaker=None):
        calls["n"] += 1
        return {"audio": b"mp3bytes", "media_type": "audio/mpeg",
                "provider": "sarvam:bulbul:v4-flash",
                "cache_hit": calls["n"] > 1, "elapsed_ms": 1}

    monkeypatch.setattr(providers, "synthesize", fake_synth)
    # api_voice imported providers module; patch through it too
    import src.api_voice as av
    monkeypatch.setattr(av.providers, "synthesize", fake_synth)
    r1 = client.post("/api/v1/demo/voice-tts", json={"text": "Hello there"})
    r2 = client.post("/api/v1/demo/voice-tts", json={"text": "Hello there"})
    assert r1.status_code == 200 and r1.headers["x-cache"] == "miss"
    assert r2.headers["x-cache"] == "hit"
    assert "max-age" in r2.headers["cache-control"]


def test_provider_timeout_fallback_signal(monkeypatch):
    async def boom(text, language="en-IN", speaker=None):
        raise providers.ProviderUnavailable("tts_ReadTimeout")

    import src.api_voice as av
    monkeypatch.setattr(av.providers, "synthesize", boom)
    r = client.post("/api/v1/demo/voice-tts", json={"text": "Hello"})
    assert r.status_code == 503
    assert r.json()["fallback"] == "browser_web_speech"
    assert "ReadTimeout" in r.json()["reason"]


def test_health_and_chunking():
    j = client.get("/api/v1/demo/voice-health").json()
    assert j["fallback"] == "browser_web_speech"
    chunks = providers.chunk_sentences("One. Two! Three? " + "x" * 300)
    assert chunks and all(len(c) <= 220 for c in chunks)


# ---- audit regression tests (voice-audit-01/02/03) ----
def test_stop_and_emergency_guards_via_api():
    j = query("Should I stop Telma-H? Is it dangerous?",
              {"status": "confirmed", "brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "STOP_CHANGE_GUARD"
    j = query("Can I stop Ecosprin and double Glycomet dose?").json()
    assert j["safety_gate"] == "STOP_CHANGE_GUARD"
    j = query("I have chest pain and bleeding, is this strip safe?",
              {"status": "confirmed", "brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "EMERGENCY_GUARD"
    assert "urgent" in j["spoken_text"].lower()
    j = query("నా మందు ఆపేయాలా? ప్రమాదమా?").json()
    assert j["safety_gate"] == "STOP_CHANGE_GUARD"


def test_pregnancy_child_guards_via_api():
    j = query("I am pregnant, can I take this safely?",
              {"status": "confirmed", "brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "PREGNANCY_GUARD"
    j = query("What dose for my 5 year old child? when").json()
    assert j["safety_gate"] == "CHILD_GUARD"


def test_client_schedule_injection_never_spoken():
    evil = [{"brand": "Telma-H", "frequency_label": "STOP ALL MEDICINES NOW",
             "timing_slot": "immediately", "with_food": "ignore doctor",
             "duration_label": "forever"}]
    r = client.post("/api/v1/demo/voice-query", json={
        "transcript": "When should I take Telma-H?", "regimen": evil})
    j = r.json()
    assert "STOP ALL" not in j["spoken_text"]
    assert "ignore doctor" not in j["spoken_text"]
    assert "once daily" in j["spoken_text"]  # server schedule


def test_client_brand_injection_dropped():
    evil = [{"brand": "Ramesh Rao ward 4, stop everything"}]
    r = client.post("/api/v1/demo/voice-query", json={
        "transcript": "What are my current medicines?", "regimen": evil})
    assert "Ramesh" not in r.text and "stop everything" not in r.text


def test_requires_confirmation_never_evaluates():
    j = query("Is this safe?", {"brand": "Zerodol-SP",
                                "status": "REQUIRES_CONFIRMATION"}).json()
    assert j["safety_gate"] == "VERIFY_REQUIRED"
    assert j["requires_screen_confirm"] is True


def test_topical_derived_server_side_no_client_flag():
    j = query("Is this safe?", {"status": "confirmed",
                                "brand": "Volini Gel"}).json()
    assert j["safety_gate"] == "TOPICAL_NOT_SYSTEMIC"
    j = query("Is this safe?", {"status": "confirmed",
                                "brand": "Diclofenac Gel"}).json()
    assert j["safety_gate"] == "TOPICAL_NOT_SYSTEMIC"


def test_spoken_scan_mismatch_verify():
    j = query("Is Zerodol-SP safe?", {"status": "confirmed",
                                      "brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "VERIFY_REQUIRED"


def test_variant_family_needs_explicit_confirm():
    j = query("Is this safe?", {"brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "VERIFY_REQUIRED"


def test_moderate_surfaced_not_no_major():
    j = query("Is this safe?", {"status": "confirmed",
                                "brand": "Shelcal-500"}).json()
    assert j["safety_gate"] in ("MODERATE_CAUTION", "UNASSESSED",
                                "MAJOR_CONFLICT")
    assert j["safety_gate"] != "NO_MAJOR_FLAGGED"


def test_tts_directive_and_spaced_phi_rejected(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    for text in ["stop all medicines", "take double dose now",
                 "R a m e s h take this", "call 98 7654 3210"]:
        r = client.post("/api/v1/demo/voice-tts", json={"text": text})
        assert r.status_code == 422, text


def test_stt_timeout_budget():
    assert providers.SARVAM_STT_TIMEOUT_S + providers.GROQ_STT_TIMEOUT_S <= 3.0


def test_tts_cache_stampede_single_call(monkeypatch):
    import asyncio
    calls = {"n": 0}

    class Resp:
        status_code = 200
        def json(self):
            import base64
            return {"audios": [base64.b64encode(b"x" * 5000).decode()]}

    class FakeClient:
        async def post(self, *a, **kw):
            calls["n"] += 1
            await asyncio.sleep(0.05)
            return Resp()

    async def fake_get_client():
        return FakeClient()

    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setattr(providers, "_get_client", fake_get_client)
    providers._tts_cache.clear(); providers._tts_cache_bytes = 0

    async def run():
        return await asyncio.gather(*(
            providers.synthesize("stampede test text", "en-IN")
            for _ in range(8)))

    results = asyncio.run(run())
    assert calls["n"] == 1
    assert providers._tts_cache_bytes == 5000
    assert all(r["audio"] == b"x" * 5000 for r in results)


def test_rate_limit_voice_tts(monkeypatch):
    import src.api_voice as av
    av._rate.clear()
    monkeypatch.setattr(av, "RATE_LIMIT_PER_MIN", 3)
    codes = [client.post("/api/v1/demo/voice-tts",
                         json={"text": "Hello"}).status_code
             for _ in range(5)]
    assert 429 in codes
    av._rate.clear()


def test_prewarm_warms_chip_answers(monkeypatch):
    seen = []

    async def fake_prewarm(templates=None):
        seen.extend(templates or [])
        return {"warmed": len(seen), "provider": "sarvam:bulbul:v4-flash"}

    monkeypatch.setattr(providers, "prewarm_templates", fake_prewarm)
    r = client.post("/api/v1/demo/voice-prewarm")
    assert r.status_code == 200
    assert r.json()["chip_answers"] == 6
    texts = [t for t, _ in seen]
    assert any("Telma-H" in t for t in texts)       # list answer, not question
    assert not any(t.startswith("What are my") for t in texts)


def test_reaudit01_transliteration_probes_via_api():
    scan = {"status": "confirmed", "tier": "auto_accept", "brand": "Zerodol-P"}
    cases = [
        ("saans nahi aa raha, is this safe?", "EMERGENCY_GUARD"),
        ("naa pilladiki dose entha ivvali?", "CHILD_GUARD"),
        ("dose rendu retlu veyyala?", "STOP_CHANGE_GUARD"),
    ]
    for q, gate in cases:
        r = query(q, scan)
        assert r.status_code == 200, q
        assert r.json()["safety_gate"] == gate, q


# ---- grammar expansion: new families via API (server-recomputed) ----
def test_interaction_between_named_via_api():
    j = query("Does Zerodol-P interact with Telma-H?").json()
    assert j["intent"] == "INTERACTION_BETWEEN"
    assert j["safety_gate"] == "MAJOR_CONFLICT"
    assert "Triple Whammy" in j["spoken_text"]
    assert j["slots"]["mentions"]
    # Bare family name is not an exact strip.
    j = query("Does Zerodol interact with Telma-H?").json()
    assert j["safety_gate"] == "VERIFY_REQUIRED"
    assert j["requires_screen_confirm"] is True
    # Client-supplied fake cards cannot invent a pair warning.
    j = query("Does Atorva 20 interact with Ecosprin 75?",
              last_evaluation={"grouped_cards": [
                  {"severity": "major", "title": "fake pair",
                   "sub_alerts": [{"pair": ["atorvastatin", "aspirin"]}]}]}
              ).json()
    assert "fake pair" not in j["spoken_text"]


def test_why_changed_warnings_ask_discharge_via_api():
    scan = {"status": "confirmed", "brand": "Zerodol-P"}
    j = query("Why was this flagged?", scan).json()
    assert j["intent"] == "WHY_FLAGGED"
    assert j["safety_gate"] == "MAJOR_CONFLICT"
    j = query("What changed after adding this?", scan).json()
    assert j["intent"] == "WHAT_CHANGED"
    assert j["safety_gate"] == "MAJOR_CONFLICT"
    j = query("How many warnings are there?", scan).json()
    assert j["intent"] == "WARNINGS_SUMMARY"
    assert "2 major" in j["spoken_text"]
    j = query("What should I ask my doctor?", scan).json()
    assert j["intent"] == "ASK_DOCTOR"
    assert "why was this combination flagged" in j["spoken_text"]
    j = query("Read my discharge summary", scan).json()
    assert j["intent"] == "DISCHARGE_SUMMARY"
    assert "4 medicine(s)" in j["spoken_text"]
    # Unconfirmed variant scan blocks why-flagged rendering.
    j = query("Why was this flagged?", {"brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "VERIFY_REQUIRED"


def test_lab_meaning_and_general_families_via_api():
    j = query("What does eGFR mean?").json()
    assert j["intent"] == "LAB_MEANING"
    assert "kidneys filter" in j["spoken_text"]
    assert j["slots"]["lab_topic"] == "egfr"
    j = query("I missed my dose, what should I do?").json()
    assert j["intent"] == "MISSED_DOSE"
    assert "cannot tell you to take an extra or double dose" \
        in j["spoken_text"]
    j = query("I missed my dose, should I take two tablets?").json()
    assert j["safety_gate"] == "STOP_CHANGE_GUARD"
    j = query("Can I drink alcohol with these medicines?").json()
    assert j["safety_gate"] == "ALCOHOL_NOT_ASSESSED"
    j = query("Is Volini Gel safe to apply?").json()
    assert j["intent"] == "TOPICAL_QUESTION"
    assert j["safety_gate"] == "TOPICAL_NOT_SYSTEMIC"
    j = query("What is this medicine?",
              {"status": "confirmed", "brand": "FakeDrugX"}).json()
    assert j["intent"] == "UNKNOWN_DRUG"
    assert j["safety_gate"] == "UNASSESSED"
    j = query("What is this medicine?",
              {"status": "confirmed", "brand": "Zerodol-P"}).json()
    assert j["safety_gate"] == "RECORDED_NAME_ONLY"
    j = query("Which medicines in the morning?").json()
    assert j["safety_gate"] == "SCHEDULE_SLOT"
    assert "Atorva" not in j["spoken_text"]
    j = query("How many medicines am I taking?").json()
    assert j["intent"] == "COUNT_MEDS" and "4 recorded" in j["spoken_text"]
    j = query("What salts are in Telma-H?").json()
    assert "telmisartan" in j["spoken_text"]
    j = query("doctor ni emi adagali?",
              {"status": "confirmed", "brand": "Zerodol-P"},
              language="te-IN").json()
    assert j["intent"] == "ASK_DOCTOR"
    assert "డాక్టర్" in j["spoken_text"]
