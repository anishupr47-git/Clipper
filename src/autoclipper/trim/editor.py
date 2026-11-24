"""Non-destructive ripple editor for multi-segment video trimming.
"""
from __future__ import annotations

from typing import Sequence
from uuid import uuid4

from autoclipper.trim.models import SnapPoint, TimelineSegment, TrimEditSession


def snap_to_nearest(
    time_s: float,
    snap_points: Sequence[SnapPoint] | None,
    tolerance: float = 0.3,
) -> tuple[float, SnapPoint | None]:
    """Snaps a timestamp to the closest magnetic snap point within tolerance."""
    if not snap_points:
        return time_s, None

    candidates = [
        pt for pt in snap_points
        if abs(pt.time_s - time_s) <= tolerance
    ]
    if not candidates:
        return time_s, None

    # Pick the closest point
    best_point = min(candidates, key=lambda pt: abs(pt.time_s - time_s))
    return round(best_point.time_s, 3), best_point


def create_session(
    video_id: str,
    clip_idx: int,
    source_duration_s: float,
    start_s: float = 0.0,
    end_s: float | None = None,
) -> TrimEditSession:
    """Creates a new editing session initialized with a single full or sub-range segment."""
    actual_start = max(0.0, float(start_s))
    actual_end = min(float(source_duration_s), float(end_s) if end_s is not None else float(source_duration_s))

    initial_segment = TimelineSegment(
        segment_id=uuid4().hex[:8],
        source_start_s=actual_start,
        source_end_s=actual_end,
        order_idx=0,
    )
    return TrimEditSession(
        video_id=video_id,
        clip_idx=clip_idx,
        source_duration_s=source_duration_s,
        segments=[initial_segment],
        history_undo=[],
        history_redo=[],
        is_modified=False,
    )


def _push_undo(session: TrimEditSession) -> None:
    session.history_undo.append([
        TimelineSegment(s.segment_id, s.source_start_s, s.source_end_s, s.order_idx)
        for s in session.segments
    ])
    session.history_redo.clear()
    session.is_modified = True


def _reindex(segments: Sequence[TimelineSegment]) -> list[TimelineSegment]:
    return [
        TimelineSegment(s.segment_id, s.source_start_s, s.source_end_s, idx)
        for idx, s in enumerate(segments)
    ]


def split_segment(
    session: TrimEditSession,
    split_time_s: float,
    snap_points: Sequence[SnapPoint] | None = None,
    snap_tolerance: float = 0.3,
) -> TrimEditSession:
    """Splits the segment spanning split_time_s into two contiguous segments."""
    snapped_time, _ = snap_to_nearest(split_time_s, snap_points, snap_tolerance)

    target_idx = -1
    for i, seg in enumerate(session.segments):
        # Must be strictly inside segment with minimum 50ms padding
        if seg.source_start_s + 0.05 < snapped_time < seg.source_end_s - 0.05:
            target_idx = i
            break

    if target_idx == -1:
        return session

    _push_undo(session)
    target = session.segments[target_idx]
    left = TimelineSegment(uuid4().hex[:8], target.source_start_s, snapped_time, 0)
    right = TimelineSegment(uuid4().hex[:8], snapped_time, target.source_end_s, 0)

    new_segments = (
        session.segments[:target_idx]
        + [left, right]
        + session.segments[target_idx + 1 :]
    )
    session.segments = _reindex(new_segments)
    return session


def delete_segment(session: TrimEditSession, segment_id: str) -> TrimEditSession:
    """Removes a segment by ID and closes the temporal gap (ripple delete)."""
    if not any(s.segment_id == segment_id for s in session.segments):
        return session

    _push_undo(session)
    surviving = [s for s in session.segments if s.segment_id != segment_id]
    session.segments = _reindex(surviving)
    return session


def set_in_point(
    session: TrimEditSession,
    in_time_s: float,
    snap_points: Sequence[SnapPoint] | None = None,
    snap_tolerance: float = 0.3,
) -> TrimEditSession:
    """Trims media before in_time_s across the timeline."""
    if not session.segments:
        return session

    snapped_time, _ = snap_to_nearest(in_time_s, snap_points, snap_tolerance)
    _push_undo(session)

    # Discard segments ending at or before in_point
    surviving = [s for s in session.segments if s.source_end_s > snapped_time]
    if surviving:
        first = surviving[0]
        trimmed_first = TimelineSegment(
            first.segment_id,
            max(first.source_start_s, snapped_time),
            first.source_end_s,
            0,
        )
        surviving[0] = trimmed_first
        session.segments = _reindex(surviving)
    else:
        session.segments = []

    return session


def set_out_point(
    session: TrimEditSession,
    out_time_s: float,
    snap_points: Sequence[SnapPoint] | None = None,
    snap_tolerance: float = 0.3,
) -> TrimEditSession:
    """Trims media after out_time_s across the timeline."""
    if not session.segments:
        return session

    snapped_time, _ = snap_to_nearest(out_time_s, snap_points, snap_tolerance)
    _push_undo(session)

    # Discard segments starting at or after out_point
    surviving = [s for s in session.segments if s.source_start_s < snapped_time]
    if surviving:
        last = surviving[-1]
        trimmed_last = TimelineSegment(
            last.segment_id,
            last.source_start_s,
            min(last.source_end_s, snapped_time),
            0,
        )
        surviving[-1] = trimmed_last
        session.segments = _reindex(surviving)
    else:
        session.segments = []

    return session


def undo(session: TrimEditSession) -> TrimEditSession:
    """Reverts to the preceding timeline segment state."""
    if not session.history_undo:
        return session

    session.history_redo.append([
        TimelineSegment(s.segment_id, s.source_start_s, s.source_end_s, s.order_idx)
        for s in session.segments
    ])
    prev_state = session.history_undo.pop()
    session.segments = _reindex(prev_state)
    session.is_modified = True
    return session


def redo(session: TrimEditSession) -> TrimEditSession:
    """Reapplies the previously undone timeline state."""
    if not session.history_redo:
        return session

    session.history_undo.append([
        TimelineSegment(s.segment_id, s.source_start_s, s.source_end_s, s.order_idx)
        for s in session.segments
    ])
    next_state = session.history_redo.pop()
    session.segments = _reindex(next_state)
    session.is_modified = True
    return session
