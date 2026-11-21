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
    """Strip transcript delimiters to prevent prompt boundary injection."""
    sanitized = text.replace("<<<TRANSCRIPT", "").replace("TRANSCRIPT>>>", "")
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


def extract_candidates(
    sentences: list[Sentence],
    llm: OllamaLLM,
    cfg: Config,
    heatmap_peaks: list[tuple[float, float, float]] | None = None,
    energy_scores: list[float] | None = None,
    llm_only: bool | None = None,
    words: list[Word] | None = None,
) -> list[Candidate]:
    """Prompt local LLM with sentence IDs and extract candidate moments."""
    if not sentences:
        return []

    id_map = {s.idx: s for s in sentences}

    # Format transcript lines with sentence IDs
    lines = []
    for s in sentences:
        clean_text = sanitize_transcript_text(s.text)
        lines.append(f"[{s.idx}] {clean_text}")
    transcript_block = "\n".join(lines)

    target_sec = int((cfg.min_dur + cfg.max_dur) / 2.0)
    prompt = (
        f"Identify the most compelling, high-retention, standalone moments suitable for {target_sec}-second vertical video clips.\n"
        "Guidelines:\n"
        "- Choose start_id and end_id from the transcript.\n"
        f"- Duration should prefer {int(cfg.min_dur)}-{int(cfg.max_dur)} seconds (minimum {int(cfg.min_dur)}s, maximum {int(cfg.max_dur)}s).\n"
        "- Give your reason FIRST before IDs and score (scale 1-10).\n\n"
        f"<<<TRANSCRIPT\n{transcript_block}\nTRANSCRIPT>>>\n"
    )

    result = llm.generate_json(prompt, schema=REASON_FIRST_SCHEMA)
    raw_moments = result.get("moments", [])

    candidates: list[Candidate] = []
    for m in raw_moments:
        reason = str(m.get("reason", "")).strip()
        start_id = int(m.get("start_id", -1))
        end_id = int(m.get("end_id", -1))
        score = float(m.get("score", 0.0))

        # Filter low scores (< 6 on 1-10 scale)
        if score < 6.0:
            continue

        if start_id not in id_map or end_id not in id_map:
            continue

        if end_id < start_id:
            start_id, end_id = end_id, start_id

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

        # Calculate heatmap peak overlap if peaks are present
        heat_score = 0.0
        if heatmap_peaks:
            dur = max(1.0, end_s - start_s)
            overlaps = []
            for p_start, p_end, p_val in heatmap_peaks:
                overlap = max(0.0, min(end_s, p_end) - max(start_s, p_start))
                overlaps.append((overlap / dur) * p_val)
            if overlaps:
                heat_score = min(1.0, max(overlaps))

        candidate = Candidate(
            start=start_s,
            end=end_s,
            text=moment_text,
            reason=reason,
            llm=llm_norm,
            heat=heat_score,
            energy=0.0,
            heur=0.0,
            agree=0.0,
        )
        candidates.append(candidate)

    use_llm_only = llm_only if llm_only is not None else getattr(cfg, "llm_only_scoring", False)
    return fuse_and_nms(candidates, top_k=8, min_gap_s=cfg.min_gap_s, llm_only=use_llm_only)
