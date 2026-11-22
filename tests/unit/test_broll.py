"""Unit tests for local B-roll library, cutaway planning, and review controls.

Governed by V3_PLAN.md Phase 9, Task 9.4.
"""

import json
from pathlib import Path

from autoclipper.broll import (
    BrollInsertion,
    BrollLibrary,
    BrollPlan,
    build_broll_overlay_filtergraph,
    plan_broll_insertions,
)
from autoclipper.models import Word


def test_broll_library_indexing(tmp_path: Path):
    """Verify local video files are indexed with tags derived from filenames and JSON."""
    # 1. File with name-derived tags
    clip1 = tmp_path / "coding_laptop_coffee.mp4"
    clip1.write_bytes(b"mockvideodata")

    # 2. File with companion json metadata
    clip2 = tmp_path / "chart_growth.mov"
    clip2.write_bytes(b"mockvideodata")
    clip2_json = tmp_path / "chart_growth.json"
    clip2_json.write_text(
        json.dumps({
            "tags": ["finance", "analytics", "crypto"],
            "description": "Stock market upward chart",
            "duration_s": 4.0,
        }),
        encoding="utf-8",
    )

    lib = BrollLibrary(library_dir=tmp_path)
    assets = lib.list_assets()
    assert len(assets) == 2

    asset1 = lib.get_asset("coding_laptop_coffee")
    assert asset1 is not None
    assert "coding" in asset1.tags
    assert "laptop" in asset1.tags

    asset2 = lib.get_asset("chart_growth")
    assert asset2 is not None
    assert "crypto" in asset2.tags
    assert "finance" in asset2.tags
    assert asset2.duration_s == 4.0


def test_plan_broll_insertions_clamps_duration_and_enforces_gap(tmp_path: Path):
    """Verify cutaways never exceed 3.0s and enforce minimum spacing gap between cutaways."""
    clip1 = tmp_path / "ai_robot.mp4"
    clip1.write_bytes(b"mockdata")
    clip1_json = tmp_path / "ai_robot.json"
    clip1_json.write_text(json.dumps({"tags": ["ai", "robot"], "duration_s": 8.0}), encoding="utf-8")

    lib = BrollLibrary(library_dir=tmp_path)

    # Transcript with multiple mentions of 'ai'
    words = [
        Word(w="Here", s=0.0, e=0.4),
        Word(w="comes", s=0.4, e=0.8),
        Word(w="the", s=0.8, e=1.0),
        Word(w="AI", s=2.0, e=2.5),       # Match 1 at 2.0s
        Word(w="revolution", s=2.5, e=3.2),
        Word(w="with", s=3.2, e=3.5),
        Word(w="AI", s=4.0, e=4.5),       # Too soon (< 5.0s gap), should be skipped!
        Word(w="tools", s=4.5, e=5.0),
        Word(w="and", s=9.0, e=9.2),
        Word(w="robot", s=10.0, e=10.5),   # Match 2 at 10.0s (sufficient gap)
    ]

    plan = plan_broll_insertions(
        transcript=words,
        library=lib,
        clip_start_s=0.0,
        clip_end_s=25.0,
        max_cutaway_dur_s=3.0,
        min_gap_between_cutaways_s=5.0,
    )

    # Should have planned exactly 2 cutaways (the 4.0s 'AI' skipped due to spacing)
    assert len(plan.insertions) == 2

    # Verification of AC: Never covers face for long (<= 3.0s per cutaway)
    for ins in plan.insertions:
        assert ins.duration_s <= 3.0

    # Spacing verification
    assert plan.insertions[0].start_s == 2.0
    assert plan.insertions[0].end_s == 5.0  # 2.0 + 3.0s = 5.0s
    assert plan.insertions[1].start_s == 10.0  # gap = 10.0 - 5.0 = 5.0s >= 5.0s


def test_broll_plan_review_and_remove(tmp_path: Path):
    """Verify review controls allow removing or un-approving insertions."""
    plan = BrollPlan(
        insertions=[
            BrollInsertion("broll_1", "asset_1", "path_1", 2.0, 5.0, "ai", approved=True),
            BrollInsertion("broll_2", "asset_2", "path_2", 12.0, 14.5, "finance", approved=True),
        ]
    )

    # 1. Un-approve insertion 1
    ok = plan.set_approval("broll_1", approved=False)
    assert ok is True
    assert len(plan.get_approved_insertions()) == 1

    # 2. Remove insertion 2
    removed = plan.remove_insertion("broll_2")
    assert removed is True
    assert len(plan.insertions) == 1

    # 3. Export JSON review
    out_file = tmp_path / "broll_review.json"
    plan.export_json(out_file)
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "broll_1" in content


def test_build_broll_overlay_filtergraph():
    """Verify FFmpeg overlay filter generation with timed enable window."""
    ins = BrollInsertion("ins_1", "robot", "robot.mp4", 4.0, 7.0, "robot", approved=True)
    fg = build_broll_overlay_filtergraph(
        main_v_label="main_v",
        broll_v_label="broll_v",
        out_v_label="comp_v",
        insertion=ins,
        out_w=1080,
        out_h=1920,
    )

    assert "scale=1080:1920" in fg
    assert "overlay=0:0:enable='between(t,4.00,7.00)'[comp_v]" in fg


def test_build_broll_overlay_filtergraph_unapproved():
    """Verify unapproved insertion results in null passthrough filter."""
    ins = BrollInsertion("ins_1", "robot", "robot.mp4", 4.0, 7.0, "robot", approved=False)
    fg = build_broll_overlay_filtergraph(
        main_v_label="main_v",
        broll_v_label="broll_v",
        out_v_label="comp_v",
        insertion=ins,
    )

    assert fg == "[main_v]null[comp_v]"
