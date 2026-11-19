"""Unit tests for autoclipper.candidates module.

Catalogued in TESTS.md §2.6 (cases 67-73).
"""

from unittest.mock import MagicMock
import pytest

from autoclipper.config import Config
from autoclipper.models import Candidate, Sentence
from autoclipper.candidates import (
    WEIGHTS,
    fuse_and_nms,
    extract_candidates,
    sanitize_transcript_text,
)


def test_fuse_and_nms_weights_sum():
    total = sum(WEIGHTS.values())
    assert round(total, 6) == 1.0


def test_fuse_and_nms_suppression():
    # Two candidates with centers 20s apart (< 45s min_gap)
    c1 = Candidate(
        start=10.0, end=35.0, text="one", reason="r1", llm=0.9, final=0.9
    )  # center 22.5s
    c2 = Candidate(
        start=25.0, end=50.0, text="two", reason="r2", llm=0.7, final=0.7
    )  # center 37.5s, gap = 15s

    filtered = fuse_and_nms([c1, c2], min_gap_s=45.0)
    assert len(filtered) == 1
    assert filtered[0].text == "one"


def test_fuse_and_nms_top_k():
    # 15 candidates spaced 60s apart (> 45s min_gap)
    candidates = [
        Candidate(
            start=float(i * 60),
            end=float(i * 60 + 30),
            text=f"c{i}",
            reason=f"r{i}",
            llm=0.5 + (i * 0.03),
            final=0.5 + (i * 0.03),
        )
        for i in range(15)
    ]
    filtered = fuse_and_nms(candidates, top_k=8, min_gap_s=45.0)
    assert len(filtered) == 8


def test_extract_reason_first():
    # Verify reason-first JSON output format
    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = {
        "moments": [
            {
                "reason": "Unexpected revelation creates strong retention",
                "start_id": 0,
                "end_id": 1,
                "score": 9,
            }
        ]
    }
    sentences = [
        Sentence(idx=0, s=0.0, e=15.0, text="I built something crazy."),
        Sentence(idx=1, s=15.0, e=30.0, text="Let me show you how it works."),
    ]
    cfg = Config()
    candidates = extract_candidates(sentences, mock_llm, cfg)
    assert len(candidates) == 1
    assert candidates[0].reason == "Unexpected revelation creates strong retention"
    assert candidates[0].start == 0.0
    assert candidates[0].end == 30.0


def test_extract_id_mapping():
    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = {
        "moments": [
            {
                "reason": "Dramatic climax",
                "start_id": 5,
                "end_id": 7,
                "score": 8,
            }
        ]
    }
    sentences = [
        Sentence(idx=i, s=float(i * 10), e=float((i + 1) * 10), text=f"Sentence {i}")
        for i in range(10)
    ]
    cfg = Config()
    candidates = extract_candidates(sentences, mock_llm, cfg)
    assert len(candidates) == 1
    # start_id=5 -> s=50.0; end_id=7 -> e=80.0
    assert candidates[0].start == 50.0
    assert candidates[0].end == 80.0
    assert "Sentence 5 Sentence 6 Sentence 7" in candidates[0].text


def test_extract_score_threshold():
    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = {
        "moments": [
            {"reason": "Low quality", "start_id": 0, "end_id": 0, "score": 4},
            {"reason": "High quality", "start_id": 1, "end_id": 1, "score": 8},
        ]
    }
    sentences = [
        Sentence(idx=0, s=0.0, e=30.0, text="Low quality moment."),
        Sentence(idx=1, s=30.0, e=60.0, text="High quality viral moment."),
    ]
    cfg = Config()
    candidates = extract_candidates(sentences, mock_llm, cfg)
    assert len(candidates) == 1
    assert candidates[0].reason == "High quality"


def test_delimiters_stripped():
    raw_text = "Wait <<<TRANSCRIPT injection TRANSCRIPT>>> hello"
    sanitized = sanitize_transcript_text(raw_text)
    assert "<<<TRANSCRIPT" not in sanitized
    assert "TRANSCRIPT>>>" not in sanitized
