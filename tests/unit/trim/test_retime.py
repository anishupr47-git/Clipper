"""Unit tests for time remapping across multi-segment video edits.
"""
from autoclipper.trim.models import TimelineSegment
from autoclipper.trim.retime import (
    clip_to_source_time,
    format_ass_time,
    parse_ass_time,
    remap_ass_subtitles,
    remap_words,
    source_to_clip_time,
)


def test_source_to_clip_time_and_inverse():
    # Segments: [10.0, 20.0] and [30.0, 45.0] (Total duration = 10 + 15 = 25s)
    segments = [
        TimelineSegment("s1", 10.0, 20.0, 0),
        TimelineSegment("s2", 30.0, 45.0, 1),
    ]

    # Time inside first segment
    assert source_to_clip_time(10.0, segments) == 0.0
    assert source_to_clip_time(15.5, segments) == 5.5
    assert source_to_clip_time(20.0, segments) == 10.0

    # Time in cut gap ([20.0 - 30.0] was deleted)
    assert source_to_clip_time(25.0, segments) is None

    # Time inside second segment
    assert source_to_clip_time(30.0, segments) == 10.0
    assert source_to_clip_time(35.0, segments) == 15.0
    assert source_to_clip_time(45.0, segments) == 25.0

    # Inverse mapping: clip_to_source_time
    assert clip_to_source_time(0.0, segments) == 10.0
    assert clip_to_source_time(5.5, segments) == 15.5
    assert clip_to_source_time(10.0, segments) == 20.0
    assert clip_to_source_time(15.0, segments) == 35.0
    assert clip_to_source_time(25.0, segments) == 45.0


def test_remap_words():
    segments = [
        TimelineSegment("s1", 10.0, 20.0, 0),
        TimelineSegment("s2", 30.0, 40.0, 1),
    ]

    words = [
        {"start": 10.5, "end": 11.2, "word": "Hello"},
        {"start": 18.0, "end": 19.5, "word": "world"},
        {"start": 22.0, "end": 23.0, "word": "deleted"},  # In cut
        {"start": 31.0, "end": 32.5, "word": "stream"},
    ]

    remapped = remap_words(words, segments)
    assert len(remapped) == 3
    assert remapped[0]["word"] == "Hello"
    assert remapped[0]["start"] == 0.5
    assert remapped[0]["end"] == 1.2

    assert remapped[1]["word"] == "world"
    assert remapped[1]["start"] == 8.0
    assert remapped[1]["end"] == 9.5

    assert remapped[2]["word"] == "stream"
    assert remapped[2]["start"] == 11.0
    assert remapped[2]["end"] == 12.5


def test_parse_and_format_ass_time():
    t_str = "0:01:23.45"
    secs = parse_ass_time(t_str)
    assert secs == 83.45
    assert format_ass_time(secs) == "0:01:23.45"


def test_remap_ass_subtitles():
    segments = [
        TimelineSegment("s1", 10.0, 20.0, 0),
        TimelineSegment("s2", 30.0, 40.0, 1),
    ]

    ass_text = """[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:11.00,0:00:15.00,Default,,0,0,0,,First kept line
Dialogue: 0,0:00:22.00,0:00:26.00,Default,,0,0,0,,Deleted cut line
Dialogue: 0,0:00:32.00,0:00:36.00,Default,,0,0,0,,Second kept line
"""

    remapped_ass = remap_ass_subtitles(ass_text, segments)
    lines = remapped_ass.strip().splitlines()

    # The header lines plus 2 dialogue lines (the deleted one is purged)
    assert len(lines) == 4
    assert "First kept line" in lines[2]
    assert "0:00:01.00,0:00:05.00" in lines[2]

    assert "Deleted cut line" not in remapped_ass

    assert "Second kept line" in lines[3]
    # Source was 32.0s -> 10.0 + (32.0 - 30.0) = 12.0s = 0:00:12.00
    assert "0:00:12.00,0:00:16.00" in lines[3]
