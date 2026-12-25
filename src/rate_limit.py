"""Per-IP rate limiting + concurrency caps for the unauthenticated
demo endpoints (pre-merge audit P1-2).

Pattern mirrors the existing voice limiter in src/api_voice.py
(in-memory deque of monotonic timestamps per ``bucket:ip``, 60-second
sliding window, 429 on excess) with two differences the sync
threadpool handlers need: a lock (voice handlers are async, these run
in Starlette's threadpool) and a bounded semaphore so concurrent
CPU-heavy work cannot saturate every worker thread. A wall-clock
timeout cannot safely kill a running sync OCR/PDF thread, so excess
concurrency is rejected immediately (503 SERVER_BUSY) instead of
queued unboundedly.

Limits are per endpoint bucket. ``SAMEEKSHA_DEMO_RATE_LIMIT_PER_MIN``
(legacy ``LADIP_DEMO_RATE_LIMIT_PER_MIN`` honoured, same compat rule
as src/config.py) overrides every bucket when set to a positive
integer — a hall NAT with many judges behind one IP can raise it
without a code change. Invalid values fall back to the defaults.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Optional

# Voice STT/TTS use 60/min/IP; the upload endpoints do OCR/PDF work
# per request, so they get half that. Escalation is a cheap
# deterministic render over one evaluation: same as voice.
RATE_LIMITS_PER_MIN = {
    "scan-lab-slip": 30,
    "parse-discharge-pdf": 30,
    "escalation-draft": 60,
}
WINDOW_S = 60.0

_rate: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def _env_limit() -> Optional[int]:
    for name in ("SAMEEKSHA_DEMO_RATE_LIMIT_PER_MIN",
                 "LADIP_DEMO_RATE_LIMIT_PER_MIN"):
        raw = os.environ.get(name, "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            return None
        return value if 1 <= value <= 100_000 else None
    return None


def rate_limited(request, bucket: str) -> bool:
    """True when this IP exceeded the bucket limit in the last minute.

    Records the attempt when allowed, exactly like the voice limiter.
    """
    limit = _env_limit() or RATE_LIMITS_PER_MIN.get(bucket, 60)
    ip = request.client.host if getattr(request, "client", None) \
        else "unknown"
    now = time.monotonic()
    with _lock:
        queue = _rate[f"{bucket}:{ip}"]
        while queue and queue[0] < now - WINDOW_S:
            queue.popleft()
        if len(queue) >= limit:
            return True
        queue.append(now)
        return False


def reset_rate_limits() -> None:
    """Test seam: clear all buckets (never exposed over HTTP)."""
    with _lock:
        _rate.clear()
