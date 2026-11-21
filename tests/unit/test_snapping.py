"""Unit tests for word boundary snapping and candidate window generation.

Governed by PLAN.md §4.3 and Phase 2 Task 2.1.
"""

from unittest.mock import MagicMock

from autoclipper.candidates import extract_candidates
from autoclipper.config import Config
from autoclipper.models import Sentence, Word
from autoclipper.snapping import (
    generate_candidate_windows,
    is_mid_word,
    snap_to_word_boundaries,
)


def _make_word_sequence() -> list[Word]:
    """Helper creating a 60-second word sequence with known word intervals and pauses."""
    words: list[Word] = []
    # 5 words per 5-second chunk
    t = 1.0
    for i in range(50):
        # Word duration ~0.6s, pause ~0.4s
        words.append(Word(w=f"word{i}", s=round(t, 2), e=round(t + 0.6, 2)))
        t += 1.0
    return words


def test_is_mid_word():
    words = [
        Word(w="first", s=1.0, e=1.8),
        Word(w="second", s=2.5, e=3.2),
    ]

    # Inside "first"
    assert is_mid_word(1.4, words) is True
    # In silence between first and second
    assert is_mid_word(2.1, words) is False
    # Before all words
    assert is_mid_word(0.5, words) is False
    # Inside "second"
    assert is_mid_word(2.9, words) is True
    # After all words
    assert is_mid_word(5.0, words) is False


def test_snap_to_word_boundaries_no_mid_word_cut():
    """AC: no clip starts/ends mid-word."""
    words = _make_word_sequence()

    # Intentionally test 20 arbitrary float cut bounds that fall inside words
    for raw_start in [2.3, 5.2, 8.45, 12.15, 17.35, 22.25]:
        for raw_end in [raw_start + 25.3, raw_start + 32.15, raw_start + 40.4]:
            s, e = snap_to_word_boundaries(raw_start, raw_end, words, min_dur=20.0, max_dur=45.0)

            # Neither boundary may cut inside any word
            assert not is_mid_word(s, words), f"Start {s} cuts mid-word for raw {raw_start}"
            assert not is_mid_word(e, words), f"End {e} cuts mid-word for raw {raw_end}"

            # Start must be <= end
            assert s < e


def test_snap_to_word_boundaries_length_constraints_honored():
    """AC: length constraints honored (min_dur <= duration <= max_dur)."""
    words = _make_word_sequence()

    # 1. Too short: request 5s when min_dur is 25.0
    s1, e1 = snap_to_word_boundaries(10.0, 15.0, words, min_dur=25.0, max_dur=40.0)
    dur1 = e1 - s1
    assert dur1 >= 25.0, f"Duration {dur1} is below min_dur 25.0"
    assert not is_mid_word(s1, words)
    assert not is_mid_word(e1, words)

    # 2. Too long: request 50s when max_dur is 35.0
    s2, e2 = snap_to_word_boundaries(5.0, 55.0, words, min_dur=20.0, max_dur=35.0)
    dur2 = e2 - s2
    assert dur2 <= 35.0, f"Duration {dur2} exceeds max_dur 35.0"
    assert dur2 >= 20.0, f"Duration {dur2} is below min_dur 20.0"
    assert not is_mid_word(s2, words)
    assert not is_mid_word(e2, words)


def test_generate_candidate_windows():
    words = _make_word_sequence()
    candidates = generate_candidate_windows(words, min_dur=20.0, max_dur=40.0, step_s=10.0)

    assert len(candidates) > 0
    for cand in candidates:
        dur = cand.end - cand.start
        assert 20.0 <= dur <= 40.0, f"Candidate duration {dur} out of bounds"
        assert not is_mid_word(cand.start, words)
        assert not is_mid_word(cand.end, words)
        assert len(cand.text.strip()) > 0


def test_extract_candidates_with_word_snapping():
    words = _make_word_sequence()
    # Create sentences covering the words
    sentences = [
        Sentence(idx=0, s=1.0, e=15.0, text="First sentence covering 1 to 15."),
        Sentence(idx=1, s=15.0, e=22.0, text="Short middle sentence."),
        Sentence(idx=2, s=22.0, e=45.0, text="Third sentence continuing up to 45."),
    ]
    cfg = Config(min_dur=25.0, max_dur=45.0)

    llm = MagicMock()
    # Mock LLM selecting start_id=0, end_id=1 (which would only be 21s, below min_dur 25s!)
    llm.generate_json.return_value = {
        "moments": [
            {"reason": "Interesting hook", "start_id": 0, "end_id": 1, "score": 8.5}
        ]
    }

    cands = extract_candidates(sentences, llm, cfg, words=words)
    assert len(cands) == 1
    cand = cands[0]

    # Duration must be expanded to meet min_dur >= 25.0
    dur = cand.end - cand.start
    assert dur >= 25.0
    assert not is_mid_word(cand.start, words)
    assert not is_mid_word(cand.end, words)
