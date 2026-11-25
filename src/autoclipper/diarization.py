"""Speaker diarization engine with local heuristic VAD fallback.

Provides speaker segmentation and identification for multi-speaker podcasts,
debates, and interviews. Evaluates neural model prerequisites (e.g., pyannote.audio
and Hugging Face authentication tokens) and seamlessly falls back to 100% local,
offline spectral VAD + audio-visual clustering.

Governed by V3_PLAN.md Phase 8, Task 8.3.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class SpeakerSegment:
    """A continuous audio interval attributed to a specific speaker."""

    speaker_id: str
    s: float
    e: float
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker_id": self.speaker_id,
            "s": round(self.s, 3),
            "e": round(self.e, 3),
            "confidence": round(self.confidence, 3),
        }


@dataclass
class DiarizationResult:
    """Outcome of speaker diarization."""

    segments: list[SpeakerSegment] = field(default_factory=list)
    num_speakers: int = 1
    method: str = "local_heuristic"
    is_fallback: bool = True
    notes: str = ""

    def get_speaker_timeline(self, duration_s: float, step_s: float = 0.1) -> list[str]:
        """Generate a discrete timeline mapping every step_s to the active speaker."""
        timeline: list[str] = []
        t = 0.0
        while t < duration_s:
            active = "unknown"
            for seg in self.segments:
                if seg.s <= t <= seg.e:
                    active = seg.speaker_id
                    break
            timeline.append(active)
            t += step_s
        return timeline


def check_neural_prerequisites(hf_token: str | None = None) -> tuple[bool, str]:
    """Check if neural diarization (pyannote.audio) and required tokens are present."""
    import importlib

    token = hf_token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")

    try:
        importlib.import_module("pyannote.audio")
    except ImportError:
        return (
            False,
            "pyannote.audio is not installed. To use neural diarization, install "
            "'pyannote.audio' and accept user condition on Hugging Face.",
        )

    if not token:
        return (
            False,
            "HF_TOKEN environment variable not set. Pyannote neural weights require "
            "a Hugging Face token with access to pyannote/speaker-diarization-3.1.",
        )

    return True, "Neural diarization available and authorized."


def extract_spectral_features(samples: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
    """Extract audio acoustic features: spectral centroid, zero-crossing rate, and energy ratio.

    Returns a 3-element feature vector:
    [normalized_spectral_centroid, zero_crossing_rate, high_band_energy_ratio].
    """
    if len(samples) == 0:
        return np.zeros(3, dtype=np.float64)

    data = samples.astype(np.float64)
    # Zero-crossing rate
    signs = np.sign(data)
    signs[signs == 0] = 1
    zcr = float(np.mean(np.abs(signs[1:] - signs[:-1])) / 2.0)

    # FFT & Spectral Centroid
    # Apply Hanning window
    windowed = data * np.hanning(len(data))
    fft_vals = np.abs(np.fft.rfft(windowed))
    freqs = np.fft.rfftfreq(len(data), d=1.0 / sample_rate)

    fft_sum = np.sum(fft_vals)
    if fft_sum > 1e-6:
        centroid = float(np.sum(freqs * fft_vals) / fft_sum)
    else:
        centroid = 0.0

    # High band energy ratio (> 2000 Hz)
    high_band_mask = freqs >= 2000.0
    if fft_sum > 1e-6:
        high_energy_ratio = float(np.sum(fft_vals[high_band_mask]) / fft_sum)
    else:
        high_energy_ratio = 0.0

    # Normalize centroid assuming human speech range 0 - 4000 Hz
    norm_centroid = float(np.clip(centroid / 4000.0, 0.0, 2.0))

    return np.array([norm_centroid, zcr, high_energy_ratio], dtype=np.float64)


def cluster_features_kmeans(
    features: np.ndarray,
    k: int = 2,
    max_iters: int = 25,
    seed: int = 42,
) -> np.ndarray:
    """Deterministic, lightweight k-means clustering in pure numpy.

    Returns an array of integer cluster assignments (0 .. k-1).
    """
    n_samples = len(features)
    if n_samples == 0:
        return np.array([], dtype=int)
    if n_samples <= k:
        return np.arange(n_samples, dtype=int) % k

    # Deterministic centroid initialization
    rng = np.random.RandomState(seed)
    # Pick distinct initial centroids
    indices = rng.permutation(n_samples)[:k]
    centroids = features[indices].copy()

    labels = np.zeros(n_samples, dtype=int)

    for _ in range(max_iters):
        # Calculate distances: shape (n_samples, k)
        distances = np.linalg.norm(features[:, np.newaxis, :] - centroids[np.newaxis, :, :], axis=2)
        new_labels = np.argmin(distances, axis=1)

        if np.array_equal(labels, new_labels):
            break
        labels = new_labels

        # Recompute centroids
        for c in range(k):
            members = features[labels == c]
            if len(members) > 0:
                centroids[c] = np.mean(members, axis=0)

    return labels


def read_audio_pcm(
    audio_path: Path | str,
    start_s: float = 0.0,
    duration_s: float | None = None,
    sample_rate: int = 16000,
) -> np.ndarray:
    """Decode audio stream to mono 16-bit 16kHz PCM numpy array via ffmpeg."""
    p = Path(audio_path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"Audio file not found: {p}")

    cmd = [
        "ffmpeg",
        "-nostdin",
        "-ss", f"{start_s:.3f}",
        "-i", str(p),
    ]
    if duration_s is not None and duration_s > 0:
        cmd.extend(["-t", f"{duration_s:.3f}"])

    cmd.extend([
        "-f", "s16le",
        "-ac", "1",
        "-ar", str(sample_rate),
        "-",
    ])

    try:
        from autoclipper.security.proc import run as safe_run

        proc = safe_run(cmd, timeout=60, text=False)
        if proc.returncode != 0 or not proc.stdout:
            return np.array([], dtype=np.float64)
        raw_int16 = np.frombuffer(proc.stdout, dtype=np.int16)
        # Normalize to [-1.0, 1.0]
        return (raw_int16 / 32768.0).astype(np.float64)
    except Exception as exc:
        logger.warning("Failed to decode audio PCM via ffmpeg: %s", exc)
        return np.array([], dtype=np.float64)


def diarize_audio_samples(
    samples: np.ndarray,
    sample_rate: int = 16000,
    num_speakers: int = 2,
    window_s: float = 0.5,
    energy_threshold: float = 0.008,
) -> DiarizationResult:
    """Perform heuristic spectral clustering diarization directly on audio samples."""
    if len(samples) == 0:
        return DiarizationResult(
            segments=[],
            num_speakers=1,
            method="local_heuristic_vad",
            is_fallback=True,
            notes="Empty audio sample stream.",
        )

    window_len = int(sample_rate * window_s)
    total_samples = len(samples)
    num_windows = total_samples // window_len

    if num_windows == 0:
        total_dur = total_samples / sample_rate
        return DiarizationResult(
            segments=[SpeakerSegment(speaker_id="speaker_0", s=0.0, e=total_dur)],
            num_speakers=1,
            method="local_heuristic_vad",
            is_fallback=True,
        )

    # 1. Energy-based VAD filtering
    speech_windows: list[tuple[int, float, float, np.ndarray]] = []
    features_list: list[np.ndarray] = []

    for w_idx in range(num_windows):
        start_samp = w_idx * window_len
        end_samp = start_samp + window_len
        chunk = samples[start_samp:end_samp]
        rms = float(np.sqrt(np.mean(chunk**2)))

        if rms >= energy_threshold:
            s_time = start_samp / sample_rate
            e_time = end_samp / sample_rate
            feat = extract_spectral_features(chunk, sample_rate=sample_rate)
            speech_windows.append((w_idx, s_time, e_time, chunk))
            features_list.append(feat)

    if not features_list:
        total_dur = total_samples / sample_rate
        return DiarizationResult(
            segments=[SpeakerSegment(speaker_id="speaker_0", s=0.0, e=total_dur, confidence=0.5)],
            num_speakers=1,
            method="local_heuristic_vad",
            is_fallback=True,
            notes="No segments exceeded voice energy threshold; marked single speaker.",
        )

    k = min(max(1, num_speakers), len(features_list))
    if k == 1:
        # Single speaker
        merged: list[SpeakerSegment] = [
            SpeakerSegment(
                speaker_id="speaker_0",
                s=speech_windows[0][1],
                e=speech_windows[-1][2],
                confidence=0.9,
            )
        ]
        return DiarizationResult(
            segments=merged,
            num_speakers=1,
            method="local_heuristic_vad",
            is_fallback=True,
        )

    # 2. Cluster features with k-means
    features_matrix = np.array(features_list)
    labels = cluster_features_kmeans(features_matrix, k=k)

    # 3. Assemble and smooth raw speaker segments
    raw_segments: list[SpeakerSegment] = []
    for (_, s_time, e_time, _), label in zip(speech_windows, labels, strict=False):
        spk_id = f"speaker_{label}"
        raw_segments.append(SpeakerSegment(speaker_id=spk_id, s=s_time, e=e_time, confidence=0.85))

    # 4. Merge contiguous segments of the same speaker if gap <= 0.3s
    smoothed: list[SpeakerSegment] = []
    for seg in raw_segments:
        if not smoothed:
            smoothed.append(seg)
            continue
        prev = smoothed[-1]
        if prev.speaker_id == seg.speaker_id and (seg.s - prev.e) <= 0.35:
            # Merge
            smoothed[-1] = SpeakerSegment(
                speaker_id=prev.speaker_id,
                s=prev.s,
                e=seg.e,
                confidence=round((prev.confidence + seg.confidence) / 2.0, 2),
            )
        else:
            smoothed.append(seg)

    return DiarizationResult(
        segments=smoothed,
        num_speakers=k,
        method="local_heuristic_vad",
        is_fallback=True,
        notes=f"Clustered into {k} speakers via local spectral centroid and VAD.",
    )


def require_biometric_consent(db_path: Path | str | None = None) -> None:
    """Enforce explicit user consent before biometric voice diarization (PV1)."""
    from autoclipper import db as db_mod

    conn = db_mod.get_connection(db_path)
    try:
        if not db_mod.has_biometric_consent(conn, "biometric"):
            raise PermissionError("Biometric voice diarization requires explicit user consent.")
    finally:
        conn.close()


def diarize(
    audio_path: Path | str,
    num_speakers: int = 2,
    hf_token: str | None = None,
) -> DiarizationResult:
    """Execute speaker diarization with automatic offline fallback.

    If pyannote.audio is available and authorized via HF_TOKEN, runs neural diarization.
    Otherwise, cleanly executes local spectral VAD clustering. Never breaks the pipeline.
    """
    require_biometric_consent()
    audio_p = Path(audio_path).resolve()
    if not audio_p.exists():
        raise FileNotFoundError(f"Audio file does not exist: {audio_p}")

    has_neural, neural_msg = check_neural_prerequisites(hf_token)
    if has_neural:
        try:
            import torch
            from pyannote.audio import Pipeline

            token = hf_token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
            pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=token)
            if torch.cuda.is_available():
                pipeline.to(torch.device("cuda"))

            diarization = pipeline(str(audio_p))
            segments: list[SpeakerSegment] = []
            distinct_speakers = set()

            for turn, _, speaker in diarization.itertracks(yield_label=True):
                segments.append(
                    SpeakerSegment(
                        speaker_id=str(speaker).lower(),
                        s=turn.start,
                        e=turn.end,
                        confidence=0.95,
                    )
                )
                distinct_speakers.add(speaker)

            return DiarizationResult(
                segments=segments,
                num_speakers=len(distinct_speakers),
                method="pyannote_neural",
                is_fallback=False,
                notes="Neural diarization pipeline executed successfully.",
            )
        except Exception as exc:
            logger.warning("Neural diarization failed; gracefully falling back to local heuristic: %s", exc)

    logger.info("Using local heuristic diarization fallback: %s", neural_msg)
    samples = read_audio_pcm(audio_p)
    res = diarize_audio_samples(samples, num_speakers=num_speakers)
    res.notes = f"Fallback active: {neural_msg}"
    return res


def fuse_audiovisual_diarization(
    result: DiarizationResult,
    face_centers_x: list[float],
    fps: float = 30.0,
) -> DiarizationResult:
    """Fuse audio diarization results with video face coordinates.

    Assigns spatial labels (e.g. left speaker vs right speaker) based on normalized
    face center coordinates (cx < 0.5 = left, cx >= 0.5 = right).
    """
    if not result.segments or not face_centers_x or fps <= 0:
        return result

    updated_segments: list[SpeakerSegment] = []
    for seg in result.segments:
        start_frame = max(0, int(seg.s * fps))
        end_frame = min(len(face_centers_x), int(seg.e * fps))
        if start_frame < end_frame:
            window_cx = face_centers_x[start_frame:end_frame]
            avg_cx = float(np.mean(window_cx))
            spatial_label = "speaker_left" if avg_cx < 0.5 else "speaker_right"
            updated_segments.append(
                SpeakerSegment(
                    speaker_id=spatial_label,
                    s=seg.s,
                    e=seg.e,
                    confidence=seg.confidence,
                )
            )
        else:
            updated_segments.append(seg)

    return DiarizationResult(
        segments=updated_segments,
        num_speakers=result.num_speakers,
        method=f"{result.method}+visual_fusion",
        is_fallback=result.is_fallback,
        notes=result.notes,
    )
