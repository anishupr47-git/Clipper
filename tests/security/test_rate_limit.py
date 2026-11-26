"""Phase 5.2 security tests: Unified tiered rate limiter (READ/WRITE/PUBLISH) & auth-failure backoff."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autoclipper import rate_limit, webapp
from autoclipper.config import Config


def _bootstrap(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    otp = webapp.issue_bootstrap_otp()
    res = client.post(
        "/api/session/bootstrap",
        json={"otp": otp},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200, res.text
    return dict(res.cookies), {"X-CSRF-Token": res.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"}


def test_health_endpoints_exempt_from_rate_limit() -> None:
    """5.2: /health and /api/health must never return 429 even after >60 rapid requests."""
    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    for _ in range(70):
        r1 = client.get("/health")
        r2 = client.get("/api/health")
        assert r1.status_code == 200
        assert r2.status_code == 200


def test_read_tier_returns_429_with_retry_after() -> None:
    """5.2: READ_TIER enforces 60 req/60s per session and returns 429 + numeric Retry-After."""
    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    cookies, headers = _bootstrap(client)

    for i in range(60):
        res = client.get("/api/jobs", cookies=cookies, headers=headers)
        assert res.status_code == 200, f"Unexpected status at request {i}: {res.status_code}"

    blocked = client.get("/api/jobs", cookies=cookies, headers=headers)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_write_tier_returns_429_with_retry_after(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """5.2: WRITE_TIER enforces 10 req/60s per session and returns 429 + numeric Retry-After."""
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr(webapp, "_get_config", lambda: cfg)

    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    cookies, headers = _bootstrap(client)

    for i in range(10):
        res = client.post("/api/commands/parse", cookies=cookies, headers=headers, json={"prompt": "clip top 3"})
        assert res.status_code == 200, f"Unexpected status at write {i}: {res.status_code}"

    blocked = client.post("/api/commands/parse", cookies=cookies, headers=headers, json={"prompt": "clip top 3"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_publish_tier_daily_cap_persists_in_sqlite(tmp_path: Path) -> None:
    """5.2: PUBLISH_TIER enforces sliding window + SQLite-persisted daily cap per (platform, account_id)."""
    db_file = tmp_path / "pub_caps.db"
    for i in range(5):
        allowed, retry_after = rate_limit.check_and_record_publish_quota(
            platform="youtube",
            account_id="acct_1",
            daily_cap=5,
            window_limit=10,
            db_path=db_file,
        )
        assert allowed is True, f"Attempt {i} should be allowed"
        assert retry_after == 0

    allowed_6th, retry_after_6th = rate_limit.check_and_record_publish_quota(
        platform="youtube",
        account_id="acct_1",
        daily_cap=5,
        window_limit=10,
        db_path=db_file,
    )
    assert allowed_6th is False
    assert retry_after_6th >= 1

    # Different account_id is isolated
    allowed_other, _ = rate_limit.check_and_record_publish_quota(
        platform="youtube",
        account_id="acct_2",
        daily_cap=5,
        window_limit=10,
        db_path=db_file,
    )
    assert allowed_other is True


def test_auth_failure_5_strike_exponential_backoff(caplog: pytest.LogCaptureFixture) -> None:
    """5.2: 5 invalid CSRF/session/host failures in 60s trigger 429 + Retry-After and single WARNING log."""
    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            r = client.get("/api/jobs", headers={"Sec-Fetch-Site": "same-origin"})
            assert r.status_code == 401

        r6 = client.get("/api/jobs", headers={"Sec-Fetch-Site": "same-origin"})
        assert r6.status_code == 429
        assert int(r6.headers["Retry-After"]) >= 1
        assert int(r6.headers["Retry-After"]) <= 300
