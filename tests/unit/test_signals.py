"""Unit tests for audio signals, laughter heuristics, scene changes, and silence ratio.

Governed by PLAN.md §4.3 and Phase 2 Task 2.2.
"""

import subprocess
from pathlib import Path

import numpy as np
import pytest

from autoclipper.models import Word
from autoclipper.signals import (
    compute_audio_peaks,
    compute_laughter_score,
    compute_scene_change_density,
    compute_silence_ratio,
)


def _generate_test_audio_with_spikes(path: Path, duration_s: float = 3.0) -> None:
    """Generate 16kHz mono WAV with quiet background and two loud bursts."""
    sr = 16000
    n = int(sr * duration_s)
    # Quiet baseline
    audio = np.random.normal(0, 100, n).astype(np.int16)
    # Spike 1 at 0.5s - 0.7s
    audio[int(0.5 * sr) : int(0.7 * sr)] = 25000
    # Spike 2 at 1.8s - 2.0s
    audio[int(1.8 * sr) : int(2.0 * sr)] = 25000

    import wave
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(audio.tobytes())


def test_compute_audio_peaks(tmp_path: Path):
    wav_path = tmp_path / "peaks_test.wav"
    _generate_test_audio_with_spikes(wav_path, duration_s=3.0)

    rms, peak_rate = compute_audio_peaks(wav_path, start=0.0, end=3.0, threshold_factor=1.8)
    assert rms > 0.0
    # The two spikes should be detected as peaks
    assert peak_rate > 0.05

    # Test non-existent file fallback
    missing_rms, missing_peaks = compute_audio_peaks(tmp_path / "missing.wav", 0.0, 3.0)
    assert missing_rms == 1000.0
    assert missing_peaks == 0.0


def test_compute_laughter_score():
    words_laugh = [
        Word(w="That", s=0.0, e=0.3),
        Word(w="was", s=0.3, e=0.5),
        Word(w="hilarious", s=0.5, e=1.0),
        Word(w="haha", s=1.0, e=1.4),
        Word(w="haha", s=1.4, e=1.8),
    ]
    # 1. Obvious laughter in text
    score_laugh = compute_laughter_score("That was hilarious hahaha [laughter]", words_laugh)
    assert score_laugh >= 0.60

    # 2. Token repetition without bracket
    score_rep = compute_laughter_score("haha haha", words_laugh)
    assert score_rep >= 0.30

    # 3. Completely neutral text
    words_neutral = [Word(w="Today", s=0.0, e=0.5), Word(w="we", s=0.5, e=0.7), Word(w="discuss", s=0.7, e=1.2)]
    score_neutral = compute_laughter_score("Today we discuss quarterly financial earnings.", words_neutral)
    assert score_neutral == 0.0


def test_compute_scene_change_density(tmp_path: Path):
    """AC: signals computed on a test clip with known events."""
    # Create 2-second clip with abrupt scene change at 1.0s (red -> blue)
    test_video = tmp_path / "scene_cut.mp4"
    gen_cmd = [
        "ffmpeg", "-nostdin", "-y",
        "-f", "lavfi", "-i", "color=c=red:s=320x240:d=1.0:r=30",
        "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=1.0:r=30",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]",
        "-map", "[v]",
        "-c:v", "libx264", "-preset", "ultrafast",
        str(test_video),
    ]
    proc = subprocess.run(gen_cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        pytest.skip(f"FFmpeg unable to generate scene cut clip: {proc.stderr}")

    density = compute_scene_change_density(test_video, start=0.0, end=2.0)
    assert density > 0.0, f"Expected scene change to be detected, got {density}"

    # Missing file returns 0.0
    assert compute_scene_change_density(tmp_path / "missing.mp4", 0.0, 2.0) == 0.0


def test_compute_silence_ratio():
    # 10s total duration, words occupy 8.0s -> ~20% silence
    words = [
        Word(w="Hello", s=1.0, e=5.0),
        Word(w="world", s=6.0, e=10.0),
    ]
    silence = compute_silence_ratio(words, start=0.0, end=10.0)
    # 8s voiced / 10s = 2s silence -> ratio 0.20
    assert np.isclose(silence, 0.20, atol=0.02)

    # Empty words -> 100% silence
    assert compute_silence_ratio([], 0.0, 10.0) == 1.0
