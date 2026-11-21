"""Audio and visual signal extraction for candidate moment scoring.

Extracts audio energy peak density, lightweight laughter heuristics,
scene-change cut density, and silence ratio without heavy model dependencies.
Governed by PLAN.md §4.3 and Phase 2 Task 2.2.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

import cv2
import numpy as np

from autoclipper.models import Word

logger = logging.getLogger(__name__)

LAUGHTER_PATTERNS = re.compile(
    r"(\bha(\s*ha)+\b|\bhe(\s*he)+\b|\bho(\s*ho)+\b|\[laughter\]|\(laughter\)|\blol\b|\blmao\b|\bchuckle\b|\bgiggle\b)",
    re.IGNORECASE,
)


def compute_audio_peaks(
    audio_path: Path,
    start: float,
    end: float,
    threshold_factor: float = 2.0,
) -> tuple[float, float]:
    """Calculate audio RMS energy and peak density (spikes > threshold_factor * rms).

    Returns (rms_energy, peak_density_per_second_normalized).
    """
    dur = max(0.1, end - start)
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-ss", f"{start:.2f}",
        "-i", str(audio_path),
        "-t", f"{dur:.2f}",
        "-f", "s16le",
        "-ac", "1",
        "-ar", "16000",
        "-",
    ]
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
        if res.returncode == 0 and res.stdout:
            data = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float64)
            if len(data) > 0:
                rms = float(np.sqrt(np.mean(data**2)))
                if rms <= 1e-4:
                    return (0.0, 0.0)

                # Divide into 50ms frames to detect peak bursts
                frame_size = int(16000 * 0.05)
                num_frames = len(data) // frame_size
                if num_frames == 0:
                    return (rms, 0.0)

                frames = data[: num_frames * frame_size].reshape((num_frames, frame_size))
                frame_rms = np.sqrt(np.mean(frames**2, axis=1))

                # Peaks are frames with RMS > threshold_factor * overall_rms
                peak_threshold = threshold_factor * rms
                peak_count = int(np.sum(frame_rms > peak_threshold))

                # Normalize peak rate: 0 to 4 peaks/sec maps to 0.0 - 1.0
                peak_rate = peak_count / dur
                norm_peaks = float(np.clip(peak_rate / 4.0, 0.0, 1.0))
                return (round(rms, 2), round(norm_peaks, 4))
    except Exception as exc:
        logger.debug("Audio peak extraction failed for %s: %s", audio_path, exc)

    return (1000.0, 0.0)


def compute_laughter_score(
    cand_text: str,
    cand_words: list[Word],
    audio_path: Path | None = None,
    start: float = 0.0,
    end: float = 0.0,
) -> float:
    """Lightweight heuristic scoring for laughter / comedy punchlines (0.0 to 1.0).

    Uses regex patterns on transcripts and checks burst acoustic energy when audio is available.
    """
    score = 0.0

    # 1. Transcript regex detection (+0.60)
    match = LAUGHTER_PATTERNS.search(cand_text)
    if match:
        score += 0.60

    # 2. Token repetition heuristic ("ha", "he", "lol") (+0.30)
    lower_tokens = [w.w.strip().lower() for w in cand_words]
    laughter_tokens = sum(1 for t in lower_tokens if t in ("ha", "haha", "hahaha", "lol", "lmao", "snicker"))
    if laughter_tokens >= 2:
        score += 0.30
    elif laughter_tokens == 1:
        score += 0.15

    # 3. Acoustic burst verification if audio path exists
    if audio_path and Path(audio_path).is_file() and end > start:
        # Sample quick segment RMS
        _, peak_density = compute_audio_peaks(audio_path, start, end, threshold_factor=1.8)
        if peak_density > 0.35 and score > 0:
            score += 0.20

    return float(np.clip(round(score, 4), 0.0, 1.0))


def compute_scene_change_density(
    video_path: Path,
    start: float,
    end: float,
    threshold: float = 0.25,
    sample_fps: float = 2.0,
) -> float:
    """Calculate scene change cut density using low-overhead frame difference sampling.

    Samples at sample_fps (default 2 fps) to ensure minimal CPU cost (< 30ms on modest machines).
    Returns normalized score in [0.0, 1.0].
    """
    if not video_path or not Path(video_path).is_file() or end <= start:
        return 0.0

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return 0.0

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    start_frame = int(start * fps)
    end_frame = int(end * fps)
    step_frames = max(1, int(fps / sample_fps))

    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    curr_frame_idx = start_frame
    prev_gray: np.ndarray | None = None
    cuts_count = 0

    try:
        while curr_frame_idx < end_frame:
            ret, frame = cap.read()
            if not ret or frame is None:
                break

            # Resize to tiny thumbnail (160x90) for lightning-fast difference calculation
            small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_NEAREST)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

            if prev_gray is not None:
                diff = float(cv2.absdiff(prev_gray, gray).mean()) / 255.0
                if diff > threshold:
                    cuts_count += 1

            prev_gray = gray
            curr_frame_idx += step_frames
            cap.set(cv2.CAP_PROP_POS_FRAMES, curr_frame_idx)
    finally:
        cap.release()

    dur = max(1.0, end - start)
    # Cuts per minute: 0 to 15 cuts/min normalized to [0.0, 1.0]
    cuts_per_min = (cuts_count / dur) * 60.0
    return float(np.clip(round(cuts_per_min / 15.0, 4), 0.0, 1.0))


def compute_silence_ratio(
    words: list[Word],
    start: float,
    end: float,
) -> float:
    """Calculate dead-air silence fraction within candidate bounds [start, end].

    Returns float in [0.0, 1.0] representing ratio of unvoiced audio.
    """
    dur = max(0.1, end - start)
    if not words:
        return 1.0

    # Sum non-overlapping voiced word durations clamped to [start, end]
    voiced_dur = 0.0
    for w in words:
        w_start = max(start, w.s)
        w_end = min(end, w.e)
        if w_end > w_start:
            voiced_dur += w_end - w_start

    silence = max(0.0, dur - voiced_dur)
    ratio = silence / dur
    return float(np.clip(round(ratio, 4), 0.0, 1.0))
