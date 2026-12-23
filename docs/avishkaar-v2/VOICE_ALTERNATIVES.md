# Voice Alternatives — Sarvam vs Free/Better Options (researched 23 Dec 2026)

Question: is there a free or better alternative to Sarvam AI for Sameeksha's
hybrid voice layer (en-IN / te-IN templates; hi-IN STT/TTS accepted but spoken templates English until reviewed — Hindi answers not claimed; hall demo tomorrow,
hospital product later)? Short answer: **no single free option beats Sarvam
for Telugu quality + latency, but the free stack around it is strong** —
chips + browser speech are instant and ₹0, Groq Whisper is a genuinely free
STT backup, Deepgram's $200 credit is the best free STT pool, and Piper is
the only practical offline Telugu TTS. Sarvam stays the quality layer;
everything else is fallback/insurance.

## Verdict table

| Option | Cost | Telugu | Latency | Quality | Offline | PHI posture | Verdict |
|---|---|---|---|---|---|---|---|
| **Sarvam Saaras v4 STT** | ₹0.49/min PAYG, ₹100 free credits, no expiry | ✅ 22 Indian langs + English, code-mixed | Vendor claim: <150 ms first token streaming, <250 ms median | Best-in-class Indic, 8 kHz telephony-tuned | ❌ cloud | Audio leaves device to Sarvam (India) | **Primary STT** |
| **Sarvam Bulbul v4 Flash TTS** | ₹2/1k chars PAYG | ✅ Telugu among 10 langs, 200+ voices | Vendor claim: <250 ms first audio | Natural Indian voices, pronunciation dict | ❌ cloud | Text leaves device — templates are de-identified by design | **Primary TTS** |
| **Browser Web Speech** | ₹0 forever | ⚠️ te-IN depends on device voices; Chrome recognition server-based | Instant start (local TTS voices) | Robotic TTS; recognition decent in Chrome | TTS local voices ✅ / recognition ❌ (Chrome sends audio to Google) | Recognition audio → browser vendor cloud; local TTS stays on device | **Instant fallback, chip path** |
| **Groq Whisper large-v3-turbo** | Free tier: 10 RPM / 100 RPD / 1,800 audio-sec/hr / 7,200/day (limits cut Dec 2026, volatile); paid $0.04/hr | ✅ Whisper covers Telugu; brand names weaker than Saaras | Very fast (LPU), batch not streaming | Strong general, weaker Indic code-mix | ❌ cloud | Audio → Groq (US) | **Free STT backup** |
| **Deepgram Nova-3** | $200 free credit, no card, no expiry (~700 hrs claimed); then $0.0043–0.0058/min promo | ✅ Telugu in Nova-3 mono + multilingual; Aura TTS has **no Telugu** | Streaming, low | Strong STT; TTS useless for us | ❌ cloud (India endpoint exists) | Audio → Deepgram | **Best free STT pool; STT-only** |
| **ElevenLabs** | Free 10k credits/mo (~10 min TTS / 20k Flash chars), **non-commercial only** | ⚠️ Multilingual voices, Telugu not a strength | Flash ~75 ms claimed | Excellent English TTS | ❌ cloud | Text/audio → ElevenLabs | Demo garnish only; licence blocks product |
| **Bhashini (ULCA/Dhruva)** | Govt platform, free-ish; quota unpublished | ✅ 22+ langs ASR/TTS (Conformer/FastSpeech2) | Unpublished; pipeline 2-step | Decent Indic | ❌ cloud | Audio → Govt of India infra | **Apply now, can't rely tomorrow** — DIBD approval 1–2 business days, no published quota/SLA |
| **AI4Bharat IndicConformer** | Free weights, MIT (gated download) | ✅ all 22 scheduled; 120M monolingual / 600M multilingual | CPU RTF workable at 120M; 600M server-only | Hindi WER 13.2 (Vaani) | ✅ fully local | **Nothing leaves device** | Product offline STT candidate; too heavy to integrate tonight beside RapidOCR RAM |
| **AI4Bharat IndicF5 / Indic Parler-TTS** | Free weights MIT / Apache-2.0 (gated) | ✅ 11 / 21 langs incl. Telugu | CPU RTF ~21–34× (measured by third party) — seconds per sentence | Natural | ✅ local | Nothing leaves | **Too slow on CPU for live demo**; GPU product option |
| **Piper TTS** | Free; engine GPL-3.0, per-voice licences vary | ✅ te_IN voices (venkatesh/maya), 60–115 MB/voice | Near-instant CPU, Raspberry-Pi class | Basic/robotic vs Bulbul | ✅ fully local | Nothing leaves | **Offline Telugu TTS insurance**; check voice licence before commercial |
| **Kokoro-82M** | Free, Apache-2.0 | ❌ Hindi only among Indian langs, **no Telugu** | Fast CPU | Natural English/Hindi | ✅ local | Nothing leaves | English/Hindi only — not our gap |
| **Edge TTS (edge-tts)** | ₹0 unofficial | ✅ Microsoft neural te-IN voices | Fast | Natural | ❌ Microsoft servers | Text → Microsoft | **Do not build on it** — unofficial endpoint, no commercial licence grant, breaks without warning |

Sources checked 23 Dec 2026: Sarvam pricing/docs (₹0.49/min STT, ₹2/1k
Bulbul v4 Flash, ₹100 free, <150 ms/<250 ms vendor latency claims), Groq
rate-limits reporting (free Whisper cut to 10 RPM/100 RPD/7,200 audio-sec
per day in Dec 2026; $0.04/hr turbo paid), Deepgram pricing ($200 credit,
Nova-3 Telugu, Aura no Telugu), ElevenLabs pricing (10k credits/mo free,
non-commercial), Bhashini developer portal (DIBD review 1–2 business days),
AI4Bharat model cards via secondary reads (IndicConformer MIT 120M/600M,
IndicF5 MIT 0.35B, Indic Parler Apache-2.0 0.94B, CPU RTF 21–34×), Piper/
Kokoro voice lists, MDN/Web Speech behaviour (Chrome recognition is
server-based), Microsoft Q&A on edge-tts licensing. Vendor latency/quality
figures are vendor claims until measured on our audio/network.

## Cost maths (why Sarvam is already cheap enough)

- One demo interaction: ~5 s STT (₹0.04) + ~300 chars TTS (₹0.60) ≈ **₹0.64**
- ₹100 free credits ≈ **150+ demo interactions** — the whole finals, free
- Hospital scale: 100 voice queries/day ≈ ₹64/day ≈ ₹1,900/mo — inside the
  ₹4,999/mo starter hypothesis; TTS caching of locked templates cuts this
  further (cache hit = ₹0 and ~0 ms)
- Groq free STT (100 req/day) and Deepgram $200 credit make STT effectively
  free at demo/pilot scale regardless

## Recommended stack

**Hall (tomorrow):**
1. **Chips first** — 3 one-tap queries skip STT entirely; local query
   measured 2.7–7.1 ms warm median on shipped route and TTS cache hit
   ~0.09 ms (`scripts/voice_latency_benchmark.py`). Pre-caching chip
   *answer* audio at startup is the design intent but audit-02 found
   prewarm warming questions and never called — do not claim instant
   pre-cached audio until fix re-audited. Browser `speechSynthesis`
   if network dies.
2. **Mic:** Sarvam Saaras v4 (quality Telugu/code-mix) with 3 s timeout →
   browser `SpeechRecognition` fallback → chips always visible.
3. **TTS:** Sarvam Bulbul v4 Flash + pronunciation dictionary for brands,
   template-audio cache, browser synthesis fallback. Stream/chunk long
   answers; never wait for full synthesis.
4. Optional insurance if keys are handy: Groq Whisper as STT second
   fallback (free tier), Deepgram credit untouched unless Sarvam fails.

**Product (post-finals):**
1. Sarvam primary (India-hosted, rupee pricing, pronunciation control);
   Bhashini as govt-channel option once approved (NABH/govt-hospital
   narrative) — apply during finals week, approval is the friction.
2. Offline tier for low-connectivity hospitals: IndicConformer 120M STT +
   Piper te_IN TTS on-device — the only stack where audio never leaves.
3. Template TTS cache + chip/shortcut queries keep marginal cost near zero;
   free tiers (Groq/Deepgram) are pilot insurance, not a business model —
   limits are volatile (Groq cut free limits in Dec 2026).

## Latency budget (perceived smoothness)

Target: first audio **<800 ms** after tap/release. Measured local
(23 Dec 2026, shipped `/voice-query` route, exact UI chip transcripts):
warm query median 2.7–7.1 ms/chip (safety includes engine recompute),
health ~2.7 ms, seeded TTS cache hit ~0.09 ms; cold first safety call
~459 ms (audit-02, engine load — pre-warm before judges). Mic path
budget: 150 ms STT first token (vendor claim) + ~7 ms local query +
250 ms TTS first audio (vendor claim) + 300 ms hall-network RTT budget
≈ **700 ms** — fits only if vendor claims hold on hall Wi-Fi (unmeasured,
no key in audit env), hence chips + browser fallback are the guarantee,
Sarvam is the polish. Default speaker `shubh_enhi_ads` is an
English/Hindi persona; Telugu TTS quality untested.

## PHI honesty (do not overclaim)

- **TTS text** is locked templates with brand/salt names only — no patient
  name/age/ward/ID by construction. De-identified claim holds for TTS.
- **STT audio cannot be de-identified before transcription.** A user can
  say anything into the mic, including names. "Zero PHI leaves the device"
  is **false** for cloud STT (Sarvam/Groq/Deepgram) and for Chrome's
  server-based recognition. Honest claim: *"Voice answers are generated
  locally from locked templates; speech recognition audio is sent to
  [provider] for transcription only. Chips and local browser TTS
  voices keep everything on-device; Chrome recognition does not."* Product needs consent copy + provider DPA;
  offline IndicConformer/Piper tier is the true zero-egress option.
- Demo uses synthetic Ramesh data only — no real PHI in the hall regardless.
