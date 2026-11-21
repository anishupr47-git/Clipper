"""Unit tests for autoclipper.webapp FastAPI endpoints."""

from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from autoclipper.webapp import app, _new_job, _job_log, _job_done, _JOBS

client = TestClient(app)


def test_webapp_index():
    response = client.get("/")
    assert response.status_code == 200
    assert "AutoClipper" in response.text
    assert "upload-zone" in response.text


def test_webapp_status_not_found():
    response = client.get("/api/status/invalid99")
    assert response.status_code == 404


def test_webapp_status_existing():
    job_id = _new_job("testvideo11")
    _job_log(job_id, "Test log message")
    response = client.get(f"/api/status/{job_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["state"] == "running"
    assert data["video_id"] == "testvideo11"
    assert "Test log message" in data["log"]


def test_webapp_cancel():
    job_id = _new_job("testvideo22")
    response = client.post(f"/api/cancel/{job_id}")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    # Verify job state changed to error/cancelled
    assert _JOBS[job_id]["state"] == "error"


def test_webapp_clear():
    with patch("autoclipper.housekeeping.release_in_process") as mock_rel, \
         patch("autoclipper.housekeeping.vram_used_mb", return_value=1200):
        response = client.post("/api/clear")
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is True
        assert data["vram_mb"] == 1200
        mock_rel.assert_called_once()
