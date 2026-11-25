"""Safety module for AutoClipper.

Defines input validation, sanitization, path traversal defenses,
rate limiting primitives, and safe subprocess execution.
Governed by PLAN.md §6.2 and FIX.md C3-C6.
"""

import base64
import hashlib
import logging
import os
import re
import signal
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

logger = logging.getLogger(__name__)

ALLOWED_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})


def validate_video_id(s: str) -> str:
    """Validate a YouTube video ID. Must be exactly 11 characters matching [A-Za-z0-9_-]."""
    if not isinstance(s, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        raise ValueError(f"Invalid video_id: {s!r}. Must be 11 characters matching [A-Za-z0-9_-].")
    return s


def validate_url(url: str) -> str:
    """Validate a YouTube URL and return the canonical https://www.youtube.com/watch?v=<id>.

    Delegates to the canonical security.validate_media_url wrapper (V1-V4, V8).
    """
    from autoclipper.security.url_validator import validate_media_url

    validated = validate_media_url(url)
    if validated.platform != "youtube":
        raise ValueError(f"Disallowed host for YouTube URL: {validated.host!r}")
    return validated.canonical_url


def local_video_id(path: Path | str) -> str:
    """Generate an 11-character identifier for a local file: 'L' + 10 chars base64url."""
    p = Path(path).resolve()
    if not p.is_file():
        raise ValueError(f"Local file does not exist: {p}")

    file_size = p.stat().st_size
    with open(p, "rb") as f:
        first_1mb = f.read(1024 * 1024)

    payload = first_1mb + str(file_size).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    b64 = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    vid = "L" + b64[:10]
    return validate_video_id(vid)


def safe_join(root: Path | str, *parts: str | Path) -> Path:
    """Safely resolve child path under root directory, delegating to security.safe_join (F1, F2)."""
    from autoclipper.security.paths import safe_join as _sec_safe_join

    return _sec_safe_join(root, *parts)


def ass_escape(text: str, max_length: int = 500) -> str:
    """Escape text for ASS subtitles.

    Strips override tags {\\...}, controls, formatting codes, collapses whitespace,
    and removes Unicode category Cf characters.
    """
    if not text:
        return ""

    # 1. Strip override blocks {...}
    s = re.sub(r"\{[^}]*\}", "", text)

    # 2. Convert explicit newline markers to spaces
    s = s.replace(r"\N", " ").replace(r"\n", " ").replace("\n", " ").replace("\r", " ")

    # 3. Strip leftover braces and backslashes
    s = s.replace("{", "").replace("}", "").replace("\\", "")

    # 4. Filter control characters and Unicode category Cf (Format characters like ZWSP)
    cleaned_chars = []
    for ch in s:
        cat = unicodedata.category(ch)
        if cat == "Cf":
            continue
        if ord(ch) < 32 and ch not in " \t":
            cleaned_chars.append(" ")
        else:
            cleaned_chars.append(ch)
    s = "".join(cleaned_chars)

    # 5. Collapse multiple whitespace
    s = re.sub(r"\s+", " ", s).strip()

    # 6. Cap length
    if len(s) > max_length:
        s = s[:max_length].rstrip()

    return s


def is_bot_block(text: str) -> bool:
    """Detect YouTube anti-bot challenge or rate limit."""
    if not text:
        return False
    norm = text.lower().replace("’", "'")
    return "429" in norm or ("confirm you" in norm and "not a bot" in norm)


class CircuitOpenError(Exception):
    """Raised when an operation is attempted while the circuit breaker is OPEN."""


class CircuitBreaker:
    """Circuit breaker for protecting network / scraping operations."""

    def __init__(
        self,
        threshold: int = 3,
        cooldown_s: float = 1800.0,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.clock = clock
        self.consecutive_failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "CLOSED"
        now = self.clock()
        if now - self.opened_at >= self.cooldown_s:
            return "HALF-OPEN"
        return "OPEN"

    def check(self) -> None:
        """Check circuit breaker state. Raises CircuitOpenError if OPEN."""
        st = self.state
        if st == "OPEN":
            elapsed = self.clock() - (self.opened_at or 0.0)
            remaining = max(0.0, self.cooldown_s - elapsed)
            raise CircuitOpenError(f"Circuit breaker is OPEN. Cooldown remaining: {remaining:.1f}s")

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.threshold:
            self.opened_at = self.clock()

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.opened_at = None


class TokenBucket:
    """Leaky / token bucket rate limiter with injectable clock and sleep."""

    def __init__(
        self,
        rate_per_s: float,
        capacity: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_s <= 0:
            raise ValueError("rate_per_s must be positive")
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.rate_per_s = rate_per_s
        self.capacity = capacity
        self.tokens = float(capacity)
        self.clock = clock
        self.sleep = sleep
        self.last_update = clock()

    def _refill(self) -> None:
        now = self.clock()
        delta = max(0.0, now - self.last_update)
        self.last_update = now
        self.tokens = min(float(self.capacity), self.tokens + delta * self.rate_per_s)

    def try_acquire(self, n: int = 1) -> bool:
        """Attempt to acquire n tokens without sleeping. Returns True if granted."""
        if n > self.capacity:
            return False
        self._refill()
        if self.tokens >= n:
            self.tokens -= n
            return True
        return False

    def acquire(self, n: int = 1) -> None:
        """Acquire n tokens, sleeping if necessary. Raises ValueError if n > capacity."""
        if n > self.capacity:
            raise ValueError(f"Requested {n} tokens exceeds capacity {self.capacity}")
        while True:
            self._refill()
            if self.tokens >= n:
                self.tokens -= n
                return
            needed = n - self.tokens
            wait_time = needed / self.rate_per_s
            self.sleep(wait_time)


def run(
    cmd: list[str],
    timeout: int = 300,
    cwd: Path | str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a command safely via security.proc.run (P1, E1, E2, E4)."""
    from autoclipper.security.proc import run as _sec_run

    return _sec_run(cmd, timeout=timeout, cwd=cwd)


def strip_emojis(text: str) -> str:
    """Remove emoji characters from text."""
    emoji_pattern = re.compile(
        r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe00-\ufe0f]",
        flags=re.UNICODE,
    )
    return emoji_pattern.sub("", text)

