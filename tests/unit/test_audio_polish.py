"""Unit tests for audio polish: loudness normalization, denoise, silence trimming, filler removal.

Governed by PLAN.md §4.3 and Phase 2 Task 2.4.
AC: before/after loudness measured; no cut mid-word; toggleable per preset.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoclipper.audio_polish import (
    AudioPolishReport,
    LoudnessStats,
    build_audio_polish_filters,
    measure_loudness,
    parse_loudness_output,
    remove_filler_words_from_boundaries,
    trim_silence_from_words,
)
from autoclipper.cut import calculate_cut_bounds
from autoclipper.models import Candidate, Word
from autoclipper.snapping import is_mid_word

SAMPLE_LOUDNORM_STDERR = """
[Parsed_loudnorm_0 @ 0000021a8d0]
{
    "input_i" : "-24.50",
    "input_tp" : "-3.20",
    "input_lra" : "8.40",
    "input_thresh" : "-35.10",
    "output_i" : "-14.10",
    "output_tp" : "-1.50",
    "output_lra" : "6.80",
    "output_thresh" : "-24.70",
    "normalization_type" : "dynamic",
    "target_offset" : "0.50"
}
"""


def test_parse_loudness_output():
    stats = parse_loudness_output(SAMPLE_LOUDNORM_STDERR)
    assert stats.input_i == -24.50
    assert stats.input_tp == -3.20
    assert stats.input_lra == 8.40
    assert stats.input_thresh == -35.10
    assert stats.target_offset == 0.50

    filter_dict = stats.to_filter_dict()
    assert filter_dict["input_i"] == "-24.50"
    assert filter_dict["target_offset"] == "0.50"


def test_parse_loudness_output_invalid():
    with pytest.raises(ValueError, match="Could not parse loudnorm analysis JSON"):
        parse_loudness_output("some random ffmpeg log without json")


def test_measure_loudness_before_and_after(tmp_path: Path):
    """AC: before/after loudness measured."""
    dummy_file = tmp_path / "clip.mp4"
    dummy_file.write_bytes(b"dummy_data")

    # Mock FFmpeg loudnorm analysis pass 1
    mock_res = MagicMock()
    mock_res.stderr = SAMPLE_LOUDNORM_STDERR

    with patch("autoclipper.audio_polish.launch_sandboxed", return_value=mock_res) as mock_run:
        stats = measure_loudness(dummy_file, target_i=-14.0, target_tp=-1.5)
        assert stats.input_i == -24.50
        assert mock_run.called

        # Verify command arguments passed to FFmpeg
        cmd_args = mock_run.call_args[0][0]
        assert any("loudnorm=I=-14.0:TP=-1.5:LRA=11.0:print_format=json" in arg for arg in cmd_args)

    # Verify report model holds before and after stats
    after_stats = LoudnessStats(
        input_i=-14.05,
        input_tp=-1.50,
        input_lra=7.0,
        input_thresh=-24.5,
        target_offset=0.0,
    )
    report = AudioPolishReport(
        before_loudness=stats,
        after_loudness=after_stats,
        denoise_applied=True,
        silence_trimmed_s=0.45,
    )
    assert report.before_loudness.input_i == -24.50
    assert report.after_loudness.input_i == -14.05
    assert report.denoise_applied is True


def test_build_audio_polish_filters_combinations():
    """AC: toggleable per preset/config."""
    stats = LoudnessStats(
        input_i=-22.0,
        input_tp=-4.0,
        input_lra=9.0,
        input_thresh=-32.0,
        target_offset=1.2,
    )

    # 1. Loudnorm only (default)
    af_default = build_audio_polish_filters(stats=stats, denoise=False, enable_loudnorm=True)
    assert "afftdn" not in af_default
    assert "loudnorm=I=-14.0:TP=-1.5:LRA=11.0:measured_I=-22.00" in af_default
    assert "linear=true" in af_default

    # 2. Both denoise and loudnorm
    af_both = build_audio_polish_filters(stats=stats, denoise=True, enable_loudnorm=True)
    assert af_both.startswith("afftdn=nf=-25,loudnorm=")

    # 3. Denoise only (loudnorm disabled)
    af_denoise_only = build_audio_polish_filters(stats=stats, denoise=True, enable_loudnorm=False)
    assert af_denoise_only == "afftdn=nf=-25"

    # 4. Neither (all audio polish disabled)
    af_none = build_audio_polish_filters(stats=stats, denoise=False, enable_loudnorm=False)
    assert af_none == "anull"


def test_trim_silence_no_mid_word():
    """AC: silence trimming with no cut mid-word."""
    words = [
        Word(w="Welcome", s=2.0, e=2.5),
        Word(w="to", s=2.6, e=2.7),
        Word(w="the", s=2.8, e=2.9),
        Word(w="show", s=3.0, e=3.5),
        Word(w="everyone", s=3.6, e=4.2),
        Word(w="today", s=4.3, e=4.8),
        Word(w="we", s=4.9, e=5.1),
        Word(w="talk", s=5.2, e=5.6),
        Word(w="about", s=5.7, e=6.1),
        Word(w="coding", s=6.2, e=6.8),
        Word(w="and", s=6.9, e=7.1),
        Word(w="cool", s=7.2, e=7.5),
        Word(w="tools", s=7.6, e=8.0),
        Word(w="goodbye", s=18.0, e=18.6),
    ]

    # Clip with 2.0s of dead air at start (0.0s to 2.0s) and 2.4s of dead air at end (18.6s to 21.0s)
    raw_start = 0.0
    raw_end = 21.0

    trimmed_start, trimmed_end = trim_silence_from_words(
        start_s=raw_start,
        end_s=raw_end,
        words=words,
        max_lead_silence=0.3,
        max_tail_silence=0.3,
        min_dur=15.0,
        pad_start=0.15,
        pad_end=0.25,
    )

    # Lead silence trimmed: should be near 2.0 - 0.15 = 1.85s
    assert trimmed_start > raw_start
    assert abs(trimmed_start - 1.85) < 0.01

    # Tail silence trimmed: should be near 18.6 + 0.25 = 18.85s
    assert trimmed_end < raw_end
    assert abs(trimmed_end - 18.85) < 0.01

    # CRITICAL: Verify NO boundary cuts mid-word
    assert not is_mid_word(trimmed_start, words), "Trimmed start must not be mid-word"
    assert not is_mid_word(trimmed_end, words), "Trimmed end must not be mid-word"


def test_remove_filler_words_from_boundaries():
    """AC: optional filler-word removal with no cut mid-word."""
    words = [
        Word(w="Um,", s=1.0, e=1.4),
        Word(w="uh,", s=1.6, e=1.9),
        Word(w="so", s=2.2, e=2.4),
        Word(w="this", s=2.5, e=2.7),
        Word(w="is", s=2.8, e=2.9),
        Word(w="an", s=3.0, e=3.1),
        Word(w="amazing", s=3.2, e=3.8),
        Word(w="podcast", s=3.9, e=4.5),
        Word(w="about", s=4.6, e=5.0),
        Word(w="technology", s=5.1, e=6.0),
        Word(w="and", s=6.1, e=6.3),
        Word(w="future", s=6.4, e=7.0),
        Word(w="developments", s=7.1, e=8.0),
        Word(w="for", s=8.1, e=8.3),
        Word(w="everyone", s=8.4, e=9.0),
        Word(w="worldwide", s=9.1, e=9.9),
        Word(w="today", s=10.0, e=10.5),
        Word(w="here", s=10.6, e=11.0),
        Word(w="thanks", s=11.1, e=11.6),
        Word(w="for", s=11.7, e=11.9),
        Word(w="watching", s=12.0, e=12.6),
        Word(w="this", s=12.7, e=13.0),
        Word(w="episode", s=13.1, e=13.8),
        Word(w="right", s=13.9, e=14.3),
        Word(w="now", s=14.4, e=14.8),
        Word(w="guys", s=14.9, e=15.4),
        Word(w="uh", s=18.0, e=18.4),
    ]

    start_s = 0.8
    end_s = 18.8

    new_start, new_end, removed = remove_filler_words_from_boundaries(
        start_s=start_s,
        end_s=end_s,
        words=words,
        min_dur=10.0,
        pad_start=0.15,
        pad_end=0.25,
    )

    # Both "Um," and "uh," should be removed from start
    assert "Um," in removed
    assert "uh," in removed
    # Trailing "uh" removed from end
    assert "uh" in removed

    # Start should now precede "so" (which starts at 2.2)
    assert new_start > 1.9
    assert abs(new_start - (2.2 - 0.15)) < 0.01

    # End should now follow "guys" (which ends at 15.4)
    assert new_end < 18.0
    assert abs(new_end - (15.4 + 0.25)) < 0.01

    # CRITICAL: Verify NO cut mid-word
    assert not is_mid_word(new_start, words), "Boundary start must not cut mid-word"
    assert not is_mid_word(new_end, words), "Boundary end must not cut mid-word"


def test_calculate_cut_bounds_with_audio_polish_options():
    """Verify calculate_cut_bounds toggles silence trimming and filler removal."""
    words = [
        Word(w="Um", s=5.0, e=5.4),
        Word(w="actually", s=6.0, e=6.5),
        Word(w="this", s=6.6, e=6.8),
        Word(w="is", s=6.9, e=7.0),
        Word(w="a", s=7.1, e=7.2),
        Word(w="great", s=7.3, e=7.6),
        Word(w="story", s=7.7, e=8.2),
        Word(w="that", s=8.3, e=8.6),
        Word(w="continues", s=8.7, e=9.4),
        Word(w="for", s=9.5, e=9.7),
        Word(w="a", s=9.8, e=9.9),
        Word(w="while", s=10.0, e=10.5),
        Word(w="until", s=10.6, e=11.0),
        Word(w="the", s=11.1, e=11.2),
        Word(w="very", s=11.3, e=11.6),
        Word(w="end", s=11.7, e=12.2),
        Word(w="of", s=12.3, e=12.5),
        Word(w="time", s=12.6, e=13.0),
        Word(w="itself", s=13.1, e=13.7),
        Word(w="right", s=13.8, e=14.2),
        Word(w="here", s=14.3, e=14.8),
        Word(w="today", s=14.9, e=15.4),
        Word(w="always", s=25.0, e=25.5),
    ]

    cand = Candidate(
        start=4.0,
        end=28.0,
        text="Um actually this is a story",
        reason="Good story",
        llm=0.85,
    )

    # 1. Without audio polish flags
    s_raw, e_raw = calculate_cut_bounds(
        cand,
        source_duration=100.0,
        words=words,
        trim_silence=False,
        remove_fillers=False,
    )
    # Starts before "Um" (5.0 - 0.15 = 4.85)
    assert abs(s_raw - 4.85) < 0.05

    # 2. With filler removal enabled: "Um" stripped -> starts before "actually" (6.0 - 0.15 = 5.85)
    s_no_filler, _ = calculate_cut_bounds(
        cand,
        source_duration=100.0,
        words=words,
        trim_silence=False,
        remove_fillers=True,
    )
    assert abs(s_no_filler - 5.85) < 0.05

    # 3. With silence trimming enabled: end trimmed after "always" (25.5 + 0.40 = 25.9)
    _, e_trimmed = calculate_cut_bounds(
        cand,
        source_duration=100.0,
        words=words,
        trim_silence=True,
        remove_fillers=False,
    )
    assert e_trimmed < 27.0
