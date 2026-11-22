"""Unit tests for multilingual script detection, font resolution, and ASR quality matrix.

Governed by V3_PLAN.md Phase 8, Task 8.1.
"""

from pathlib import Path
import pytest

from autoclipper.captions import generate_ass
from autoclipper.models import Word
from autoclipper.multilingual import (
    LANGUAGE_CATALOG,
    ScriptType,
    detect_script,
    get_language_quality,
    resolve_font_for_text,
    shape_text_bidi,
)


def test_detect_script():
    """Verify script detection across Devanagari (Nepali/Hindi), Arabic, CJK, and Latin."""
    # Nepali
    assert detect_script("नमस्ते साथीहरू स्वागत छ") == ScriptType.DEVANAGARI
    # Hindi
    assert detect_script("यह एक बहुत ही मजेदार वीडियो है") == ScriptType.DEVANAGARI
    # Arabic
    assert detect_script("مرحبا بكم في هذا البث المباشر") == ScriptType.ARABIC
    # Japanese
    assert detect_script("最新のゲーム実況動画です") == ScriptType.CJK
    # English
    assert detect_script("Welcome to the ultimate clipping pipeline") == ScriptType.LATIN


def test_language_quality_catalog():
    """Verify honest language quality matrix entries for South Asian and global languages."""
    # Nepali
    ne_qual = get_language_quality("ne")
    assert ne_qual.name == "Nepali"
    assert ne_qual.script == ScriptType.DEVANAGARI
    assert ne_qual.asr_quality == "usable"
    assert ne_qual.font_name == "Noto Sans Devanagari"
    assert ne_qual.verified is True

    # Hindi
    hi_qual = get_language_quality("hi")
    assert hi_qual.name == "Hindi"
    assert hi_qual.script == ScriptType.DEVANAGARI
    assert hi_qual.asr_quality == "good"

    # English
    en_qual = get_language_quality("en")
    assert en_qual.asr_quality == "good"

    # Untested language fallback
    fake_qual = get_language_quality("xyz")
    assert fake_qual.asr_quality == "untested"
    assert fake_qual.verified is False


def test_resolve_font_for_text():
    """Verify fonts dynamically map to script needs without tofu boxes."""
    font_ne, script_ne = resolve_font_for_text("यो मेरो युट्युब भिडियो हो")
    assert font_ne == "Noto Sans Devanagari"
    assert script_ne == ScriptType.DEVANAGARI

    font_ar, script_ar = resolve_font_for_text("شكرا للمشاهدة")
    assert font_ar == "Noto Sans Arabic"
    assert script_ar == ScriptType.ARABIC

    font_en, script_en = resolve_font_for_text("Subscribe to my channel!")
    assert font_en == "Montserrat ExtraBold"
    assert script_en == ScriptType.LATIN


def test_shape_text_bidi():
    """Verify RTL text reordering for subtitle engines."""
    arabic_text = "مرحبا بكم"
    shaped = shape_text_bidi(arabic_text)
    assert shaped != ""
    assert detect_script(shaped) == ScriptType.ARABIC

    # Non-Arabic text remains untouched
    assert shape_text_bidi("Hello World 123") == "Hello World 123"


def test_captions_devanagari_font_override(tmp_path: Path):
    """Verify generate_ass automatically overrides font to Noto Sans Devanagari for Nepali/Hindi."""
    words = [
        Word(w="नमस्ते", s=0.5, e=1.5),
        Word(w="साथीहरू", s=1.5, e=2.5),
        Word(w="स्वागत", s=2.5, e=3.2),
        Word(w="छ!", s=3.2, e=4.0),
    ]

    ass_out = tmp_path / "nepali_test.ass"
    generate_ass(words, t0=0.0, out_path=ass_out, aspect_ratio="9:16")

    assert ass_out.exists()
    content = ass_out.read_text(encoding="utf-8")
    assert "Noto Sans Devanagari" in content
