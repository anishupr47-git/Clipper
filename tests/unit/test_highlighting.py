"""Unit tests for keyword and emoji caption highlighting (Task 3.8)."""

from pathlib import Path

from autoclipper.caption_styles import load_caption_styles
from autoclipper.captions import generate_ass
from autoclipper.highlighting import (
    extract_keywords_heuristic,
    load_emoji_table,
    lookup_emoji,
)
from autoclipper.models import Word


def test_load_emoji_table():
    table = load_emoji_table()
    assert isinstance(table, dict)
    assert "fire" in table
    assert table["fire"] == "🔥"
    assert "money" in table
    assert table["money"] == "💰"
    assert "insane" in table
    assert table["insane"] == "🤯"


def test_extract_keywords_heuristic():
    words = [
        Word(w="And", s=1.0, e=1.2),
        Word(w="then", s=1.3, e=1.5),
        Word(w="the", s=1.6, e=1.8),
        Word(w="fire", s=1.9, e=2.3),
        Word(w="was", s=2.4, e=2.6),
        Word(w="UNREAL!", s=2.7, e=3.2),
    ]

    kw = extract_keywords_heuristic(words, max_keywords=2)
    assert "fire" in kw or "unreal" in kw
    # Stop words must never be selected as keywords
    assert "and" not in kw
    assert "the" not in kw
    assert "was" not in kw


def test_lookup_emoji():
    table = {"fire": "🔥", "money": "💰"}
    assert lookup_emoji("fire!", table) == "🔥"
    assert lookup_emoji("  MONEY... ", table) == "💰"
    assert lookup_emoji("nonexistent", table) is None


def test_generate_ass_off_by_default(tmp_path: Path):
    words = [
        Word(w="This", s=1.0, e=1.5),
        Word(w="is", s=1.6, e=1.8),
        Word(w="fire", s=1.9, e=2.5),
    ]
    out_p = tmp_path / "captions_default.ass"
    generate_ass(
        words=words,
        t0=0.0,
        out_path=out_p,
        enable_keyword_highlights=False,
        enable_emojis=False,
    )

    content = out_p.read_text(encoding="utf-8")
    assert "🔥" not in content


def test_generate_ass_with_keyword_and_emoji(tmp_path: Path):
    words = [
        Word(w="Making", s=1.0, e=1.5),
        Word(w="crazy", s=1.6, e=2.0),
        Word(w="money", s=2.1, e=2.8),
    ]
    out_p = tmp_path / "captions_highlighted.ass"
    generate_ass(
        words=words,
        t0=0.0,
        out_path=out_p,
        style="yellow_impact",
        enable_keyword_highlights=True,
        enable_emojis=True,
    )

    content = out_p.read_text(encoding="utf-8")
    assert out_p.is_file()
    # At least one emoji (🤯 for crazy or 💰 for money) should be present
    assert "🤯" in content or "💰" in content


def test_works_with_all_caption_templates(tmp_path: Path):
    styles = load_caption_styles()
    words = [
        Word(w="Unbelievable", s=1.0, e=1.5),
        Word(w="gaming", s=1.6, e=2.2),
        Word(w="win", s=2.3, e=2.8),
    ]

    for style_name in styles:
        out_p = tmp_path / f"captions_{style_name}.ass"
        res = generate_ass(
            words=words,
            t0=0.0,
            out_path=out_p,
            style=style_name,
            enable_keyword_highlights=True,
            enable_emojis=True,
        )
        assert res.is_file()
        content = res.read_text(encoding="utf-8")
        assert "Dialogue: 0," in content
