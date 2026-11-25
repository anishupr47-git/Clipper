"""Tests for AutoClipper Wizard Surfaces (CLI & Web UI Setup Endpoints).

Governed by V3_PLAN.md Phase 1A Task 1.7.
Verifies 'autoclipper setup' flags (--check, --plan, --dry-run, --verify),
'autoclipper diag' path/username sanitization, and Web UI setup endpoints.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from autoclipper.cli import app
from autoclipper.webapp import app as web_app

runner = CliRunner()
client = TestClient(web_app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_cli_setup_check_json():
    result = runner.invoke(app, ["setup", "--check", "--json"])
    assert result.exit_code in (0, 1)
    data = json.loads(result.stdout)
    assert "profile" in data
    assert "review" in data
    assert "overall" in data["review"]


def test_cli_setup_plan_json():
    result = runner.invoke(app, ["setup", "--plan", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert "plan" in data
    assert "recommendation" in data
    assert "items" in data["plan"]


def test_cli_setup_dry_run():
    result = runner.invoke(app, ["setup", "--dry-run", "--json", "--yes"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert "results" in data
    for res in data["results"]:
        assert res["skipped"] is True


def test_cli_diag_sanitization(tmp_path: Path):
    diag_file = tmp_path / "test_diag.json"
    result = runner.invoke(app, ["diag", "--output", str(diag_file)])
    assert result.exit_code == 0
    assert diag_file.is_file()

    content = diag_file.read_text(encoding="utf-8")
    assert "<USER_DIR>" in content
    # Ensure raw username path is not exposed
    assert "C:\\Users\\user" not in content

    # Test stdout JSON
    res_json = runner.invoke(app, ["diag", "--json"])
    assert res_json.exit_code == 0
    data = json.loads(res_json.stdout)
    assert "profile" in data
    assert "timestamp" in data


def test_webapp_setup_review_endpoint():
    resp = client.get("/api/setup/review")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "profile" in data
    assert "review" in data
    assert "recommendation" in data
    assert "plan" in data


def test_webapp_setup_run_dry_run():
    resp = client.post("/api/setup/run?dry_run=true")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "results" in data


def test_webapp_setup_diag_endpoint():
    resp = client.get("/api/setup/diag")
    assert resp.status_code == 200
    data = resp.json()
    assert "profile" in data
    assert "timestamp" in data
