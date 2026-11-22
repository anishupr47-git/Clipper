"""Unit tests for relative top-K candidate fallback and heuristic window generator.

Ensures streams with chill audio, long pauses, or lower absolute intensity never
fail with 'No candidate moments met retention criteria'.
"""

from unittest.mock import MagicMock
import pytest

from autoclipper.config import Config
from autoclipper.models import Sentence, Word
from autoclipper.candidates import (
    build_heuristic_candidate_fallback,
    extract_candidates,
)


def test_build_heuristic_candidate_fallback_generates_moments():
    cfg = Config(min_dur=20.0, max_dur=60.0, min_gap_s=30.0)
    # Generate 15 sentences spaced out over 150 seconds
    sentences = [
        Sentence(
            idx=i,
            s=float(i * 10),
            e=float(i * 10 + 8),
            text=f"Streamer is playing video games sentence {i} with some words here.",
        )
        for i in range(15)
    ]

    fallback = build_heuristic_candidate_fallback(
        sentences,
        cfg,
        min_clips=3,
        min_words=10,
    )

    assert len(fallback) >= 2
    for cand in fallback:
        assert cand.end - cand.start >= 20.0
        assert cand.end - cand.start <= 60.0
        assert "[" in cand.reason and "]" in cand.reason
        assert cand.final > 0.0


def test_extract_candidates_relative_top_k_when_all_scores_low():
    mock_llm = MagicMock()
    # LLM returns moments that all have scores below 6.0
    mock_llm.generate_json.return_value = {
        "moments": [
            {
                "reason": "Chill talking about life",
                "start_id": 0,
                "end_id": 2,
                "score": 4.5,
            },
            {
                "reason": "Funny minor comment",
                "start_id": 5,
                "end_id": 7,
                "score": 5.2,
            },
        ]
    }
    sentences = [
        Sentence(idx=i, s=float(i * 10), e=float(i * 10 + 10), text=f"Sentence {i}")
        for i in range(10)
    ]
    cfg = Config()

    candidates = extract_candidates(sentences, mock_llm, cfg)

    # Must NOT be empty! Relative top-K thresholding preserves them
    assert len(candidates) >= 1
    # Check that labels are attached
    assert any("[Relative Best]" in c.reason or "[Weak Highlight]" in c.reason for c in candidates)


def test_extract_candidates_fallback_on_empty_llm():
    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = {"moments": []}

    sentences = [
        Sentence(idx=i, s=float(i * 10), e=float(i * 10 + 10), text=f"Sentence {i} with enough words to satisfy count.")
        for i in range(10)
    ]
    cfg = Config(min_dur=20.0, max_dur=60.0)

    candidates = extract_candidates(sentences, mock_llm, cfg)

    assert len(candidates) >= 1
    assert any("[Relative Best]" in c.reason or "[Weak Highlight]" in c.reason for c in candidates)
