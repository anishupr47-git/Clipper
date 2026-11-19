"""Unit tests for autoclipper.transcribe module.

Catalogued in TESTS.md §2.8 (cases 81-86).
"""

from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

from autoclipper.config import Config
from autoclipper.models import Word
from autoclipper.transcribe import (
    merge_ranges,
    clean_words,
    transcribe,
)


def test_merge_ranges_overlapping():
    raw = [(0.0, 30.0), (20.0, 50.0)]
    merged = merge_ranges(raw)
    assert merged == [(0.0, 50.0)]


def test_merge_ranges_disjoint():
    raw = [(0.0, 30.0), (45.0, 90.0)]
    merged = merge_ranges(raw)
    assert merged == [(0.0, 30.0), (45.0, 90.0)]


def test_range_offset_restored(tmp_path: Path):
    cfg = Config(app_home=tmp_path)
    work_dir = tmp_path / "work" / "test_vid"
    work_dir.mkdir(parents=True)
    source_file = work_dir / "source.mp4"
    source_file.write_bytes(b"dummy")

    # Mock isolated worker returning words relative to range [100.0, 130.0]
    mock_raw_words = [
        {"w": "Hello", "s": 1.5, "e": 2.0},
        {"w": "world", "s": 2.1, "e": 2.8},
    ]

    with patch("autoclipper.transcribe.run_isolated", return_value=mock_raw_words) as mock_iso, \
         patch("autoclipper.transcribe.get_cache", return_value=None), \
         patch("autoclipper.transcribe.set_cache"):
        words = transcribe(source_file, work_dir, cfg, ranges=[(100.0, 130.0)])
        assert len(words) == 2
        # Offset +100.0s restored
        assert words[0].s == 101.5
        assert words[0].e == 102.0
        assert words[1].s == 102.1
        assert words[1].e == 102.8


def test_monotonic_word_times():
    raw = [
        {"w": "b", "s": 10.0, "e": 12.0},
        {"w": "a", "s": 5.0, "e": 7.0},
        {"w": "c", "s": 13.0, "e": 15.0},
    ]
    cleaned = clean_words(raw)
    # Sorted chronologically: 5.0, 10.0, 13.0
    assert cleaned[0].s == 5.0
    assert cleaned[1].s == 10.0
    assert cleaned[2].s == 13.0
    for i in range(len(cleaned) - 1):
        assert cleaned[i].s <= cleaned[i + 1].s


def test_zero_negative_durations():
    # End time before start time should be clamped
    raw = [
        {"w": "test", "s": 10.0, "e": 8.0},
    ]
    cleaned = clean_words(raw)
    assert cleaned[0].e >= cleaned[0].s


def test_vram_guard_called(tmp_path: Path):
    cfg = Config(app_home=tmp_path)
    work_dir = tmp_path / "work" / "test_vid"
    work_dir.mkdir(parents=True)
    source_file = work_dir / "source.mp4"
    source_file.write_bytes(b"dummy")

    with patch("autoclipper.transcribe.run_isolated", return_value=[]) as mock_iso, \
         patch("autoclipper.transcribe.get_cache", return_value=None), \
         patch("autoclipper.transcribe.set_cache"):
        transcribe(source_file, work_dir, cfg)
        mock_iso.assert_called_once()
