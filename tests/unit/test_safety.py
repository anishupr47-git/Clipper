"""Unit tests for autoclipper.safety module.

Catalogued in TESTS.md §2.1 (22 cases).
"""

from pathlib import Path

import pytest

from autoclipper.safety import (
    CircuitBreaker,
    CircuitOpenError,
    TokenBucket,
    ass_escape,
    is_bot_block,
    local_video_id,
    validate_url,
    validate_video_id,
)
from autoclipper.security.paths import safe_join


def test_validate_video_id_valid():
    assert validate_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_validate_video_id_too_short():
    with pytest.raises(ValueError):
        validate_video_id("abc123")


def test_validate_video_id_too_long():
    with pytest.raises(ValueError):
        validate_video_id("dQw4w9WgXcQ123")


def test_validate_video_id_invalid_chars():
    with pytest.raises(ValueError):
        validate_video_id("dQw4w9WgXc!")


def test_validate_video_id_newline():
    with pytest.raises(ValueError):
        validate_video_id("dQw4w9WgXcQ\n")


def test_validate_url_canonical_watch():
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert validate_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_validate_url_short():
    url = "https://youtu.be/dQw4w9WgXcQ"
    assert validate_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_validate_url_shorts_path():
    url = "https://www.youtube.com/shorts/dQw4w9WgXcQ"
    assert validate_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_validate_url_live_path():
    url = "https://www.youtube.com/live/dQw4w9WgXcQ"
    assert validate_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_validate_url_strips_playlist():
    url = "https://youtube.com/watch?v=dQw4w9WgXcQ&list=PL123&t=10s"
    assert validate_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_validate_url_rejects_http():
    with pytest.raises(ValueError):
        validate_url("http://www.youtube.com/watch?v=dQw4w9WgXcQ")


def test_validate_url_rejects_credentials():
    with pytest.raises(ValueError):
        validate_url("https://user:pass@youtube.com/watch?v=dQw4w9WgXcQ")


def test_validate_url_rejects_port():
    with pytest.raises(ValueError):
        validate_url("https://youtube.com:8080/watch?v=dQw4w9WgXcQ")


def test_validate_url_smuggling():
    with pytest.raises(ValueError):
        validate_url("https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ")


def test_local_video_id(tmp_path: Path):
    test_file = tmp_path / "sample.mp4"
    test_file.write_bytes(b"A" * (2 * 1024 * 1024))  # 2 MB file
    vid = local_video_id(test_file)
    assert len(vid) == 11
    assert vid.startswith("L")
    validate_video_id(vid)


def test_safe_join_valid(tmp_path: Path):
    res = safe_join(tmp_path, "sub", "file.txt")
    assert res == (tmp_path / "sub" / "file.txt").resolve()


def test_safe_join_traversal_dotdot(tmp_path: Path):
    with pytest.raises(ValueError):
        safe_join(tmp_path, "..", "secret.txt")


def test_safe_join_traversal_windows(tmp_path: Path):
    with pytest.raises(ValueError):
        safe_join(tmp_path, r"..\system32\calc.exe")


def test_ass_escape_strip_override():
    assert ass_escape(r"{\an8}Hello world") == "Hello world"


def test_ass_escape_newlines():
    assert ass_escape(r"Line1\NLine2\nLine3") == "Line1 Line2 Line3"


def test_ass_escape_unicode_cf():
    # \u200b is Zero Width Space (category Cf)
    raw = "Hello\u200BWorld\u200E"
    assert ass_escape(raw) == "HelloWorld"


def test_is_bot_block():
    assert is_bot_block("HTTP 429 Too Many Requests") is True
    assert is_bot_block("Please confirm you’re not a bot") is True
    assert is_bot_block("Please confirm you're not a bot") is True
    assert is_bot_block("Welcome robot to the party") is False


def test_token_bucket_timing():
    current_time = 100.0

    def fake_clock():
        nonlocal current_time
        return current_time

    def fake_sleep(seconds: float):
        nonlocal current_time
        current_time += seconds

    # Rate 1 token per second, capacity 2
    tb = TokenBucket(rate_per_s=1.0, capacity=2, clock=fake_clock, sleep=fake_sleep)

    # Capacity is 2; asking for 3 should immediately raise ValueError
    with pytest.raises(ValueError):
        tb.acquire(3)

    # Acquire 2 tokens immediately
    assert tb.try_acquire(2) is True
    # Now bucket is empty
    assert tb.try_acquire(1) is False

    # Calling acquire(1) will sleep for 1.0 second
    tb.acquire(1)
    assert current_time == 101.0


def test_circuit_breaker_trips():
    current_time = 1000.0

    def fake_clock():
        nonlocal current_time
        return current_time

    cb = CircuitBreaker(threshold=3, cooldown_s=1800.0, clock=fake_clock)
    cb.check()  # initially closed

    cb.record_failure()
    cb.record_failure()
    cb.check()  # still closed (2 failures < 3)

    cb.record_failure()
    # Now tripped to OPEN
    with pytest.raises(CircuitOpenError):
        cb.check()

    # After 1799s, still OPEN
    current_time += 1799.0
    with pytest.raises(CircuitOpenError):
        cb.check()

    # After cooldown (1800s total), switches to HALF-OPEN / resets
    current_time += 2.0
    cb.check()  # does not raise

    # Success resets failure count
    cb.record_success()
    cb.check()
