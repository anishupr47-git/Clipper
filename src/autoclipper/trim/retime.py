"""Time remapping for transcript words, ASS subtitles, and overlays across multi-segment edits.
"""
from __future__ import annotations

import re
from typing import Sequence

from autoclipper.trim.models import TimelineSegment


def source_to_clip_time(
    source_time_s: float,
    segments: Sequence[TimelineSegment],
) -> float | None:
    """Transforms a source video timestamp to its continuous trimmed clip timestamp.
    
    Returns:
        Remapped time in seconds, or None if the timestamp falls inside a deleted cut.
    """
    elapsed_duration = 0.0
    for seg in segments:
        if seg.source_start_s <= source_time_s <= seg.source_end_s:
            return elapsed_duration + (source_time_s - seg.source_start_s)
        elapsed_duration += seg.duration_s

    return None


def clip_to_source_time(
    clip_time_s: float,
    segments: Sequence[TimelineSegment],
) -> float:
    """Transforms a continuous trimmed clip timestamp back to the original source time."""
    if not segments:
        return 0.0

    target = max(0.0, float(clip_time_s))
    elapsed_duration = 0.0

    for seg in segments:
        seg_dur = seg.duration_s
        if elapsed_duration <= target <= elapsed_duration + seg_dur:
            offset = target - elapsed_duration
            return seg.source_start_s + offset
        elapsed_duration += seg_dur

    # Beyond total duration, clamp to end of last segment
    return segments[-1].source_end_s


def remap_words(
    words: Sequence[dict],
    segments: Sequence[TimelineSegment],
) -> list[dict]:
    """Remaps Faster-Whisper word-level timestamp dictionaries through the segment cuts.
    
    Each word dict has keys {"start": float, "end": float, "word": str}.
    Words falling into deleted regions are dropped.
    """
    remapped: list[dict] = []

    for w in words:
        w_start = float(w.get("start", 0.0))
        w_end = float(w.get("end", 0.0))
        w_text = w.get("word", "")

        # Find if the word falls within any segment
        for seg in segments:
            # Check overlap between word [w_start, w_end] and segment [seg.source_start_s, seg.source_end_s]
            overlap_start = max(w_start, seg.source_start_s)
            overlap_end = min(w_end, seg.source_end_s)

            if overlap_end > overlap_start:
                # Word overlaps this kept segment
                c_start = source_to_clip_time(overlap_start, segments)
                c_end = source_to_clip_time(overlap_end, segments)

                if c_start is not None and c_end is not None and c_end > c_start:
                    item = dict(w)
                    item["start"] = round(c_start, 3)
                    item["end"] = round(c_end, 3)
                    item["word"] = w_text
                    remapped.append(item)
                break  # Matched segment

    return remapped


def parse_ass_time(time_str: str) -> float:
    """Parses an ASS subtitle timestamp 'H:MM:SS.cs' into float seconds."""
    parts = time_str.strip().split(":")
    if len(parts) != 3:
        return 0.0
    hours = float(parts[0])
    minutes = float(parts[1])
    seconds = float(parts[2])
    return hours * 3600.0 + minutes * 60.0 + seconds


def format_ass_time(seconds: float) -> str:
    """Formats float seconds into an ASS timestamp 'H:MM:SS.cs'."""
    clamped = max(0.0, seconds)
    hours = int(clamped // 3600)
    remainder = clamped % 3600
    minutes = int(remainder // 60)
    secs = remainder % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


_DIALOGUE_REGEX = re.compile(
    r"^(Dialogue:\s*\d+),([^,]+),([^,]+),(.*)$"
)


def remap_ass_subtitles(
    ass_content: str,
    segments: Sequence[TimelineSegment],
) -> str:
    """Remaps all Dialogue lines in an ASS subtitle script through segment cuts.
    
    Lines falling entirely in deleted intervals are purged.
    Lines spanning preserved intervals have their Start/End updated.
    """
    output_lines: list[str] = []

    for line in ass_content.splitlines():
        match = _DIALOGUE_REGEX.match(line)
        if not match:
            output_lines.append(line)
            continue

        prefix, start_str, end_str, suffix = match.groups()
        s_src = parse_ass_time(start_str)
        e_src = parse_ass_time(end_str)

        # Check overlap with any preserved segments
        kept_slices: list[tuple[float, float]] = []
        for seg in segments:
            ov_s = max(s_src, seg.source_start_s)
            ov_e = min(e_src, seg.source_end_s)
            if ov_e > ov_s:
                kept_slices.append((ov_s, ov_e))

        if not kept_slices:
            # Subtitle was in a deleted cut; omit line
            continue

        # Remap each surviving slice
        for ov_s, ov_e in kept_slices:
            c_start = source_to_clip_time(ov_s, segments)
            c_end = source_to_clip_time(ov_e, segments)
            if c_start is not None and c_end is not None and c_end > c_start:
                new_start_str = format_ass_time(c_start)
                new_end_str = format_ass_time(c_end)
                output_lines.append(f"{prefix},{new_start_str},{new_end_str},{suffix}")

    return "\n".join(output_lines)
