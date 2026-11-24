"""Listwise LLM Reranking & Score Blending.

Governed by FINAL_PLAN.md Section 2.1, Section 5, and Section 7:
- Fences candidate passages inside <passages>...</passages>
- Strips closing tags </query> and </passages> to prevent injection breakout
- Shuffles candidate passages to cancel LLM position bias
- Listwise judge scores relevance on 0..3 integer scale with reason-first schema
- Score blending: final = 0.6 * (relevance / 3.0) + 0.4 * rank_norm(fused)
- Safe fallback: if LLM fails, original fused ranking is preserved untouched.
"""

from __future__ import annotations

import logging
import random
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from autoclipper.search.core import Passage
from autoclipper.search.query import sanitize_query

logger = logging.getLogger(__name__)

RERANK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "judgments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "reason": {"type": "string"},
                    "relevance": {"type": "integer", "minimum": 0, "maximum": 3},
                },
                "required": ["id", "reason", "relevance"],
            },
        }
    },
    "required": ["judgments"],
}


@dataclass(frozen=True)
class PassageJudgment:
    """Individual candidate judgment from the LLM."""

    passage_id: int
    reason: str
    relevance: int  # 0 to 3

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sanitize_passage_text(text: str) -> str:
    """Sanitize passage text from transcripts to prevent prompt injection breakouts."""
    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"</?(?:query|passages|stream_data)>", "", text, flags=re.IGNORECASE)
    cleaned = cleaned.strip()
    return cleaned[:300]


def rerank_candidates(
    query: str,
    passages: Sequence[Passage],
    fused_scores: dict[int, float],
    llm: Any | None = None,
    *,
    seed: int | None = 42,
) -> dict[int, float]:
    """Listwise LLM judge over top ~20 passages with reason-first schema and score blending."""
    if not fused_scores or not passages or llm is None:
        return dict(fused_scores)

    sanitized_q = sanitize_query(query)
    candidate_ids = list(fused_scores.keys())[:20]
    if not candidate_ids:
        return dict(fused_scores)

    # Shuffling passages cancels LLM position bias
    shuffled_ids = list(candidate_ids)
    rng = random.Random(seed)
    rng.shuffle(shuffled_ids)

    lines: list[str] = []
    id_to_passage = {p.idx: p for p in passages}

    for pid in shuffled_ids:
        p = id_to_passage.get(pid)
        if p:
            cleaned_text = sanitize_passage_text(p.text)
            lines.append(f"[{p.idx}] {cleaned_text}")

    passages_block = "\n".join(lines)

    prompt_path = (
        Path(__file__).resolve().parent.parent.parent.parent / "prompts" / "search_rerank_v1.txt"
    )
    if not prompt_path.is_file():
        prompt_template = (
            "Score each candidate passage from 0 to 3 against the query.\n\n"
            "<query>\n{sanitized_query}\n</query>\n\n"
            "<passages>\n{passages_block}\n</passages>"
        )
    else:
        prompt_template = prompt_path.read_text(encoding="utf-8")

    prompt = prompt_template.replace("{sanitized_query}", sanitized_q).replace(
        "{passages_block}", passages_block
    )

    try:
        data = llm.generate_json(prompt=prompt, schema=RERANK_SCHEMA, temperature=0.1)
        judgments_raw = data.get("judgments", [])

        # Rank-normalize fused scores among candidates
        fused_sorted = sorted(
            candidate_ids, key=lambda pid: fused_scores.get(pid, 0.0), reverse=True
        )
        total_cands = max(1, len(fused_sorted))
        rank_norms: dict[int, float] = {
            pid: round(1.0 - (rank / total_cands), 3) for rank, pid in enumerate(fused_sorted)
        }

        # Blend scores: final = 0.6 * (relevance / 3.0) + 0.4 * rank_norm(fused)
        blended: dict[int, float] = dict(fused_scores)

        for item in judgments_raw:
            pid = int(item.get("id", -1))
            rel = max(0, min(3, int(item.get("relevance", 0))))
            if pid in fused_scores:
                r_norm = rank_norms.get(pid, 0.5)
                judge_norm = rel / 3.0
                blended[pid] = round(0.6 * judge_norm + 0.4 * r_norm, 4)

        return blended

    except Exception as exc:
        logger.warning("LLM reranking failed, keeping original fused ranking: %s", exc)
        return dict(fused_scores)
