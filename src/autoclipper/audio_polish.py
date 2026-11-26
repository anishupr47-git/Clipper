"""Audio polish module for AutoClipper.

Provides EBU R128 loudness normalization (via FFmpeg loudnorm pass 1 & pass 2),
optional spectral audio denoising (afftdn), silence trimming from word timestamps,
and boundary filler-word removal with mid-word cut prevention.

Governed by PLAN.md §4.3 and Phase 2 Task 2.4.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from pydantic import BaseModel, Field

from autoclipper.models import Word
from autoclipper.security.proc import launch_sandboxed
from autoclipper.snapping import is_mid_word

logger = logging.getLogger(__name__)

DEFAULT_FILLER_WORDS = {
    "um",
    "uh",
    "uhm",
    "umm",
    "er",
    "ah",
    "like",
    "you know",
    "you-know",
}


class LoudnessStats(BaseModel):
    """EBU R128 loudness measurements extracted from FFmpeg loudnorm analysis."""

    input_i: float = Field(description="Integrated loudness in LUFS")
    input_tp: float = Field(description="True peak in dBTP")
    input_lra: float = Field(description="Loudness range in LU")
    input_thresh: float = Field(description="Threshold in LUFS")
    target_offset: float = Field(description="Gain offset in LU")

    def to_filter_dict(self) -> dict[str, str]:
        """Convert float measurements back to string mapping expected by loudnorm filter."""
        return {
            "input_i": f"{self.input_i:.2f}",
            "input_tp": f"{self.input_tp:.2f}",
            "input_lra": f"{self.input_lra:.2f}",
            "input_thresh": f"{self.input_thresh:.2f}",
            "target_offset": f"{self.target_offset:.2f}",
        }


class AudioPolishReport(BaseModel):
    """Diagnostic report capturing before/after loudness and cleaning actions."""

    before_loudness: LoudnessStats | None = None
    after_loudness: LoudnessStats | None = None
    denoise_applied: bool = False
    silence_trimmed_s: float = 0.0
    filler_words_removed: list[str] = Field(default_factory=list)


def parse_loudness_output(stderr_text: str) -> LoudnessStats:
    """Extract and validate loudnorm JSON analysis stats from FFmpeg stderr."""
    match = re.search(r"\{\s*\"input_i\"[\s\S]*?\"target_offset\"[\s\S]*?\}", stderr_text)
    if not match:
        raise ValueError(f"Could not parse loudnorm analysis JSON from output: {stderr_text[:300]}")

    data = json.loads(match.group(0))
    return LoudnessStats(
        input_i=float(data["input_i"]),
        input_tp=float(data["input_tp"]),
        input_lra=float(data["input_lra"]),
        input_thresh=float(data["input_thresh"]),
        target_offset=float(data["target_offset"]),
    )


def measure_loudness(
    media_path: Path | str,
    target_i: float = -14.0,
    target_tp: float = -1.5,
    target_lra: float = 11.0,
    timeout: int = 120,
) -> LoudnessStats:
    """Execute Pass 1 loudness measurement against target EBU R128 specifications."""
    p = Path(media_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Media file not found for loudness measurement: {p}")

    cmd = [
        "ffmpeg",
        "-i",
        str(p),
        "-vn",
        "-af",
        f"loudnorm=I={target_i:.1f}:TP={target_tp:.1f}:LRA={target_lra:.1f}:print_format=json",
        "-f",
        "null",
        "-",
    ]
    res = launch_sandboxed(cmd, p.parent, timeout=timeout, read_paths=[p.parent])
    return parse_loudness_output(res.stderr)


def build_audio_polish_filters(
    stats: LoudnessStats | dict[str, str] | None = None,
    denoise: bool = False,
    denoise_filter: str = "afftdn=nf=-25",
    target_i: float = -14.0,
    target_tp: float = -1.5,
    target_lra: float = 11.0,
    enable_loudnorm: bool = True,
    enable_soft_limiter: bool = False,
) -> str:
    """Build FFmpeg audio filter string combining limiter, noise reduction, and EBU R128 loudnorm."""
    filters: list[str] = []

    # C3 Soft Limiter for streamer screaming / mic clipping protection
    if enable_soft_limiter:
        filters.append("alimiter=limit=-1.5dB:attack=5:release=50")

    if denoise and denoise_filter:
        filters.append(denoise_filter)

    if enable_loudnorm:
        if stats is not None:
            if isinstance(stats, LoudnessStats):
                d = stats.to_filter_dict()
            else:
                d = stats

            loudnorm_str = (
                f"loudnorm=I={target_i:.1f}:TP={target_tp:.1f}:LRA={target_lra:.1f}:"
                f"measured_I={d['input_i']}:"
                f"measured_TP={d['input_tp']}:"
                f"measured_LRA={d['input_lra']}:"
                f"measured_thresh={d['input_thresh']}:"
                f"offset={d['target_offset']}:"
                f"linear=true"
            )
        else:
            # Single-pass fallback if stats not provided
            loudnorm_str = f"loudnorm=I={target_i:.1f}:TP={target_tp:.1f}:LRA={target_lra:.1f}"
        filters.append(loudnorm_str)

    if not filters:
        return "anull"

    return ",".join(filters)


def is_dmca_muted_candidate(
    silences: list[tuple[float, float]],
    cand_start: float,
    cand_end: float,
    max_muted_fraction: float = 0.30,
) -> bool:
    """Catalog v3 §9 Problem C6: Reject moments falling in DMCA muted VOD stretches."""
    cand_dur = max(0.1, cand_end - cand_start)
    muted_seconds = 0.0

    for s_start, s_end in silences:
        # Overlap between candidate and silence interval
        overlap = max(0.0, min(cand_end, s_end) - max(cand_start, s_start))
        # Continuous silence >= 6.0s indicates DMCA muted chunk
        if (s_end - s_start) >= 6.0:
            muted_seconds += overlap

    muted_fraction = muted_seconds / cand_dur
    return bool(muted_fraction > max_muted_fraction)


def trim_silence_from_words(
    start_s: float,
    end_s: float,
    words: list[Word],
    max_lead_silence: float = 0.35,
    max_tail_silence: float = 0.40,
    min_dur: float = 15.0,
    pad_start: float = 0.15,
    pad_end: float = 0.25,
) -> tuple[float, float]:
    """Trim excessive lead or tail silence while guaranteeing no boundary cuts mid-word."""
    if not words or (end_s - start_s) <= min_dur:
        return (start_s, end_s)

    # Filter words belonging to the candidate range
    in_range = [w for w in words if w.s >= (start_s - 0.05) and w.e <= (end_s + 0.05)]
    if not in_range:
        return (start_s, end_s)

    first_word = in_range[0]
    last_word = in_range[-1]

    new_start = start_s
    new_end = end_s

    # 1. Check leading silence
    lead_silence = first_word.s - start_s
    if lead_silence > max_lead_silence:
        candidate_start = max(0.0, first_word.s - pad_start)
        # Check if duration constraint is preserved and not mid-word
        if (new_end - candidate_start) >= min_dur and not is_mid_word(candidate_start, words):
            new_start = candidate_start

    # 2. Check trailing silence
    tail_silence = end_s - last_word.e
    if tail_silence > max_tail_silence:
        candidate_end = last_word.e + pad_end
        if (candidate_end - new_start) >= min_dur and not is_mid_word(candidate_end, words):
            new_end = candidate_end

    return (new_start, new_end)


def remove_filler_words_from_boundaries(
    start_s: float,
    end_s: float,
    words: list[Word],
    filler_words: set[str] | None = None,
    min_dur: float = 15.0,
    pad_start: float = 0.15,
    pad_end: float = 0.25,
) -> tuple[float, float, list[str]]:
    """Remove filler words from clip start and end boundaries without mid-word cutting."""
    if not words or (end_s - start_s) <= min_dur:
        return (start_s, end_s, [])

    fillers = DEFAULT_FILLER_WORDS if filler_words is None else {f.lower() for f in filler_words}

    in_range = [w for w in words if w.s >= (start_s - 0.05) and w.e <= (end_s + 0.05)]
    if len(in_range) < 2:
        return (start_s, end_s, [])

    removed: list[str] = []
    new_start = start_s
    new_end = end_s

    # Check leading fillers
    idx = 0
    while idx < len(in_range) - 1:
        w_clean = re.sub(r"[^\w\s]", "", in_range[idx].w).strip().lower()
        if w_clean in fillers:
            next_w = in_range[idx + 1]
            candidate_start = max(0.0, next_w.s - pad_start)
            if (new_end - candidate_start) >= min_dur and not is_mid_word(candidate_start, words):
                new_start = candidate_start
                removed.append(in_range[idx].w)
                idx += 1
                continue
        break

    # Check trailing fillers
    idx_end = len(in_range) - 1
    while idx_end > idx:
        w_clean = re.sub(r"[^\w\s]", "", in_range[idx_end].w).strip().lower()
        if w_clean in fillers:
            prev_w = in_range[idx_end - 1]
            candidate_end = prev_w.e + pad_end
            if (candidate_end - new_start) >= min_dur and not is_mid_word(candidate_end, words):
                new_end = candidate_end
                removed.append(in_range[idx_end].w)
                idx_end -= 1
                continue
        break

    return (new_start, new_end, removed)
