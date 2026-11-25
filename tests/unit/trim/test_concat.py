"""Unit tests for FFmpeg concat filtergraph and render command generation.
"""
import pytest

from autoclipper.trim.concat import build_concat_filtergraph, build_render_command
from autoclipper.trim.models import TimelineSegment


def test_concat_single_segment():
    segs = [TimelineSegment("seg1", 10.0, 25.0, 0)]
    filter_str, v_out, a_out = build_concat_filtergraph(segs)

    assert v_out == "[vout]"
    assert a_out == "[aout]"
    assert "trim=start=10.000:end=25.000" in filter_str
    assert "atrim=start=10.000:end=25.000" in filter_str
    assert "acrossfade" not in filter_str


def test_concat_two_segments_with_audio_crossfade():
    segs = [
        TimelineSegment("seg1", 10.0, 25.0, 0),
        TimelineSegment("seg2", 35.0, 48.0, 1),
    ]
    filter_str, v_out, a_out = build_concat_filtergraph(segs, crossfade_s=0.03)

    assert v_out == "[vout]"
    assert a_out == "[aout]"
    assert "[v0][v1]concat=n=2:v=1:a=0[vout]" in filter_str
    assert "[a0][a1]acrossfade=d=0.030:c1=tri:c2=tri[aout]" in filter_str


def test_concat_three_segments_chained_crossfade():
    segs = [
        TimelineSegment("seg1", 5.0, 15.0, 0),
        TimelineSegment("seg2", 20.0, 30.0, 1),
        TimelineSegment("seg3", 40.0, 50.0, 2),
    ]
    filter_str, v_out, a_out = build_concat_filtergraph(segs, crossfade_s=0.03)

    assert "[v0][v1][v2]concat=n=3:v=1:a=0[vout]" in filter_str
    assert "[a0][a1]acrossfade=d=0.030:c1=tri:c2=tri[axf_1]" in filter_str
    assert "[axf_1][a2]acrossfade=d=0.030:c1=tri:c2=tri[aout]" in filter_str


def test_concat_empty_raises():
    with pytest.raises(ValueError, match="Cannot build concat filtergraph with 0 segments"):
        build_concat_filtergraph([])


def test_build_render_command_arguments():
    segs = [TimelineSegment("seg1", 0.0, 10.0, 0)]
    cmd = build_render_command(
        source_video_path="input.mp4",
        segments=segs,
        output_video_path="output.mp4",
        nvenc=True,
        bitrate="8M",
    )
    assert cmd[0] == "ffmpeg"
    assert "-i" in cmd
    assert "input.mp4" in cmd
    assert "-c:v" in cmd
    assert "h264_nvenc" in cmd
    assert "output.mp4" in cmd
