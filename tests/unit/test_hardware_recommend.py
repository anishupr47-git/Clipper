"""Tests for AutoClipper Hardware Recommendation Engine.

Governed by V3_PLAN.md Phase 1A Task 1.3.
Verifies hardware tier classification (T0-T4), encoder selection,
Fast/Balanced/Best profiles, resource headroom (≤85% VRAM), and estimates.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autoclipper.hardware.recommend import (
    RecommendedConfiguration,
    determine_tier,
    recommend,
    select_encoder,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "profiles"


def load_profile(name: str) -> dict:
    path = FIXTURES_DIR / name
    assert path.is_file(), f"Fixture {name} not found at {path}"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("filename", "expected_tier"),
    [
        ("cpu_low_ram.json", "T0"),
        ("cpu_decent.json", "T0"),
        ("gpu_4gb_nvidia.json", "T1"),
        ("gpu_6gb_nvidia.json", "T1"),
        ("gpu_8gb_nvidia.json", "T2"),
        ("gpu_12gb_nvidia.json", "T3"),
        ("gpu_16gb_plus_nvidia.json", "T4"),
        ("amd_gpu.json", "T3"),
        ("intel_igpu.json", "T0"),
        ("apple_silicon.json", "T2"),
    ],
)
def test_determine_tier(filename: str, expected_tier: str):
    profile_data = load_profile(filename)
    tier, _ = determine_tier(profile_data)
    assert tier == expected_tier, f"{filename}: expected tier {expected_tier}, got {tier}"


def test_encoder_selection():
    nvidia_p = load_profile("gpu_8gb_nvidia.json")
    enc, presets = select_encoder(nvidia_p, "T2")
    assert enc == "h264_nvenc"
    assert "fast" in presets and "balanced" in presets and "best" in presets

    amd_p = load_profile("amd_gpu.json")
    enc, presets = select_encoder(amd_p, "T3")
    assert enc == "h264_amf"

    apple_p = load_profile("apple_silicon.json")
    enc, _ = select_encoder(apple_p, "T2")
    assert enc == "h264_videotoolbox"

    cpu_p = load_profile("cpu_decent.json")
    enc, _ = select_encoder(cpu_p, "T0")
    assert enc == "libx264"


def test_recommendation_profiles_and_headroom():
    fixture_files = list(FIXTURES_DIR.glob("*.json"))
    assert len(fixture_files) >= 15

    for pfile in fixture_files:
        pdata = json.loads(pfile.read_text(encoding="utf-8"))
        rec = recommend(pdata)

        assert isinstance(rec, RecommendedConfiguration)
        assert rec.balanced.is_default is True
        assert rec.fast.is_default is False
        assert rec.best.is_default is False

        # Check all time estimates are labeled clearly
        for prof in (rec.fast, rec.balanced, rec.best):
            assert "(estimate)" in prof.est_time_per_10min
            assert prof.download_size_gb > 0

        # VRAM headroom rule: never recommend >85% of physical VRAM
        discrete_gpus = [g for g in pdata.get("gpus", {}).get("gpus", []) if not g.get("is_integrated")]
        if discrete_gpus:
            max_vram = discrete_gpus[0].get("total_vram_mb", 0)
            if max_vram > 0:
                for prof in (rec.fast, rec.balanced, rec.best):
                    assert prof.est_vram_mb <= int(max_vram * 0.85) + 1, (
                        f"{pfile.name} mode {prof.mode}: est {prof.est_vram_mb} MB exceeds 85% of {max_vram} MB"
                    )


def test_selected_mode_switch():
    pdata = load_profile("gpu_8gb_nvidia.json")
    rec = recommend(pdata)

    assert rec.selected == rec.balanced
    rec.selected_mode = "fast"
    assert rec.selected == rec.fast
    rec.selected_mode = "best"
    assert rec.selected == rec.best


def test_serialization_and_formatting():
    pdata = load_profile("gpu_8gb_nvidia.json")
    rec = recommend(pdata)

    d = rec.to_dict()
    assert d["tier"] == "T2"
    assert "fast" in d
    assert "balanced" in d
    assert "best" in d

    console = rec.format_console()
    assert "AutoClipper Hardware Recommendations" in console
    assert "Detected Tier:    T2" in console
    assert "[BALANCED] (Default)" in console
