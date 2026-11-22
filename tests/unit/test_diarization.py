"""Unit tests for speaker diarization engine and local heuristic VAD fallback.

Governed by V3_PLAN.md Phase 8, Task 8.3.
"""

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from autoclipper.diarization import (
    DiarizationResult,
    SpeakerSegment,
    check_neural_prerequisites,
    cluster_features_kmeans,
    diarize,
    diarize_audio_samples,
    extract_spectral_features,
    fuse_audiovisual_diarization,
)


def test_check_neural_prerequisites_missing_token():
    """Verify neural check safely fails and advises when HF_TOKEN is absent."""
    with patch.dict("os.environ", {}, clear=True):
        available, msg = check_neural_prerequisites(hf_token=None)
        assert not available
        assert "pyannote" in msg or "HF_TOKEN" in msg


def test_extract_spectral_features_distinguishes_pitch():
    """Verify spectral features distinguish low-frequency and high-frequency audio tones."""
    sr = 16000
    t = np.linspace(0, 1.0, sr, endpoint=False)
    # Low frequency tone (200 Hz - deeper voice)
    low_tone = (0.5 * np.sin(2 * np.pi * 200 * t)).astype(np.float64)
    # High frequency tone (2000 Hz - higher pitch)
    high_tone = (0.5 * np.sin(2 * np.pi * 2000 * t)).astype(np.float64)

    feat_low = extract_spectral_features(low_tone, sample_rate=sr)
    feat_high = extract_spectral_features(high_tone, sample_rate=sr)

    # High tone should have higher spectral centroid and higher energy ratio
    assert feat_high[0] > feat_low[0]
    assert feat_high[2] > feat_low[2]


def test_cluster_features_kmeans():
    """Verify deterministic k-means clusters 2 clearly separated 3D clusters."""
    cluster_a = np.array([[0.1, 0.05, 0.01], [0.12, 0.06, 0.02], [0.09, 0.04, 0.01]])
    cluster_b = np.array([[0.9, 0.35, 0.70], [0.85, 0.32, 0.68], [0.92, 0.38, 0.75]])
    features = np.vstack([cluster_a, cluster_b])

    labels = cluster_features_kmeans(features, k=2, seed=42)
    assert len(labels) == 6
    # First 3 samples belong to one cluster, next 3 to another
    assert labels[0] == labels[1] == labels[2]
    assert labels[3] == labels[4] == labels[5]
    assert labels[0] != labels[3]


def test_diarize_audio_samples_two_speaker_synthetic():
    """Verify diarization separates a synthetic 2-speaker dialogue track."""
    sr = 16000
    # Speaker 1: 0.0 - 2.0s (300 Hz)
    # Speaker 2: 2.0 - 4.0s (1800 Hz)
    t_seg = np.linspace(0, 2.0, sr * 2, endpoint=False)
    speaker_1 = 0.6 * np.sin(2 * np.pi * 300 * t_seg)
    speaker_2 = 0.6 * np.sin(2 * np.pi * 1800 * t_seg)

    synthetic_audio = np.concatenate([speaker_1, speaker_2])

    result = diarize_audio_samples(
        synthetic_audio,
        sample_rate=sr,
        num_speakers=2,
        window_s=0.5,
        energy_threshold=0.01,
    )

    assert result.num_speakers == 2
    assert result.is_fallback is True
    assert len(result.segments) >= 2

    # Check that segments in the first half have a different speaker than the second half
    first_speaker = result.segments[0].speaker_id
    last_speaker = result.segments[-1].speaker_id
    assert first_speaker != last_speaker


def test_diarization_timeline():
    """Verify timeline discretization maps active speaker intervals."""
    segments = [
        SpeakerSegment(speaker_id="speaker_0", s=0.0, e=0.9),
        SpeakerSegment(speaker_id="speaker_1", s=1.2, e=2.0),
    ]
    res = DiarizationResult(segments=segments, num_speakers=2)
    timeline = res.get_speaker_timeline(duration_s=2.0, step_s=0.5)

    assert timeline[0] == "speaker_0"  # 0.0s
    assert timeline[1] == "speaker_0"  # 0.5s
    assert timeline[2] == "unknown"    # 1.05s
    assert timeline[3] == "speaker_1"  # 1.5s


def test_fuse_audiovisual_diarization():
    """Verify audio segments are augmented with left/right visual placement."""
    segments = [
        SpeakerSegment(speaker_id="speaker_0", s=0.0, e=1.0),
        SpeakerSegment(speaker_id="speaker_1", s=1.0, e=2.0),
    ]
    res = DiarizationResult(segments=segments, num_speakers=2)

    # 30 fps: 60 frames. First 30 frames at cx=0.2 (left), next 30 frames at cx=0.8 (right)
    face_cx = [0.2] * 30 + [0.8] * 30

    fused = fuse_audiovisual_diarization(res, face_cx, fps=30.0)
    assert len(fused.segments) == 2
    assert fused.segments[0].speaker_id == "speaker_left"
    assert fused.segments[1].speaker_id == "speaker_right"


def test_diarize_missing_file_raises():
    """Verify passing a non-existent audio file cleanly raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        diarize(Path("non_existent_audio.wav"))
