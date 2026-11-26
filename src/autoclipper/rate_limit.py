"""Unified tiered rate limiter, SQLite daily publish quota, and auth-failure exponential backoff (R1, R2)."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

from autoclipper import db as db_mod

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()

READ_LIMIT = 60
READ_WINDOW_S = 60.0
WRITE_LIMIT = 10
WRITE_WINDOW_S = 60.0
PUBLISH_WINDOW_LIMIT = 5
PUBLISH_WINDOW_S = 600.0
PUBLISH_DAILY_CAP = 20

AUTH_FAILURE_THRESHOLD = 5
AUTH_FAILURE_WINDOW_S = 60.0
AUTH_BACKOFF_BASE_S = 5
AUTH_BACKOFF_MAX_S = 300

_EXEMPT_PATHS = frozenset({"/health", "/api/health"})
_PUBLISH_PATHS = frozenset({"/api/publish/direct", "/api/schedules"})

_TIER_BUCKETS: dict[tuple[str, str], deque[float]] = {}
_PUBLISH_WINDOW_BUCKETS: dict[tuple[str, str], deque[float]] = {}
_AUTH_FAILURES: dict[str, deque[float]] = {}
_AUTH_BLOCK_UNTIL: dict[str, float] = {}
_AUTH_WARN_LOGGED: dict[str, float] = {}


def reset_state() -> None:
    """Clear all in-memory rate-limit and auth-backoff buckets (for tests)."""
    with _LOCK:
        _TIER_BUCKETS.clear()
        _PUBLISH_WINDOW_BUCKETS.clear()
        _AUTH_FAILURES.clear()
        _AUTH_BLOCK_UNTIL.clear()
        _AUTH_WARN_LOGGED.clear()


def derive_client_bucket(headers: dict[bytes, bytes], scope: dict[str, Any]) -> str:
    """Derive a rate-limit bucket key from authenticated session identity with safe pre-session fallback."""
    raw_cookie = headers.get(b"cookie", b"").decode("latin-1")
    session_id = ""
    if raw_cookie:
        c = SimpleCookie()
        try:
            c.load(raw_cookie)
            if "autoclipper_session" in c:
                session_id = c["autoclipper_session"].value.strip()
        except Exception:
            session_id = ""

    if session_id:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]
        return f"sess:{digest}"

    tok = headers.get(b"x-session-token", b"").decode("latin-1").strip()
    if tok:
        digest = hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16]
        return f"tok:{digest}"

    client = scope.get("client")
    host = str(client[0]) if isinstance(client, (list, tuple)) and client else "local"
    ua = headers.get(b"user-agent", b"").decode("latin-1")[:64]
    digest = hashlib.sha256(f"{host}|{ua}".encode("utf-8")).hexdigest()[:16]
    return f"anon:{digest}"


def is_auth_blocked(bucket_key: str) -> int:
    """Return remaining backoff seconds (>0) if bucket is currently auth-blocked, else 0."""
    now = time.monotonic()
    with _LOCK:
        until = _AUTH_BLOCK_UNTIL.get(bucket_key, 0.0)
        if until > now:
            return max(1, int(math.ceil(until - now)))
        if until > 0.0:
            _AUTH_BLOCK_UNTIL.pop(bucket_key, None)
    return 0


def record_auth_failure(bucket_key: str) -> int:
    """Record an auth/origin/CSRF failure; after 5 in 60s, enforce exponential backoff up to 300s."""
    now = time.monotonic()
    with _LOCK:
        q = _AUTH_FAILURES.setdefault(bucket_key, deque())
        cutoff = now - AUTH_FAILURE_WINDOW_S
        while q and q[0] < cutoff:
            q.popleft()
        q.append(now)
        count = len(q)
        if count >= AUTH_FAILURE_THRESHOLD:
            exponent = count - AUTH_FAILURE_THRESHOLD
            backoff_s = min(AUTH_BACKOFF_MAX_S, AUTH_BACKOFF_BASE_S * (2**exponent))
            _AUTH_BLOCK_UNTIL[bucket_key] = now + backoff_s
            last_warn = _AUTH_WARN_LOGGED.get(bucket_key, 0.0)
            if now - last_warn >= AUTH_FAILURE_WINDOW_S:
                _AUTH_WARN_LOGGED[bucket_key] = now
                logger.warning(
                    "Auth failure threshold (%d) reached for %s; enforcing %ds backoff",
                    count,
                    bucket_key,
                    backoff_s,
                )
            return int(backoff_s)
    return 0


def check_tier_limit(bucket_key: str, tier: str) -> tuple[bool, int]:
    """Check and record a request against READ_TIER, WRITE_TIER, or PUBLISH_TIER sliding window."""
    if tier == "READ":
        limit, window_s = READ_LIMIT, READ_WINDOW_S
    elif tier == "WRITE":
        limit, window_s = WRITE_LIMIT, WRITE_WINDOW_S
    elif tier == "PUBLISH":
        limit, window_s = PUBLISH_WINDOW_LIMIT, PUBLISH_WINDOW_S
    else:
        return True, 0

    now = time.monotonic()
    key = (tier, bucket_key)
    with _LOCK:
        q = _TIER_BUCKETS.setdefault(key, deque())
        cutoff = now - window_s
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(math.ceil((q[0] + window_s) - now)))
            return False, retry_after
        q.append(now)
        return True, 0


def check_and_record_publish_quota(
    platform: str,
    account_id: str,
    *,
    daily_cap: int = PUBLISH_DAILY_CAP,
    window_limit: int = PUBLISH_WINDOW_LIMIT,
    window_seconds: float = PUBLISH_WINDOW_S,
    db_path: Path | str | None = None,
) -> tuple[bool, int]:
    """Enforce sliding window and SQLite-persisted daily cap per (platform, account_id)."""
    plat = (platform or "unknown").strip().lower()
    acct = (account_id or "default").strip()
    now_mono = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    day_utc = now_utc.strftime("%Y-%m-%d")

    with _LOCK:
        wq = _PUBLISH_WINDOW_BUCKETS.setdefault((plat, acct), deque())
        cutoff = now_mono - window_seconds
        while wq and wq[0] < cutoff:
            wq.popleft()
        if len(wq) >= window_limit:
            retry_after = max(1, int(math.ceil((wq[0] + window_seconds) - now_mono)))
            return False, retry_after

        conn = db_mod.get_connection(db_path)
        try:
            with conn:
                row = conn.execute(
                    "SELECT count FROM publish_daily_quota WHERE platform = ? AND account_id = ? AND day_utc = ?",
                    (plat, acct, day_utc),
                ).fetchone()
                current = int(row["count"]) if row else 0
                if current >= daily_cap:
                    tomorrow = (now_utc + timedelta(days=1)).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    )
                    retry_after = max(1, int((tomorrow - now_utc).total_seconds()))
                    return False, retry_after

                conn.execute(
                    """
                    INSERT INTO publish_daily_quota (platform, account_id, day_utc, count, updated_at)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT(platform, account_id, day_utc)
                    DO UPDATE SET count = count + 1, updated_at = excluded.updated_at
                    """,
                    (plat, acct, day_utc, time.time()),
                )
        finally:
            conn.close()

        wq.append(now_mono)
        return True, 0


def classify_request_tier(path: str, method: str) -> str | None:
    """Map (path, method) to READ, WRITE, PUBLISH, or None (exempt)."""
    if path in _EXEMPT_PATHS or not path.startswith("/api/"):
        return None
    if path in ("/api/session/bootstrap", "/api/session/csrf"):
        return None
    m = method.upper()
    if m == "POST" and path in _PUBLISH_PATHS:
        return "PUBLISH"
    if m in ("POST", "PUT", "DELETE", "PATCH"):
        return "WRITE"
    if m in ("GET", "HEAD"):
        return "READ"
    return None


class RateLimitMiddleware:
    """ASGI middleware enforcing unified READ/WRITE/PUBLISH rate limits with Retry-After."""

    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app

    @staticmethod
    async def _send_429(send: Any, retry_after: int, message: str) -> None:
        body = json.dumps({"error": message, "retry_after": retry_after}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"retry-after", str(max(1, retry_after)).encode("ascii")),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
        ]
        await send({"type": "http.response.start", "status": 429, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = (scope.get("method") or "GET").upper()
        tier = classify_request_tier(path, method)
        if tier is None:
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        bucket_key = derive_client_bucket(headers, scope)
        allowed, retry_after = check_tier_limit(bucket_key, tier)
        if not allowed:
            await self._send_429(
                send,
                retry_after,
                f"Rate limit exceeded ({tier} tier). Retry in {retry_after}s.",
            )
            return

        await self.app(scope, receive, send)

