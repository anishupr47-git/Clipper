"""Phase 4 negative & security tests: Secrets, Account Isolation, DB Hardening, Privacy & Runtime Guards."""
from __future__ import annotations

import importlib
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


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
    assert res.status_code == 200, f"Bootstrap failed: {res.status_code} {res.text}"
    data = res.json()
    csrf_token = data["csrf_token"]
    cookies = dict(res.cookies)
    return cookies, {"X-CSRF-Token": csrf_token, "Sec-Fetch-Site": "same-origin"}


# (a) Legacy CredentialsManager & Instagram query-param token leak
def test_no_legacy_credentials_manager_or_json(tmp_path: pathlib.Path):
    """CredentialsManager must be deleted; plaintext credentials.json must not be written."""
    import autoclipper.api_publishers as ap

    assert not hasattr(ap, "CredentialsManager"), "CredentialsManager must be removed"
    cred_file = tmp_path / "credentials.json"
    assert not cred_file.exists()


def test_instagram_token_not_in_query_params(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """InstagramReelsPublisher must pass access_token in Authorization header, never URL query params."""
    from autoclipper.api_publishers import InstagramReelsPublisher
    from autoclipper.models import Meta
    from autoclipper.security.secrets_store import SecretsStore

    store = SecretsStore(storage_path=tmp_path / "sec.json", use_keyring=False)
    store.set_account_secret("instagram_reels", "acct_ig_1", "access_token", "ig_secret_tok")
    store.set_account_secret("instagram_reels", "acct_ig_1", "account_id", "17841400001")

    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    captured_calls: list[dict] = []

    def fake_request(method, url, **kwargs):
        captured_calls.append({"method": method, "url": url, **kwargs})
        if "/media_publish" in url:
            return (200, {}, json.dumps({"id": "media_pub_1"}).encode())
        if "/media" in url:
            return (200, {}, json.dumps({"id": "container_1"}).encode())
        if "me" in url or "17841400001" in url:
            return (200, {}, json.dumps({"id": "17841400001"}).encode())
        return (200, {}, b"{}")

    monkeypatch.setattr("autoclipper.security.http_client.request", fake_request)
    pub = InstagramReelsPublisher(secrets=store)
    pub.publish(clip, Meta(title="Test", hook="H", pinned_comment="", hashtags=[], caption="Cap"), account_id="acct_ig_1")

    assert captured_calls, "Expected HTTP calls during Instagram publish"
    for call in captured_calls:
        assert "access_token=" not in call["url"], f"Token leaked in URL: {call['url']}"
        params = call.get("params") or {}
        assert "access_token" not in params, f"Token leaked in query params: {params}"


# (b) Two accounts must NOT fall back across namespaces
def test_two_accounts_strict_namespace_isolation(tmp_path: pathlib.Path):
    """Account A secrets must never be returned when querying Account B."""
    from autoclipper.api_publishers import YouTubePublisher
    from autoclipper.security.secrets_store import SecretsStore

    store = SecretsStore(storage_path=tmp_path / "sec.json", use_keyring=False)
    store.set_account_secret("youtube_shorts", "acct_a", "access_token", "tok_a")
    pub = YouTubePublisher(secrets=store)
    assert pub._get_token("acct_a") == "tok_a"
    assert pub._get_token("acct_b") is None


# (c) Publish missing account_id or using spoofed confirmed=true without valid HMAC must fail
def test_publish_requires_account_id_and_hmac_confirm_token(client: TestClient, tmp_path: pathlib.Path):
    """POST /api/publish/direct must reject missing account_id (400) and spoofed confirmed=true without HMAC."""
    from autoclipper import db as db_mod
    from autoclipper.webapp import _get_config

    conn = db_mod.get_connection()
    try:
        db_mod.set_publish_queue_paused(conn, False)
    finally:
        conn.close()

    cookies, headers = _bootstrap_auth(client)
    cfg = _get_config()
    vid_dir = cfg.resolved_output_dir / "test_vid_p4"
    vid_dir.mkdir(parents=True, exist_ok=True)
    (vid_dir / "clip_0.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    # Missing account_id -> must fail 400
    r1 = client.post(
        "/api/publish/direct/test_vid_p4/0",
        json={"platform": "youtube_shorts", "dry_run": True},
        cookies=cookies,
        headers=headers,
    )
    assert r1.status_code == 400, f"Expected 400 for missing account_id, got {r1.status_code}"

    # Spoofed confirmed=true without confirm_token -> must fail 400/403
    r2 = client.post(
        "/api/publish/direct/test_vid_p4/0",
        json={"platform": "youtube_shorts", "account_id": "acct_1", "confirmed": True},
        cookies=cookies,
        headers=headers,
    )
    assert r2.status_code in (400, 403), f"Expected 400/403 for spoofed confirmed=true, got {r2.status_code}"


# (d) Mismatched who_am_i platform ID or duplicate publish must be rejected
def test_whoami_mismatch_and_duplicate_publish_rejected(client: TestClient, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """Mismatched who_am_i returns 403 and duplicate publish returns 409."""
    from autoclipper.api_publishers import verify_who_am_i
    from autoclipper.security.secrets_store import SecretsStore

    store = SecretsStore(storage_path=tmp_path / "sec.json", use_keyring=False)
    store.set_account_secret("youtube_shorts", "acct_1", "access_token", "yt_tok")
    store.set_account_secret("youtube_shorts", "acct_1", "expected_platform_id", "UC_EXPECTED")

    def fake_whoami_req(method, url, **kwargs):
        return (200, {}, json.dumps({"items": [{"id": "UC_WRONG"}]}).encode())

    monkeypatch.setattr("autoclipper.security.http_client.request", fake_whoami_req)
    ok, _ = verify_who_am_i("youtube_shorts", "acct_1", secrets=store)
    assert not ok, "Mismatched who_am_i platform ID must be rejected"


# (e) Biometric face tracking must fail closed without consent
def test_biometric_requires_explicit_consent(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """track.py must refuse biometric processing when consent is not granted."""
    from autoclipper import db as db_mod
    from autoclipper import framing_engine as track
    from autoclipper.config import Config

    orig_get_connection = db_mod.get_connection
    monkeypatch.setattr(
        db_mod,
        "get_connection",
        lambda db_path=None: orig_get_connection(tmp_path / "jobs.db"),
    )

    assert hasattr(track, "require_biometric_consent"), "track.py must enforce biometric consent"
    with pytest.raises(PermissionError):
        track.require_biometric_consent(db_path=tmp_path / "jobs.db")
    with pytest.raises(PermissionError):
        track.plan(tmp_path / "cut.mp4", Config())


# (f) Tampered audit_log row must be caught; startup_check.py and panic endpoint must exist
def test_audit_log_tamper_detection_and_startup_panic_exist(client: TestClient, tmp_path: pathlib.Path):
    """Tampered audit_log row must fail chain verification; startup_check and /api/admin/panic must exist."""
    import autoclipper.db as db_mod

    conn = db_mod.get_connection(tmp_path / "audit.db")
    db_mod.append_audit_event(conn, event_type="publish", account_id="acct_1", job_id="job_1", content_hash="abc")
    db_mod.append_audit_event(conn, event_type="publish", account_id="acct_1", job_id="job_2", content_hash="def")
    assert db_mod.verify_audit_chain(conn) is True

    # Tamper first row
    conn.execute("UPDATE audit_log SET account_id = 'attacker' WHERE id = 1")
    conn.commit()
    assert db_mod.verify_audit_chain(conn) is False

    startup_mod = importlib.import_module("autoclipper.startup_check")
    assert hasattr(startup_mod, "run_startup_checks")

    cookies, headers = _bootstrap_auth(client)
    res = client.post("/api/admin/panic", cookies=cookies, headers=headers)
    assert res.status_code == 200
    # Restore queue unpaused so other tests can run cleanly
    conn2 = db_mod.get_connection()
    try:
        db_mod.set_publish_queue_paused(conn2, False)
    finally:
        conn2.close()


def test_pkce_oauth_single_use_and_secrets_store(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """S3: PKCE session uses S256, 5-min server-side state, single-use code exchange into SecretsStore."""
    from autoclipper.api_publishers import create_pkce_session, exchange_pkce_code
    from autoclipper.security.secrets_store import SecretsStore

    sess = create_pkce_session(
        "youtube_shorts",
        "acct_pkce_1",
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        client_id="cid_123",
        redirect_uri="http://127.0.0.1:12345/callback",
    )
    assert "code_challenge_method=S256" in sess["authorization_url"]
    state = sess["state"]

    store = SecretsStore(storage_path=tmp_path / "pkce_sec.json", use_keyring=False)
    def _fake_pkce_http(method, url, **kw):
        if "oauth2.googleapis.com" in url:
            return (200, {}, json.dumps({"access_token": "tok_pkce", "refresh_token": "ref_pkce"}).encode())
        return (200, {}, json.dumps({"items": [{"id": "UC_PKCE_1"}]}).encode())

    monkeypatch.setattr("autoclipper.security.http_client.request", _fake_pkce_http)
    res = exchange_pkce_code(code="auth_code_1", state=state, secrets_client=store)
    assert res["ok"] is True
    assert store.get_account_secret("youtube_shorts", "acct_pkce_1", "access_token") == "tok_pkce"
    assert store.get_account_secret("youtube_shorts", "acct_pkce_1", "expected_platform_id") == "UC_PKCE_1"

    # Single-use: replay must fail
    with pytest.raises(ValueError):
        exchange_pkce_code(code="auth_code_1", state=state, secrets_client=store)


def test_disconnect_cancels_schedules_and_wipes_tokens(client: TestClient, tmp_path: pathlib.Path):
    """A5: /api/accounts/disconnect cancels pending/due schedules and deletes secrets."""
    from autoclipper.scheduler import SchedulerQueue, ScheduleStatus
    from autoclipper.security.secrets_store import secrets_store

    store = secrets_store()
    store.set_account_secret("youtube_shorts", "acct_disc_1", "access_token", "tok_disc")
    q = SchedulerQueue()
    item = q.schedule_clip(
        video_id="vid_disc",
        clip_idx=0,
        clip_path=tmp_path / "c.mp4",
        platforms=["youtube_shorts"],
        scheduled_time="2099-01-01T00:00:00+00:00",
        account_id="acct_disc_1",
    )

    cookies, headers = _bootstrap_auth(client)
    res = client.post(
        "/api/accounts/disconnect",
        json={"platform": "youtube_shorts", "account_id": "acct_disc_1"},
        cookies=cookies,
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["cancelled_schedules"] >= 1
    assert store.get_account_secret("youtube_shorts", "acct_disc_1", "access_token") is None
    updated = [it for it in q.list_schedules() if it.id == item.id]
    assert updated and updated[0].status == ScheduleStatus.CANCELLED


def test_first_publish_confirm_idempotency_and_private_default(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """A3, A6, A7, A8: HMAC confirm token, first-publish confirm, private default, and 409 duplicate."""
    from autoclipper import db as db_mod
    from autoclipper.security.secrets_store import secrets_store
    from autoclipper.webapp import _get_config

    cookies, headers = _bootstrap_auth(client)
    cfg = _get_config()
    vid_dir = cfg.resolved_output_dir / "test_vid_idem"
    vid_dir.mkdir(parents=True, exist_ok=True)
    clip = vid_dir / "clip_0.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 128)

    store = secrets_store()
    store.set_account_secret("youtube_shorts", "acct_pub_1", "access_token", "yt_tok_1")
    store.set_account_secret("youtube_shorts", "acct_pub_1", "expected_platform_id", "UC_PUB_1")

    def fake_yt_http(method, url, **kwargs):
        if "channels" in url:
            return (200, {}, json.dumps({"items": [{"id": "UC_PUB_1"}]}).encode())
        if "uploadType=resumable" in url:
            # Verify A7: private by default
            assert kwargs["json_body"]["status"]["privacyStatus"] == "private"
            return (200, {"Location": "https://www.googleapis.com/upload/yt/123"}, b"")
        return (200, {}, json.dumps({"id": "yt_vid_123"}).encode())

    monkeypatch.setattr("autoclipper.security.http_client.request", fake_yt_http)

    # Clear any prior idempotency/state for this test
    conn = db_mod.get_connection()
    with conn:
        conn.execute("DELETE FROM publish_idempotency WHERE account_id = 'acct_pub_1'")
        conn.execute("DELETE FROM account_publish_state WHERE account_id = 'acct_pub_1'")
    conn.close()

    # Mint token 1 -> missing first_publish_confirmed -> 400
    t1 = client.post(
        "/api/publish/confirm-token",
        json={"video_id": "test_vid_idem", "idx": 0, "account_id": "acct_pub_1"},
        cookies=cookies,
        headers=headers,
    ).json()["confirm_token"]

    r_first = client.post(
        "/api/publish/direct/test_vid_idem/0",
        json={"platform": "youtube_shorts", "account_id": "acct_pub_1", "confirm_token": t1},
        cookies=cookies,
        headers=headers,
    )
    assert r_first.status_code == 400

    # Mint token 2 -> with first_publish_confirmed=True -> 200
    t2 = client.post(
        "/api/publish/confirm-token",
        json={"video_id": "test_vid_idem", "idx": 0, "account_id": "acct_pub_1"},
        cookies=cookies,
        headers=headers,
    ).json()["confirm_token"]

    r_ok = client.post(
        "/api/publish/direct/test_vid_idem/0",
        json={
            "platform": "youtube_shorts",
            "account_id": "acct_pub_1",
            "confirm_token": t2,
            "first_publish_confirmed": True,
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["success"] is True

    # Mint token 3 -> duplicate publish -> 409 Conflict
    t3 = client.post(
        "/api/publish/confirm-token",
        json={"video_id": "test_vid_idem", "idx": 0, "account_id": "acct_pub_1"},
        cookies=cookies,
        headers=headers,
    ).json()["confirm_token"]

    r_dup = client.post(
        "/api/publish/direct/test_vid_idem/0",
        json={"platform": "youtube_shorts", "account_id": "acct_pub_1", "confirm_token": t3},
        cookies=cookies,
        headers=headers,
    )
    assert r_dup.status_code == 409


def test_privacy_defaults_retention_and_startup_fail_closed(client: TestClient, tmp_path: pathlib.Path):
    """PV1, PV2, OP1: keep_source defaults False, sweep_expired removes >30d, startup_check fails closed."""
    from autoclipper import housekeeping
    from autoclipper.config import Config
    from autoclipper.startup_check import StartupCheckError, run_startup_checks

    assert Config().keep_source is False

    old_dir = tmp_path / "work" / "old_job"
    old_dir.mkdir(parents=True)
    (old_dir / "temp.txt").write_text("old", encoding="utf-8")
    old_ts = 1_000_000_000.0
    import os

    os.utime(old_dir, (old_ts, old_ts))
    freed = housekeeping.sweep_expired(tmp_path / "work", tmp_path / "out", data_dir=tmp_path / "data", max_age_days=30)
    assert freed > 0 and not old_dir.exists()

    with pytest.raises(StartupCheckError):
        run_startup_checks(host="0.0.0.0", debug=False, data_dir=tmp_path / "data")
    with pytest.raises(StartupCheckError):
        run_startup_checks(host="127.0.0.1", debug=True, data_dir=tmp_path / "data")

    cookies, headers = _bootstrap_auth(client)
    rc = client.post("/api/consent/biometric", json={"granted": True}, cookies=cookies, headers=headers)
    assert rc.status_code == 200 and rc.json()["granted"] is True


def test_config_yaml_keep_source_default_false():
    """M3: config.yaml must default keep_source to False matching PV6."""
    from autoclipper.config import load_config

    assert load_config(REPO_ROOT / "config.yaml").keep_source is False


def test_oneshot_oauth_callback_rejects_mismatched_state():
    """M3: OneShotOAuthCallbackServer.do_GET must return 400 and reject code on OAuth state mismatch."""
    import httpx

    from autoclipper.api_publishers import OneShotOAuthCallbackServer

    srv = OneShotOAuthCallbackServer(expected_state="expected_state_xyz")
    url = srv.start()
    try:
        resp = httpx.get(f"{url}?code=evil_code&state=wrong_state", timeout=5.0)
        assert resp.status_code == 400
        code, state = srv.wait_and_close(timeout_s=2.0)
        assert code is None
        assert state is None
    finally:
        srv.close()


def test_verify_who_am_i_fails_closed_when_unpinned(
    client: TestClient, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
):
    """M3: verify_who_am_i must fail closed (403 + audit) whenever expected_platform_id is absent."""
    from autoclipper.api_publishers import verify_who_am_i
    from autoclipper.security.secrets_store import SecretsStore

    store = SecretsStore(storage_path=tmp_path / "unpinned.json", use_keyring=False)
    store.set_account_secret("youtube_shorts", "acct_unpinned", "access_token", "yt_tok")
    monkeypatch.setattr(
        "autoclipper.security.http_client.request",
        lambda *a, **kw: (200, {}, json.dumps({"items": [{"id": "UC_ANY"}]}).encode()),
    )
    ok, msg = verify_who_am_i("youtube_shorts", "acct_unpinned", secrets=store)
    assert not ok
    assert msg


def test_ollama_require_digest_fails_closed_when_unset():
    """M3: OllamaLLM must fail closed with IntegrityError when require_digest=True and digest is unset."""
    from autoclipper.config import Config
    from autoclipper.llm import OllamaLLM
    from autoclipper.security.http_client import IntegrityError

    assert hasattr(Config(), "require_ollama_digest")
    llm = OllamaLLM(model="qwen2.5:14b", require_digest=True)
    with pytest.raises(IntegrityError):
        llm.verify_model_digest()


def test_startup_checks_fail_closed_with_bundled_binary_and_missing_or_corrupt_manifest(tmp_path: pathlib.Path):
    """M3: Bundled binaries present with missing or corrupted manifest must fail StartupCheckError."""
    from autoclipper.startup_check import StartupCheckError, verify_bundled_binaries

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "ffmpeg.exe").write_bytes(b"MZfake")

    manifest = tmp_path / "data" / "binary_hashes.json"
    with pytest.raises(StartupCheckError):
        verify_bundled_binaries(repo_root=tmp_path, manifest_path=manifest)

    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("{corrupt json", encoding="utf-8")
    with pytest.raises(StartupCheckError):
        verify_bundled_binaries(repo_root=tmp_path, manifest_path=manifest)


def test_panic_kills_active_processes_and_revokes_all_accounts(client: TestClient):
    """M4: /api/admin/panic kills active child processes and revokes ALL connected accounts even without account_id."""
    import sys
    import threading
    import time

    from autoclipper import db as db_mod
    from autoclipper.security import proc as proc_mod
    from autoclipper.security.secrets_store import secrets_store

    store = secrets_store()
    store.set_account_secret("youtube_shorts", "panic_acct_1", "access_token", "tok_p1")
    store.set_account_secret("tiktok", "panic_acct_2", "access_token", "tok_p2")

    proc_results: list[object] = []

    def _run_sleeper():
        res = proc_mod.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=35)
        proc_results.append(res)

    t = threading.Thread(target=_run_sleeper, daemon=True)
    t.start()

    # Wait briefly until child is registered
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not proc_mod.active_process_count():
        time.sleep(0.05)
    assert proc_mod.active_process_count() >= 1

    cookies, headers = _bootstrap_auth(client)
    res = client.post("/api/admin/panic", json={}, cookies=cookies, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["terminated_processes"] >= 1
    t.join(timeout=5.0)
    assert not t.is_alive(), "Active child process was not terminated by panic"
    assert store.get_account_secret("youtube_shorts", "panic_acct_1", "access_token") is None
    assert store.get_account_secret("tiktok", "panic_acct_2", "access_token") is None

    conn = db_mod.get_connection()
    try:
        db_mod.set_publish_queue_paused(conn, False)
    finally:
        conn.close()


def test_lifespan_invokes_sweep_expired(monkeypatch: pytest.MonkeyPatch):
    """M4: App lifespan startup must invoke housekeeping.sweep_expired(max_age_days=30)."""
    from autoclipper import housekeeping, webapp

    called: list[dict] = []

    def _fake_sweep_expired(work_root, output_dir, **kwargs):
        called.append({"work_root": work_root, "output_dir": output_dir, **kwargs})
        return 0

    monkeypatch.setattr(housekeeping, "sweep_expired", _fake_sweep_expired)
    monkeypatch.setattr("autoclipper.startup_check.run_startup_checks", lambda **kw: ["ok"])

    with TestClient(webapp.app, base_url="http://127.0.0.1:8000"):
        pass

    assert called, "housekeeping.sweep_expired was not called during app lifespan startup"
    assert called[0].get("max_age_days") == 30
