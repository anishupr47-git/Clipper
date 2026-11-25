"""Negative & invariant tests for secrets_store, log scrubber, and cookies lifecycle (S1, S2, S4, DB2, A4)."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from autoclipper.security.secrets_store import (
    SecretInstallError,
    SecretScrubFilter,
    ephemeral_cookies_file,
    scrub_secrets,
    secrets_store,
    verify_token_constant_time,
)


def test_namespaced_account_isolation(tmp_path: Path):
    """A4: Keyring/fallback entries are strictly isolated per platform+account_id."""
    store = secrets_store(storage_path=tmp_path / "creds.json", use_keyring=False)
    store.set_account_secret("youtube", "acct_1", "access_token", "tok_for_acct_1")
    store.set_account_secret("youtube", "acct_2", "access_token", "tok_for_acct_2")

    assert store.get_account_secret("youtube", "acct_1", "access_token") == "tok_for_acct_1"
    assert store.get_account_secret("youtube", "acct_2", "access_token") == "tok_for_acct_2"
    # Non-existent account never falls back to another account
    assert store.get_account_secret("youtube", "acct_3", "access_token") is None


def test_constant_time_token_comparison():
    """DB2: Constant-time digest comparison works identically for match/mismatch."""
    assert verify_token_constant_time("abc123secret", "abc123secret") is True
    assert verify_token_constant_time("abc123secret", "abc123WRONG") is False
    assert verify_token_constant_time("", "abc") is False


def test_central_log_scrubber():
    """S2: Central log scrubber masks Bearer tokens, client secrets, cookies, and signed URLs."""
    raw = (
        "Authorization: Bearer ya29.a0AfH6SMC_SECRET_TOKEN "
        "client_secret=my_top_secret "
        "Cookie: sessionid=evil_cookie_val "
        "https://storage.example.com/clip.mp4?X-Amz-Signature=deadbeef1234&access_token=abc999"
    )
    scrubbed = scrub_secrets(raw)
    assert "ya29.a0AfH6SMC_SECRET_TOKEN" not in scrubbed
    assert "my_top_secret" not in scrubbed
    assert "evil_cookie_val" not in scrubbed
    assert "deadbeef1234" not in scrubbed
    assert "abc999" not in scrubbed

    # Verify logging.Filter integration
    flt = SecretScrubFilter()
    rec = logging.LogRecord("test", logging.INFO, "", 1, "Token Authorization: Bearer secret123", (), None)
    assert flt.filter(rec) is True
    assert "secret123" not in rec.getMessage()


def test_ephemeral_cookies_file_secure_cleanup(tmp_path: Path):
    """S4: Temporary cookies copy is wiped and deleted in finally even on error."""
    user_cookies = tmp_path / "user_cookies.txt"
    user_cookies.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tSECRETVAL\n", encoding="utf-8")

    captured_temp: Path | None = None
    with pytest.raises(RuntimeError):
        with ephemeral_cookies_file(user_cookies) as temp_path:
            captured_temp = temp_path
            assert temp_path.exists()
            assert temp_path != user_cookies
            assert "SECRETVAL" in temp_path.read_text(encoding="utf-8")
            raise RuntimeError("Simulated yt-dlp crash")

    assert captured_temp is not None
    assert not captured_temp.exists()
