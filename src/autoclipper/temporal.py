"""Temporal integrity and boundary snapping engine for AutoClipper.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §2 & §10 (Step 4).
Ensures video clips capture complete moments, never fragments or chopped sentences,
with frame-accurate cuts and CFR/A-V synchronization.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable

from autoclipper.config import Config
from autoclipper.models import Sentence, Word

logger = logging.getLogger(__name__)

# Default duration limits per content profile (Catalog v3 §2)
PROFILE_DURATIONS: dict[str, tuple[float, float]] = {
    "podcast": (25.0, 40.0),
    "gaming": (20.0, 60.0),
    "irl": (25.0, 75.0),
    "default": (20.0, 60.0),
}


def is_mid_word(t: float, words: list[Word], margin_s: float = 0.03) -> bool:
    """Return True if timestamp t falls strictly inside any word's spoken interval."""
    if not words:
        return False
    for w in words:
        if (w.s + margin_s) < t < (w.e - margin_s):
            return True
        if w.s > t:
            break
    return False


def snap_boundaries(
    start: float,
    end: float,
    words: list[Word] | None = None,
    sentences: list[Sentence] | None = None,
    silences: list[tuple[float, float]] | None = None,
    scene_cuts: list[float] | None = None,
    vad_edges: list[float] | None = None,
    energy_decay_fn: Callable[[float], float] | None = None,
    cfg: Config | None = None,
    profile: str = "gaming",
    pre_roll_s: float = 0.15,
    post_roll_s: float = 0.40,
) -> tuple[float, float]:
    """Snap start and end bounds to sentence, silence, and acoustic action boundaries.

    Guarantees:
    1. Start: selects sentence starts in [start-3.0, start+1.0]. Prefers one following
       silence >= 300ms or a scene cut. If none, uses first word start. Subtracts 0.15s pre-roll.
       Never starts mid-word.
    2. End: selects sentence ends in [end-1.0, end+4.0] (bounded by max_dur). Adds 0.40s tail.
       Applies action tail: if audio energy in the trailing window is > 6 dB above floor,
       extends in 0.25s steps (up to +1.5s) to preserve punchlines/laughs/sound effects.
    3. Timestamp refinement: snaps to nearest VAD edge within +/-0.3s if available.
    4. Profile duration clamping: honors profile duration boundaries [min_dur, max_dur].
    """
    # 1. Resolve duration limits
    prof = profile.lower().strip() if profile else "default"
    def_min, def_max = PROFILE_DURATIONS.get(prof, PROFILE_DURATIONS["default"])

    min_dur = getattr(cfg, "min_dur", def_min) if cfg else def_min
    max_dur = getattr(cfg, "max_dur", def_max) if cfg else def_max

    snapped_start = start
    snapped_end = end

    # 2. Refine START boundary using sentences & silences
    if sentences:
        start_min_win = start - 3.0
        start_max_win = start + 1.0
        cands = [s for s in sentences if start_min_win <= s.s <= start_max_win]

        best_cand: Sentence | None = None
        best_score = -1.0

        for cand in cands:
            score = 1.0
            # Prefer candidate following silence >= 300ms (0.3s)
            if silences:
                for sil_s, sil_e in silences:
                    if sil_e <= cand.s and (cand.s - sil_e) <= 0.5 and (sil_e - sil_s) >= 0.3:
                        score += 3.0
                        break
            # Prefer candidate following scene cut
            if scene_cuts:
                for sc in scene_cuts:
                    if abs(sc - cand.s) <= 0.4:
                        score += 2.0
                        break
            # Closeness to requested start
            dist = abs(cand.s - start)
            score -= dist * 0.5

            if score > best_score:
                best_score = score
                best_cand = cand

        if best_cand is not None:
            snapped_start = best_cand.s
        elif words:
            # Fall back to first word start in range
            w_cands = [w for w in words if w.s >= (start - 1.0)]
            if w_cands:
                snapped_start = w_cands[0].s
    elif words:
        w_cands = [w for w in words if w.s >= (start - 1.0)]
        if w_cands:
            snapped_start = w_cands[0].s

    # Always subtract pre-roll
    snapped_start = max(0.0, snapped_start - pre_roll_s)

    # Protection: Never start inside a word
    if words and is_mid_word(snapped_start, words):
        for w in words:
            if w.s <= snapped_start <= w.e:
                snapped_start = max(0.0, w.s - pre_roll_s)
                break

    # 3. Refine END boundary using sentences
    if sentences:
        end_min_win = end - 1.0
        end_max_win = end + 4.0
        end_cands = [s for s in sentences if end_min_win <= s.e <= end_max_win]

        # Pick nearest sentence end that does not exceed max_dur
        valid_end_cands = [s for s in end_cands if (s.e + post_roll_s - snapped_start) <= max_dur]
        if valid_end_cands:
            nearest_cand = min(valid_end_cands, key=lambda s: abs(s.e - end))
            snapped_end = nearest_cand.e
        elif words:
            valid_words = [w for w in words if (w.e + post_roll_s - snapped_start) <= max_dur]
            if valid_words:
                snapped_end = valid_words[-1].e
    elif words:
        valid_words = [w for w in words if (w.e + post_roll_s - snapped_start) <= max_dur]
        if valid_words:
            snapped_end = valid_words[-1].e

    # Add tail post-roll
    snapped_end += post_roll_s

    # Protection: Never end inside a word
    if words and is_mid_word(snapped_end, words):
        for w in words:
            if w.s <= snapped_end <= w.e:
                snapped_end = w.e + post_roll_s
                break

    # 4. Action tail: extend in 0.25s steps (up to +1.5s) if audio energy is still decaying
    if energy_decay_fn:
        extra_tail = 0.0
        while extra_tail < 1.5:
            check_t = snapped_end + extra_tail
            if (check_t + 0.25 - snapped_start) > max_dur:
                break
            db_above_floor = energy_decay_fn(check_t)
            if db_above_floor > 6.0:
                extra_tail += 0.25
            else:
                break
        snapped_end += extra_tail

    # 5. Whisper timestamp drift refinement against VAD edges (+/- 0.3s)
    if vad_edges:
        # Refine start
        best_vad_s = min(vad_edges, key=lambda t: abs(t - snapped_start), default=None)
        if best_vad_s is not None and abs(best_vad_s - snapped_start) <= 0.3:
            snapped_start = max(0.0, best_vad_s - pre_roll_s)

        # Refine end
        best_vad_e = min(vad_edges, key=lambda t: abs(t - snapped_end), default=None)
        if best_vad_e is not None and abs(best_vad_e - snapped_end) <= 0.3:
            snapped_end = best_vad_e + post_roll_s

    # 6. Clamp to duration bounds
    dur = snapped_end - snapped_start
    if dur < min_dur:
        snapped_end = snapped_start + min_dur
    elif dur > max_dur:
        snapped_end = snapped_start + max_dur

    return round(float(snapped_start), 3), round(float(snapped_end), 3)


def build_cut_command(
    source_path: Path | str,
    out_path: Path | str,
    start: float,
    dur: float,
    is_vfr: bool = False,
    target_fps: int = 30,
    crf: int = 12,
    preset: str = "veryfast",
    audio_bitrate: str = "256k",
) -> list[str]:
    """Generate the frame-accurate FFmpeg cut command.

    Uses -ss before -i with re-encode for exact frame accuracy.
    Applies CFR normalization (-vf fps=... -fps_mode cfr) and audio async resampling if VFR is detected.
    """
    src = str(Path(source_path).resolve())
    out = str(Path(out_path).resolve())

    cmd = [
        "ffmpeg",
        "-y",
        "-ss", f"{start:.3f}",
        "-i", src,
        "-t", f"{dur:.3f}",
    ]

    if is_vfr:
        cmd.extend([
            "-vf", f"fps={target_fps}",
            "-fps_mode", "cfr",
            "-af", "aresample=async=1:first_pts=0",
        ])

    cmd.extend([
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", preset,
        "-c:a", "aac",
        "-b:a", audio_bitrate,
        out,
    ])
    return cmd


def check_moment_iou(start_a: float, end_a: float, start_b: float, end_b: float) -> float:
    """Calculate 1D temporal Intersection over Union (IoU) between two time intervals."""
    intersection = max(0.0, min(end_a, end_b) - max(start_a, start_b))
    union = (end_a - start_a) + (end_b - start_b) - intersection
    return 0.0 if union <= 0.0 else float(intersection / union)


def is_moment_duplicate(
    video_id: str,
    start: float,
    end: float,
    registry_path: Path | str,
    max_iou: float = 0.3,
) -> bool:
    """Check if moment overlaps with an already posted moment in posted_moments.jsonl."""
    reg = Path(registry_path).resolve()
    if not reg.is_file():
        return False

    with open(reg, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if entry.get("video_id") == video_id:
                    p_start = float(entry.get("start", 0.0))
                    p_end = float(entry.get("end", 0.0))
                    if check_moment_iou(start, end, p_start, p_end) > max_iou:
                        return True
            except Exception:
                continue
    return False


def register_posted_moment(
    video_id: str,
    start: float,
    end: float,
    registry_path: Path | str,
    clip_id: str = "",
) -> None:
    """Record a posted moment to posted_moments.jsonl to prevent duplicate generation."""
    reg = Path(registry_path).resolve()
    reg.parent.mkdir(parents=True, exist_ok=True)

    entry = {
        "video_id": video_id,
        "clip_id": clip_id,
        "start": round(start, 3),
        "end": round(end, 3),
        "duration": round(end - start, 3),
    }

    with open(reg, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
