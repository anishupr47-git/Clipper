"""Tests for search/api.py REST endpoints and per-session rate limiting.

Governed by FINAL_PLAN.md Section 2, Section 4, and User Security Requirements.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from autoclipper.search.api import SessionRateLimiter
from autoclipper.search.core import Sent
from autoclipper.search.embed import MockEmbedder
from autoclipper.search.index import build_search_index
from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_session_rate_limiter_isolation():
    """Verify rate limits are partitioned strictly by session token, never per IP."""
    limiter = SessionRateLimiter(rate_per_s=1.0, capacity=2)

    token_a = "session_user_alice"
    token_b = "session_user_bob"

    # Alice uses up capacity 2
    assert limiter.check(token_a) is True
    assert limiter.check(token_a) is True
    assert limiter.check(token_a) is False  # Exceeded

    # Bob should still have full capacity available
    assert limiter.check(token_b) is True
    assert limiter.check(token_b) is True
    assert limiter.check(token_b) is False


def test_ask_api_rate_limiting_http_429():
    with patch("autoclipper.search.api.session_limiter.check", return_value=False):
        resp = client.get("/api/ask?video_id=any&q=test", headers={"x-session-token": "test-token"})
        assert resp.status_code == 429
        data = resp.json()
        assert data["ok"] is False
        assert "Rate limit exceeded" in data["error"]


def test_ask_api_missing_video(tmp_path: Path):
    with patch("autoclipper.search.api.load_config") as mock_cfg:
        mock_obj = mock_cfg.return_value
        mock_obj.resolved_work_dir = tmp_path

        resp = client.get("/api/ask?video_id=nonexistent&q=hello")
        assert resp.status_code == 404
        data = resp.json()
        assert data["ok"] is False
        assert "No transcript" in data["error"]


def test_ask_api_search_and_coverage_success(tmp_path: Path):
    work_dir = tmp_path / "work"
    vid_dir = work_dir / "vid_demo"
    idx_dir = vid_dir / "search_index"
    vid_dir.mkdir(parents=True, exist_ok=True)

    sents = [
        Sent(0.0, 5.0, "Welcome to the exciting gaming finals."),
        Sent(10.0, 18.0, "He screams and smashes the mouse in rage quit!"),
    ]
    embedder = MockEmbedder(model_name="nomic-embed-text", dim=768)
    build_search_index(idx_dir, sents, embedder)

    with patch("autoclipper.search.api.load_config") as mock_cfg:
        mock_obj = mock_cfg.return_value
        mock_obj.resolved_work_dir = work_dir

        with patch("autoclipper.search.api.OllamaEmbedder", return_value=embedder):
            # Test GET /api/ask
            resp = client.get("/api/ask?video_id=vid_demo&q=rage+quit")
            assert resp.status_code == 200
            data = resp.json()
            assert data["ok"] is True
            assert data["video_id"] == "vid_demo"
            assert len(data["hits"]) >= 1
            assert "rage" in data["hits"][0]["matched_terms"] or "screams" in data["hits"][0]["matched_terms"]
            assert "coverage" in data

            # Test GET /api/ask/coverage
            cov_resp = client.get("/api/ask/coverage?video_id=vid_demo")
            assert cov_resp.status_code == 200
            cov_data = cov_resp.json()
            assert cov_data["ok"] is True
            assert cov_data["indexed"] is True
            assert len(cov_data["coverage"]) >= 1
