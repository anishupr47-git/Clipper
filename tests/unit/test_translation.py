"""Unit tests for the local translated captions engine and subtitle track export.

Governed by V3_PLAN.md Phase 8, Task 8.2.
"""

from pathlib import Path
from unittest.mock import MagicMock

from autoclipper.models import Sentence
from autoclipper.translation import (
    LocalTranslator,
    TranslatedSentence,
    interpolate_word_timings,
)


def test_interpolate_word_timings():
    """Verify word timing interpolation distributes tokens across sentence interval."""
    words = interpolate_word_timings("Hello beautiful world today", start_s=10.0, end_s=14.0)

    assert len(words) == 4
    assert words[0].w == "Hello"
    assert words[0].s == 10.0
    assert words[-1].w == "today"
    assert words[-1].e == 14.0

    # Verify monotonic continuity
    for i in range(len(words) - 1):
        assert words[i].s <= words[i].e
        assert words[i].e <= words[i + 1].s + 0.05


def test_local_translator_single_sentence():
    """Verify translate_sentence calls Ollama and cleans output."""
    mock_llm = MagicMock()
    mock_llm.generate.return_value = '  "नमस्ते संसार"  '

    translator = LocalTranslator(llm=mock_llm)
    translated = translator.translate_sentence("Hello world", target_lang="ne")

    assert translated == "नमस्ते संसार"
    assert mock_llm.generate.called


def test_translate_transcript_preserves_timeline():
    """Verify transcript translation maintains exact sentence boundaries."""
    mock_llm = MagicMock()
    mock_llm.generate.side_effect = ["Hola mundo", "Esto es una prueba"]

    sentences = [
        Sentence(idx=0, s=2.5, e=6.0, text="Hello world"),
        Sentence(idx=1, s=6.5, e=11.2, text="This is a test"),
    ]

    translator = LocalTranslator(llm=mock_llm)
    translated = translator.translate_transcript(sentences, target_lang="es")

    assert len(translated) == 2
    assert translated[0].s == 2.5
    assert translated[0].e == 6.0
    assert translated[0].translated_text == "Hola mundo"
    assert len(translated[0].translated_words) == 2

    assert translated[1].s == 6.5
    assert translated[1].e == 11.2
    assert translated[1].translated_text == "Esto es una prueba"


def test_export_translated_tracks(tmp_path: Path):
    """Verify exporting translated tracks creates JSON, SRT, VTT, and ASS files."""
    sentences = [
        TranslatedSentence(
            idx=0,
            s=0.0,
            e=4.0,
            original_text="Good morning",
            translated_text="Bonjour tout le monde",
            target_lang="fr",
            translated_words=interpolate_word_timings("Bonjour tout le monde", 0.0, 4.0),
        )
    ]

    translator = LocalTranslator(llm=MagicMock())
    out_files = translator.export_translated_tracks(sentences, output_dir=tmp_path, prefix="french_test")

    assert out_files["json"].exists()
    assert out_files["srt"].exists()
    assert out_files["vtt"].exists()
    assert out_files["ass"].exists()

    srt_content = out_files["srt"].read_text(encoding="utf-8")
    assert "Bonjour tout le monde" in srt_content
    assert "00:00:00,000 --> 00:00:04,000" in srt_content

    vtt_content = out_files["vtt"].read_text(encoding="utf-8")
    assert "WEBVTT" in vtt_content
    assert "00:00:00.000 --> 00:00:04.000" in vtt_content
