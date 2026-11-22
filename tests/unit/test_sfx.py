"""Unit tests for sound effects library, timing alignment, and mix filters.

Governed by V3_PLAN.md Phase 9, Task 9.2.
"""

from pathlib import Path

from autoclipper.models import Word
from autoclipper.sfx import (
    SfxConfig,
    SfxLibrary,
    SfxPlacement,
    align_sfx_to_transcript,
    build_sfx_filtergraph,
    verify_no_clipping,
)


def test_sfx_library_bundled_cues(tmp_path: Path):
    """Verify bundled CC0 SFX catalog loads with verified metadata."""
    lib = SfxLibrary(sfx_dir=tmp_path)
    cues = lib.list_cues()

    assert len(cues) >= 3
    cue_ids = {c.id for c in cues}
    assert "hook_pop" in cue_ids
    assert "emphasis_whoosh" in cue_ids
    assert "bell_ding" in cue_ids

    for c in cues:
        assert c.license.startswith("CC0")
        assert c.duration_s > 0
        assert 0.0 < c.default_volume <= 1.0


def test_sfx_library_export_manifest(tmp_path: Path):
    """Verify license documentation export."""
    lib = SfxLibrary(sfx_dir=tmp_path)
    out_json = tmp_path / "sfx_manifest.json"
    manifest = lib.export_license_manifest(out_json)

    assert manifest.exists()
    content = manifest.read_text(encoding="utf-8")
    assert "emphasis_whoosh" in content
    assert "CC0 1.0 Universal" in content


def test_align_sfx_to_transcript_disabled():
    """Verify disabled config returns zero SFX placements."""
    cfg = SfxConfig(enabled=False)
    words = [Word(w="Hello", s=0.0, e=0.5)]
    placements = align_sfx_to_transcript(words, config=cfg)
    assert placements == []


def test_align_sfx_to_transcript_hook_and_emphasis():
    """Verify enabled config places hook pop and aligns emphasis whoosh to chosen words."""
    cfg = SfxConfig(enabled=True, hook_pop=True, emphasis_whoosh=True, min_interval_s=3.0)

    words = [
        Word(w="Listen", s=1.0, e=1.5),
        Word(w="to", s=1.5, e=1.8),
        Word(w="this", s=1.8, e=2.0),
        Word(w="SECRET", s=5.0, e=5.6),  # Uppercase emphasis
        Word(w="formula", s=5.6, e=6.0),
        Word(w="UNBELIEVABLE", s=6.2, e=6.8),  # Too close (< 3.0s), should be skipped
        Word(w="breakthrough", s=10.0, e=10.7),
    ]

    placements = align_sfx_to_transcript(
        words,
        emphasis_words=["breakthrough"],
        config=cfg,
        clip_start_s=0.0,
        clip_end_s=20.0,
    )

    assert len(placements) == 3
    # 1. Opening hook pop
    assert placements[0].sfx_id == "hook_pop"
    assert placements[0].timestamp_s == 0.25

    # 2. Uppercase word 'SECRET' at 5.0s
    assert placements[1].sfx_id == "emphasis_whoosh"
    assert placements[1].timestamp_s == 5.0

    # 3. Explicit emphasis word 'breakthrough' at 10.0s (UNBELIEVABLE skipped due to spacing)
    assert placements[2].sfx_id == "emphasis_whoosh"
    assert placements[2].timestamp_s == 10.0


def test_build_sfx_filtergraph():
    """Verify FFmpeg filtergraph correctly offsets SFX with adelay and mixes without error."""
    placements = [
        SfxPlacement(sfx_id="hook_pop", timestamp_s=0.25, volume=0.35),
        SfxPlacement(sfx_id="emphasis_whoosh", timestamp_s=4.50, volume=0.30),
    ]

    sfx_inputs = {
        "hook_pop": "1:a",
        "emphasis_whoosh": "2:a",
    }

    fg = build_sfx_filtergraph(
        speech_label="0:a",
        sfx_placements=placements,
        sfx_input_labels=sfx_inputs,
        out_label="mix_out",
    )

    assert "adelay=250|250" in fg
    assert "adelay=4500|4500" in fg
    assert "volume=0.35" in fg
    assert "volume=0.30" in fg
    assert "amix=inputs=3" in fg
    assert "[mix_out]" in fg


def test_verify_no_clipping():
    """Verify headroom calculation prevents digital clipping."""
    safe = verify_no_clipping(speech_peak_dbfs=-1.0, sfx_volume=0.35)
    assert safe is True
