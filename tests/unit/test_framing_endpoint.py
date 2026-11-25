import shutil

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import load_config
from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


@pytest.fixture(autouse=True)
def cleanup_test_framing_artifacts():
    cfg = load_config()
    for vid in ("testvid1234", "testviddefault"):
        shutil.rmtree(cfg.resolved_output_dir / vid, ignore_errors=True)
        shutil.rmtree(cfg.resolved_work_dir / vid, ignore_errors=True)
    yield
    for vid in ("testvid1234", "testviddefault"):
        shutil.rmtree(cfg.resolved_output_dir / vid, ignore_errors=True)
        shutil.rmtree(cfg.resolved_work_dir / vid, ignore_errors=True)


def test_get_framing_default():
    res = client.get("/api/clips/testviddefault/0/framing")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "framing" in data
    assert data["framing"]["canvas"] == [1080, 1920]
    assert data["framing"]["fidelity"] == "complete"


def test_post_framing_validation_and_clamping():
    # Valid custom crop
    payload = {
        "canvas": [1080, 1920],
        "backdrop": {"type": "blur", "brightness": -0.06},
        "panels": [
            {
                "src": [0.15, 0.0, 0.5625, 1.0],
                "dst": [0.0, 0.0, 1.0, 1.0],
                "fit": "cover",
                "focus": [0.5, 0.5],
            }
        ],
    }
    res = client.post("/api/clips/testvid1234/0/framing", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["framing"]["fidelity"] == "user_cropped"
    assert len(data["framing"]["panels"]) == 1

    # Over 4 panels rejected with 422
    too_many_panels = {
        "canvas": [1080, 1920],
        "panels": [
            {"src": [0, 0, 0.5, 0.5], "dst": [0, 0, 0.5, 0.5], "fit": "contain"} for _ in range(5)
        ],
    }
    res_too_many = client.post("/api/clips/testvid1234/0/framing", json=too_many_panels)
    assert res_too_many.status_code == 422

    # Invalid fit mode rejected with 422
    bad_fit = {
        "canvas": [1080, 1920],
        "panels": [
            {"src": [0, 0, 1, 1], "dst": [0, 0, 1, 1], "fit": "distort"}
        ],
    }
    res_bad_fit = client.post("/api/clips/testvid1234/0/framing", json=bad_fit)
    assert res_bad_fit.status_code == 422


def test_post_framing_upscale_warning():
    # Small crop window that requires large upscale > 2.5x
    small_crop = {
        "canvas": [1080, 1920],
        "panels": [
            {"src": [0.4, 0.4, 0.1, 0.1], "dst": [0.0, 0.0, 1.0, 1.0], "fit": "contain"}
        ],
    }
    res = client.post("/api/clips/testvid1234/0/framing", json=small_crop)
    assert res.status_code == 200
    data = res.json()
    assert len(data["warnings"]) > 0
    assert any("soft" in w.lower() for w in data["warnings"])


def test_post_framing_with_overlays():
    payload = {
        "canvas": [1080, 1920],
        "panels": [
            {"src": [0.0, 0.0, 1.0, 1.0], "dst": [0.0, 0.0, 1.0, 1.0], "fit": "contain"}
        ],
        "overlays": [
            {
                "id": "banner_0",
                "type": "banner",
                "text": "TEST HEADLINE BANNER",
                "rect": [0.1, 0.12, 0.8, 0.08],
                "font": {"family": "Montserrat-ExtraBold", "size_px": 56},
                "style": "viral_pill",
                "timing": {"mode": "first", "seconds": 5},
            }
        ],
    }
    res = client.post("/api/clips/testvid1234/0/framing", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "overlays" in data["framing"]
    assert len(data["framing"]["overlays"]) == 1
    assert data["framing"]["overlays"][0]["text"] == "TEST HEADLINE BANNER"

    # Verify retrieval
    get_res = client.get("/api/clips/testvid1234/0/framing")
    assert get_res.status_code == 200
    get_data = get_res.json()
    assert get_data["framing"]["overlays"][0]["text"] == "TEST HEADLINE BANNER"


def test_api_overlay_preview_dual_fields():
    payload = {
        "id": "b1",
        "type": "banner",
        "text": "VIRAL HOOK PREVIEW",
        "rect": [0.1, 0.12, 0.8, 0.08],
        "font": {"family": "Montserrat-ExtraBold", "size_px": 56},
        "style": "viral_pill",
        "timing": {"mode": "first", "seconds": 5.0},
    }
    res = client.post("/api/overlays/preview", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "data_url" in data
    assert "preview_data_uri" in data
    assert data["data_url"] == data["preview_data_uri"]
    assert data["data_url"].startswith("data:image/png;base64,")

