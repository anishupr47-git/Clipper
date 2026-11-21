"""Keyword and emoji highlighting for video captions.

Picks 1 to 3 salient keywords/phrases per caption chunk and attaches emoji from
a curated local table (data/emojis.json). Zero cloud calls.
Governed by PLAN.md Phase 3 Task 3.8.
"""

from __future__ import annotations

import json
import logging
import string
from pathlib import Path

from autoclipper.models import Word

logger = logging.getLogger(__name__)

STOP_WORDS: set[str] = {
    "a", "about", "above", "after", "again", "all", "am", "an", "and", "any",
    "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can", "cannot", "could", "did",
    "do", "does", "doing", "down", "during", "each", "few", "for", "from",
    "further", "had", "has", "have", "having", "he", "her", "here", "hers",
    "herself", "him", "himself", "his", "how", "i", "if", "in", "into", "is",
    "it", "its", "itself", "just", "me", "more", "most", "my", "myself", "no",
    "nor", "not", "of", "off", "on", "once", "only", "or", "other", "ought",
    "our", "ours", "ourselves", "out", "over", "own", "same", "she", "should",
    "so", "some", "such", "than", "that", "the", "their", "theirs", "them",
    "themselves", "then", "there", "these", "they", "this", "those", "through",
    "to", "too", "under", "until", "up", "very", "was", "we", "were", "what",
    "when", "where", "which", "while", "who", "whom", "why", "with", "would",
    "you", "your", "yours", "yourself", "yourselves",
}

_EMOJI_CACHE: dict[str, str] | None = None


def load_emoji_table(path: Path | str | None = None) -> dict[str, str]:
    """Load local curated emoji dictionary mapping keywords to Unicode emojis."""
    global _EMOJI_CACHE
    if _EMOJI_CACHE is not None and path is None:
        return _EMOJI_CACHE

    target_p = Path(path) if path else Path(__file__).resolve().parent.parent.parent / "data" / "emojis.json"
    if not target_p.is_file():
        # Check relative to cwd
        alt_p = Path("data/emojis.json")
        if alt_p.is_file():
            target_p = alt_p

    if target_p.is_file():
        try:
            table = json.loads(target_p.read_text(encoding="utf-8"))
            if path is None:
                _EMOJI_CACHE = table
            return table
        except Exception as exc:
            logger.warning("Failed to parse emoji table at %s: %s", target_p, exc)

    # Built-in fallback
    fallback = {
        "fire": "🔥",
        "lit": "🔥",
        "insane": "🤯",
        "crazy": "🤯",
        "love": "❤️",
        "money": "💰",
        "win": "🏆",
        "warning": "⚠️",
        "ai": "🤖",
        "tech": "💻",
    }
    if path is None:
        _EMOJI_CACHE = fallback
    return fallback


def clean_word(token: str) -> str:
    """Normalize word token by stripping punctuation and lowercasing."""
    return token.strip(string.punctuation + " \t\r\n").lower()


def lookup_emoji(word: str, emoji_table: dict[str, str] | None = None) -> str | None:
    """Check if normalized word has an emoji representation in the local table."""
    table = emoji_table if emoji_table is not None else load_emoji_table()
    clean = clean_word(word)
    if not clean:
        return None
    return table.get(clean)


def extract_keywords_heuristic(
    words: list[Word],
    max_keywords: int = 2,
    emoji_table: dict[str, str] | None = None,
) -> set[str]:
    """Extract 1 to max_keywords emphasis keywords from a sequence of words.

    Prioritizes words with emoji matches, ALL_CAPS words, and salient content nouns/verbs.
    """
    table = emoji_table if emoji_table is not None else load_emoji_table()
    scored: list[tuple[float, str]] = []

    for w in words:
        clean = clean_word(w.w)
        if not clean or clean in STOP_WORDS or len(clean) <= 2:
            continue

        score = 1.0
        # Priority 1: Has an associated emoji
        if clean in table:
            score += 3.0
        # Priority 2: In original transcript was ALL CAPS or capitalized
        orig_clean = w.w.strip(string.punctuation)
        if orig_clean.isupper() and len(orig_clean) >= 3:
            score += 2.0
        elif orig_clean and orig_clean[0].isupper():
            score += 0.5
        # Priority 3: Longer content word
        if len(clean) >= 6:
            score += 0.5

        scored.append((score, clean))

    scored.sort(key=lambda item: item[0], reverse=True)
    return {clean for _, clean in scored[:max_keywords]}
