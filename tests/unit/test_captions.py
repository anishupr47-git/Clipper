"""Unit tests for autoclipper.captions module."""

from pathlib import Path
import pytest
from autoclipper.models import Word
from autoclipper.captions import (
    format_ass_time,
    generate_ass,
)


def test_format_ass_time():
    # 0.40s -> 0:00:00.40
    assert format_ass_time(0.4) == "0:00:00.40"
    # 65.125s -> 0:01:05.12
    assert format_ass_time(65.125) == "0:01:05.12"
    # 3600.0s -> 1:00:00.00
    assert format_ass_time(3600.0) == "1:00:00.00"


def test_generate_ass_contains_headers(tmp_path: Path):
    out_file = tmp_path / "test.ass"
    words = [
        Word(w="Hello", s=10.0, e=10.5),
        Word(w="world", s=10.6, e=11.0),
    ]
    res = generate_ass(words, t0=10.0, out_path=out_file)
    assert res == out_file
    content = out_file.read_text(encoding="utf-8")

    assert "[Script Info]" in content
    assert "PlayResX: 1080" in content
    assert "PlayResY: 1920" in content
    assert "[V4+ Styles]" in content
    assert "Style: Cap" in content
    assert "[Events]" in content


def test_generate_ass_subtracts_t0(tmp_path: Path):
    out_file = tmp_path / "test.ass"
    words = [
        Word(w="First", s=20.0, e=20.5),
        Word(w="Second", s=20.6, e=21.2),
    ]
    generate_ass(words, t0=20.0, out_path=out_file)
    content = out_file.read_text(encoding="utf-8")

    # Word 1 relative start should be 0:00:00.00
    assert "Dialogue: 0,0:00:00.00" in content


def test_generate_ass_word_highlight(tmp_path: Path):
    out_file = tmp_path / "test.ass"
    words = [
        Word(w="NOBODY", s=0.4, e=0.78),
        Word(w="actually", s=0.78, e=1.2),
        Word(w="KNOWS", s=1.2, e=1.8),
    ]
    generate_ass(words, t0=0.0, out_path=out_file)
    content = out_file.read_text(encoding="utf-8")

    # Contains yellow highlight override & scale pop
    assert r"{\c&H0000FFFF&\fscx115\fscy115\t(0,80,\fscx100\fscy100)}" in content
    assert "NOBODY" in content


def test_generate_ass_escapes_text(tmp_path: Path):
    out_file = tmp_path / "test.ass"
    words = [
        Word(w="{bad}text", s=0.0, e=0.5),
    ]
    generate_ass(words, t0=0.0, out_path=out_file)
    content = out_file.read_text(encoding="utf-8")
    # Braces should be stripped by ass_escape
    assert "{bad}" not in content
    assert "text" in content
