"""H1 contract tests: verify app.js publish/schedule/credentials flows match backend FastAPI schemas."""
from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
APP_JS = REPO_ROOT / "src" / "autoclipper" / "static" / "app.js"
INDEX_HTML = REPO_ROOT / "src" / "autoclipper" / "templates" / "index.html"


@pytest.fixture(scope="module")
def client():
    from autoclipper.webapp import app

    return TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)


def _bootstrap_auth(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    from autoclipper.webapp import issue_bootstrap_otp

    otp = issue_bootstrap_otp()
    res = client.post(
        "/api/session/bootstrap",
        json={"otp": otp},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200
    return dict(res.cookies), {"X-CSRF-Token": res.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"}


def test_app_js_and_index_html_use_phase4_account_and_publish_schemas():
    """H1: app.js and index.html must align with Phase 4 account_id, confirm-token, publish, and schedule schemas."""
    js = APP_JS.read_text(encoding="utf-8")
    html = INDEX_HTML.read_text(encoding="utf-8")

    # Active account_id state and UI input
    assert "getActiveAccountId" in js
    assert "accounts-account-id" in html
    assert "pub-account-id" in html

    # Confirm-token flow before direct publish + exact api_publish_direct field names
    assert "/api/publish/confirm-token" in js
    assert "confirm_token" in js
    assert "first_publish_confirmed" in js
    assert "visibility" in js
    assert "privacy_status" not in js

    # Canonical platform keys in credentials status/load
    assert "youtube_shorts" in js
    assert "instagram_reels" in js
    assert "/api/publish/credentials?account_id=" in js
    assert "YOUTUBE_ACCESS_TOKEN" not in js


def test_ui_payload_contract_end_to_end(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """H1: Exact payloads constructed by app.js pass end-to-end against real FastAPI Phase 4 routes."""
    from autoclipper import db as db_mod
    from autoclipper.security.secrets_store import secrets_store
    from autoclipper.webapp import _get_config

    conn = db_mod.get_connection()
    try:
        db_mod.set_publish_queue_paused(conn, False)
        with conn:
            conn.execute("DELETE FROM publish_idempotency WHERE account_id = 'contract_acct_1'")
            conn.execute("DELETE FROM account_publish_state WHERE account_id = 'contract_acct_1'")
    finally:
        conn.close()

    cookies, headers = _bootstrap_auth(client)
    cfg = _get_config()
    vid_dir = cfg.resolved_output_dir / "contract_vid_1"
    vid_dir.mkdir(parents=True, exist_ok=True)
    (vid_dir / "clip_0.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    # 1. saveAccountsCredentials payload shape
    r_set = client.post(
        "/api/publish/credentials",
        json={
            "platform": "youtube_shorts",
            "account_id": "contract_acct_1",
            "access_token": "tok_contract_yt",
            "expected_platform_id": "UC_CONTRACT_1",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_set.status_code == 200, r_set.text

    # 2. checkCredentialsStatus / loadAccountsCredentials query shape
    r_stat = client.get("/api/publish/credentials?account_id=contract_acct_1", cookies=cookies, headers=headers)
    assert r_stat.status_code == 200
    stat = r_stat.json()
    assert stat["youtube_shorts"] is True
    assert "tiktok" in stat and "instagram_reels" in stat and "x" in stat

    # 3. testAccountConnection payload shape
    r_test = client.post(
        "/api/publish/credentials/test",
        json={"platform": "youtube_shorts", "account_id": "contract_acct_1"},
        cookies=cookies,
        headers=headers,
    )
    assert r_test.status_code == 200, r_test.text

    # 4. executeDirectPublish: confirm-token -> direct publish
    def fake_yt_http(method, url, **kwargs):
        if "channels" in url:
            return (200, {}, json.dumps({"items": [{"id": "UC_CONTRACT_1"}]}).encode())
        if "uploadType=resumable" in url:
            return (200, {"Location": "https://www.googleapis.com/upload/yt/contract"}, b"")
        return (200, {}, json.dumps({"id": "yt_contract_99"}).encode())

    monkeypatch.setattr("autoclipper.security.http_client.request", fake_yt_http)

    r_tok = client.post(
        "/api/publish/confirm-token",
        json={"video_id": "contract_vid_1", "idx": 0, "account_id": "contract_acct_1"},
        cookies=cookies,
        headers=headers,
    )
    assert r_tok.status_code == 200, r_tok.text
    confirm_token = r_tok.json()["confirm_token"]

    r_pub = client.post(
        "/api/publish/direct/contract_vid_1/0",
        json={
            "account_id": "contract_acct_1",
            "platform": "youtube_shorts",
            "dry_run": False,
            "confirm_token": confirm_token,
            "first_publish_confirmed": True,
            "visibility": "private",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_pub.status_code == 200, r_pub.text
    assert r_pub.json()["success"] is True

    # 5. schedulePost payload shape
    r_sched = client.post(
        "/api/schedules",
        json={
            "video_id": "contract_vid_1",
            "account_id": "contract_acct_1",
            "clip_idx": 0,
            "platforms": ["youtube_shorts"],
            "scheduled_time": "2099-01-01T18:00:00.000Z",
            "title": "Contract Test",
            "caption": "Contract Caption",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_sched.status_code == 200, r_sched.text
    sched_id = r_sched.json()["item"]["id"]
    client.delete(f"/api/schedules/{sched_id}", cookies=cookies, headers=headers)
    secrets_store().delete_account_secret("youtube_shorts", "contract_acct_1", "access_token")
    secrets_store().delete_account_secret("youtube_shorts", "contract_acct_1", "expected_platform_id")
