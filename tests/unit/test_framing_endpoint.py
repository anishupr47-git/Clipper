import shutil
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from autoclipper.config import load_config
from autoclipper.webapp import app

client = TestClient(app)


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
