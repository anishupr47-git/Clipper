import json
import shutil

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import load_config
from autoclipper.webapp import app, issue_bootstrap_otp

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    boot = client.post(
        "/api/session/bootstrap",
        json={"otp": issue_bootstrap_otp()},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


@pytest.fixture(autouse=True)
def setup_teardown_test_dirs():
    cfg = load_config()
    test_dir = cfg.resolved_output_dir / "testassistvid"
    test_dir.mkdir(parents=True, exist_ok=True)
    clip_file = test_dir / "clip_0.mp4"
    clip_file.write_bytes(b"dummy mp4 content")

    meta_file = test_dir / "upload_metadata.json"
    meta_payload = {
        "clips": [
            {
                "title": "Epic Gaming Play #1",
                "hook": "Wait until the end",
                "hashtags": ["#gaming", "#epic", "#viral"],
                "pinned_comment": "Sub for more clips!",
                "caption": "Insane clutch moment",
            }
        ]
    }
    meta_file.write_text(json.dumps(meta_payload), encoding="utf-8")

    yield

    shutil.rmtree(test_dir, ignore_errors=True)
    posts_csv = cfg.resolved_output_dir / "posts.csv"
    if posts_csv.is_file():
        try:
            posts_csv.unlink()
        except Exception:
            pass


def test_publish_credentials_status_and_test():
    res_anon = client.get("/api/publish/credentials")
    assert res_anon.status_code == 200
    assert res_anon.json()["accounts"] == {}

    res = client.get("/api/publish/credentials?account_id=acct_1")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["account_id"] == "acct_1"
    assert "youtube_shorts" in data
    assert "tiktok" in data

    # Test endpoint for unconfigured platform returns 400
    test_res = client.post("/api/publish/credentials/test", json={"platform": "tiktok", "account_id": "acct_1"})
    assert test_res.status_code in (200, 400)


def test_publish_assist_endpoint():
    res = client.post("/api/publish/testassistvid/0/assist", json={"platform": "youtube"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["name"] == "YouTube Shorts"
    assert "studio.youtube.com" in data["upload_url"]
    assert "Epic Gaming Play #1" in data["metadata"]["bundle_text"]
    assert "#gaming" in data["metadata"]["bundle_text"]
    assert data["metadata"]["pinned_comment"] == "Sub for more clips!"

    # Instagram platform routing
    res_ig = client.post("/api/publish/testassistvid/0/assist", json={"platform": "instagram"})
    assert res_ig.status_code == 200
    data_ig = res_ig.json()
    assert data_ig["name"] == "Instagram Reels"
    assert "instagram.com" in data_ig["upload_url"]


def test_publish_reveal_endpoint():
    res = client.post("/api/publish/testassistvid/0/reveal")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "clip_0.mp4" in data["path"]


def test_clip_mark_posted_endpoint():
    from autoclipper import db as db_mod

    res = client.post("/api/clips/testassistvid/0/mark-posted", json={"platform": "youtube"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["posted"] is True

    conn = db_mod.get_connection()
    try:
        rows = conn.execute(
            "SELECT event_type, job_id FROM audit_log WHERE job_id = ?",
            ("testassistvid:0",),
        ).fetchall()
        assert any("youtube" in str(r["event_type"]) for r in rows)
    finally:
        conn.close()
