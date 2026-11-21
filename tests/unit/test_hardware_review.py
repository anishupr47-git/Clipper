"""Tests for AutoClipper Hardware Review and Verdict Engine.

Governed by V3_PLAN.md Phase 1A Task 1.2.
Verifies all 15 fixture profiles, verdict statuses, and hard contract invariants:
Every LIMITS or BLOCKING verdict MUST include a non-empty reason and a non-empty fix.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autoclipper.hardware.review import (
    ComponentVerdict,
    VerdictStatus,
    review,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "profiles"


def load_profile(name: str) -> dict:
    path = FIXTURES_DIR / name
    assert path.is_file(), f"Fixture {name} not found at {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def test_verdict_status_properties():
    assert VerdictStatus.READY.symbol == "✅"
    assert VerdictStatus.LIMITS.symbol == "⚠️"
    assert VerdictStatus.BLOCKING.symbol == "❌"
    assert VerdictStatus.UNKNOWN.symbol == "❔"

    assert VerdictStatus.READY.display_name == "Ready"
    assert VerdictStatus.LIMITS.display_name == "Works with limits"
    assert VerdictStatus.BLOCKING.display_name == "Blocking"


def test_component_verdict_serialization():
    cv = ComponentVerdict(
        component="cpu",
        name="CPU",
        status=VerdictStatus.LIMITS,
        headline="4 cores",
        reason="Low core count",
        fix="Upgrade CPU",
    )
    d = cv.to_dict()
    assert d["component"] == "cpu"
    assert d["status"] == "limits"
    assert d["reason"] == "Low core count"
    assert d["fix"] == "Upgrade CPU"


@pytest.mark.parametrize(
    ("filename", "expected_overall", "expected_comp", "expected_status"),
    [
        ("cpu_low_ram.json", VerdictStatus.BLOCKING, "ram", VerdictStatus.BLOCKING),
        ("cpu_decent.json", VerdictStatus.LIMITS, "gpu", VerdictStatus.LIMITS),
        ("gpu_4gb_nvidia.json", VerdictStatus.LIMITS, "gpu", VerdictStatus.LIMITS),
        ("gpu_6gb_nvidia.json", VerdictStatus.READY, "gpu", VerdictStatus.READY),
        ("gpu_8gb_nvidia.json", VerdictStatus.READY, "gpu", VerdictStatus.READY),
        ("gpu_12gb_nvidia.json", VerdictStatus.READY, "gpu", VerdictStatus.READY),
        ("gpu_16gb_plus_nvidia.json", VerdictStatus.READY, "gpu", VerdictStatus.READY),
        ("amd_gpu.json", VerdictStatus.READY, "gpu", VerdictStatus.READY),
        ("intel_igpu.json", VerdictStatus.LIMITS, "gpu", VerdictStatus.LIMITS),
        ("apple_silicon.json", VerdictStatus.READY, "gpu", VerdictStatus.READY),
        ("hybrid_laptop.json", VerdictStatus.LIMITS, "gpu", VerdictStatus.LIMITS),
        ("ollama_not_running.json", VerdictStatus.BLOCKING, "ollama", VerdictStatus.BLOCKING),
        ("ffmpeg_missing.json", VerdictStatus.BLOCKING, "ffmpeg", VerdictStatus.BLOCKING),
        ("low_disk.json", VerdictStatus.BLOCKING, "disk", VerdictStatus.BLOCKING),
        ("offline.json", VerdictStatus.LIMITS, "network", VerdictStatus.LIMITS),
    ],
)
def test_fixture_profiles(
    filename: str,
    expected_overall: VerdictStatus,
    expected_comp: str,
    expected_status: VerdictStatus,
):
    profile_data = load_profile(filename)
    report = review(profile_data)

    assert report.overall == expected_overall, (
        f"Fixture {filename}: expected overall {expected_overall}, got {report.overall}"
    )
    assert expected_comp in report.verdicts
    assert report.verdicts[expected_comp].status == expected_status, (
        f"Fixture {filename}: component {expected_comp} expected {expected_status}, "
        f"got {report.verdicts[expected_comp].status}"
    )


def test_contract_all_limits_and_blocking_have_reason_and_fix():
    """Hard invariant: Every LIMITS or BLOCKING verdict MUST include a non-empty reason and fix."""
    fixture_files = list(FIXTURES_DIR.glob("*.json"))
    assert len(fixture_files) >= 15

    for pfile in fixture_files:
        profile_data = json.loads(pfile.read_text(encoding="utf-8"))
        report = review(profile_data)

        for comp, v in report.verdicts.items():
            if v.status in (VerdictStatus.LIMITS, VerdictStatus.BLOCKING):
                assert v.reason and v.reason.strip(), (
                    f"Profile {pfile.name}, comp '{comp}' ({v.status}) missing reason"
                )
                assert v.fix and v.fix.strip(), (
                    f"Profile {pfile.name}, comp '{comp}' ({v.status}) missing fix"
                )


def test_report_formatting_and_dict():
    profile_data = load_profile("gpu_8gb_nvidia.json")
    report = review(profile_data)

    d = report.to_dict()
    assert d["overall"] == "ready"
    assert "verdicts" in d
    assert d["blocking_count"] == 0
    assert d["limits_count"] == 0
    assert d["ready_count"] >= 8

    console = report.format_console()
    assert "AutoClipper System Review" in console
    assert "Verdict: Ready" in console
