"""Unit tests for autoclipper.models module."""

import pytest
from pydantic import ValidationError

from autoclipper.models import (
    SCHEMA_VERSION,
    Candidate,
    Clip,
    FramePlan,
    Meta,
    Sentence,
    Word,
)


def test_schema_version():
    assert SCHEMA_VERSION == "1"


def test_word_model():
    w = Word(w="hello", s=1.25, e=1.85)
    assert w.w == "hello"
    assert w.s == 1.25
    assert w.e == 1.85
    data = w.model_dump()
    assert data == {"w": "hello", "s": 1.25, "e": 1.85}


def test_sentence_model():
    s = Sentence(idx=0, s=0.0, e=3.5, text="Welcome back everyone.")
    assert s.idx == 0
    assert s.text == "Welcome back everyone."


def test_candidate_defaults_and_mutation():
    c = Candidate(
        start=10.0,
        end=35.0,
        text="This is an insane moment.",
        reason="High surprise factor and strong hook",
        llm=0.9,
    )
    assert c.heat == 0.0
    assert c.energy == 0.0
    assert c.heur == 0.0
    assert c.agree == 0.0
    assert c.final == 0.0

    # Test mutable score updates during fusion
    c.heat = 0.8
    c.energy = 0.7
    c.heur = 0.6
    c.agree = 0.95
    c.final = (
        0.45 * c.llm
        + 0.20 * c.heat
        + 0.15 * c.energy
        + 0.10 * c.heur
        + 0.10 * c.agree
    )
    assert round(c.final, 4) == round(0.405 + 0.16 + 0.105 + 0.06 + 0.095, 4)


def test_candidate_validation_error():
    with pytest.raises(ValidationError):
        # Missing required fields
        Candidate(start=0.0, end=10.0)


def test_meta_and_clip():
    meta = Meta(
        hook="Wait until you see this",
        title="Insane Coding Hack Revealed",
        pinned_comment="Drop your thoughts below!",
        hashtags=["#coding", "#python", "#shorts"],
    )
    clip = Clip(
        id="c0",
        source_id="dQw4w9WgXcQ",
        start=12.0,
        end=38.0,
        meta=meta,
        framing="TRACK",
        path="output/clip_0.mp4",
    )
    assert clip.id == "c0"
    assert clip.meta.title == "Insane Coding Hack Revealed"
    assert len(clip.meta.hashtags) == 3


def test_frame_plan():
    fp = FramePlan(
        fps=30.0,
        mode=["TRACK", "TRACK"],
        cx=[0.5, 0.52],
        faces=[[(10.0, 20.0, 50.0, 60.0)], [(12.0, 20.0, 50.0, 60.0)]],
    )
    assert fp.fps == 30.0
    assert len(fp.mode) == 2
