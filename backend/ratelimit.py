"""In-memory token-bucket rate limiting for the login endpoint (H2 fix).

Two layers (HG-02):

- per-(IP,email) bucket: 5 failures/min — stops targeted guessing
  against one account without locking out other users;
- per-IP bucket: 20 failures/min — stops email-rotation guessing
  (each failure burns a full bcrypt verify) from one source address.

Only *failed* attempts consume a token, so legitimate users logging in
successfully are never throttled. Both buckets must allow; on denial
the caller must reject BEFORE running bcrypt (429 + Retry-After).

The client IP comes from ``request.client.host``; the app runs behind
nginx with ``ProxyHeadersMiddleware`` + gunicorn
``--forwarded-allow-ips='*'`` so the real client IP (not the nginx
container IP) keys the buckets. This is safe only because the backend
is reachable solely via nginx on the isolated compose network.

HG-04: the bucket store is capped at MAX_BUCKETS entries with FIFO
eviction of the oldest-inserted keys, and fully-refilled idle buckets
are lazily purged on peek — rotation attacks can no longer grow memory
unboundedly (~150 B/entry/worker).

NOTE — multi-worker multiplier: buckets live in process memory, and
production runs gunicorn with 3 uvicorn workers, each with its own copy.
The effective cluster-wide limit per key is therefore ~3x the per-worker
limit per window. That is acceptable for a guessing throttle; switch to
a shared store (Redis) if exact global accounting is ever required.
"""
from __future__ import annotations

import math
import threading
import time

MAX_ATTEMPTS = 5
WINDOW_SECONDS = 60.0

# HG-02: IP-only layer — caps distinct-email rotation from one source.
IP_MAX_ATTEMPTS = 20
IP_WINDOW_SECONDS = 60.0

# HG-04: hard cap on the bucket store (both layers share it).
MAX_BUCKETS = 10000

_REFILL_PER_SECOND = MAX_ATTEMPTS / WINDOW_SECONDS
_IP_REFILL_PER_SECOND = IP_MAX_ATTEMPTS / IP_WINDOW_SECONDS

# key -> [tokens, last_refill (monotonic s), capacity, refill_per_second].
# Per-entry capacity/rate lets the ip:email and IP-only layers share one
# bounded store. Buckets are process-local (rebuilt on restart), so no
# migration of the old 2-element shape is needed; tests use reset().
_buckets: dict[str, list[float]] = {}
_lock = threading.Lock()

# Swappable clock for unit tests (monkeypatch `ratelimit._clock`).
_clock = time.monotonic


def key_for(client_ip: str, email: str) -> str:
    """Build the per-(IP,email) bucket key for a login attempt."""
    return f"{client_ip or 'unknown'}:{email.strip().lower()}"


def ip_key_for(client_ip: str) -> str:
    """Build the IP-only bucket key (HG-02 rotation cap)."""
    return f"ip:{client_ip or 'unknown'}"


def _refill(bucket: list[float], now: float) -> None:
    elapsed = now - bucket[1]
    if elapsed > 0:
        bucket[0] = min(bucket[2], bucket[0] + elapsed * bucket[3])
        bucket[1] = now


def _peek(key: str, capacity: float, refill_per_second: float) -> tuple[bool, float]:
    now = _clock()
    with _lock:
        bucket = _buckets.get(key)
        if bucket is None:
            return True, 0.0
        _refill(bucket, now)
        if bucket[0] >= 1.0:
            # HG-04: lazily purge fully-refilled idle buckets so the
            # store shrinks back once an attack stops.
            if bucket[0] >= capacity:
                del _buckets[key]
            return True, 0.0
        deficit = 1.0 - bucket[0]
        return False, deficit / refill_per_second


def _consume(key: str, capacity: float, refill_per_second: float) -> None:
    now = _clock()
    with _lock:
        bucket = _buckets.get(key)
        if bucket is None:
            # HG-04: FIFO eviction — drop oldest-inserted keys first.
            # dict preserves insertion order; only brand-new keys can
            # trigger eviction (consuming an existing key never grows).
            while len(_buckets) >= MAX_BUCKETS:
                _buckets.pop(next(iter(_buckets)))
            bucket = [capacity, now, capacity, refill_per_second]
            _buckets[key] = bucket
        _refill(bucket, now)
        bucket[0] = max(0.0, bucket[0] - 1.0)


def is_allowed(key: str) -> tuple[bool, float]:
    """Peek at a per-(IP,email) bucket WITHOUT consuming: (allowed, retry_after).

    Call this before bcrypt; on denial the caller must reject immediately.
    retry_after is 0.0 when allowed, else seconds until one token refills.
    """
    return _peek(key, float(MAX_ATTEMPTS), _REFILL_PER_SECOND)


def record_failure(key: str) -> None:
    """Consume one per-(IP,email) token after a failed login attempt."""
    _consume(key, float(MAX_ATTEMPTS), _REFILL_PER_SECOND)


def is_ip_allowed(key: str) -> tuple[bool, float]:
    """Peek at an IP-only bucket WITHOUT consuming (HG-02 layer)."""
    return _peek(key, float(IP_MAX_ATTEMPTS), _IP_REFILL_PER_SECOND)


def record_ip_failure(key: str) -> None:
    """Consume one IP-only token after a failed login attempt."""
    _consume(key, float(IP_MAX_ATTEMPTS), _IP_REFILL_PER_SECOND)


def retry_after_header(retry_after: float) -> str:
    """Format Retry-After in whole seconds (minimum 1)."""
    return str(max(1, math.ceil(retry_after)))


def reset() -> None:
    """Clear all buckets (tests only)."""
    with _lock:
        _buckets.clear()
