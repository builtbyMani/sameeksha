# Sameeksha Avishkaar v2 — Go / No-Go

Date: 23 Dec 2026. Sources: re-audits 01 (clinical), 02 (data/API),
03 (honesty) at HEAD `d4547fc`, plus fix wave 2 in progress.
Local only; no push/deploy authorised.

## Verdict: Manikanta scope GO locally — hall NO-GO — push NO-GO yet

Manikanta engine/API/benchmark is **GO locally** per re-audit-03 (all
audit-03 P0s verified fixed in v2 paths). Two things still block wider
claims: (1) the **concurrency P0** from re-audit-02 is fixed and
orchestrator-verified (16 threads × 400 evaluations, static count
stable at 10, 0 errors; regression tests in suite); (2) **hall**
needs Manasa/user items below. **Push** additionally needs the
git-history decision (gate 6).

| # | Gate | Owner | Verdict |
|---|---|---|---|
| 1 | Tests green, count honest | Manikanta | ✅ GO — 375 passed (334 engine/OCR + 41 voice, full suite re-run 23 Dec after voice final fix). Quote measured count only. |
| 2 | DDInter loaded + count/licence honest | Manikanta | ✅ GO — 507,655 rows → 234,981 unique pairs, CC BY-NC-SA 4.0 attributed. Never "302k". |
| 3 | Demo triggers computed | Manikanta | ✅ GO — baseline static 5, +Zerodol-P static 10 with 2 major grouped cards, eGFR 62→26 lab card, FakeDrugX UNASSESSED. Demo labs must include potassium 4.2 for collapse. |
| 4 | Unknown-drug UNASSESSED, no silent safety | Manikanta | ✅ GO |
| 5 | No invented data in v2 paths | Manikanta | ✅ GO |
| 6 | No invented data anywhere | Manikanta/user | ⚠️ GO at HEAD tree; ❌ history/disk — invented `data/faers.db` is in baseline commit `a5a02e0` (untracked at HEAD). **Before push: squash/filter history, or accept + document quarantine — Manikanta's explicit decision required; do not rewrite history without it. Before demo: delete local `data/faers.db` + `data/faers_real.db`** so legacy routes 503 UNASSESSED. |
| 7 | Banned claims purged (Manikanta files) | Manikanta | ✅ GO — incl. `src/app.py` legacy quarantine gate + suppression/Naranjo meta removal (fix wave 2, re-verify by grep). Do not show legacy Streamlit to judges. |
| 8 | Benchmark runner ready for frozen 30 | Manikanta | ✅ GO — 5/5 real-engine fixture, exit 3/2 verified. No result yet, by design. Denominators: fixture 4 vs static 11 (never cite) ≠ baseline static 5 ≠ +Zerodol-P static 10. |
| 9 | Fresh-clone rebuild documented | Manikanta | ✅ GO — README: venv → `requirements-dev.txt` (pytest) → DDInter build → pytest → uvicorn; degraded mode stated. |
| 10 | README/GO_NO_GO/HANDOVER match measured | Manikanta | ✅ GO — refreshed to re-audit numbers in fix wave 2. |
| 11 | Latency honesty | Manikanta | ✅ GO — lookup ~0.11–0.36 ms mean; engine ~5.1 ms warm local (baseline median 2.97 ms); cold ~31 ms not <15 ms. Quote warm only. |
| 12 | Licence attribution + commercial caveat | Manikanta | ✅ GO |
| 13 | Regulatory wording (CDSCO/NABH) | Manikanta | ✅ GO — intended/likely Class B, not yet licensed; supports MOM.4.e documentation, draft for sign-off. |
| 14 | Concurrency correctness (judges' phones) | Manikanta | ⏳ P0 BEING FIXED — re-audit-02: concurrent lookups corrupt counts. Pending fix + ≥8-thread regression + independent verification. Stage claim blocked until then. |
| 15 | Local-only, no push/deploy | Manikanta/user | ✅ GO — branch `avishkaar-v2-manikanta`; push only when Manikanta says so, after gate 6 decision. |
| 16 | Web/mobile judge-safe | Manasa | ❌ NO-GO until rebuilt — banned-content table in `HANDOVER_MANASA.md` §2; status-rendering copy §7. |
| 17 | Registration/theme/roster P0-0 | Manasa/Manikanta | ❌ UNVERIFIED — Finals Portal/WhatsApp check not done by this build. |
| 18 | `indian_fdc_map.json` (100 brands + AYUSH) | Manasa | ❌ PENDING — demo seed only. |
| 19 | `benchmark_30_cases.json` frozen+hashed, then results | Manasa → Manikanta run | ❌ PENDING — no benchmark number exists until then. |
| 20 | Deck, clinician quote, props, QR, prints | Manasa | ❌ PENDING — never fabricate. |
| 21 | Strip OCR engine + synthetic benchmark | Manikanta | ✅ GO (OCR re-audits) — RapidOCR offline, rot180 strong-yield stop verified: full synthetic rerun 240 images (30 brands × 8 conditions) core recall 100% every condition incl. rot180 (median 7.3 s); warm clean median ~1.75 s / p95 ~2.2 s (n=10 quiet); prewarm() exposed (~4.8 s cold once). Synthetic = upper bound, never a real-foil claim. |
| 22 | OCR lexicon coverage + licence honesty | Manikanta | ✅ GO (OCR re-audits) — 179,404 brand bases / 246,068 allopathy products / 1,716 salts + cited OTC overlay; raw CSV+DB gitignored, never redistributed (scrape-origin licence caveat in README). Banned: "most OTC", "reads any strip", any real-world accuracy %. |
| 23 | OCR wrong-medicine safety tiers | Manikanta | ✅ GO (OCR re-audits + topical fix, 334 tests) — auto_accept only high-score/clear-margin/salts-resolved; verify tier = candidates + confirm tap, no evaluation; unknown = UNASSESSED.  |
| 24 | OCR fresh-clone degraded mode | Manikanta | ✅ GO (OCR re-audits) — README rebuild (`build_ocr_lexicon.py --download`, ~31 MB CSV → ~174 MB DB); DB absent = demo-seed-only provenance, build before judging. |
| 25 | Voice deterministic core + safety gates | Manikanta | ⏳ BUILT+AUDITED, fix wave pending re-audit — 5 intents, OCR verify-tier voice block, topical/UNASSESSED/null-schedule honesty, non-directive closing, no LLM answers. Audits found: hardcoded confirmed-scan default in UI, TE chip-label intent miss, duplicate routers (voice-audit-01/02/03). en-IN/te-IN templates only; hi-IN templates English, Hindi not claimed. |
| 26 | Voice latency smoothness | Manikanta | ⏳ MEASURED LOCAL, provider unmeasured, pending re-audit — shipped `/voice-query` warm median 2.7–7.1 ms/chip, health ~2.7 ms, TTS cache hit ~0.09 ms (`scripts/voice_latency_benchmark.py`); cold safety ~459 ms first engine call (audit-02). Sarvam <150/<250 ms are vendor claims, no key/hall measurement. Pre-cached-chip-audio claim BLOCKED until prewarm-of-answers + timeout-stack fixes re-audited. Default speaker `shubh_enhi_ads` (en/hi persona), Telugu quality untested. Browser fallback mandatory. |
| 27 | Voice provider cost/free-tier honesty | Manikanta | ✅ RESEARCHED — Sarvam ₹0.49/min STT + ₹2/1k TTS, ₹100 free ≈150 demo interactions; Groq free STT backup (limits volatile), Deepgram $200 credit STT-only, Bhashini approval-gated. Full table `VOICE_ALTERNATIVES.md`. Never claim ElevenLabs-free/edge-tts commercial. |
| 28 | Voice PHI claim honesty | Manikanta | ⚠️ WORDING LOCK — TTS templates de-identified; cloud STT audio is NOT de-identifiable pre-transcription. Banned: "zero PHI leaves the device" for mic mode incl. Chrome server-based recognition. Chips + local browser TTS voices = on-device path. |

## Rule
**Local Manikanta demo = GO. Hall = NO-GO** until gates 14, 16–20 flip on
evidence (concurrency regression, rebuilt surfaces, registration check,
frozen benchmark, real quote/props). **Push = NO-GO** until gate 6 history
decision + local legacy DBs deleted + Manikanta's explicit say-so.
