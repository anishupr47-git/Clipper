"""Local Topic & Transcript Search Engine.

Governed by V3_PLAN.md Phase 7, Task 7.4:
- Local keyword and BM25 search over transcribed sentences and word intervals
- Instant jump-to-timestamp and direct clip generation from search hits
- Works on low hardware tiers with keyword fallback and zero VRAM footprint
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
import re
from pathlib import Path
from typing import Any, Iterable

from autoclipper.config import Config, load_config
from autoclipper.models import Sentence


@dataclass
class SearchHit:
    """A ranked search hit matching a query in the transcript."""

    video_id: str
    sentence_idx: int
    start_s: float
    end_s: float
    text: str
    matched_terms: list[str]
    score: float
    clip_start_s: float
    clip_end_s: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def tokenize(text: str) -> list[str]:
    """Extract lowercase alphanumeric tokens."""
    return [w.lower() for w in re.findall(r"\b[A-Za-z0-9_-]+\b", text)]


class TranscriptSearchEngine:
    """Local BM25-based keyword search engine over video transcripts."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.documents: list[dict[str, Any]] = []  # {video_id, idx, start, end, text, tokens}
        self.doc_lengths: list[int] = []
        self.avg_doc_len: float = 0.0
        self.inverted_index: dict[str, list[int]] = {}  # term -> list of doc indices
        self.doc_freq: dict[str, int] = {}

    def index_sentences(self, video_id: str, sentences: Iterable[Sentence | dict[str, Any]]) -> int:
        """Add a sequence of sentences for a specific video into the search index."""
        indexed_count = 0
        for s in sentences:
            if isinstance(s, dict):
                idx = int(s.get("idx", indexed_count))
                start = float(s.get("s", 0.0))
                end = float(s.get("e", 0.0))
                text = str(s.get("text", "")).strip()
            else:
                idx = getattr(s, "idx", indexed_count)
                start = getattr(s, "s", 0.0)
                end = getattr(s, "e", 0.0)
                text = getattr(s, "text", "").strip()

            if not text:
                continue

            tokens = tokenize(text)
            doc_idx = len(self.documents)
            self.documents.append({
                "video_id": video_id,
                "sentence_idx": idx,
                "start": start,
                "end": end,
                "text": text,
                "tokens": tokens,
            })
            self.doc_lengths.append(len(tokens))

            # Update inverted index and document frequency
            unique_tokens = set(tokens)
            for token in unique_tokens:
                self.inverted_index.setdefault(token, []).append(doc_idx)
                self.doc_freq[token] = self.doc_freq.get(token, 0) + 1

            indexed_count += 1

        if self.doc_lengths:
            self.avg_doc_len = sum(self.doc_lengths) / len(self.doc_lengths)

        return indexed_count

    def index_from_file(self, video_id: str, sentences_json_path: Path | str) -> int:
        """Load and index sentences from a sentences.json file."""
        p = Path(sentences_json_path).resolve()
        if not p.is_file():
            return 0
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return self.index_sentences(video_id, data)
        return 0

    def search(
        self,
        query: str,
        video_id: str | None = None,
        top_k: int = 5,
        target_clip_duration_s: float = 30.0,
    ) -> list[SearchHit]:
        """Execute BM25 search over indexed sentences and return ranked hits."""
        query_tokens = tokenize(query)
        if not query_tokens or not self.documents:
            return []

        n_docs = len(self.documents)
        scores: dict[int, float] = {}
        matched_terms_per_doc: dict[int, set[str]] = {}

        for token in query_tokens:
            if token not in self.inverted_index:
                continue

            df = self.doc_freq[token]
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))

            for doc_idx in self.inverted_index[token]:
                doc = self.documents[doc_idx]
                if video_id and doc["video_id"] != video_id:
                    continue

                # Term frequency in document
                tf = doc["tokens"].count(token)
                doc_len = self.doc_lengths[doc_idx]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (doc_len / (self.avg_doc_len or 1.0)))
                bm25_term = idf * (tf * (self.k1 + 1.0)) / (denom or 1.0)

                scores[doc_idx] = scores.get(doc_idx, 0.0) + bm25_term
                matched_terms_per_doc.setdefault(doc_idx, set()).add(token)

        # Rank documents
        sorted_hits = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

        results: list[SearchHit] = []
        for doc_idx, score in sorted_hits:
            doc = self.documents[doc_idx]
            duration = max(1.0, doc["end"] - doc["start"])
            buffer_s = max(0.0, (target_clip_duration_s - duration) / 2.0)
            clip_start = max(0.0, doc["start"] - buffer_s)
            clip_end = clip_start + target_clip_duration_s

            results.append(
                SearchHit(
                    video_id=doc["video_id"],
                    sentence_idx=doc["sentence_idx"],
                    start_s=round(doc["start"], 2),
                    end_s=round(doc["end"], 2),
                    text=doc["text"],
                    matched_terms=sorted(matched_terms_per_doc.get(doc_idx, set())),
                    score=round(score, 3),
                    clip_start_s=round(clip_start, 2),
                    clip_end_s=round(clip_end, 2),
                )
            )

        return results
