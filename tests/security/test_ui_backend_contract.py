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

    # A2 expected_platform_id inputs in Accounts modal & saveAccountsCredentials
    assert "expected_platform_id" in js
    for elem_id in ("input-yt-expected-id", "input-tt-expected-id", "input-ig-expected-id", "input-x-expected-id"):
        assert elem_id in html
        assert elem_id in js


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

    # Mock platform HTTP calls (who_am_i + resumable upload) BEFORE saving credentials
    live_channel_id = "UC_CONTRACT_1"

    def fake_yt_http(method, url, **kwargs):
        if "channels" in url:
            return (200, {}, json.dumps({"items": [{"id": live_channel_id}]}).encode())
        if "uploadType=resumable" in url:
            return (200, {"Location": "https://www.googleapis.com/upload/yt/contract"}, b"")
        return (200, {}, json.dumps({"id": "yt_contract_99"}).encode())

    monkeypatch.setattr("autoclipper.security.http_client.request", fake_yt_http)

    # 1. saveAccountsCredentials payload shape WITHOUT manual expected_platform_id backdoor
    r_set = client.post(
        "/api/publish/credentials",
        json={
            "platform": "youtube_shorts",
            "account_id": "contract_acct_1",
            "access_token": "tok_contract_yt",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_set.status_code == 200, r_set.text
    assert secrets_store().get_account_secret("youtube_shorts", "contract_acct_1", "expected_platform_id") == "UC_CONTRACT_1"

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

    # 4b. Subsequent account mismatch must still trigger 403 from verify_who_am_i
    live_channel_id = "UC_WRONG_HIJACKED"
    r_tok_mismatch = client.post(
        "/api/publish/confirm-token",
        json={"video_id": "contract_vid_1", "idx": 0, "account_id": "contract_acct_1"},
        cookies=cookies,
        headers=headers,
    )
    assert r_tok_mismatch.status_code == 200
    r_pub_mismatch = client.post(
        "/api/publish/direct/contract_vid_1/0",
        json={
            "account_id": "contract_acct_1",
            "platform": "youtube_shorts",
            "dry_run": False,
            "confirm_token": r_tok_mismatch.json()["confirm_token"],
            "first_publish_confirmed": True,
            "visibility": "private",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_pub_mismatch.status_code == 403, f"Expected 403 on who_am_i mismatch, got {r_pub_mismatch.status_code}: {r_pub_mismatch.text}"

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


def test_pkce_and_credentials_pin_expected_platform_id_and_fail_closed(
    client: TestClient, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
):
    """A2: PKCE exchange and manual credentials must resolve & pin expected_platform_id, failing closed on lookup failure."""
    from autoclipper.api_publishers import create_pkce_session, exchange_pkce_code
    from autoclipper.security.secrets_store import SecretsStore

    store = SecretsStore(storage_path=tmp_path / "pkce_pin.json", use_keyring=False)
    sess = create_pkce_session(
        "youtube_shorts",
        "acct_pkce_pin",
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        client_id="cid_pin",
        redirect_uri="http://127.0.0.1:12345/callback",
    )

    def _fail_whoami(method, url, **kwargs):
        if "oauth2.googleapis.com" in url:
            return (200, {}, json.dumps({"access_token": "tok_unpinned"}).encode())
        return (500, {}, b"error")

    monkeypatch.setattr("autoclipper.security.http_client.request", _fail_whoami)
    with pytest.raises(RuntimeError):
        exchange_pkce_code(code="c1", state=sess["state"], secrets_client=store)
    assert store.get_account_secret("youtube_shorts", "acct_pkce_pin", "access_token") is None

    # Manual credentials without expected_platform_id must also fail closed if who_am_i fails
    cookies, headers = _bootstrap_auth(client)
    r_fail = client.post(
        "/api/publish/credentials",
        json={
            "platform": "youtube_shorts",
            "account_id": "acct_manual_fail",
            "access_token": "tok_bad",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_fail.status_code == 400


def test_rights_attestation_ui_contract_fail_closed_and_audit_log(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """X1: Studio UI must have unchecked #rights-attested checkbox, app.js wires it, and /api/run audits attested URLs."""
    import re

    from autoclipper import db as db_mod

    html = INDEX_HTML.read_text(encoding="utf-8")
    js = APP_JS.read_text(encoding="utf-8")

    # 1. index.html contains unchecked #rights-attested checkbox inside URL ingest controls, no inline style=/on*=
    m = re.search(r'<input\b[^>]*\bid=["\']rights-attested["\'][^>]*>', html, re.I)
    assert m is not None, "Missing #rights-attested input in index.html"
    tag = m.group(0)
    assert re.search(r'\btype=["\']checkbox["\']', tag, re.I), f"#rights-attested must be type=checkbox: {tag}"
    assert not re.search(r'\bchecked\b', tag, re.I), f"#rights-attested must be unchecked by default: {tag}"
    assert not re.search(r'\b(style|on[a-z]+)\s*=', tag, re.I), f"Inline style/on* forbidden on #rights-attested: {tag}"

    # 2. app.js reads #rights-attested and appends rights_attested to /api/run FormData
    assert "rights-attested" in js, "app.js must reference #rights-attested"
    assert "rights_attested" in js, "app.js must append rights_attested to FormData"

    # 3. Backend /api/run fail-closed (403) when unchecked/omitted, 200 + audit_log when checked
    monkeypatch.setattr("autoclipper.webapp._ensure_queue_worker", lambda: None)
    cookies, headers = _bootstrap_auth(client)

    conn = db_mod.get_connection()
    try:
        before_rows = conn.execute(
            "SELECT COUNT(*) AS cnt FROM audit_log WHERE event_type = 'rights_attested'"
        ).fetchone()["cnt"]
    finally:
        conn.close()

    unapproved_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    expected_detail = (
        "Source channel is not approved in sources.yaml — "
        "check the Rights Attestation box or upload a local video file."
    )

    # Omitted rights_attested -> fail-closed 403
    r_omitted = client.post(
        "/api/run",
        data={"source": unapproved_url, "channel_id": "UC_UNAPPROVED_X1"},
        cookies=cookies,
        headers=headers,
    )
    assert r_omitted.status_code == 403, f"Expected 403 when omitted, got {r_omitted.status_code}: {r_omitted.text}"
    assert r_omitted.json().get("detail") == expected_detail

    # Explicit rights_attested=false -> fail-closed 403
    r_false = client.post(
        "/api/run",
        data={"source": unapproved_url, "channel_id": "UC_UNAPPROVED_X1", "rights_attested": "false"},
        cookies=cookies,
        headers=headers,
    )
    assert r_false.status_code == 403, f"Expected 403 when false, got {r_false.status_code}: {r_false.text}"
    assert r_false.json().get("detail") == expected_detail

    # Explicit rights_attested=true -> 200 queued + audit_log entry
    r_true = client.post(
        "/api/run",
        data={"source": unapproved_url, "channel_id": "UC_UNAPPROVED_X1", "rights_attested": "true"},
        cookies=cookies,
        headers=headers,
    )
    assert r_true.status_code == 200, f"Expected 200 when rights_attested=true, got {r_true.status_code}: {r_true.text}"
    body = r_true.json()
    assert body.get("status") == "queued"
    assert body.get("job_id")

    conn = db_mod.get_connection()
    try:
        rows = conn.execute(
            "SELECT event_type, account_id, job_id, content_hash FROM audit_log "
            "WHERE event_type = 'rights_attested' ORDER BY id DESC"
        ).fetchall()
        assert len(rows) == before_rows + 1, f"Expected new rights_attested audit_log row, got {len(rows)} vs {before_rows}"
        latest = rows[0]
        assert latest["event_type"] == "rights_attested"
        assert latest["job_id"] == body["job_id"]
        assert len(latest["content_hash"]) == 64
        assert db_mod.verify_audit_chain(conn) is True
    finally:
        conn.close()
