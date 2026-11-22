"""Multi-speaker layout planner for podcasts, debates, and interviews.

Implements intelligent framing for multi-person video:
- ACTIVE_SPEAKER_SWITCH: Dynamic camera switching cutting to whoever is currently talking,
  with hysteresis to prevent rapid flickering.
- SIDE_BY_SIDE_SPLIT: Dual vertical stack/split showing both speakers simultaneously.
- FALLBACK_TRACK: Single speaker detected; standard single-speaker tracking.
- FALLBACK_STACK: Multiple faces detected but diarization signals absent; standard dual stack.
- FALLBACK_BLUR: Faces or signals missing; ambient blurred background.

Governed by V3_PLAN.md Phase 8, Task 8.4.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from autoclipper.diarization import DiarizationResult

logger = logging.getLogger(__name__)


class MultiSpeakerLayout(str, Enum):
    """Layout modes for multi-speaker content."""

    ACTIVE_SPEAKER_SWITCH = "active_speaker_switch"
    SIDE_BY_SIDE_SPLIT = "side_by_side_split"
    FALLBACK_TRACK = "fallback_track"
    FALLBACK_STACK = "fallback_stack"
    FALLBACK_BLUR = "fallback_blur"


@dataclass
class SpeakerSwitchEvent:
    """A camera cut or crop shift to a speaker during active-speaker switching."""

    start_s: float
    end_s: float
    speaker_id: str
    crop_cx: float  # Normalized horizontal crop center (0.0 - 1.0)
    face_roi: tuple[float, float, float, float] | None = None  # (x, y, w, h)


@dataclass
class MultiSpeakerPlan:
    """Execution plan for multi-speaker video rendering."""

    layout: MultiSpeakerLayout
    switch_events: list[SpeakerSwitchEvent] = field(default_factory=list)
    speaker_rois: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)
    notes: str = ""
    is_fallback: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "layout": self.layout.value,
            "switch_events": [
                {
                    "start_s": round(e.start_s, 3),
                    "end_s": round(e.end_s, 3),
                    "speaker_id": e.speaker_id,
                    "crop_cx": round(e.crop_cx, 3),
                }
                for e in self.switch_events
            ],
            "speaker_rois": {
                k: [round(v, 3) for v in roi] for k, roi in self.speaker_rois.items()
            },
            "notes": self.notes,
            "is_fallback": self.is_fallback,
        }


def identify_speaker_faces(
    faces_per_frame: list[list[tuple[float, float, float, float]]],
    video_w: int = 1920,
    video_h: int = 1080,
) -> dict[str, tuple[float, float, float, float]]:
    """Cluster face detections across frames into distinct speaker spatial ROIs.

    In typical podcasts/interviews, speakers sit at stable positions (e.g., left and right).
    Returns a dict mapping speaker spatial identifiers (e.g. 'speaker_left', 'speaker_right')
    to their normalized (x, y, w, h) bounding boxes.
    """
    all_faces: list[tuple[float, float, float, float]] = []
    for frame_faces in faces_per_frame:
        for f in frame_faces:
            all_faces.append(f)

    if not all_faces:
        return {}

    # Separate into left (cx < 0.5) and right (cx >= 0.5)
    left_faces: list[tuple[float, float, float, float]] = []
    right_faces: list[tuple[float, float, float, float]] = []

    for fx, fy, fw, fh in all_faces:
        # Normalize if in pixels
        if fw > 1.0 or fh > 1.0:
            n_fx, n_fy, n_fw, n_fh = fx / video_w, fy / video_h, fw / video_w, fh / video_h
        else:
            n_fx, n_fy, n_fw, n_fh = fx, fy, fw, fh

        cx = n_fx + n_fw / 2.0
        if cx < 0.5:
            left_faces.append((n_fx, n_fy, n_fw, n_fh))
        else:
            right_faces.append((n_fx, n_fy, n_fw, n_fh))

    speaker_rois: dict[str, tuple[float, float, float, float]] = {}

    if left_faces:
        avg_x = sum(f[0] for f in left_faces) / len(left_faces)
        avg_y = sum(f[1] for f in left_faces) / len(left_faces)
        avg_w = sum(f[2] for f in left_faces) / len(left_faces)
        avg_h = sum(f[3] for f in left_faces) / len(left_faces)
        speaker_rois["speaker_left"] = (
            round(avg_x, 3),
            round(avg_y, 3),
            round(avg_w, 3),
            round(avg_h, 3),
        )

    if right_faces:
        avg_x = sum(f[0] for f in right_faces) / len(right_faces)
        avg_y = sum(f[1] for f in right_faces) / len(right_faces)
        avg_w = sum(f[2] for f in right_faces) / len(right_faces)
        avg_h = sum(f[3] for f in right_faces) / len(right_faces)
        speaker_rois["speaker_right"] = (
            round(avg_x, 3),
            round(avg_y, 3),
            round(avg_w, 3),
            round(avg_h, 3),
        )

    return speaker_rois


def plan_multispeaker_layout(
    faces_per_frame: list[list[tuple[float, float, float, float]]],
    diarization: DiarizationResult | None = None,
    duration_s: float = 30.0,
    fps: float = 30.0,
    video_w: int = 1920,
    video_h: int = 1080,
    min_switch_s: float = 1.5,
    prefer_split: bool = False,
) -> MultiSpeakerPlan:
    """Determine the optimal framing layout for multi-speaker content.

    Automatically picks:
    - ACTIVE_SPEAKER_SWITCH if distinct speakers alternate in conversation.
    - SIDE_BY_SIDE_SPLIT if prefer_split=True or speakers talk concurrently.
    - FALLBACK_TRACK if only 1 speaker or 1 face is present.
    - FALLBACK_STACK if 2 faces are detected but diarization signals are absent.
    - FALLBACK_BLUR if no faces or video signals are detected.
    """
    total_frames = len(faces_per_frame)
    if total_frames == 0 and duration_s > 0:
        total_frames = int(round(duration_s * fps))

    # 1. Evaluate visual face presence
    frames_with_faces = sum(1 for f in faces_per_frame if len(f) > 0)
    avg_faces = (
        sum(len(f) for f in faces_per_frame) / max(1, len(faces_per_frame))
        if faces_per_frame
        else 0.0
    )

    if frames_with_faces == 0:
        return MultiSpeakerPlan(
            layout=MultiSpeakerLayout.FALLBACK_BLUR,
            notes="No faces detected in video; falling back to BLUR layout.",
            is_fallback=True,
        )

    speaker_rois = identify_speaker_faces(faces_per_frame, video_w=video_w, video_h=video_h)
    num_spatial_speakers = len(speaker_rois)

    # 2. Evaluate audio diarization presence
    has_diarization = diarization is not None and len(diarization.segments) > 0
    num_diarized_speakers = diarization.num_speakers if diarization else 1

    # Case A: Missing diarization signals
    if not has_diarization or num_diarized_speakers <= 1:
        if num_spatial_speakers >= 2 or avg_faces >= 1.5:
            # 2 faces on screen without speaker turn signals -> STACK
            return MultiSpeakerPlan(
                layout=MultiSpeakerLayout.FALLBACK_STACK,
                speaker_rois=speaker_rois,
                notes="2 faces present but diarization signals absent; falling back to STACK layout.",
                is_fallback=True,
            )
        else:
            # 1 face present -> TRACK
            return MultiSpeakerPlan(
                layout=MultiSpeakerLayout.FALLBACK_TRACK,
                speaker_rois=speaker_rois,
                notes="Single speaker/face detected; falling back to TRACK layout.",
                is_fallback=True,
            )

    # Case B: Multi-speaker diarization available
    # If prefer_split is set or podcast style prefers simultaneous view
    if prefer_split:
        return MultiSpeakerPlan(
            layout=MultiSpeakerLayout.SIDE_BY_SIDE_SPLIT,
            speaker_rois=speaker_rois,
            notes="Side-by-side split layout selected for dual-speaker podcast.",
            is_fallback=False,
        )

    # Case C: Dynamic Active-Speaker Camera Switching
    # Build timeline of active speakers
    raw_segments = sorted(diarization.segments, key=lambda s: s.s)
    if not raw_segments:
        return MultiSpeakerPlan(
            layout=MultiSpeakerLayout.FALLBACK_TRACK,
            is_fallback=True,
            notes="Empty speaker segments; falling back to TRACK.",
        )

    # Apply switching hysteresis: merge rapid speaker oscillations shorter than min_switch_s
    switch_events: list[SpeakerSwitchEvent] = []

    # Map speaker IDs to horizontal center
    # speaker_left or speaker_0 -> left side (e.g. 0.25), speaker_right or speaker_1 -> right side (0.75)
    def get_speaker_cx(spk_id: str) -> float:
        if "left" in spk_id or spk_id == "speaker_0":
            if "speaker_left" in speaker_rois:
                roi = speaker_rois["speaker_left"]
                return roi[0] + roi[2] / 2.0
            return 0.30
        else:
            if "speaker_right" in speaker_rois:
                roi = speaker_rois["speaker_right"]
                return roi[0] + roi[2] / 2.0
            return 0.70

    for seg in raw_segments:
        cx = get_speaker_cx(seg.speaker_id)
        face_roi = speaker_rois.get("speaker_left" if cx < 0.5 else "speaker_right")

        if not switch_events:
            switch_events.append(
                SpeakerSwitchEvent(
                    start_s=seg.s,
                    end_s=seg.e,
                    speaker_id=seg.speaker_id,
                    crop_cx=cx,
                    face_roi=face_roi,
                )
            )
            continue

        prev = switch_events[-1]
        # If same speaker, extend interval
        if prev.speaker_id == seg.speaker_id:
            prev.end_s = max(prev.end_s, seg.e)
        else:
            # Different speaker: check hysteresis
            # If the new speech segment is too brief to justify a camera cut, absorb into current
            seg_dur = seg.e - seg.s
            if seg_dur < min_switch_s:
                prev.end_s = max(prev.end_s, seg.e)
            else:
                switch_events.append(
                    SpeakerSwitchEvent(
                        start_s=seg.s,
                        end_s=seg.e,
                        speaker_id=seg.speaker_id,
                        crop_cx=cx,
                        face_roi=face_roi,
                    )
                )

    # Merge consecutive events of the same speaker
    merged_events: list[SpeakerSwitchEvent] = []
    for ev in switch_events:
        if not merged_events:
            merged_events.append(ev)
        elif merged_events[-1].speaker_id == ev.speaker_id:
            merged_events[-1].end_s = max(merged_events[-1].end_s, ev.end_s)
        else:
            merged_events.append(ev)
    switch_events = merged_events

    # Extend first event to 0.0 and last event to duration_s
    if switch_events:
        switch_events[0].start_s = 0.0
        if duration_s > 0:
            switch_events[-1].end_s = max(switch_events[-1].end_s, duration_s)

    return MultiSpeakerPlan(
        layout=MultiSpeakerLayout.ACTIVE_SPEAKER_SWITCH,
        switch_events=switch_events,
        speaker_rois=speaker_rois,
        notes=f"Active speaker switching planned across {len(switch_events)} camera cuts.",
        is_fallback=False,
    )


def build_multispeaker_filtergraph(
    plan: MultiSpeakerPlan,
    in_w: int = 1920,
    in_h: int = 1080,
    out_w: int = 1080,
    out_h: int = 1920,
) -> str:
    """Generate FFmpeg filtergraph string for multi-speaker layouts."""
    if plan.layout == MultiSpeakerLayout.SIDE_BY_SIDE_SPLIT:
        # Dual vertical stack: top half = Speaker Left, bottom half = Speaker Right
        half_h = out_h // 2
        left_roi = plan.speaker_rois.get("speaker_left", (0.05, 0.1, 0.4, 0.8))
        right_roi = plan.speaker_rois.get("speaker_right", (0.55, 0.1, 0.4, 0.8))

        lx = max(0, int(left_roi[0] * in_w))
        ly = max(0, int(left_roi[1] * in_h))
        lw = max(64, min(in_w - lx, int(left_roi[2] * in_w)))
        lh = max(64, min(in_h - ly, int(left_roi[3] * in_h)))

        rx = max(0, int(right_roi[0] * in_w))
        ry = max(0, int(right_roi[1] * in_h))
        rw = max(64, min(in_w - rx, int(right_roi[2] * in_w)))
        rh = max(64, min(in_h - ry, int(right_roi[3] * in_h)))

        return (
            f"[0:v]split=2[v_left][v_right];"
            f"[v_left]crop={lw}:{lh}:{lx}:{ly},scale={out_w}:{half_h}:force_original_aspect_ratio=increase,crop={out_w}:{half_h}[top_part];"
            f"[v_right]crop={rw}:{rh}:{rx}:{ry},scale={out_w}:{half_h}:force_original_aspect_ratio=increase,crop={out_w}:{half_h}[bot_part];"
            f"[top_part][bot_part]vstack=inputs=2[out_v]"
        )

    # For other layouts, standard cropping filter
    target_crop_w = int(in_h * (out_w / out_h))
    default_crop_x = (in_w - target_crop_w) // 2
    return f"[0:v]crop={target_crop_w}:{in_h}:{default_crop_x}:0,scale={out_w}:{out_h}[out_v]"
