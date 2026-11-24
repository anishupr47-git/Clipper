"""Unit tests for non-destructive multi-segment timeline editor.
"""
import pytest
from autoclipper.trim.models import SnapPoint, TimelineSegment, TrimEditSession
from autoclipper.trim.editor import (
    create_session,
    delete_segment,
    redo,
    set_in_point,
    set_out_point,
    snap_to_nearest,
    split_segment,
    undo,
)


def test_create_session_defaults():
    session = create_session(video_id="stream_42", clip_idx=1, source_duration_s=120.0, start_s=10.0, end_s=50.0)
    assert session.video_id == "stream_42"
    assert session.clip_idx == 1
    assert len(session.segments) == 1
    assert session.segments[0].source_start_s == 10.0
    assert session.segments[0].source_end_s == 50.0
    assert session.segments[0].duration_s == 40.0
    assert session.total_duration_s == 40.0
    assert not session.is_over_limit(60.0)
    assert not session.is_modified


def test_snap_to_nearest():
    snap_points = [
        SnapPoint(time_s=15.2, kind="word", label="word_start"),
        SnapPoint(time_s=25.8, kind="silence", label="acoustic_silence"),
        SnapPoint(time_s=35.0, kind="scene", label="cut"),
    ]

    # Within 0.3s tolerance -> snaps to 15.2
    snapped, pt = snap_to_nearest(15.35, snap_points, tolerance=0.3)
    assert snapped == 15.2
    assert pt is not None
    assert pt.kind == "word"

    # Outside tolerance -> keeps original time
    snapped_none, pt_none = snap_to_nearest(16.0, snap_points, tolerance=0.3)
    assert snapped_none == 16.0
    assert pt_none is None


def test_split_segment_with_magnetic_snap():
    session = create_session("stream_1", 0, 100.0, start_s=10.0, end_s=70.0)
    snap_points = [SnapPoint(time_s=30.05, kind="word")]

    # Split near 30.0s (within 0.3s of 30.05s)
    session = split_segment(session, split_time_s=30.2, snap_points=snap_points, snap_tolerance=0.3)
    assert len(session.segments) == 2
    assert session.segments[0].source_start_s == 10.0
    assert session.segments[0].source_end_s == 30.05
    assert session.segments[0].order_idx == 0

    assert session.segments[1].source_start_s == 30.05
    assert session.segments[1].source_end_s == 70.0
    assert session.segments[1].order_idx == 1

    assert session.is_modified
    assert len(session.history_undo) == 1


def test_ripple_delete_segment():
    session = create_session("stream_1", 0, 100.0, start_s=0.0, end_s=60.0)
    # Split into 3 segments: [0-20], [20-40], [40-60]
    session = split_segment(session, 20.0)
    session = split_segment(session, 40.0)
    assert len(session.segments) == 3

    middle_id = session.segments[1].segment_id
    assert session.segments[1].source_start_s == 20.0
    assert session.segments[1].source_end_s == 40.0

    # Ripple delete middle segment
    session = delete_segment(session, middle_id)
    assert len(session.segments) == 2
    assert session.segments[0].source_start_s == 0.0
    assert session.segments[0].source_end_s == 20.0
    assert session.segments[0].order_idx == 0

    assert session.segments[1].source_start_s == 40.0
    assert session.segments[1].source_end_s == 60.0
    assert session.segments[1].order_idx == 1

    # Total duration is now 20 + 20 = 40.0s
    assert session.total_duration_s == 40.0


def test_in_and_out_points():
    session = create_session("stream_1", 0, 100.0, start_s=10.0, end_s=90.0)
    # Set In point to 25.0
    session = set_in_point(session, 25.0)
    assert len(session.segments) == 1
    assert session.segments[0].source_start_s == 25.0
    assert session.segments[0].source_end_s == 90.0

    # Set Out point to 75.0
    session = set_out_point(session, 75.0)
    assert len(session.segments) == 1
    assert session.segments[0].source_start_s == 25.0
    assert session.segments[0].source_end_s == 75.0
    assert session.total_duration_s == 50.0


def test_undo_and_redo_stack():
    session = create_session("stream_1", 0, 100.0, start_s=0.0, end_s=60.0)
    assert len(session.segments) == 1

    session = split_segment(session, 30.0)
    assert len(session.segments) == 2

    # Undo split
    session = undo(session)
    assert len(session.segments) == 1
    assert session.segments[0].source_start_s == 0.0
    assert session.segments[0].source_end_s == 60.0

    # Redo split
    session = redo(session)
    assert len(session.segments) == 2
    assert session.segments[0].source_end_s == 30.0
    assert session.segments[1].source_start_s == 30.0


def test_duration_platform_limit():
    session = create_session("stream_1", 0, 100.0, start_s=0.0, end_s=65.0)
    assert session.total_duration_s == 65.0
    assert session.is_over_limit(60.0)

    # Trim down below 60s
    session = set_out_point(session, 55.0)
    assert session.total_duration_s == 55.0
    assert not session.is_over_limit(60.0)
