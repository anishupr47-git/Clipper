"""FFmpeg concat filtergraph and rendering generator for multi-segment trims.
"""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

from autoclipper.trim.models import TimelineSegment


def build_concat_filtergraph(
    segments: Sequence[TimelineSegment],
    crossfade_s: float = 0.03,
) -> tuple[str, str, str]:
    """Generates an FFmpeg filter_complex script for non-destructive multi-segment cuts.
    
    Uses frame-accurate video trim and a 30ms linear audio crossfade to eliminate audio pops.
    
    Args:
        segments: Sequence of TimelineSegment intervals to concatenate.
        crossfade_s: Duration in seconds of audio crossfade (default: 0.03 = 30ms).
        
    Returns:
        tuple of (filter_complex_string, video_output_label, audio_output_label)
    """
    if not segments:
        raise ValueError("Cannot build concat filtergraph with 0 segments")

    if len(segments) == 1:
        seg = segments[0]
        v_filter = f"[0:v]trim=start={seg.source_start_s:.3f}:end={seg.source_end_s:.3f},setpts=PTS-STARTPTS[vout]"
        a_filter = f"[0:a]atrim=start={seg.source_start_s:.3f}:end={seg.source_end_s:.3f},asetpts=PTS-STARTPTS[aout]"
        return f"{v_filter};{a_filter}", "[vout]", "[aout]"

    n = len(segments)
    filter_parts: list[str] = []

    # 1. Video and audio trim stages
    v_inputs: list[str] = []
    a_inputs: list[str] = []

    # Ensure crossfade duration does not exceed any segment duration
    min_seg_duration = min(s.duration_s for s in segments)
    effective_crossfade = min(crossfade_s, max(0.0, min_seg_duration * 0.4))

    for i, seg in enumerate(segments):
        v_in = f"[v{i}]"
        a_in = f"[a{i}]"
        filter_parts.append(
            f"[0:v]trim=start={seg.source_start_s:.3f}:end={seg.source_end_s:.3f},setpts=PTS-STARTPTS{v_in}"
        )
        filter_parts.append(
            f"[0:a]atrim=start={seg.source_start_s:.3f}:end={seg.source_end_s:.3f},asetpts=PTS-STARTPTS{a_in}"
        )
        v_inputs.append(v_in)
        a_inputs.append(a_in)

    # 2. Video concatenation
    all_v = "".join(v_inputs)
    filter_parts.append(f"{all_v}concat=n={n}:v=1:a=0[vout]")

    # 3. Audio crossfade / concatenation
    if effective_crossfade > 0.005:
        # Chain acrossfade filters sequentially
        current_a = a_inputs[0]
        for i in range(1, n):
            next_a = a_inputs[i]
            out_label = "[aout]" if i == n - 1 else f"[axf_{i}]"
            filter_parts.append(
                f"{current_a}{next_a}acrossfade=d={effective_crossfade:.3f}:c1=tri:c2=tri{out_label}"
            )
            current_a = out_label
    else:
        # Straight concat without crossfade
        all_a = "".join(a_inputs)
        filter_parts.append(f"{all_a}concat=n={n}:v=0:a=1[aout]")

    return ";".join(filter_parts), "[vout]", "[aout]"


def build_render_command(
    source_video_path: Path | str,
    segments: Sequence[TimelineSegment],
    output_video_path: Path | str,
    crossfade_s: float = 0.03,
    nvenc: bool = False,
    bitrate: str = "6M",
) -> list[str]:
    """Generates the full ffmpeg command line to render a multi-segment edit."""
    filter_complex, v_out, a_out = build_concat_filtergraph(segments, crossfade_s=crossfade_s)

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(source_video_path),
        "-filter_complex",
        filter_complex,
        "-map",
        v_out,
        "-map",
        a_out,
        "-c:v",
        "h264_nvenc" if nvenc else "libx264",
        "-b:v",
        bitrate,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(output_video_path),
    ]
    return cmd
