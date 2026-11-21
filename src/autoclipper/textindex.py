"""Text indexing module for AutoClipper.

Groups Word tokens into coherent Sentences, guarding against false abbreviation splits,
and provides fast O(log n) binary search time slicing.
Governed by PLAN.md §6.6 and MODULES.md §2.10.
"""

import bisect
import re

from autoclipper.models import Sentence, Word

# Known abbreviations that do not terminate sentences
ABBREVIATIONS = frozenset({
    "mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.",
    "vs.", "etc.", "u.s.", "inc.", "ltd.", "co.", "dept.",
    "fig.", "approx.", "est.", "no.", "vol.", "gen.", "rep.",
})


def is_sentence_terminator(word_text: str) -> bool:
    """Return True if word ends with terminal punctuation and is not an abbreviation or number."""
    if not word_text:
        return False

    clean = word_text.strip()
    lower = clean.lower()

    if lower in ABBREVIATIONS:
        return False

    # Check for decimal numbers like 3.5 or v1.0
    if re.match(r"^\d+\.\d+$", clean):
        return False

    return clean.endswith((".", "?", "!"))


def build_sentences(words: list[Word]) -> list[Sentence]:
    """Segment word tokens into sentences based on punctuation, inter-word pauses, and length."""
    if not words:
        return []

    sentences: list[Sentence] = []
    chunk: list[Word] = []

    for i, w in enumerate(words):
        chunk.append(w)
        split = False

        # 1. Punctuation split
        if is_sentence_terminator(w.w):
            split = True
        # 2. Maximum words without punctuation threshold
        elif len(chunk) >= 35:
            split = True
        # 3. Inter-word pause > 1.0 second
        elif i + 1 < len(words):
            next_w = words[i + 1]
            if (next_w.s - w.e) > 1.0:
                split = True

        if split:
            s_time = chunk[0].s
            e_time = chunk[-1].e
            text = " ".join(token.w for token in chunk)
            sentences.append(Sentence(idx=len(sentences), s=s_time, e=e_time, text=text))
            chunk = []

    if chunk:
        s_time = chunk[0].s
        e_time = chunk[-1].e
        text = " ".join(token.w for token in chunk)
        sentences.append(Sentence(idx=len(sentences), s=s_time, e=e_time, text=text))

    return sentences


class WordIndex:
    """Fast binary-search index over words and sentences."""

    def __init__(self, words: list[Word], sentences: list[Sentence]) -> None:
        self.words = sorted(words, key=lambda w: w.s)
        self.sentences = sorted(sentences, key=lambda s: s.idx)
        self._word_starts = [w.s for w in self.words]
        self._sent_starts = [s.s for s in self.sentences]

    def slice(self, start_s: float, end_s: float) -> list[Word]:
        """Return words starting within [start_s, end_s)."""
        left = bisect.bisect_left(self._word_starts, start_s)
        right = bisect.bisect_left(self._word_starts, end_s)
        return self.words[left:right]

    def sentence_at(self, t: float) -> int:
        """Find index of the sentence active at timestamp t (clamped to bounds)."""
        if not self.sentences:
            raise ValueError("No sentences in index")

        idx = bisect.bisect_right(self._sent_starts, t) - 1
        if idx < 0:
            return 0
        if idx >= len(self.sentences):
            return len(self.sentences) - 1
        return self.sentences[idx].idx
