"""Unit tests for auto-trim dead air and hesitation pause detection.
"""
from autoclipper.trim.autotrim import apply_auto_trim_suggestions, detect_auto_trim_suggestions
from autoclipper.trim.editor import create_session
from autoclipper.trim.models import AutoTrimSuggestion


def test_detect_dead_air_and_pauses():
    words = [
        {"start": 2.5, "end": 4.0, "word": "Hello"},
        {"start": 5.2, "end": 6.0, "word": "world"},  # gap = 5.2 - 4.0 = 1.2s >= 0.7s
        {"start": 6.1, "end": 7.0, "word": "stream"}, # gap = 0.1s < 0.7s
    ]

    suggestions = detect_auto_trim_suggestions(
        words=words,
        clip_start_s=0.0,
        clip_end_s=10.0,
        min_pause_s=0.7,
        dead_air_padding_s=0.5,
    )

    assert len(suggestions) == 3
    # 1. Leading dead air: 0.0 -> 2.5
    assert suggestions[0].reason == "dead_air"
    assert suggestions[0].start_s == 0.0
    assert suggestions[0].end_s == 2.5

    # 2. Internal hesitation pause: 4.0 -> 5.2
    assert suggestions[1].reason == "pause"
    assert suggestions[1].start_s == 4.0
    assert suggestions[1].end_s == 5.2

    # 3. Trailing dead air: 7.0 -> 10.0
    assert suggestions[2].reason == "dead_air"
    assert suggestions[2].start_s == 7.0
    assert suggestions[2].end_s == 10.0


def test_detect_all_dead_air_no_words():
    suggestions = detect_auto_trim_suggestions(
        words=[],
        clip_start_s=10.0,
        clip_end_s=35.0,
    )
    assert len(suggestions) == 1
    assert suggestions[0].reason == "dead_air"
    assert suggestions[0].start_s == 10.0
    assert suggestions[0].end_s == 35.0


def test_apply_auto_trim_suggestions():
    session = create_session("stream_1", 0, 100.0, start_s=0.0, end_s=50.0)
    assert session.total_duration_s == 50.0

    suggestions = [
        AutoTrimSuggestion("sugg1", start_s=0.0, end_s=10.0, reason="dead_air", confidence=0.9),
        AutoTrimSuggestion("sugg2", start_s=40.0, end_s=50.0, reason="dead_air", confidence=0.9),
    ]

    session = apply_auto_trim_suggestions(session, suggestions)
    # The middle [10.0 - 40.0] interval should remain (duration = 30.0s)
    assert len(session.segments) == 1
    assert session.segments[0].source_start_s == 10.0
    assert session.segments[0].source_end_s == 40.0
    assert session.total_duration_s == 30.0
