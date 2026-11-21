"""Rule-based subtle auto punch-in / zoom engine.

Triggered by emphasis cues (punctuation, all-caps words, and audio energy).
Intensity presets: off (1.0x), low (1.06x), med (1.10x), high (1.15x).
Governed by PLAN.md Phase 3 Task 3.7.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from autoclipper.models import Word

logger = logging.getLogger(__name__)

INTENSITY_SCALES: dict[str, float] = {
    "off": 1.0,
    "low": 1.06,
    "med": 1.10,
    "high": 1.15,
}


@dataclass(frozen=True)
class ZoomCue:
    """A single deterministic zoom punch-in moment."""

    start: float
    duration: float
    scale: float


def detect_zoom_cues(
    words: list[Word] | None,
    clip_duration: float,
    intensity: str = "off",
    min_gap_s: float = 5.0,
    max_zooms: int = 3,
) -> list[ZoomCue]:
    """Detect deterministic emphasis moments for punch-in zooming.

    Args:
        words: List of transcribed Word tokens.
        clip_duration: Total clip length in seconds.
        intensity: 'off', 'low', 'med', or 'high'.
        min_gap_s: Minimum temporal spacing between successive zoom events.
        max_zooms: Maximum number of punch-ins per clip.

    Returns:
        List of ZoomCue objects.
    """
    mode = intensity.lower().strip()
    if mode == "off" or mode not in INTENSITY_SCALES:
        return []

    scale_val = INTENSITY_SCALES[mode]
    if clip_duration < 8.0:
        return []

    earliest_t = 2.0
    latest_t = max(earliest_t, clip_duration - 3.0)

    # 1. Search for natural emphasis cues in transcript
    candidate_times: list[float] = []
    if words:
        for idx, w in enumerate(words):
            word_str = w.w.strip()
            # Cue 1: Strong punctuation (! or ?)
            if word_str.endswith("!") or word_str.endswith("?"):
                # Punch in on the next word or current word
                cue_t = words[idx + 1].s if idx + 1 < len(words) else w.s
                if earliest_t <= cue_t <= latest_t:
                    candidate_times.append(cue_t)
            # Cue 2: ALL_CAPS emphasis (e.g. WOW, NEVER, INSANE)
            elif len(word_str) >= 3 and word_str.isupper() and word_str.isalpha():
                if earliest_t <= w.s <= latest_t:
                    candidate_times.append(w.s)

    # 2. If no lexical cues found, place deterministic rhythmic cues
    if not candidate_times:
        # 1 cue around 35% mark
        candidate_times.append(round(clip_duration * 0.35, 2))
        if clip_duration >= 20.0:
            # 2nd cue around 70% mark
            candidate_times.append(round(clip_duration * 0.70, 2))

    # 3. Filter with min_gap_s and max_zooms
    candidate_times.sort()
    selected_cues: list[ZoomCue] = []
    last_end = -999.0

    zoom_dur = 2.2  # 2.2 seconds punch duration

    for t in candidate_times:
        if len(selected_cues) >= max_zooms:
            break
        if t - last_end >= min_gap_s and (t + zoom_dur) <= clip_duration:
            selected_cues.append(ZoomCue(start=round(t, 2), duration=zoom_dur, scale=scale_val))
            last_end = t + zoom_dur

    return selected_cues


def build_zoom_scale_expression(cues: list[ZoomCue]) -> str:
    """Format FFmpeg mathematical evaluation expression for zoom scale S(t).

    Returns a nested if(between(t, start, end), scale, 1.0) expression.
    """
    if not cues:
        return "1.0"

    expr = "1.0"
    for cue in reversed(cues):
        t0 = cue.start
        t1 = cue.start + cue.duration
        s = cue.scale
        expr = f"if(between(t\\,{t0:.2f}\\,{t1:.2f})\\,{s:.3f}\\,{expr})"
    return expr


def build_zoom_crop_filter(
    cues: list[ZoomCue],
    aspect_ratio: str = "9:16",
    crop_center_x: float | None = None,
) -> str:
    """Format dynamic FFmpeg crop expression combining zoom scale and horizontal crop positioning.

    Respects aspect ratio geometry and bounds without jitter.
    """
    if not cues:
        return ""

    scale_expr = build_zoom_scale_expression(cues)

    # Crop box dimensions scaled by 1/S(t)
    if aspect_ratio == "9:16":
        w_expr = f"(ih*9/16)/({scale_expr})"
        h_expr = f"ih/({scale_expr})"
    elif aspect_ratio == "1:1":
        w_expr = f"min(iw\\,ih)/({scale_expr})"
        h_expr = f"min(iw\\,ih)/({scale_expr})"
    elif aspect_ratio == "4:5":
        w_expr = f"(ih*4/5)/({scale_expr})"
        h_expr = f"ih/({scale_expr})"
    else:  # 16:9
        w_expr = f"iw/({scale_expr})"
        h_expr = f"(iw*9/16)/({scale_expr})"

    # Horizontal positioning
    if crop_center_x is not None:
        if 0.0 <= crop_center_x <= 1.0:
            x_expr = f"min(max(0\\,iw*{crop_center_x:.4f}-({w_expr})/2)\\,iw-({w_expr}))"
        else:
            x_expr = f"min(max(0\\,{crop_center_x:.1f}-({w_expr})/2)\\,iw-({w_expr}))"
    else:
        x_expr = f"(iw-({w_expr}))/2"

    y_expr = f"(ih-({h_expr}))/2"

    return f"crop=w='{w_expr}':h='{h_expr}':x='{x_expr}':y='{y_expr}'"
