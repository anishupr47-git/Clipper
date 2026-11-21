"""Candidate scoring and ranking engine for AutoClipper.

Combines LLM standalone value, engagement heatmap overlap, audio RMS energy,
peak density, laughter heuristics, scene changes, hook heuristics, and silence penalty.
Supports custom weights from config and LLM-only fallback for modest hardware.
Governed by PLAN.md §4.3 and Phase 2 Task 2.3.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

from autoclipper.models import Candidate

logger = logging.getLogger(__name__)

DEFAULT_SCORING_WEIGHTS: dict[str, float] = {
    "llm": 0.35,
    "heat": 0.15,
    "energy": 0.15,
    "peaks": 0.10,
    "laughter": 0.10,
    "scene_changes": 0.05,
    "heur": 0.05,
    "agree": 0.05,
    "silence_penalty": 0.10,
}


def calculate_candidate_score(
    cand: Candidate,
    weights: dict[str, float] | None = None,
    llm_only: bool = False,
) -> float:
    """Calculate normalized final score in [0.0, 1.0] for a single candidate."""
    if llm_only:
        return float(round(cand.llm, 4))

    active_weights = weights or DEFAULT_SCORING_WEIGHTS

    score = (
        active_weights.get("llm", 0.35) * cand.llm
        + active_weights.get("heat", 0.15) * cand.heat
        + active_weights.get("energy", 0.15) * cand.energy
        + active_weights.get("peaks", 0.10) * cand.peaks
        + active_weights.get("laughter", 0.10) * cand.laughter
        + active_weights.get("scene_changes", 0.05) * cand.scene_changes
        + active_weights.get("heur", 0.05) * cand.heur
        + active_weights.get("agree", 0.05) * cand.agree
        - active_weights.get("silence_penalty", 0.10) * cand.silence_penalty
    )

    return float(np.clip(round(score, 4), 0.0, 1.0))


def rank_candidates(
    candidates: list[Candidate],
    weights: dict[str, float] | None = None,
    llm_only: bool = False,
    top_n: int | None = None,
) -> list[Candidate]:
    """Score and rank candidate moments in descending order of quality.

    Governed by PLAN.md §4.3:
    Outputs a ranked list with visible confidence/score and a one-line reason per clip.
    """
    if not candidates:
        return []

    scored_cands: list[Candidate] = []
    for c in candidates:
        final_score = calculate_candidate_score(c, weights=weights, llm_only=llm_only)
        updated = c.model_copy(update={"final": final_score})
        scored_cands.append(updated)

    ranked = sorted(scored_cands, key=lambda c: c.final, reverse=True)
    if top_n is not None and top_n > 0:
        return ranked[:top_n]
    return ranked


def format_clip_score_meta(cand: Candidate) -> dict[str, Any]:
    """Format human-readable score, confidence percentage, and reasoning for metadata."""
    conf_pct = int(round(cand.final * 100))
    return {
        "score": round(cand.final, 4),
        "confidence": f"{conf_pct}%",
        "reason": cand.reason or "High engagement viral candidate",
    }
