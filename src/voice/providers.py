"""Voice STT/TTS providers — Sarvam primary, Groq STT fallback, browser last.

Speech I/O only: providers never generate clinical content. Keys are read
from env per call (tests can monkeypatch), never logged or returned.
Latency: one keep-alive httpx.AsyncClient singleton, tight timeouts, and a
bounded LRU TTS cache so repeated chip/template speech is instant.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
import time
from collections import OrderedDict
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    return val if val > 0 else default


SARVAM_STT_TIMEOUT_S = _env_float("SARVAM_STT_TIMEOUT_S", 8.0)
GROQ_STT_TIMEOUT_S = _env_float("GROQ_STT_TIMEOUT_S", 6.0)
STT_TIMEOUT_S = _env_float("STT_TIMEOUT_S", 14.0)
TTS_TIMEOUT_S = _env_float("TTS_TIMEOUT_S", 8.0)
SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
# Speaker must belong to the model (Sarvam docs): bulbul:v4-flash default.
DEFAULT_SPEAKER = os.environ.get("SARVAM_TTS_SPEAKER", "shubh_enhi_ads")


def _default_speaker(language: str = "en-IN") -> str:
    """Resolve per-language default speaker from env without inventing IDs."""
    if (language or "").lower().startswith("te"):
        te_speaker = os.environ.get("SARVAM_TTS_SPEAKER_TE", "").strip()
        if te_speaker:
            return te_speaker
    return os.environ.get("SARVAM_TTS_SPEAKER", "").strip() or DEFAULT_SPEAKER


def _truncate_error_body(resp: httpx.Response, secret: str = "",
                         limit: int = 240) -> str:
    try:
        body = resp.text or ""
    except Exception:
        return ""
    body = " ".join(body.split())
    if secret:
        body = body.replace(secret, "[REDACTED]")
    return body[:limit]


def _sniff_audio_media(audio: bytes) -> str:
    if audio.startswith(b"RIFF"):
        return "audio/wav"
    if audio.startswith(b"OggS"):
        return "audio/ogg"
    if audio.startswith(b"fLaC"):
        return "audio/flac"
    if audio.startswith(b"ID3"):
        return "audio/mpeg"
    if len(audio) > 2 and audio[0] == 0xFF and (audio[1] & 0xE0) == 0xE0:
        return "audio/mpeg"
    return "audio/mpeg"

_client: Optional[httpx.AsyncClient] = None
_client_lock = asyncio.Lock()


async def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        async with _client_lock:
            if _client is None or _client.is_closed:
                _client = httpx.AsyncClient(
                    trust_env=False,  # ignore ambient proxy env; direct API
                    limits=httpx.Limits(max_keepalive_connections=4,
                                        max_connections=8,
                                        keepalive_expiry=120.0),
                    timeout=httpx.Timeout(
                        STT_TIMEOUT_S, connect=min(4.0, STT_TIMEOUT_S)),
                )
    return _client


class ProviderUnavailable(Exception):
    """No provider configured or provider failed -> browser fallback."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def provider_status() -> dict:
    return {
        "stt": ("sarvam" if os.environ.get("SARVAM_API_KEY")
                else "groq" if os.environ.get("GROQ_API_KEY") else None),
        "tts": "sarvam" if os.environ.get("SARVAM_API_KEY") else None,
        "tts_speaker_te_configured": bool(
            os.environ.get("SARVAM_TTS_SPEAKER_TE", "").strip()),
        "fallback": "browser_web_speech",
        "tts_cache": {"entries": len(_tts_cache), "bytes": _tts_cache_bytes},
    }


# ---------------------------------------------------------------- STT
async def transcribe(audio: bytes, filename: str, content_type: str,
                     language: str = "en-IN") -> dict:
    started = time.perf_counter()
    sarvam_key = os.environ.get("SARVAM_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    client = await _get_client()
    errors = []
    if sarvam_key:
        try:
            resp = await client.post(
                SARVAM_STT_URL,
                headers={"api-subscription-key": sarvam_key},
                files={"file": (filename, audio, content_type)},
                data={"model": "saaras:v4", "language_code": language,
                      "mode": "transcribe"},
                timeout=httpx.Timeout(
                    SARVAM_STT_TIMEOUT_S,
                    connect=min(4.0, SARVAM_STT_TIMEOUT_S)),
            )
            if resp.status_code == 200:
                body = resp.json()
                text = (body.get("transcript") or "").strip()
                if text:
                    return {"transcript": text,
                            "language": body.get("language_code") or language,
                            "provider": "sarvam:saaras:v4",
                            "elapsed_ms": round((time.perf_counter() - started) * 1000)}
            else:
                logger.warning(
                    "Sarvam STT HTTP %s: %s",
                    resp.status_code,
                    _truncate_error_body(resp, sarvam_key),
                )
            errors.append(f"sarvam_http_{resp.status_code}")
        except Exception as exc:  # timeout/connect/parse -> try next
            logger.warning("Sarvam STT failed: %s", type(exc).__name__)
            errors.append(f"sarvam_{type(exc).__name__}")
    if groq_key:
        try:
            resp = await client.post(
                GROQ_STT_URL,
                headers={"Authorization": f"Bearer {groq_key}"},
                files={"file": (filename, audio, content_type)},
                data={"model": "whisper-large-v3-turbo",
                      "language": language.split("-")[0],
                      "response_format": "json", "temperature": "0"},
                timeout=httpx.Timeout(
                    GROQ_STT_TIMEOUT_S,
                    connect=min(3.5, GROQ_STT_TIMEOUT_S)),
            )
            if resp.status_code == 200:
                text = (resp.json().get("text") or "").strip()
                if text:
                    return {"transcript": text, "language": language,
                            "provider": "groq:whisper-large-v3-turbo",
                            "elapsed_ms": round((time.perf_counter() - started) * 1000)}
            else:
                logger.warning(
                    "Groq STT HTTP %s: %s",
                    resp.status_code,
                    _truncate_error_body(resp, groq_key),
                )
            errors.append(f"groq_http_{resp.status_code}")
        except Exception as exc:
            logger.warning("Groq STT failed: %s", type(exc).__name__)
            errors.append(f"groq_{type(exc).__name__}")
    raise ProviderUnavailable(
        "no_stt_provider" if not (sarvam_key or groq_key)
        else "stt_failed:" + ",".join(errors))


# ---------------------------------------------------------------- TTS
_tts_cache: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
_tts_cache_bytes = 0
_tts_key_locks: dict[str, asyncio.Lock] = {}
_tts_locks_guard = asyncio.Lock()


async def _key_lock(key: str) -> asyncio.Lock:
    async with _tts_locks_guard:
        lock = _tts_key_locks.get(key)
        if lock is None:
            lock = _tts_key_locks[key] = asyncio.Lock()
        return lock
_TTS_CACHE_MAX_ENTRIES = 64
_TTS_CACHE_MAX_BYTES = 8 * 1024 * 1024


def _cache_key(text: str, language: str, speaker: str) -> str:
    return hashlib.sha256(f"{language}\0{speaker}\0{text}".encode()).hexdigest()


def chunk_sentences(text: str, max_chars: int = 220) -> list[str]:
    """Sentence chunks for streaming-style playback / provider limits."""
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    chunks, cur = [], ""
    for part in parts:
        if not part:
            continue
        if len(cur) + len(part) + 1 <= max_chars:
            cur = f"{cur} {part}".strip()
        else:
            if cur:
                chunks.append(cur)
            while len(part) > max_chars:
                chunks.append(part[:max_chars])
                part = part[max_chars:]
            cur = part
    if cur:
        chunks.append(cur)
    return chunks


async def synthesize(text: str, language: str = "en-IN",
                     speaker: Optional[str] = None) -> dict:
    speaker = speaker or _default_speaker(language)
    key = _cache_key(text, language, speaker)
    lock = await _key_lock(key)
    async with lock:  # stampede guard: one provider call per key
        return await _synthesize_locked(text, language, speaker)


async def _synthesize_locked(text: str, language: str = "en-IN",
                             speaker: Optional[str] = None) -> dict:
    global _tts_cache_bytes
    started = time.perf_counter()
    speaker = speaker or _default_speaker(language)
    key = _cache_key(text, language, speaker)
    hit = _tts_cache.get(key)
    if hit is not None:
        _tts_cache.move_to_end(key)
        audio, media = hit
        return {"audio": audio, "media_type": media, "provider": "cache",
                "cache_hit": True,
                "elapsed_ms": round((time.perf_counter() - started) * 1000)}
    sarvam_key = os.environ.get("SARVAM_API_KEY")
    if not sarvam_key:
        raise ProviderUnavailable("no_tts_provider")
    payload = {"text": text, "language_code": language,
               "model": "bulbul:v4-flash", "speaker": speaker,
               "output_audio_codec": "mp3", "speech_sample_rate": 22050,
               "pace": 1.0}
    dict_id = os.environ.get("SARVAM_DICT_ID")
    if dict_id:
        payload["dict_id"] = dict_id
    client = await _get_client()
    try:
        resp = await client.post(
            SARVAM_TTS_URL,
            headers={"api-subscription-key": sarvam_key,
                     "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(
                TTS_TIMEOUT_S, connect=min(4.0, TTS_TIMEOUT_S)),
        )
    except Exception as exc:
        logger.warning("Sarvam TTS failed: %s", type(exc).__name__)
        raise ProviderUnavailable(f"tts_{type(exc).__name__}") from exc
    if resp.status_code != 200:
        logger.warning(
            "Sarvam TTS HTTP %s: %s",
            resp.status_code,
            _truncate_error_body(resp, sarvam_key),
        )
        raise ProviderUnavailable(f"tts_http_{resp.status_code}")
    try:
        audios = resp.json().get("audios") or []
        audio = base64.b64decode(audios[0]) if audios else b""
    except Exception as exc:
        raise ProviderUnavailable("tts_bad_response") from exc
    if not audio:
        raise ProviderUnavailable("tts_empty_audio")
    media = _sniff_audio_media(audio)
    old_entry = _tts_cache.get(key)
    if old_entry is not None:
        _tts_cache_bytes -= len(old_entry[0])
    _tts_cache[key] = (audio, media)
    _tts_cache.move_to_end(key)
    _tts_cache_bytes += len(audio)
    while (len(_tts_cache) > _TTS_CACHE_MAX_ENTRIES
           or _tts_cache_bytes > _TTS_CACHE_MAX_BYTES) and _tts_cache:
        _, (old, _) = _tts_cache.popitem(last=False)
        _tts_cache_bytes -= len(old)
    return {"audio": audio, "media_type": media,
            "provider": "sarvam:bulbul:v4-flash", "cache_hit": False,
            "elapsed_ms": round((time.perf_counter() - started) * 1000)}


# NOTE: prewarm must warm ANSWER text (what TTS speaks), not chip questions.
# api_voice builds chip answers via answer_query and passes them in.
CHIP_TEMPLATES: list = []


async def prewarm_templates(templates=None) -> dict:
    """Warm TTS cache for chip answers; no-op honest when no key."""
    if not os.environ.get("SARVAM_API_KEY"):
        return {"warmed": 0, "provider": None, "fallback": "browser_web_speech"}
    items = list(templates or CHIP_TEMPLATES)
    results = await asyncio.gather(
        *(synthesize(text, lang) for text, lang in items),
        return_exceptions=True)
    warmed = sum(1 for r in results if not isinstance(r, Exception))
    return {"warmed": warmed, "provider": "sarvam:bulbul:v4-flash"}
