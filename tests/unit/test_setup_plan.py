"""Tests for AutoClipper Setup Action Plan Generator.

Governed by V3_PLAN.md Phase 1A Task 1.4.
Verifies action plan generation, item prioritization ('Do this first'),
status transitions, allowlisted download URLs, and checklist formatting.
"""

from __future__ import annotations

import json
from pathlib import Path

from autoclipper.setup.plan import (
    ActionStatus,
    SetupActionPlan,
    generate_plan,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "profiles"


def load_profile(name: str) -> dict:
    path = FIXTURES_DIR / name
    assert path.is_file(), f"Fixture {name} not found at {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def test_action_status_symbols():
    assert ActionStatus.ALREADY_OK.symbol == "✅"
    assert ActionStatus.PENDING.symbol == "⏳"
    assert ActionStatus.MANUAL_ONLY.symbol == "⚙️"


def test_plan_ffmpeg_missing():
    pdata = load_profile("ffmpeg_missing.json")
    plan = generate_plan(pdata)

    assert isinstance(plan, SetupActionPlan)
    assert plan.do_this_first is not None
    assert plan.do_this_first.id == "install_ffmpeg"
    assert plan.do_this_first.blocking is True


def test_plan_ollama_not_running():
    pdata = load_profile("ollama_not_running.json")
    plan = generate_plan(pdata)

    assert plan.do_this_first is not None
    assert plan.do_this_first.id == "start_ollama"
    assert plan.do_this_first.blocking is True


def test_plan_pull_llm_when_missing():
    pdata = load_profile("gpu_8gb_nvidia.json")
    # Simulate no models installed
    pdata["ollama"]["installed_models"] = []
    plan = generate_plan(pdata)

    pull_item = next((i for i in plan.items if i.id == "pull_llm"), None)
    assert pull_item is not None
    assert pull_item.status == ActionStatus.PENDING
    assert "ollama pull" in pull_item.exact_command
    assert pull_item.est_download_size_mb > 0


def test_plan_assets_download():
    pdata = load_profile("gpu_8gb_nvidia.json")
    pdata["assets"]["has_face_model"] = False
    pdata["assets"]["has_font"] = False
    plan = generate_plan(pdata)

    face_item = next((i for i in plan.items if i.id == "download_face_model"), None)
    font_item = next((i for i in plan.items if i.id == "download_font"), None)

    assert face_item is not None
    assert font_item is not None
    assert face_item.source_url.startswith("https://")
    assert font_item.source_url.startswith("https://")
    assert "face_detection_yunet" in face_item.destination_path
    assert "Montserrat" in font_item.destination_path


def test_plan_serialization_and_formatting():
    pdata = load_profile("gpu_8gb_nvidia.json")
    plan = generate_plan(pdata)

    d = plan.to_dict()
    assert "recommended_mode" in d
    assert "items" in d
    assert "pending_count" in d
    assert "total_download_mb" in d

    console = plan.format_console()
    assert "AutoClipper Setup Action Plan" in console
    assert "All Setup Actions:" in console
