"""Multi-modal feature extraction and signal fusion for candidate moments.

Governed by PLAN.md §6.8, LLM_PLAYBOOK.md §4, and FINAL_VER.md §2.
"""

import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from autoclipper.models import WEIGHTS, Candidate, Word
from autoclipper.signals import (
    compute_audio_peaks,
    compute_laughter_score,
    compute_scene_change_density,
    compute_silence_ratio,
)

logger = logging.getLogger(__name__)


def squash_energy_zscore(z: float) -> float:
    """Squash audio energy RMS z-score to [0.0, 1.0] using standard logistic sigmoid."""
    # Clip z to avoid numerical overflow
    clipped_z = float(np.clip(z, -20.0, 20.0))
    return float(1.0 / (1.0 + np.exp(-clipped_z)))


def compute_heuristics(cand_text: str, start: float, cand_words: list[Word]) -> float:
    """Score candidate opening hook heuristics (0.0 to 1.0).

    Rewards question openings, bold claims, numbers/stats, ideal conversational cadence,
    and penalizes excessive filler words.
    """
    score = 0.0
    text_lower = cand_text.strip().lower()

    # 1. Question start or bold claim (+0.25)
    question_triggers = (
        "why", "how", "what", "who", "when", "where",
        "did you", "have you", "imagine", "look at",
        "watch this", "nobody", "the secret", "here's why",
    )
    if any(text_lower.startswith(q) for q in question_triggers) or "?" in cand_text[:60]:
        score += 0.25

    # 2. Specific numbers, stats, currencies, or stakes (+0.25)
    stat_regex = re.compile(r"(\b\d+\b|%|percent|\$|dollar|million|billion|thousand)")
    if stat_regex.search(text_lower):
        score += 0.25

    # 3. Filler word penalty / bonus
    filler_tokens = {"um", "uh", "like", "basically", "you know", "actually", "whatever"}
    if cand_words:
        token_count = len(cand_words)
        filler_count = sum(1 for w in cand_words if w.w.strip().lower() in filler_tokens)
        filler_rate = filler_count / max(1, token_count)
        if filler_rate < 0.05:
            score += 0.25
        elif filler_rate < 0.12:
            score += 0.10
        # If filler rate is high, no points added

    # 4. Speech cadence (Words per minute, ideal 130-170 WPM) (+0.20)
    if len(cand_words) >= 4:
        duration = cand_words[-1].e - cand_words[0].s
        if duration > 0:
            wpm = (len(cand_words) / duration) * 60.0
            if 130.0 <= wpm <= 170.0:
                score += 0.20
            elif 110.0 <= wpm <= 190.0:
                score += 0.10

    # 5. Prompt speech start (+0.05)
    if cand_words and (cand_words[0].s - start) <= 0.35:
        score += 0.05

    return float(np.clip(score, 0.0, 1.0))


def compute_heatmap_overlap(
    cand_start: float,
    cand_end: float,
    heat_peaks: Optional[Any] = None,
) -> float:
    """Calculate temporal overlap ratio between candidate bounds and engagement heatmap peaks.

    Robust to peaks of any length (2-tuple, 3-tuple, 4-tuple, or N-element sequences) by
    safely extracting index 0 as start and index 1 as end.
    """
    if not heat_peaks or cand_end <= cand_start:
        return 0.0

    cand_len = cand_end - cand_start
    best_overlap = 0.0

    for peak in heat_peaks:
        try:
            if isinstance(peak, (list, tuple)) and len(peak) >= 2:
                p_start = float(peak[0])
                p_end = float(peak[1])
            else:
                continue
        except (TypeError, ValueError, IndexError):
            continue

        overlap = max(0.0, min(cand_end, p_end) - max(cand_start, p_start))
        if overlap > 0:
            peak_len = max(1e-3, p_end - p_start)
            # Coverage relative to candidate and peak window
            ratio = overlap / min(cand_len, peak_len)
            best_overlap = max(best_overlap, ratio)

    return float(np.clip(best_overlap, 0.0, 1.0))


def extract_audio_rms_segment(
    audio_path: Path,
    start: float,
    end: float,
) -> float:
    """Extract raw 16-bit PCM audio segment via FFmpeg and calculate RMS amplitude."""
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
            data = np.frombuffer(res.stdout, dtype=np.int16)
            if len(data) > 0:
                rms = np.sqrt(np.mean(data.astype(np.float64) ** 2))
                return float(rms)
    except Exception as e:
        logger.debug("Audio RMS extraction fallback: %s", e)

    return 1000.0


def add_features(
    cands: List[Candidate],
    words: List[Word],
    audio_path: Optional[Path] = None,
    heat: Optional[List[Tuple[float, float]]] = None,
    agree_scores: Optional[Dict[int, float]] = None,
    llm_only: bool = False,
    video_path: Optional[Path] = None,
    weights: Optional[Dict[str, float]] = None,
) -> List[Candidate]:
    """Enrich candidate moments with multi-modal signals and calculate final fusion scores.

    Governed by: final = 0.45*llm + 0.20*heat + 0.15*energy + 0.10*heur + 0.10*agree.
    When llm_only is True, bypasses audio/heat extraction and assigns final = llm score.
    """
    if not cands:
        return []

    if llm_only:
        return [
            Candidate(
                start=c.start,
                end=c.end,
                text=c.text,
                reason=c.reason,
                llm=c.llm,
                heat=0.0,
                energy=0.0,
                heur=0.0,
                agree=0.0,
                final=float(round(c.llm, 4)),
            )
            for c in cands
        ]

    # Pre-extract segment RMS and peaks if audio_path exists
    segment_rms_list: list[float] = []
    segment_peaks_list: list[float] = []
    if audio_path and Path(audio_path).is_file():
        for c in cands:
            rms, peak_rate = compute_audio_peaks(Path(audio_path), c.start, c.end)
            segment_rms_list.append(rms)
            segment_peaks_list.append(peak_rate)
    else:
        # Default baseline neutral RMS
        segment_rms_list = [1000.0] * len(cands)
        segment_peaks_list = [0.0] * len(cands)

    rms_arr = np.array(segment_rms_list, dtype=np.float64)
    rms_mean = float(np.mean(rms_arr)) if len(rms_arr) > 0 else 1000.0
    rms_std = float(np.std(rms_arr)) if len(rms_arr) > 0 else 0.0

    active_weights = weights or WEIGHTS
    has_extended_weights = any(k in active_weights for k in ("peaks", "laughter", "scene_changes", "silence_penalty"))

    enriched: list[Candidate] = []
    for idx, c in enumerate(cands):
        # 1. Energy
        if rms_std > 1e-4:
            z = (segment_rms_list[idx] - rms_mean) / rms_std
            energy_score = squash_energy_zscore(z)
        else:
            energy_score = 0.50

        # 2. Heatmap overlap
        heat_score = compute_heatmap_overlap(c.start, c.end, heat) if heat else 0.0

        # 3. Words in candidate window
        cand_words = [w for w in words if c.start - 0.2 <= w.s <= c.end + 0.2]

        # 4. Hook heuristics
        heur_score = compute_heuristics(c.text, start=c.start, cand_words=cand_words)

        # 5. Self-consistency agreement
        agree_score = agree_scores.get(idx, 0.0) if agree_scores else 0.0

        # 6. Audio peaks
        peaks_score = segment_peaks_list[idx]

        # 7. Laughter heuristic
        laughter_score = compute_laughter_score(
            c.text,
            cand_words,
            audio_path=Path(audio_path) if audio_path else None,
            start=c.start,
            end=c.end,
        )

        # 8. Silence penalty
        silence_score = compute_silence_ratio(cand_words, c.start, c.end)

        # 9. Scene changes
        scene_score = compute_scene_change_density(Path(video_path), c.start, c.end) if video_path else 0.0

        # 10. Signal fusion
        if has_extended_weights:
            final_raw = (
                active_weights.get("llm", 0.35) * c.llm
                + active_weights.get("heat", 0.15) * heat_score
                + active_weights.get("energy", 0.15) * energy_score
                + active_weights.get("peaks", 0.10) * peaks_score
                + active_weights.get("laughter", 0.10) * laughter_score
                + active_weights.get("scene_changes", 0.05) * scene_score
                + active_weights.get("heur", 0.05) * heur_score
                + active_weights.get("agree", 0.05) * agree_score
                - active_weights.get("silence_penalty", 0.10) * silence_score
            )
            final_score = float(np.clip(final_raw, 0.0, 1.0))
        else:
            final_score = (
                active_weights["llm"] * c.llm
                + active_weights["heat"] * heat_score
                + active_weights["energy"] * energy_score
                + active_weights["heur"] * heur_score
                + active_weights["agree"] * agree_score
            )

        updated_cand = Candidate(
            start=c.start,
            end=c.end,
            text=c.text,
            reason=c.reason,
            llm=c.llm,
            heat=float(round(heat_score, 4)),
            energy=float(round(energy_score, 4)),
            heur=float(round(heur_score, 4)),
            agree=float(round(agree_score, 4)),
            peaks=float(round(peaks_score, 4)),
            laughter=float(round(laughter_score, 4)),
            scene_changes=float(round(scene_score, 4)),
            silence_penalty=float(round(silence_score, 4)),
            final=float(round(final_score, 4)),
        )
        enriched.append(updated_cand)

    return enriched
