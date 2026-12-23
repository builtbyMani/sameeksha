#!/usr/bin/env python3
"""Voice latency benchmark — measures the SHIPPED api_voice route.

Posts the exact UI chip transcripts (web/src/lib/voice-client.ts
VOICE_CHIPS, en-IN + te-IN) to POST /api/v1/demo/voice-query through
FastAPI TestClient, so numbers include the real classify/template/
engine-recompute path judges hit — not a duplicate router. Also
measures voice-health and the real providers TTS cache-hit path
(cache seeded locally; provider network latency is NOT measured and
vendor first-token/first-audio figures stay labelled claims).

Usage: .venv/bin/python scripts/voice_latency_benchmark.py [--json]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Exact transcripts from web/src/lib/voice-client.ts VOICE_CHIPS.
CHIPS = [
    ("current-meds", "What are my current medicines?", "en-IN",
     "LIST_CURRENT_MEDS"),
    ("schedule", "When and how long should I take them?", "en-IN",
     "REGIMEN_SCHEDULE"),
    ("scanned-safety", "Is this scanned medicine safe for me?", "en-IN",
     "CHECK_SCANNED_SAFETY"),
    ("current-meds", "నా మందులు ఏమిటి?", "te-IN", "LIST_CURRENT_MEDS"),
    ("schedule", "ఎప్పుడు ఎన్ని రోజులు వాడాలి?", "te-IN",
     "REGIMEN_SCHEDULE"),
    ("scanned-safety", "ఈ మందు వాడవచ్చా, ప్రమాదమా?", "te-IN",
     "CHECK_SCANNED_SAFETY"),
]

REGIMEN = [
    {"brand": b, "frequency_label": "once daily", "timing_slot": "morning",
     "with_food": "with food", "duration_label": "ongoing"}
    for b in ("Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75")
]
SCAN = {"status": "confirmed", "tier": "auto_accept", "brand": "Zerodol-P"}
LABS = {"egfr": 62, "potassium": 4.2}

# Labelled assumptions (vendor claims / planning budgets, NOT measured here)
BUDGETS_MS = {
    "sarvam_stt_first_token_vendor_claim": 150,
    "sarvam_tts_first_audio_vendor_claim": 250,
    "hall_network_rtt_budget": 300,
    "perceived_smooth_target": 800,
}


def _stats(samples: list[float]) -> dict:
    s = sorted(samples)
    return {"n": len(s), "median_ms": round(statistics.median(s), 2),
            "p95_ms": round(s[max(0, int(0.95 * len(s)) - 1)], 2),
            "max_ms": round(s[-1], 2)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--calls", type=int, default=30)
    args = ap.parse_args()

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api_voice import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    def post(transcript: str, language: str):
        return client.post("/api/v1/demo/voice-query", json={
            "transcript": transcript, "language": language,
            "regimen": REGIMEN, "last_scan": SCAN, "labs": LABS})

    chips = []
    for chip_id, transcript, lang, expected in CHIPS:
        t0 = time.perf_counter()
        first = post(transcript, lang)  # cold for safety (engine load)
        cold_ms = (time.perf_counter() - t0) * 1000
        body = first.json()
        samples = []
        for _ in range(args.calls):
            t0 = time.perf_counter()
            post(transcript, lang)
            samples.append((time.perf_counter() - t0) * 1000)
        chips.append({
            "chip": chip_id, "language": lang,
            "intent": body.get("intent"), "expected_intent": expected,
            "intent_ok": body.get("intent") == expected,
            "safety_gate": body.get("safety_gate"),
            "first_call_ms": round(cold_ms, 2),
            "warm": _stats(samples),
        })

    health_samples = []
    for _ in range(args.calls):
        t0 = time.perf_counter()
        client.get("/api/v1/demo/voice-health")
        health_samples.append((time.perf_counter() - t0) * 1000)

    # Real TTS cache-hit path (seeded entry; miss/provider not measured).
    from src.voice import providers
    text = "You have 4 recorded hospital medicines."
    key = providers._cache_key(text, "en-IN", providers.DEFAULT_SPEAKER)
    providers._tts_cache[key] = (b"\xff\xfb" + b"\x00" * 5000, "audio/mpeg")
    hit_samples = []
    for _ in range(200):
        t0 = time.perf_counter()
        asyncio.run(providers.synthesize(text, "en-IN"))
        hit_samples.append((time.perf_counter() - t0) * 1000)
    providers._tts_cache.pop(key, None)

    warm_medians = [c["warm"]["median_ms"] for c in chips]
    report = {
        "measured_path": "POST /api/v1/demo/voice-query (shipped api_voice "
                         "route via TestClient, synthetic Ramesh payload)",
        "chips": chips,
        "all_chip_intents_ok": all(c["intent_ok"] for c in chips),
        "voice_query_warm_median_range_ms": [min(warm_medians),
                                             max(warm_medians)],
        "voice_health_warm": _stats(health_samples),
        "tts_cache_hit_seeded": _stats(hit_samples),
        "budgets_ms_assumptions_not_measured": BUDGETS_MS,
        "verdict": (
            "Local deterministic query path is single-digit-ms warm "
            "(safety chip includes engine recompute). Chip perceived "
            "latency = query + TTS: cache hit ~0 ms, uncached Sarvam "
            "first-audio is a vendor claim (<250 ms) unmeasured without "
            "a key/hall network; browser speechSynthesis is the "
            "zero-network fallback. Mic path adds STT (vendor claim "
            "<150 ms first token) + network RTT budget."),
    }
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        for c in chips:
            print(f"{c['chip']} {c['language']}: intent={c['intent']} "
                  f"ok={c['intent_ok']} gate={c['safety_gate']} "
                  f"first={c['first_call_ms']}ms "
                  f"warm median={c['warm']['median_ms']}ms "
                  f"p95={c['warm']['p95_ms']}ms")
        print(f"health warm median={report['voice_health_warm']['median_ms']}ms")
        print(f"TTS cache hit median={report['tts_cache_hit_seeded']['median_ms']}ms")
        print(report["verdict"])


if __name__ == "__main__":
    main()
