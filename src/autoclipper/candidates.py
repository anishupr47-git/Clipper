"""Candidate moment extraction and signal fusion for AutoClipper.

Extracts peak viral moments via Ollama reason-first schema,
maps sentence IDs (never timestamps) to seconds, and fuses multi-modal signals.
Governed by PLAN.md §6.8, MODULES.md §2.12, and TESTS.md §2.6.
"""

import logging
import re

from autoclipper.config import Config
from autoclipper.llm import OllamaLLM
from autoclipper.models import WEIGHTS, Candidate, Sentence, Word
from autoclipper.snapping import snap_to_word_boundaries

logger = logging.getLogger(__name__)

REASON_FIRST_SCHEMA = {
    "type": "object",
    "properties": {
        "moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "start_id": {"type": "integer"},
                    "end_id": {"type": "integer"},
                    "score": {"type": "number"},
                },
                "required": ["reason", "start_id", "end_id", "score"],
            },
        }
    },
    "required": ["moments"],
}


def sanitize_transcript_text(text: str) -> str:
    """Strip/escape transcript delimiters and XML brackets to prevent prompt boundary injection (L1)."""
    import html

    sanitized = text.replace("<<<TRANSCRIPT", "").replace("TRANSCRIPT>>>", "")
    sanitized = sanitized.replace("<<<", "").replace(">>>", "")
    sanitized = html.escape(sanitized, quote=True)
    return re.sub(r"\s+", " ", sanitized).strip()


def fuse_and_nms(
    candidates: list[Candidate],
    top_k: int = 8,
    min_gap_s: float = 45.0,
    llm_only: bool = False,
) -> list[Candidate]:
    """Calculate multi-modal fusion score and apply Non-Maximum Suppression (NMS)."""
    if not candidates:
        return []

    # 1. Calculate fusion final score
    for c in candidates:
        if llm_only:
            final_score = c.llm
        else:
            final_score = (
                WEIGHTS["llm"] * c.llm
                + WEIGHTS["heat"] * c.heat
                + WEIGHTS["energy"] * c.energy
                + WEIGHTS["heur"] * c.heur
                + WEIGHTS["agree"] * c.agree
            )
        c.final = round(final_score, 4)

    # 2. Sort descending by final score
    sorted_cands = sorted(candidates, key=lambda c: c.final, reverse=True)

    # 3. Greedy Non-Maximum Suppression
    selected: list[Candidate] = []
    for cand in sorted_cands:
        cand_center = (cand.start + cand.end) / 2.0
        if any(abs(cand_center - ((s.start + s.end) / 2.0)) < min_gap_s for s in selected):
            continue
        selected.append(cand)
        if len(selected) >= top_k:
            break

    return selected


def build_heuristic_candidate_fallback(
    sentences: list[Sentence],
    cfg: Config,
    words: list[Word] | None = None,
    min_clips: int = 3,
    min_words: int = 15,
) -> list[Candidate]:
    """Generate high-density relative fallback candidate moments when LLM returns no moments.

    Ensures streams with chill audio, long pauses, or lower absolute intensity never fail
    with an empty result. Enforces sanity floors: word count >= min_words and min_dur.
    """
    if not sentences:
        return []

    min_dur = getattr(cfg, "min_dur", 20.0)
    max_dur = getattr(cfg, "max_dur", 60.0)
    min_gap_s = getattr(cfg, "min_gap_s", 45.0)

    # 1. Slide across sentences to create valid candidate windows
    windows: list[tuple[int, int, float, float, int, str]] = []
    n = len(sentences)

    for i in range(n):
        s_start = sentences[i].s
        accum_text = []
        w_count = 0
        for j in range(i, n):
            s_end = sentences[j].e
            dur = s_end - s_start
            text_j = sentences[j].text.strip()
            accum_text.append(text_j)
            w_count += len(text_j.split())

            if dur >= min_dur:
                if dur <= max_dur:
                    if w_count >= min_words:
                        combined_text = " ".join(accum_text)
                        windows.append((i, j, s_start, s_end, w_count, combined_text))
                else:
                    break

    if not windows:
        # Fallback to evenly spaced chunks across the sentence timeline
        total_time = sentences[-1].e - sentences[0].s
        step = max(min_dur, total_time / max(1, min_clips))
        t = sentences[0].s
        while t < sentences[-1].e and len(windows) < min_clips:
            end_t = min(sentences[-1].e, t + min_dur)
            sub_sentences = [s for s in sentences if s.s >= t and s.e <= end_t]
            text = " ".join(s.text for s in sub_sentences)
            w_count = len(text.split())
            windows.append((0, 0, t, end_t, w_count, text or "Audio highlight"))
            t += step

    # 2. Score windows by speech word density
    scored_windows: list[Candidate] = []
    for _, _, start_s, end_s, w_count, text in windows:
        dur = max(1.0, end_s - start_s)
        density = w_count / dur  # words per second
        norm_score = float(min(0.55, max(0.35, 0.35 + (density / 4.0) * 0.20)))
        label = "Relative Best" if norm_score >= 0.40 else "Weak Highlight"

        if words:
            start_s, end_s = snap_to_word_boundaries(
                start_s,
                end_s,
                words=words,
                min_dur=min_dur,
                max_dur=max_dur,
            )

        cand = Candidate(
            start=start_s,
            end=end_s,
            text=text,
            reason=f"[{label}] Speech density moment ({w_count} words in {dur:.0f}s).",
            llm=norm_score,
            heat=0.0,
            energy=0.0,
            heur=0.0,
            agree=0.0,
            final=norm_score,
        )
        scored_windows.append(cand)

    # 3. Apply NMS to pick distinct, non-overlapping moments
    return fuse_and_nms(scored_windows, top_k=min_clips, min_gap_s=min_gap_s, llm_only=True)


def extract_candidates(
    sentences: list[Sentence],
    llm: OllamaLLM,
    cfg: Config,
    heatmap_peaks: list[tuple[float, float, float]] | None = None,
    energy_scores: list[float] | None = None,
    llm_only: bool | None = None,
    words: list[Word] | None = None,
) -> list[Candidate]:
    """Prompt local LLM with sentence IDs and extract candidate moments with relative top-K fallback."""
    if not sentences:
        return []

    id_map = {s.idx: s for s in sentences}
    window_s = float(getattr(cfg, "window_s", 1200.0) or 1200.0)
    overlap_s = float(getattr(cfg, "overlap_s", 120.0) or 120.0)
    step_s = max(10.0, window_s - overlap_s)

    # Build overlapping sliding transcript windows so multi-hour VODs never drop late moments
    t_min = sentences[0].s
    t_max = sentences[-1].e
    chunk_windows: list[list[Sentence]] = []
    if (t_max - t_min) <= window_s:
        chunk_windows.append(sentences)
    else:
        win_start = t_min
        while win_start < t_max:
            win_end = win_start + window_s
            chunk = [s for s in sentences if s.e >= win_start and s.s <= win_end]
            if chunk:
                chunk_windows.append(chunk)
            if win_end >= t_max:
                break
            win_start += step_s

    target_sec = int((cfg.min_dur + cfg.max_dur) / 2.0)
    parsed_moments: list[tuple[str, int, int, float]] = []
    seen_spans: set[tuple[int, int]] = set()

    for chunk in chunk_windows:
        lines = []
        for s in chunk:
            clean_text = sanitize_transcript_text(s.text)
            lines.append(f"[{s.idx}] {clean_text}")
        transcript_block = "\n".join(lines)

        prompt = (
            f"Identify the most compelling, high-retention, standalone moments suitable for {target_sec}-second vertical video clips.\n"
            "Guidelines:\n"
            "- Choose start_id and end_id from the transcript.\n"
            f"- Duration should prefer {int(cfg.min_dur)}-{int(cfg.max_dur)} seconds (minimum {int(cfg.min_dur)}s, maximum {int(cfg.max_dur)}s).\n"
            "- Give your reason FIRST before IDs and score (scale 1-10).\n\n"
            f"<transcript>\n{transcript_block}\n</transcript>\n"
        )

        try:
            result = llm.generate_json(prompt, schema=REASON_FIRST_SCHEMA)
            raw_moments = result.get("moments", [])
        except Exception as exc:
            logger.warning("LLM candidate generation failed on window, using heuristic fallback: %s", exc)
            raw_moments = []

        for m in raw_moments:
            reason = str(m.get("reason", "")).strip()
            start_id = int(m.get("start_id", -1))
            end_id = int(m.get("end_id", -1))
            score = float(m.get("score", 0.0))

            if start_id not in id_map or end_id not in id_map:
                continue
            if end_id < start_id:
                start_id, end_id = end_id, start_id
            if (start_id, end_id) in seen_spans:
                continue
            seen_spans.add((start_id, end_id))
            parsed_moments.append((reason, start_id, end_id, score))

    # Relative top-K thresholding (Section 6):
    # If any moments have score >= 6.0, keep high score moments.
    # If all moments have score < 6.0, keep all valid moments rather than dropping to zero.
    has_high_scores = any(score >= 6.0 for _, _, _, score in parsed_moments)
    if has_high_scores:
        filtered_moments = [m for m in parsed_moments if m[3] >= 6.0]
    else:
        # Sort descending by relative score and take top moments
        sorted_parsed = sorted(parsed_moments, key=lambda m: m[3], reverse=True)
        filtered_moments = sorted_parsed[:8]

    candidates: list[Candidate] = []
    for reason, start_id, end_id, score in filtered_moments:
        start_s = id_map[start_id].s
        end_s = id_map[end_id].e

        # Apply boundary snapping and duration constraint enforcement
        if words:
            start_s, end_s = snap_to_word_boundaries(
                start_s,
                end_s,
                words=words,
                min_dur=cfg.min_dur,
                max_dur=cfg.max_dur,
            )
        else:
            dur = end_s - start_s
            if dur < cfg.min_dur:
                end_s = start_s + cfg.min_dur
            elif dur > cfg.max_dur:
                end_s = start_s + cfg.max_dur
        moment_text = " ".join(id_map[i].text for i in range(start_id, end_id + 1) if i in id_map)

        # Normalize score to 0.0 - 1.0
        llm_norm = min(1.0, max(0.0, score / 10.0))

        # Add quality label if relative fallback
        labeled_reason = reason
        if not has_high_scores:
            label = "Relative Best" if llm_norm >= 0.40 else "Weak Highlight"
            labeled_reason = f"[{label}] {reason}"

        # Calculate heatmap peak overlap if peaks are present
        heat_score = 0.0
        if heatmap_peaks:
            dur = max(1.0, end_s - start_s)
            overlaps = []
            for peak in heatmap_peaks:
                try:
                    if isinstance(peak, (list, tuple)) and len(peak) >= 2:
                        p_start = float(peak[0])
                        p_end = float(peak[1])
                        p_val = float(peak[2]) if len(peak) >= 3 else 1.0
                    else:
                        continue
                except (TypeError, ValueError, IndexError):
                    continue
                overlap = max(0.0, min(end_s, p_end) - max(start_s, p_start))
                overlaps.append((overlap / dur) * p_val)
            if overlaps:
                heat_score = min(1.0, max(overlaps))

        candidate = Candidate(
            start=start_s,
            end=end_s,
            text=moment_text,
            reason=labeled_reason,
            llm=llm_norm,
            heat=heat_score,
            energy=0.0,
            heur=0.0,
            agree=0.0,
        )
        candidates.append(candidate)

    # If still no candidates found, apply heuristic sliding-window fallback
    if not candidates:
        logger.info("No candidates returned by LLM; applying heuristic sliding-window relative top-K fallback.")
        candidates = build_heuristic_candidate_fallback(
            sentences=sentences,
            cfg=cfg,
            words=words,
            min_clips=3,
        )

    use_llm_only = llm_only if llm_only is not None else getattr(cfg, "llm_only_scoring", False)
    return fuse_and_nms(candidates, top_k=8, min_gap_s=cfg.min_gap_s, llm_only=use_llm_only)
