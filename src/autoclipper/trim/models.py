"""Data models for multi-segment non-destructive timeline editing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class TimelineSegment:
    """An immutable segment interval referencing the source media.
    
    Attributes:
        segment_id: Unique 8-character hex string.
        source_start_s: Start time in source video seconds.
        source_end_s: End time in source video seconds.
        order_idx: Positional sequence index (0, 1, 2, ...).
    """
    segment_id: str
    source_start_s: float
    source_end_s: float
    order_idx: int

    @property
    def duration_s(self) -> float:
        return max(0.0, self.source_end_s - self.source_start_s)


@dataclass(frozen=True)
class AutoTrimSuggestion:
    """A suggested cut interval produced by acoustic or visual heuristics.
    
    Attributes:
        suggestion_id: Unique identifier for this suggestion.
        start_s: Start timestamp in source seconds.
        end_s: End timestamp in source seconds.
        reason: Classification of dead space.
        confidence: Normalized score [0.0, 1.0].
    """
    suggestion_id: str
    start_s: float
    end_s: float
    reason: Literal["silence", "pause", "brb_screen", "dead_air"]
    confidence: float

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)


@dataclass(frozen=True)
class SnapPoint:
    """Magnetic boundary snapping target (word, silence, scene cut)."""
    time_s: float
    kind: Literal["word", "silence", "scene"]
    label: str = ""


@dataclass
class TrimEditSession:
    """Active non-destructive multi-segment editing session.
    
    Attributes:
        video_id: Video identifier.
        clip_idx: Candidate clip index or 0.
        source_duration_s: Full duration of source video.
        segments: Ordered list of preserved timeline segments.
        history_undo: Stack of previous segment states for undo.
        history_redo: Stack of undone segment states for redo.
        is_modified: True if modifications were made.
    """
    video_id: str
    clip_idx: int
    source_duration_s: float
    segments: list[TimelineSegment] = field(default_factory=list)
    history_undo: list[list[TimelineSegment]] = field(default_factory=list)
    history_redo: list[list[TimelineSegment]] = field(default_factory=list)
    is_modified: bool = False

    @property
    def total_duration_s(self) -> float:
        """Sum of durations of all currently retained segments."""
        return sum(seg.duration_s for seg in self.segments)

    def is_over_limit(self, limit_s: float = 60.0) -> bool:
        """Checks if current edit exceeds platform limits (e.g. YouTube Shorts 60s)."""
        return self.total_duration_s > limit_s
