"""Pydantic v2 data contracts for AutoClipper.

All pipeline stages communicate exclusively through these schemas.
Governed by PLAN.md §5 and MODULES.md §2.1.
"""

from pydantic import BaseModel

from autoclipper.config import ScoringWeights

SCHEMA_VERSION: str = "1"

# Centralized base signal fusion weights summing to 1.0 (from config.ScoringWeights)
WEIGHTS: dict[str, float] = ScoringWeights.base_defaults()


class Word(BaseModel):
    """Word-level transcript token with timestamps."""

    w: str
    s: float
    e: float


class Sentence(BaseModel):
    """Sentence chunk with start/end bounds and sequential index."""

    idx: int
    s: float
    e: float
    text: str


class Candidate(BaseModel):
    """Candidate clip moment identified by LLM and scored via signal fusion."""

    start: float
    end: float
    text: str
    reason: str
    llm: float  # 0.0 - 1.0 (reason-first score)
    heat: float = 0.0  # 0.0 - 1.0 (YouTube heatmap overlap)
    energy: float = 0.0  # 0.0 - 1.0 (Audio energy z-score squashed)
    heur: float = 0.0  # 0.0 - 1.0 (Hook heuristics)
    agree: float = 0.0  # 0.0 - 1.0 (Self-consistency agreement)
    peaks: float = 0.0  # 0.0 - 1.0 (Audio volume peak density)
    laughter: float = 0.0  # 0.0 - 1.0 (Laughter / comedy heuristic)
    scene_changes: float = 0.0  # 0.0 - 1.0 (Scene change cut density)
    silence_penalty: float = 0.0  # 0.0 - 1.0 (Dead air penalty)
    final: float = 0.0


class Meta(BaseModel):
    """Upload metadata package for Shorts/Reels/TikTok."""

    hook: str
    title: str
    pinned_comment: str
    hashtags: list[str]
    caption: str = ""


class FramePlan(BaseModel):
    """Per-frame camera tracking and framing decisions."""

    fps: float
    mode: list[str]  # "TRACK" | "STACK" | "BLUR" per frame
    cx: list[float]  # crop center X normalized [0.0, 1.0] or pixel coordinate per frame
    faces: list[list[tuple[float, float, float, float]]]  # (x, y, w, h) per frame


class Clip(BaseModel):
    """Final rendered clip specification."""

    id: str
    source_id: str
    start: float
    end: float
    meta: Meta
    framing: str
    path: str | None = None
    score: float = 0.0
    reason: str = ""
