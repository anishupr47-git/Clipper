import pytest
from autoclipper.audio_polish import build_audio_polish_filters, is_dmca_muted_candidate
from autoclipper.loudnorm import LoudnessStats


def test_soft_limiter_prepended_for_screamers():
    """Catalog v3 §9 Problem C3: Screamer mic clipping soft limiter."""
    stats = LoudnessStats(
        input_i=-18.0,
        input_tp=+1.2,  # severe clipping
        input_lra=14.0,
        input_thresh=-28.0,
        target_offset=0.5,
    )
    filters = build_audio_polish_filters(
        stats=stats,
        denoise=False,
        enable_loudnorm=True,
        enable_soft_limiter=True,
    )
    assert filters.startswith("alimiter=limit=-1.5dB:attack=5:release=50,loudnorm=")
    assert "linear=true" in filters


def test_soft_limiter_disabled_by_default():
    stats = LoudnessStats(
        input_i=-20.0,
        input_tp=-2.0,
        input_lra=10.0,
        input_thresh=-30.0,
        target_offset=0.0,
    )
    filters = build_audio_polish_filters(stats=stats, enable_loudnorm=True)
    assert "alimiter" not in filters
    assert filters.startswith("loudnorm=")


def test_dmca_muted_candidate_detected():
    """Catalog v3 §9 Problem C6: DMCA muted VOD candidate rejection."""
    # A 60-second stretch of VOD muted by Twitch DMCA (silence 100.0 to 160.0)
    silences = [(10.0, 11.5), (100.0, 160.0), (200.0, 201.0)]

    # Candidate inside muted zone: 110.0 to 140.0 (100% muted)
    assert is_dmca_muted_candidate(silences, 110.0, 140.0) is True

    # Candidate partially overlapping muted zone: 95.0 to 110.0 (10s out of 15s muted = 66% > 30%)
    assert is_dmca_muted_candidate(silences, 95.0, 110.0) is True


def test_normal_speech_pauses_not_flagged_as_dmca():
    # Normal pauses during dialogue (1.5s to 2.5s)
    silences = [(5.0, 6.5), (12.0, 13.2), (18.0, 19.8)]
    # Candidate 0.0 to 30.0 has only short pauses
    assert is_dmca_muted_candidate(silences, 0.0, 30.0) is False
