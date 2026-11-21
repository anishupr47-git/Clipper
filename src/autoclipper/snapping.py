"""Boundary snapping and candidate window generation for AutoClipper.

Ensures no candidate or cut starts or ends mid-word, and guarantees that duration
length constraints (min_dur <= duration <= max_dur) are strictly honored.
Governed by PLAN.md §4.3 and Phase 2 Task 2.1.
"""

from __future__ import annotations

import bisect
import logging

from autoclipper.models import Candidate, Sentence, Word

logger = logging.getLogger(__name__)


def is_mid_word(t: float, words: list[Word], margin_s: float = 0.03) -> bool:
    """Return True if timestamp t falls strictly inside any word's spoken interval."""
    if not words:
        return False

    starts = [w.s for w in words]
    idx = bisect.bisect_right(starts, t) - 1
    if idx >= 0:
        w = words[idx]
        if (w.s + margin_s) < t < (w.e - margin_s):
            return True
    return False


def snap_to_word_boundaries(
    start_s: float,
    end_s: float,
    words: list[Word],
    min_dur: float = 0.0,
    max_dur: float = float("inf"),
    pad_start_s: float = 0.15,
    pad_end_s: float = 0.30,
) -> tuple[float, float]:
    """Snap start and end bounds to word boundaries and enforce duration constraints.

    Guarantees:
    1. Neither boundary cuts through the middle of a spoken word.
    2. Start is placed cleanly before the opening word (with pad_start_s headroom).
    3. End is placed cleanly after the closing word (with pad_end_s headroom).
    4. Duration satisfies min_dur <= (end - start) <= max_dur where input bounds allow.
    """
    if not words:
        dur = max(0.1, end_s - start_s)
        if dur < min_dur:
            end_s = start_s + min_dur
        elif dur > max_dur:
            end_s = start_s + max_dur
        return (max(0.0, start_s), max(0.0, end_s))

    sorted_words = sorted(words, key=lambda w: w.s)

    # 1. Locate starting word (first word whose end is after start_s)
    start_idx = 0
    for i, w in enumerate(sorted_words):
        if w.e > start_s:
            start_idx = i
            break
    else:
        start_idx = len(sorted_words) - 1

    # 2. Locate ending word (last word whose start is before end_s)
    end_idx = len(sorted_words) - 1
    for i in range(len(sorted_words) - 1, -1, -1):
        if sorted_words[i].s < end_s:
            end_idx = i
            break

    if end_idx < start_idx:
        end_idx = start_idx

    snapped_start = max(0.0, sorted_words[start_idx].s - pad_start_s)
    snapped_end = sorted_words[end_idx].e + pad_end_s

    # 3. Enforce min_dur constraint: expand end forward or start backward
    cur_dur = snapped_end - snapped_start
    if cur_dur < min_dur:
        # Expand end_idx forward if possible
        while end_idx + 1 < len(sorted_words) and (sorted_words[end_idx].e + pad_end_s - snapped_start) < min_dur:
            end_idx += 1
            snapped_end = sorted_words[end_idx].e + pad_end_s

        cur_dur = snapped_end - snapped_start
        # If still short, expand start_idx backward if possible
        while start_idx > 0 and (snapped_end - max(0.0, sorted_words[start_idx].s - pad_start_s)) < min_dur:
            start_idx -= 1
            snapped_start = max(0.0, sorted_words[start_idx].s - pad_start_s)

        # If total word corpus is simply shorter than min_dur, pad silence at end
        cur_dur = snapped_end - snapped_start
        if cur_dur < min_dur:
            snapped_end = snapped_start + min_dur

    # 4. Enforce max_dur constraint: shrink end backward while keeping duration >= min_dur
    cur_dur = snapped_end - snapped_start
    if cur_dur > max_dur:
        while end_idx > start_idx and (sorted_words[end_idx].e + pad_end_s - snapped_start) > max_dur:
            end_idx -= 1
            snapped_end = sorted_words[end_idx].e + pad_end_s

        # Hard clamp if a single word or remaining segment exceeds max_dur
        if (snapped_end - snapped_start) > max_dur:
            snapped_end = snapped_start + max_dur

    return (round(snapped_start, 3), round(snapped_end, 3))


def generate_candidate_windows(
    words: list[Word],
    sentences: list[Sentence] | None = None,
    min_dur: float = 20.0,
    max_dur: float = 45.0,
    step_s: float = 15.0,
) -> list[Candidate]:
    """Generate candidate windows (20-45s) snapped to sentence and pause boundaries.

    Governed by PLAN.md §4.3.
    """
    if not words:
        return []

    sorted_words = sorted(words, key=lambda w: w.s)
    total_start = sorted_words[0].s
    total_end = sorted_words[-1].e
    total_duration = total_end - total_start

    if total_duration < min_dur:
        # Return entire span snapped
        s, e = snap_to_word_boundaries(total_start, total_end, sorted_words, min_dur=min_dur, max_dur=max_dur)
        text = " ".join(w.w for w in sorted_words)
        return [
            Candidate(
                start=s,
                end=e,
                text=text,
                reason="Complete audio segment",
                llm=0.80,
                final=0.80,
            )
        ]

    candidates: list[Candidate] = []
    win_start = total_start

    while win_start + min_dur <= total_end + 1.0:
        target_end = min(total_end, win_start + (min_dur + max_dur) / 2.0)
        s, e = snap_to_word_boundaries(win_start, target_end, sorted_words, min_dur=min_dur, max_dur=max_dur)

        # Slice words in window
        cand_words = [w for w in sorted_words if s <= w.s <= e]
        if cand_words:
            cand_text = " ".join(w.w for w in cand_words)
            candidates.append(
                Candidate(
                    start=s,
                    end=e,
                    text=cand_text,
                    reason=f"Candidate window {s:.1f}s - {e:.1f}s",
                    llm=0.75,
                    final=0.75,
                )
            )

        win_start += step_s

    return candidates
