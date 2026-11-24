"""LLM Query Expansion with Data Fencing & Safe Fallbacks.

Governed by FINAL_PLAN.md Section 7 and User Security Requirements:
- Fences user query inside <query>...</query>
- Strips closing tags </query> and </passages> to prevent prompt injection breakouts
- Generates paraphrases, keywords, intent, and audio_intent (none|loud|laugh|quiet)
- Guaranteed fallback: search never fails if the LLM fails.
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from autoclipper.search.core import tokenize

logger = logging.getLogger(__name__)

EXPAND_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "intent": {"type": "string", "enum": ["find", "all"]},
        "variants": {"type": "array", "items": {"type": "string"}},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "audio_intent": {"type": "string", "enum": ["none", "loud", "laugh", "quiet"]},
    },
    "required": ["reason", "intent", "variants", "keywords", "audio_intent"],
}


@dataclass(frozen=True)
class ExpandedQuery:
    """Expanded query representation."""

    reason: str
    intent: Literal["find", "all"]
    variants: tuple[str, ...]
    keywords: tuple[str, ...]
    audio_intent: Literal["none", "loud", "laugh", "quiet"]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sanitize_query(query: str) -> str:
    """Sanitize user query text to prevent data fence injection breakouts.

    Strips </query>, </passages>, and opening fence tags, and clamps length to 500 chars.
    """
    if not isinstance(query, str):
        return ""
    # Strip dangerous XML fence closing/opening patterns
    cleaned = re.sub(r"</?(?:query|passages|stream_data)>", "", query, flags=re.IGNORECASE)
    cleaned = cleaned.strip()
    return cleaned[:500]


def _rule_based_fallback(query: str, sanitized: str) -> ExpandedQuery:
    """Deterministic fallback heuristics if LLM is unavailable or fails."""
    q_lower = sanitized.lower()
    q_words = set(q_lower.split())

    # Intent detection
    intent: Literal["find", "all"] = "find"
    if any(w in q_words for w in ("every", "all", "whenever", "each")):
        intent = "all"

    # Audio intent detection (governed by fix #6: none|loud|laugh|quiet)
    audio_intent: Literal["none", "loud", "laugh", "quiet"] = "none"
    if any(w in q_lower for w in ("scream", "loud", "rage", "crash", "bang", "yell", "shout")):
        audio_intent = "loud"
    elif any(w in q_lower for w in ("laugh", "funny", "joke", "crying", "giggle")):
        audio_intent = "laugh"
    elif any(w in q_lower for w in ("whisper", "stealth", "quiet", "sneak")):
        audio_intent = "quiet"

    keywords = tuple(tokenize(sanitized))
    variants = (sanitized,) if sanitized else ("stream moment",)

    return ExpandedQuery(
        reason="Heuristic rule-based fallback expansion",
        intent=intent,
        variants=variants,
        keywords=keywords,
        audio_intent=audio_intent,
    )


def expand_query(query: str, llm: Any | None = None) -> ExpandedQuery:
    """Expand natural language query via LLM with strict error suppression and fallbacks."""
    sanitized = sanitize_query(query)
    if not sanitized:
        return _rule_based_fallback(query, "stream moment")

    if llm is None:
        return _rule_based_fallback(query, sanitized)

    prompt_path = Path(__file__).resolve().parent.parent.parent.parent / "prompts" / "search_expand_v1.txt"
    if not prompt_path.is_file():
        prompt_template = (
            "Expand this search query for video speech retrieval.\n\n"
            "<query>\n{sanitized_query}\n</query>"
        )
    else:
        prompt_template = prompt_path.read_text(encoding="utf-8")

    prompt = prompt_template.replace("{sanitized_query}", sanitized)

    try:
        data = llm.generate_json(prompt=prompt, schema=EXPAND_SCHEMA, temperature=0.2)
        intent = "all" if data.get("intent") == "all" else "find"
        audio_raw = data.get("audio_intent", "none")
        audio_intent: Literal["none", "loud", "laugh", "quiet"] = (
            audio_raw if audio_raw in ("none", "loud", "laugh", "quiet") else "none"
        )
        variants = list(data.get("variants", []))
        if sanitized not in variants:
            variants.insert(0, sanitized)

        keywords = list(data.get("keywords", []))
        if not keywords:
            keywords = tokenize(sanitized)

        return ExpandedQuery(
            reason=str(data.get("reason", "LLM expansion")),
            intent=intent,
            variants=tuple(variants[:5]),
            keywords=tuple(keywords[:10]),
            audio_intent=audio_intent,
        )
    except Exception as exc:
        logger.warning("LLM query expansion failed, using fallback: %s", exc)
        return _rule_based_fallback(query, sanitized)
