"""Unit tests for scoring engine, configurable weights, and metadata score inclusion.

Governed by PLAN.md §4.3 and Phase 2 Task 2.3.
"""

import json
from pathlib import Path

from autoclipper.config import Config
from autoclipper.models import Candidate, Clip, Meta
from autoclipper.package import package_clips
from autoclipper.scoring import (
    calculate_candidate_score,
    format_clip_score_meta,
    rank_candidates,
)


def test_calculate_candidate_score_formula():
    cand = Candidate(
        start=0.0,
        end=30.0,
        text="A funny moment with high audio energy",
        reason="Viral laughter punchline",
        llm=0.80,
        heat=0.50,
        energy=0.90,
        peaks=0.80,
        laughter=0.95,
        scene_changes=0.40,
        heur=0.60,
        agree=0.50,
        silence_penalty=0.10,
    )

    custom_weights = {
        "llm": 0.30,
        "heat": 0.10,
        "energy": 0.10,
        "peaks": 0.10,
        "laughter": 0.20,
        "scene_changes": 0.05,
        "heur": 0.05,
        "agree": 0.05,
        "silence_penalty": 0.10,
    }

    score = calculate_candidate_score(cand, weights=custom_weights)
    assert 0.0 <= score <= 1.0
    assert score > 0.65


def test_ranking_changes_sensibly_when_weights_change():
    """AC: ranking changes sensibly when weights change."""
    # Candidate A: Comedy/Laughter moment
    cand_a = Candidate(
        start=0.0,
        end=30.0,
        text="Hilarious comedy segment",
        reason="Audience laughter",
        llm=0.70,
        energy=0.20,
        laughter=0.95,
        peaks=0.10,
    )
    # Candidate B: High action / shouting energy moment
    cand_b = Candidate(
        start=40.0,
        end=70.0,
        text="High octane gaming action",
        reason="Intense shout and audio peaks",
        llm=0.70,
        energy=0.95,
        laughter=0.05,
        peaks=0.90,
    )

    # 1. Comedy weights prioritizing laughter
    comedy_weights = {
        "llm": 0.20,
        "laughter": 0.60,
        "energy": 0.10,
        "peaks": 0.10,
    }
    ranked_comedy = rank_candidates([cand_a, cand_b], weights=comedy_weights)
    assert ranked_comedy[0].text == cand_a.text, "Candidate A (Comedy) should rank first under comedy weights"

    # 2. Action weights prioritizing energy and peaks
    action_weights = {
        "llm": 0.20,
        "laughter": 0.05,
        "energy": 0.45,
        "peaks": 0.30,
    }
    ranked_action = rank_candidates([cand_a, cand_b], weights=action_weights)
    assert ranked_action[0].text == cand_b.text, "Candidate B (Action) should rank first under action weights"


def test_llm_only_scoring_fallback():
    """AC: LLM-only fallback works."""
    cand_a = Candidate(start=0.0, end=30.0, text="A", reason="R_A", llm=0.60, energy=0.99, laughter=0.99)
    cand_b = Candidate(start=40.0, end=70.0, text="B", reason="R_B", llm=0.90, energy=0.10, laughter=0.0)

    # In LLM-only mode, B must win because llm 0.90 > 0.60
    ranked = rank_candidates([cand_a, cand_b], llm_only=True)
    assert ranked[0].text == "B"
    assert ranked[0].final == 0.90
    assert ranked[1].text == "A"
    assert ranked[1].final == 0.60


def test_format_clip_score_meta():
    cand = Candidate(start=0.0, end=25.0, text="T", reason="Epic highlight", llm=0.88, final=0.88)
    meta = format_clip_score_meta(cand)
    assert meta["score"] == 0.88
    assert meta["confidence"] == "88%"
    assert meta["reason"] == "Epic highlight"


def test_upload_metadata_contains_score_and_reason(tmp_path: Path):
    """AC: per-clip score + reason in upload_metadata.json."""
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "out")
    clips = [
        Clip(
            id="clip_0",
            source_id="test_vid",
            start=10.0,
            end=35.0,
            meta=Meta(hook="Hook line", title="Viral Title", pinned_comment="Comment", hashtags=["#viral"]),
            framing="TRACK",
            score=0.92,
            reason="High peak energy and prompt question start",
        )
    ]

    out_dir = package_clips(
        video_id="test_vid",
        clips=clips,
        rendered_paths=[],
        cfg=cfg,
    )

    meta_file = out_dir / "upload_metadata.json"
    assert meta_file.is_file()

    data = json.loads(meta_file.read_text(encoding="utf-8"))
    assert len(data) == 1
    assert data[0]["score"] == 0.92
    assert data[0]["reason"] == "High peak energy and prompt question start"
