"""Multi-modal feature extraction and signal fusion for candidate moments.

Governed by PLAN.md §6.8, LLM_PLAYBOOK.md §4, and FINAL_VER.md §2.
"""

import logging
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from autoclipper.models import WEIGHTS, Candidate, Word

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
    heat_peaks: Optional[List[Tuple[float, float]]] = None,
) -> float:
    """Calculate temporal overlap ratio between candidate bounds and engagement heatmap peaks."""
    if not heat_peaks or cand_end <= cand_start:
        return 0.0

    cand_len = cand_end - cand_start
    best_overlap = 0.0

    for p_start, p_end in heat_peaks:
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

    # Pre-extract segment RMS if audio_path exists
    segment_rms_list: list[float] = []
    if audio_path and Path(audio_path).is_file():
        for c in cands:
            rms = extract_audio_rms_segment(Path(audio_path), c.start, c.end)
            segment_rms_list.append(rms)
    else:
        # Default baseline neutral RMS
        segment_rms_list = [1000.0] * len(cands)

    rms_arr = np.array(segment_rms_list, dtype=np.float64)
    rms_mean = float(np.mean(rms_arr)) if len(rms_arr) > 0 else 1000.0
    rms_std = float(np.std(rms_arr)) if len(rms_arr) > 0 else 0.0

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

        # 3. Hook heuristics
        # Slice words belonging to this candidate
        cand_words = [w for w in words if c.start - 0.2 <= w.s <= c.end + 0.2]
        heur_score = compute_heuristics(c.text, start=c.start, cand_words=cand_words)

        # 4. Self-consistency agreement
        agree_score = agree_scores.get(idx, 0.0) if agree_scores else 0.0

        # 5. Signal fusion
        final_score = (
            WEIGHTS["llm"] * c.llm
            + WEIGHTS["heat"] * heat_score
            + WEIGHTS["energy"] * energy_score
            + WEIGHTS["heur"] * heur_score
            + WEIGHTS["agree"] * agree_score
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
            final=float(round(final_score, 4)),
        )
        enriched.append(updated_cand)

    return enriched
