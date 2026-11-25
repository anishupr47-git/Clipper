"""autoclipper.trim - Multi-segment non-destructive timeline editor and concat engine.
"""
from autoclipper.trim.concat import build_concat_filtergraph, build_render_command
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
from autoclipper.trim.models import AutoTrimSuggestion, SnapPoint, TimelineSegment, TrimEditSession
from autoclipper.trim.retime import (
    clip_to_source_time,
    remap_ass_subtitles,
    remap_words,
    source_to_clip_time,
)

__all__ = [
    "TimelineSegment",
    "AutoTrimSuggestion",
    "SnapPoint",
    "TrimEditSession",
    "create_session",
    "split_segment",
    "delete_segment",
    "set_in_point",
    "set_out_point",
    "undo",
    "redo",
    "snap_to_nearest",
    "build_concat_filtergraph",
    "build_render_command",
    "source_to_clip_time",
    "clip_to_source_time",
    "remap_words",
    "remap_ass_subtitles",
]
