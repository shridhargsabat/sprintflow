"""Hermaguard Batch 1 regressions (HG-02 login throttle, HG-04 bucket cap).

HG-02: per-(IP,email) buckets alone let an attacker rotate emails for
unbounded guessing while 5 failures lock out the victim's own login.
An IP-only bucket (20/min/IP) now sits alongside the ip:email bucket,
and the app honors X-Forwarded-For via ProxyHeadersMiddleware (safe:
backend is only reachable through nginx).

HG-04: the bucket dict grew without bound; it is now capped with FIFO
eviction plus lazy purge of fully-refilled idle buckets.
"""
import pytest

import ratelimit

ADMIN = {"email": "admin@sprintflow.local", "password": "Admin123!"}


@pytest.fixture(autouse=True)
def _reset_login_limiter():
    ratelimit.reset()
    yield
    ratelimit.reset()


def _login(client, email, password, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else None
    return client.post(
        "/api/auth/login", json={"email": email, "password": password}, headers=headers
    )


# ---------- HG-04: bounded bucket store ----------


def test_bucket_store_capped_with_fifo_eviction():
    cap = ratelimit.MAX_BUCKETS
    keys = [f"10.240.0.1:rot-{i}@x.local" for i in range(cap + 500)]
    for key in keys:
        ratelimit.record_failure(key)
    assert len(ratelimit._buckets) <= cap
    # Oldest keys were evicted FIFO; newest retained.
    assert keys[0] not in ratelimit._buckets
    assert keys[499] not in ratelimit._buckets
    assert keys[-1] in ratelimit._buckets


def test_is_allowed_purges_fully_refilled_idle_bucket(monkeypatch):
    now = [2000.0]
    monkeypatch.setattr(ratelimit, "_clock", lambda: now[0])
    key = "10.240.0.2:idle@x.local"
    ratelimit.record_failure(key)
    assert key in ratelimit._buckets
    now[0] += ratelimit.WINDOW_SECONDS + 1.0
    allowed, retry_after = ratelimit.is_allowed(key)
    assert allowed is True
    assert retry_after == 0.0
    assert key not in ratelimit._buckets


# ---------- HG-02: IP-only bucket (unit) ----------


def test_ip_bucket_blocks_after_capacity():
    key = ratelimit.ip_key_for("10.240.0.3")
    for _ in range(ratelimit.IP_MAX_ATTEMPTS):
        assert ratelimit.is_ip_allowed(key)[0] is True
        ratelimit.record_ip_failure(key)
    allowed, retry_after = ratelimit.is_ip_allowed(key)
    assert allowed is False
    assert retry_after > 0.0


def test_ip_key_differs_from_email_keys():
    assert ratelimit.ip_key_for("10.240.0.4") != ratelimit.key_for(
        "10.240.0.4", "a@x.local"
    )


# ---------- HG-02: login endpoint (HTTP) ----------


def test_login_same_email_6th_attempt_429(anon_client):
    email = "hg02-same@sprintflow.local"
    statuses = [
        _login(anon_client, email, "wrong-password", ip="10.31.0.1").status_code
        for _ in range(ratelimit.MAX_ATTEMPTS + 1)
    ]
    assert statuses == [401] * ratelimit.MAX_ATTEMPTS + [429]
    resp = _login(anon_client, email, "wrong-password", ip="10.31.0.1")
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) >= 1


def test_login_fresh_email_allowed_while_other_email_throttled(anon_client):
    ip = "10.31.0.2"
    for _ in range(ratelimit.MAX_ATTEMPTS):
        assert (
            _login(anon_client, "hg02-victim@sprintflow.local", "wrong", ip=ip).status_code
            == 401
        )
    assert (
        _login(anon_client, "hg02-victim@sprintflow.local", "wrong", ip=ip).status_code
        == 429
    )
    # Same source IP, never-tried email: IP budget (20) not exhausted → 401, not 429.
    resp = _login(anon_client, "hg02-fresh@sprintflow.local", "wrong", ip=ip)
    assert resp.status_code == 401


def test_login_ip_bucket_blocks_distinct_email_rotation(anon_client, monkeypatch):
    # Freeze the limiter clock: 20 bcrypts take seconds, during which the
    # bucket would legitimately refill — the test targets capacity, not time.
    monkeypatch.setattr(ratelimit, "_clock", lambda: 3000.0)
    ip = "10.31.0.3"
    for i in range(ratelimit.IP_MAX_ATTEMPTS):
        resp = _login(anon_client, f"hg02-rot-{i}@sprintflow.local", "wrong", ip=ip)
        assert resp.status_code == 401, f"attempt {i}: {resp.status_code}"
    resp = _login(anon_client, "hg02-rot-final@sprintflow.local", "wrong", ip=ip)
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) >= 1


def test_login_honors_x_forwarded_for_client_ip(anon_client):
    email = "hg02-xff@sprintflow.local"
    for _ in range(ratelimit.MAX_ATTEMPTS):
        assert (
            _login(anon_client, email, "wrong", ip="10.31.0.11").status_code == 401
        )
    assert _login(anon_client, email, "wrong", ip="10.31.0.11").status_code == 429
    # Same email from a different forwarded IP gets its own bucket → 401.
    assert _login(anon_client, email, "wrong", ip="10.31.0.12").status_code == 401
