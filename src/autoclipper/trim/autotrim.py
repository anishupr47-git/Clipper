"""Auto-trim detection engine for silences, long pauses, and dead air.
"""
from __future__ import annotations

from typing import Sequence
from uuid import uuid4

from autoclipper.trim.models import AutoTrimSuggestion, TimelineSegment, TrimEditSession
from autoclipper.trim.editor import delete_segment, split_segment


def detect_auto_trim_suggestions(
    words: Sequence[dict],
    clip_start_s: float,
    clip_end_s: float,
    min_pause_s: float = 0.7,
    dead_air_padding_s: float = 0.5,
    energy_series: Sequence[float] | None = None,
) -> list[AutoTrimSuggestion]:
    """Scans transcript words and optional audio energy to identify dead air and hesitation pauses.
    
    Zero silent deletion: produces suggested cut regions for user inspection and confirmation.
    
    Args:
        words: List of dicts with {"start": float, "end": float, "word": str}.
        clip_start_s: Start boundary of candidate clip in source seconds.
        clip_end_s: End boundary of candidate clip in source seconds.
        min_pause_s: Threshold in seconds to flag internal conversational silence (default: 0.7s).
        dead_air_padding_s: Threshold in seconds to flag leading/trailing speechless padding.
        energy_series: Optional decibel or loudness array.
        
    Returns:
        List of AutoTrimSuggestion instances.
    """
    suggestions: list[AutoTrimSuggestion] = []

    # Filter words strictly inside [clip_start_s, clip_end_s]
    bounded_words = [
        w for w in words
        if float(w.get("end", 0.0)) > clip_start_s and float(w.get("start", 0.0)) < clip_end_s
    ]

    if not bounded_words:
        # Entire interval has no speech
        duration = clip_end_s - clip_start_s
        if duration >= 1.0:
            suggestions.append(
                AutoTrimSuggestion(
                    suggestion_id=uuid4().hex[:8],
                    start_s=clip_start_s,
                    end_s=clip_end_s,
                    reason="dead_air",
                    confidence=0.95,
                )
            )
        return suggestions

    # 1. Leading dead air
    first_start = max(clip_start_s, float(bounded_words[0].get("start", clip_start_s)))
    if first_start - clip_start_s >= dead_air_padding_s:
        suggestions.append(
            AutoTrimSuggestion(
                suggestion_id=uuid4().hex[:8],
                start_s=round(clip_start_s, 3),
                end_s=round(first_start, 3),
                reason="dead_air",
                confidence=0.9,
            )
        )

    # 2. Internal hesitation pauses (>= 0.7s)
    for i in range(len(bounded_words) - 1):
        w_cur = bounded_words[i]
        w_next = bounded_words[i + 1]

        cur_end = float(w_cur.get("end", 0.0))
        next_start = float(w_next.get("start", 0.0))
        pause_gap = next_start - cur_end

        if pause_gap >= min_pause_s:
            conf = min(1.0, 0.7 + (pause_gap - min_pause_s) * 0.15)
            suggestions.append(
                AutoTrimSuggestion(
                    suggestion_id=uuid4().hex[:8],
                    start_s=round(cur_end, 3),
                    end_s=round(next_start, 3),
                    reason="pause",
                    confidence=round(conf, 2),
                )
            )

    # 3. Trailing dead air
    last_end = min(clip_end_s, float(bounded_words[-1].get("end", clip_end_s)))
    if clip_end_s - last_end >= dead_air_padding_s:
        suggestions.append(
            AutoTrimSuggestion(
                suggestion_id=uuid4().hex[:8],
                start_s=round(last_end, 3),
                end_s=round(clip_end_s, 3),
                reason="dead_air",
                confidence=0.9,
            )
        )

    return suggestions


def apply_auto_trim_suggestions(
    session: TrimEditSession,
    suggestions: Sequence[AutoTrimSuggestion],
) -> TrimEditSession:
    """Applies confirmed auto-trim suggestions by cutting and ripple-deleting those intervals."""
    if not suggestions or not session.segments:
        return session

    # Sort suggestions chronologically
    sorted_suggs = sorted(suggestions, key=lambda s: s.start_s)

    for sugg in sorted_suggs:
        # Split at start and end
        session = split_segment(session, sugg.start_s)
        session = split_segment(session, sugg.end_s)

        # Identify segments falling inside [sugg.start_s, sugg.end_s]
        to_delete: list[str] = []
        for seg in session.segments:
            mid = (seg.source_start_s + seg.source_end_s) / 2.0
            if sugg.start_s - 0.05 <= mid <= sugg.end_s + 0.05:
                to_delete.append(seg.segment_id)

        for seg_id in to_delete:
            session = delete_segment(session, seg_id)

    return session
