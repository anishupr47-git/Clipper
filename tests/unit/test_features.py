"""Unit tests for autoclipper.features module.

Governed by PLAN.md §6.8, LLM_PLAYBOOK.md §4, and FINAL_VER.md §2.
"""

from pathlib import Path
import numpy as np
import pytest

from autoclipper.models import Candidate, Word
from autoclipper.features import (
    compute_heuristics,
    compute_heatmap_overlap,
    squash_energy_zscore,
    add_features,
)


def test_compute_heuristics_hook_signals():
    """Verify high score for question start, numbers/stats, and ideal speech cadence."""
    text = "Why do 90% of engineers fail this one simple test?"
    words = [
        Word(w="Why", s=0.0, e=0.3),
        Word(w="do", s=0.3, e=0.5),
        Word(w="90%", s=0.5, e=1.0),
        Word(w="of", s=1.0, e=1.2),
        Word(w="engineers", s=1.2, e=1.8),
        Word(w="fail", s=1.8, e=2.2),
        Word(w="this", s=2.2, e=2.5),
        Word(w="one", s=2.5, e=2.8),
        Word(w="simple", s=2.8, e=3.2),
        Word(w="test?", s=3.2, e=3.8),
    ]
    # Duration ~3.8s, 10 words -> ~158 wpm (ideal 130-170)
    score = compute_heuristics(text, start=0.0, cand_words=words)
    assert score >= 0.70


def test_compute_heuristics_filler_penalty():
    """Verify low score for sentence loaded with filler words and sluggish speech."""
    text = "Um uh like basically you know like whatever um"
    words = [
        Word(w="Um", s=0.0, e=1.0),
        Word(w="uh", s=1.0, e=2.0),
        Word(w="like", s=2.0, e=3.0),
        Word(w="basically", s=3.0, e=5.0),
        Word(w="you", s=5.0, e=6.0),
        Word(w="know", s=6.0, e=7.0),
        Word(w="like", s=7.0, e=8.0),
        Word(w="whatever", s=8.0, e=10.0),
        Word(w="um", s=10.0, e=12.0),
    ]
    score = compute_heuristics(text, start=0.0, cand_words=words)
    assert score < 0.35


def test_squash_energy_zscore():
    """Verify sigmoid z-score mapping to [0.0, 1.0]."""
    # z = 0 -> 0.5
    assert np.isclose(squash_energy_zscore(0.0), 0.5)
    # z = +3.0 -> > 0.95
    assert squash_energy_zscore(3.0) > 0.95
    # z = -3.0 -> < 0.05
    assert squash_energy_zscore(-3.0) < 0.05


def test_compute_heatmap_overlap():
    """Verify overlap calculation with engagement peak windows."""
    peaks = [(10.0, 20.0), (50.0, 60.0)]

    # Perfect overlap with peak 1
    score_full = compute_heatmap_overlap(10.0, 20.0, peaks)
    assert np.isclose(score_full, 1.0)

    # 50% overlap
    score_half = compute_heatmap_overlap(5.0, 15.0, peaks)
    assert np.isclose(score_half, 0.5)

    # Zero overlap
    score_zero = compute_heatmap_overlap(30.0, 40.0, peaks)
    assert np.isclose(score_zero, 0.0)

    # None peaks -> 0.0
    assert compute_heatmap_overlap(10.0, 20.0, None) == 0.0

    # Arbitrary N-element tuples: 3-tuple, 5-tuple, and 100-element tuple
    large_100_tuple = tuple([10.0, 20.0] + [0.5] * 98)
    five_tuple = (10.0, 20.0, 0.9, "extra", True)
    assert np.isclose(compute_heatmap_overlap(10.0, 20.0, [large_100_tuple]), 1.0)
    assert np.isclose(compute_heatmap_overlap(10.0, 20.0, [five_tuple]), 1.0)
    assert np.isclose(compute_heatmap_overlap(10.0, 20.0, [("bad",), None, (10.0, 20.0, 1.0)]), 1.0)


def test_add_features_multi_modal_formula():
    """Verify final multi-modal formula: 0.45*llm + 0.20*heat + 0.15*energy + 0.10*heur + 0.10*agree."""
    cand = Candidate(
        start=10.0,
        end=40.0,
        text="Why does this happen? We lost 500 dollars.",
        reason="Shock value",
        llm=0.80,
    )
    words = [
        Word(w="Why", s=10.0, e=10.5),
        Word(w="does", s=10.5, e=11.0),
        Word(w="this", s=11.0, e=11.5),
        Word(w="happen?", s=11.5, e=12.0),
        Word(w="We", s=12.0, e=12.5),
        Word(w="lost", s=12.5, e=13.0),
        Word(w="500", s=13.0, e=13.5),
        Word(w="dollars.", s=13.5, e=14.0),
    ]
    peaks = [(10.0, 40.0)]  # 100% overlap -> heat = 1.0

    enriched = add_features(
        cands=[cand],
        words=words,
        audio_path=None,
        heat=peaks,
        agree_scores={0: 0.90},
    )

    res = enriched[0]
    assert res.heat == 1.0
    assert res.agree == 0.90
    assert 0.0 <= res.heur <= 1.0
    assert 0.0 <= res.energy <= 1.0

    expected_final = (
        0.45 * res.llm
        + 0.20 * res.heat
        + 0.15 * res.energy
        + 0.10 * res.heur
        + 0.10 * res.agree
    )
    assert np.isclose(res.final, expected_final, atol=1e-4)
