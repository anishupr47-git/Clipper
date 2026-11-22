"""Unit tests for multi-speaker layouts and active-speaker dynamic switching.

Governed by V3_PLAN.md Phase 8, Task 8.4.
"""

from autoclipper.diarization import DiarizationResult, SpeakerSegment
from autoclipper.multispeaker import (
    MultiSpeakerLayout,
    MultiSpeakerPlan,
    build_multispeaker_filtergraph,
    identify_speaker_faces,
    plan_multispeaker_layout,
)


def test_identify_speaker_faces():
    """Verify face clustering accurately identifies left and right speaker regions."""
    # Frame 1: left face at (0.1, 0.2, 0.2, 0.3), right face at (0.7, 0.2, 0.2, 0.3)
    frames_faces = [
        [(0.1, 0.2, 0.2, 0.3), (0.7, 0.2, 0.2, 0.3)],
        [(0.12, 0.22, 0.19, 0.28), (0.68, 0.21, 0.21, 0.31)],
    ]

    speaker_rois = identify_speaker_faces(frames_faces, video_w=1920, video_h=1080)
    assert "speaker_left" in speaker_rois
    assert "speaker_right" in speaker_rois

    # Left speaker center x should be < 0.5
    left_cx = speaker_rois["speaker_left"][0] + speaker_rois["speaker_left"][2] / 2.0
    assert left_cx < 0.5

    # Right speaker center x should be > 0.5
    right_cx = speaker_rois["speaker_right"][0] + speaker_rois["speaker_right"][2] / 2.0
    assert right_cx > 0.5


def test_plan_multispeaker_active_speaker_switch():
    """Verify podcast dialogue produces ACTIVE_SPEAKER_SWITCH camera cut sequence."""
    frames_faces = [[(0.1, 0.2, 0.2, 0.3), (0.7, 0.2, 0.2, 0.3)]] * 60

    # 2 speakers alternating turns
    segments = [
        SpeakerSegment(speaker_id="speaker_0", s=0.0, e=4.0),
        SpeakerSegment(speaker_id="speaker_1", s=4.0, e=8.0),
        SpeakerSegment(speaker_id="speaker_0", s=8.0, e=12.0),
    ]
    diarization = DiarizationResult(segments=segments, num_speakers=2)

    plan = plan_multispeaker_layout(
        faces_per_frame=frames_faces,
        diarization=diarization,
        duration_s=12.0,
        fps=30.0,
        min_switch_s=1.5,
    )

    assert plan.layout == MultiSpeakerLayout.ACTIVE_SPEAKER_SWITCH
    assert plan.is_fallback is False
    assert len(plan.switch_events) == 3
    assert plan.switch_events[0].speaker_id == "speaker_0"
    assert plan.switch_events[1].speaker_id == "speaker_1"
    assert plan.switch_events[2].speaker_id == "speaker_0"


def test_plan_multispeaker_hysteresis_suppresses_flicker():
    """Verify quick speech interruptions (< min_switch_s) do not trigger rapid camera cuts."""
    frames_faces = [[(0.1, 0.2, 0.2, 0.3), (0.7, 0.2, 0.2, 0.3)]] * 30

    # Speaker 1 talks, then speaker 2 briefly says "yeah" (0.4s), then speaker 1 continues
    segments = [
        SpeakerSegment(speaker_id="speaker_0", s=0.0, e=3.0),
        SpeakerSegment(speaker_id="speaker_1", s=3.0, e=3.4),  # < 1.5s
        SpeakerSegment(speaker_id="speaker_0", s=3.4, e=6.0),
    ]
    diarization = DiarizationResult(segments=segments, num_speakers=2)

    plan = plan_multispeaker_layout(
        faces_per_frame=frames_faces,
        diarization=diarization,
        duration_s=6.0,
        fps=30.0,
        min_switch_s=1.5,
    )

    # The 0.4s flicker should be absorbed into speaker_0
    assert plan.layout == MultiSpeakerLayout.ACTIVE_SPEAKER_SWITCH
    assert len(plan.switch_events) == 1
    assert plan.switch_events[0].speaker_id == "speaker_0"


def test_plan_multispeaker_prefer_split():
    """Verify prefer_split flag selects SIDE_BY_SIDE_SPLIT layout."""
    frames_faces = [[(0.1, 0.2, 0.2, 0.3), (0.7, 0.2, 0.2, 0.3)]] * 30
    segments = [
        SpeakerSegment(speaker_id="speaker_0", s=0.0, e=3.0),
        SpeakerSegment(speaker_id="speaker_1", s=3.0, e=6.0),
    ]
    diarization = DiarizationResult(segments=segments, num_speakers=2)

    plan = plan_multispeaker_layout(
        faces_per_frame=frames_faces,
        diarization=diarization,
        duration_s=6.0,
        prefer_split=True,
    )

    assert plan.layout == MultiSpeakerLayout.SIDE_BY_SIDE_SPLIT
    assert plan.is_fallback is False


def test_plan_multispeaker_fallbacks():
    """Verify fallback behavior when audio or visual signals are missing."""
    # 1. No faces detected -> FALLBACK_BLUR
    plan_blur = plan_multispeaker_layout(faces_per_frame=[])
    assert plan_blur.layout == MultiSpeakerLayout.FALLBACK_BLUR
    assert plan_blur.is_fallback is True

    # 2. 2 faces detected but diarization missing -> FALLBACK_STACK
    frames_dual = [[(0.1, 0.2, 0.2, 0.3), (0.7, 0.2, 0.2, 0.3)]] * 10
    plan_stack = plan_multispeaker_layout(faces_per_frame=frames_dual, diarization=None)
    assert plan_stack.layout == MultiSpeakerLayout.FALLBACK_STACK
    assert plan_stack.is_fallback is True

    # 3. 1 face detected and diarization missing -> FALLBACK_TRACK
    frames_single = [[(0.4, 0.2, 0.2, 0.3)]] * 10
    plan_track = plan_multispeaker_layout(faces_per_frame=frames_single, diarization=None)
    assert plan_track.layout == MultiSpeakerLayout.FALLBACK_TRACK
    assert plan_track.is_fallback is True


def test_build_multispeaker_filtergraph_split():
    """Verify filtergraph generation for dual vertical stack."""
    plan = MultiSpeakerPlan(
        layout=MultiSpeakerLayout.SIDE_BY_SIDE_SPLIT,
        speaker_rois={
            "speaker_left": (0.1, 0.1, 0.3, 0.4),
            "speaker_right": (0.6, 0.1, 0.3, 0.4),
        },
    )

    filtergraph = build_multispeaker_filtergraph(plan, in_w=1920, in_h=1080, out_w=1080, out_h=1920)
    assert "split=2[v_left][v_right]" in filtergraph
    assert "vstack=inputs=2[out_v]" in filtergraph
    assert "crop=" in filtergraph


def test_multispeaker_plan_to_dict():
    """Verify dictionary serialization for API and review displays."""
    plan = MultiSpeakerPlan(
        layout=MultiSpeakerLayout.ACTIVE_SPEAKER_SWITCH,
        speaker_rois={"speaker_left": (0.1, 0.1, 0.3, 0.3)},
        notes="Active speaker test",
    )
    d = plan.to_dict()
    assert d["layout"] == "active_speaker_switch"
    assert "speaker_left" in d["speaker_rois"]
    assert d["notes"] == "Active speaker test"
