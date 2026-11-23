"""YouTube engagement heatmap peak extraction for AutoClipper.

Extracts viral peak moment windows [peak - 45s, peak + 45s]
with Non-Maximum Suppression (NMS) and boundary clamping.
Governed by PLAN.md §6.4 and MODULES.md §2.8.
"""

from typing import Any


def peaks(
    heatmap: list[dict[str, Any]] | None,
    duration: float,
    top_k: int = 6,
    min_value: float = 0.70,
    min_gap: float = 45.0,
    skip_head: float = 0.04,
) -> list[tuple[float, float, float]]:
    """Extract top peak engagement time windows from YouTube heatmap telemetry.

    Returns list of (start_s, end_s, peak_value) tuples.
    """
    if not heatmap or len(heatmap) < 20:
        return []

    head_cutoff = duration * skip_head
    candidates: list[tuple[float, float]] = []  # (center, value)

    for b in heatmap:
        try:
            start_t = float(b["start_time"])
            end_t = float(b["end_time"])
            val = float(b["value"])
        except (KeyError, TypeError, ValueError):
            continue

        center = (start_t + end_t) / 2.0
        if center < head_cutoff:
            continue
        if val < min_value:
            continue
        candidates.append((center, val))

    if not candidates:
        return []

    # Sort candidates by value descending, then by center ascending for stable ties
    candidates.sort(key=lambda x: (-x[1], x[0]))

    # Greedy Non-Maximum Suppression (NMS) with min_gap
    selected: list[tuple[float, float]] = []  # (center, val)
    for center, val in candidates:
        if any(abs(center - s_center) < min_gap for s_center, _ in selected):
            continue
        selected.append((center, val))
        if len(selected) >= top_k:
            break

    # Build clamped windows [center - 45.0, center + 45.0]
    windows: list[tuple[float, float, float]] = []
    for center, val in selected:
        w_start = max(0.0, center - 45.0)
        w_end = min(duration, center + 45.0)
        windows.append((w_start, w_end, val))

    # Sort final windows chronologically by start time
    windows.sort(key=lambda w: w[0])
    return windows


def slice_words_around_peaks(
    words: list[Any],
    peak_windows: list[tuple[float, float, float]],
    buffer_s: float = 30.0,
) -> list[Any]:
    """Filter transcript words to only those falling within peak windows.

    For a 5-hour stream with 60,000 words, this prunes the word list to
    only the high-engagement ~3,000 words across the top peaks, allowing
    instant sub-second LLM inference.
    """
    if not words or not peak_windows:
        return words

    # Expand windows by buffer_s and merge overlapping intervals
    expanded_intervals: list[tuple[float, float]] = []
    for window in peak_windows:
        try:
            if isinstance(window, (list, tuple)) and len(window) >= 2:
                w_start = float(window[0])
                w_end = float(window[1])
            else:
                continue
        except (TypeError, ValueError, IndexError):
            continue
        expanded_intervals.append((max(0.0, w_start - buffer_s), w_end + buffer_s))

    expanded_intervals.sort(key=lambda x: x[0])
    merged: list[tuple[float, float]] = []
    for start, end in expanded_intervals:
        if not merged:
            merged.append((start, end))
        else:
            prev_start, prev_end = merged[-1]
            if start <= prev_end:
                merged[-1] = (prev_start, max(prev_end, end))
            else:
                merged.append((start, end))

    # Keep only words whose midpoint falls inside any merged interval
    filtered_words = []
    for w in words:
        mid = (w.s + w.e) / 2.0
        if any(start <= mid <= end for start, end in merged):
            filtered_words.append(w)

    return filtered_words

