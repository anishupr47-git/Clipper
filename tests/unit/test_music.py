"""Unit tests for background music library and auto-ducking engine.

Governed by V3_PLAN.md Phase 9, Task 9.1.
"""

from pathlib import Path

from autoclipper.music import (
    DuckingConfig,
    MusicLibrary,
    build_ducking_filtergraph,
    calculate_speech_intelligibility_margin,
)


def test_music_library_bundled_tracks(tmp_path: Path):
    """Verify default music library initializes bundled CC0 catalog with licenses."""
    lib = MusicLibrary(library_dir=tmp_path)
    tracks = lib.list_tracks()

    assert len(tracks) >= 3
    track_ids = {t.id for t in tracks}
    assert "ambient_chill" in track_ids
    assert "energetic_synth" in track_ids
    assert "dramatic_pulse" in track_ids

    for t in tracks:
        assert t.license.startswith("CC0")
        assert t.duration_s > 0


def test_music_library_local_file_discovery(tmp_path: Path):
    """Verify user-added audio files in music folder are automatically indexed."""
    custom_track = tmp_path / "creator_lofi.mp3"
    custom_track.write_bytes(b"ID3mockaudio")

    lib = MusicLibrary(library_dir=tmp_path)
    track = lib.get_track("creator_lofi")

    assert track is not None
    assert track.title == "Creator Lofi"
    assert track.path == custom_track


def test_music_library_export_manifest(tmp_path: Path):
    """Verify exporting license manifest creates valid JSON documentation."""
    lib = MusicLibrary(library_dir=tmp_path)
    manifest_path = tmp_path / "manifest.json"
    out_file = lib.export_license_manifest(manifest_path)

    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "ambient_chill" in content
    assert "CC0 1.0 Universal" in content


def test_build_ducking_filtergraph():
    """Verify filtergraph contains sidechaincompress, volume scale, and amix."""
    cfg = DuckingConfig(
        enabled=True,
        music_volume=0.18,
        ducking_amount_db=16.0,
        attack_ms=80.0,
        release_ms=600.0,
        fade_out_s=2.0,
    )

    filtergraph = build_ducking_filtergraph(
        speech_label="0:a",
        music_label="1:a",
        out_label="final_a",
        clip_duration_s=45.0,
        config=cfg,
    )

    assert "volume=0.180" in filtergraph
    assert "afade=t=out:st=43.00:d=2.00" in filtergraph
    assert "sidechaincompress=" in filtergraph
    assert "attack=80" in filtergraph
    assert "release=600" in filtergraph
    assert "amix=inputs=2" in filtergraph
    assert "[final_a]" in filtergraph


def test_build_ducking_filtergraph_disabled():
    """Verify disabled music config returns clean passthrough."""
    cfg = DuckingConfig(enabled=False)
    fg = build_ducking_filtergraph(speech_label="0:a", out_label="clean_a", config=cfg)
    assert fg == "[0:a]anull[clean_a]"


def test_calculate_speech_intelligibility_margin():
    """Verify speech intelligibility margin ensures speech stays > 14dB above ducked music."""
    margin = calculate_speech_intelligibility_margin(
        speech_loudness_lufs=-14.0,
        music_base_loudness_lufs=-22.0,
        ducking_db=14.0,
    )

    # Ducked music is at -22 - 14 = -36 LUFS.
    # Speech is at -14 LUFS -> margin = -14 - (-36) = +22 dB!
    assert margin >= 14.0
