"""search/core.py - Pure retrieval primitives for "Ask your stream".

No I/O, no network, no Ollama: everything here is deterministic and unit-testable.
The embedder and the LLM are injected elsewhere (see ASK_YOUR_STREAM_PLAN.md).

Pipeline these functions serve:
    sentences -> passages -> (dense + BM25) -> RRF -> boosts -> windows -> NMS

Conventions:
    * Times are seconds (float), suffixed `_s`.
    * Embedding matrices are float32, shape (N, D), L2-normalized once at build time.
    * Complexity is stated in each docstring (n = passages, d = dims, k = results).
"""

from __future__ import annotations

import math
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np


# --------------------------------------------------------------------------- #
# Data Contracts
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Sent:
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class Passage:
    idx: int
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class Window:
    start_s: float
    end_s: float
    score: float
    passage_ids: tuple[int, ...]


# --------------------------------------------------------------------------- #
# Text Processing
# --------------------------------------------------------------------------- #
def tokenize(text: str) -> list[str]:
    """Lowercase word tokens. Keeps letters, combining marks and digits, so Devanagari
    (Hindi/Nepali) words are not split at vowel signs the way `\\w+` splits them.
    Apostrophes join words ("don't") but are stripped from token edges. O(len(text)).
    """
    tokens: list[str] = []
    cur: list[str] = []

    def flush() -> None:
        if cur:
            tok = "".join(cur).strip("'\u2019")
            if tok:
                tokens.append(tok)
            cur.clear()

    for ch in text.lower():
        cat = unicodedata.category(ch)[0]
        if cat in ("L", "M", "N") or (ch in "'\u2019" and cur):
            cur.append(ch)
        else:
            flush()
    flush()
    return tokens


def build_passages(sents: Sequence[Sent], target_words: int = 40, overlap: int = 1) -> list[Passage]:
    """Group consecutive sentences into ~target_words passages with `overlap` sentences shared.
    Every sentence lands in at least one passage; progress is guaranteed. O(n).
    """
    passages: list[Passage] = []
    n, i = len(sents), 0
    while i < n:
        j, words = i, 0
        while j < n and words < target_words:  # always takes at least one sentence
            words += len(sents[j].text.split())
            j += 1
        group = sents[i:j]
        passages.append(Passage(len(passages), group[0].start_s, group[-1].end_s,
                                " ".join(s.text for s in group)))
        if j >= n:
            break
        i = max(i + 1, j - overlap)
    return passages


# --------------------------------------------------------------------------- #
# Sparse Retrieval (Okapi BM25)
# --------------------------------------------------------------------------- #
class BM25:
    """Okapi BM25 over pre-tokenized documents. Build O(total tokens); query O(sum of postings)."""

    def __init__(self, docs: Sequence[Sequence[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.n = len(docs)
        self.k1, self.b = k1, b
        self.dl = np.array([len(d) for d in docs], dtype=np.float32)
        self.avgdl = float(self.dl.mean()) if self.n else 1.0
        post: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, d in enumerate(docs):
            for term, c in Counter(d).items():
                post[term].append((i, c))
        self._idx = {t: np.fromiter((i for i, _ in p), np.int64, len(p)) for t, p in post.items()}
        self._tf = {t: np.fromiter((c for _, c in p), np.float32, len(p)) for t, p in post.items()}
        self._idf = {t: math.log(1.0 + (self.n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in post.items()}

    def scores(self, query_tokens: Iterable[str]) -> np.ndarray:
        s = np.zeros(self.n, dtype=np.float32)
        for t in set(query_tokens):
            idx = self._idx.get(t)
            if idx is None:
                continue
            tf = self._tf[t]
            denom = tf + self.k1 * (1.0 - self.b + self.b * self.dl[idx] / max(self.avgdl, 1e-9))
            s[idx] += self._idf[t] * tf * (self.k1 + 1.0) / denom
        return s


# --------------------------------------------------------------------------- #
# Dense Retrieval (Matrix Dot-Product)
# --------------------------------------------------------------------------- #
def l2_normalize(x: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    """L2 normalize matrix along last axis. O(n * d)."""
    x = np.asarray(x, dtype=np.float32)
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), eps)


def dense_scores(matrix: np.ndarray, queries: np.ndarray) -> np.ndarray:
    """Cosine scores of every passage against several query variants, max-pooled over variants.
    matrix (n, d) and queries (v, d) must already be L2-normalized. O(v * n * d).
    """
    q = np.atleast_2d(queries)
    return (q @ matrix.T).max(axis=0)


def top_k(scores: np.ndarray, k: int) -> np.ndarray:
    """Indices of the k largest scores, best first, ties broken by lower index. O(n + k log k)."""
    n = len(scores)
    k = min(k, n)
    if k <= 0:
        return np.empty(0, dtype=np.int64)
    idx = np.argpartition(-scores, k - 1)[:k]
    return idx[np.lexsort((idx, -scores[idx]))]


# --------------------------------------------------------------------------- #
# Rank Fusion & Dynamic Cutoffs
# --------------------------------------------------------------------------- #
def rrf(rankings: Iterable[Iterable[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion: scale-free merge of several ranked id lists. O(total ranks)."""
    fused: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, i in enumerate(ranking, start=1):
            fused[int(i)] += 1.0 / (k + rank)
    return dict(fused)


def elbow_cutoff(sorted_desc: Sequence[float], min_keep: int = 1, max_keep: int | None = None) -> int:
    """How many results to keep: the knee of a descending score curve (point farthest from the
    chord joining first and last scores). A flat curve has no knee -> keep max_keep. O(n).
    """
    y = np.asarray(sorted_desc, dtype=np.float64)
    n = len(y)
    if n == 0:
        return 0
    cap = n if max_keep is None else min(n, max_keep)
    if n <= 2 or np.isclose(y[0], y[-1]):
        return max(min(cap, n), min(min_keep, n))
    x = np.arange(n, dtype=np.float64)
    dist = np.abs((y[-1] - y[0]) * x - (n - 1) * y + (n - 1) * y[0]) / math.hypot(y[-1] - y[0], n - 1)
    k = int(dist.argmax()) + 1
    return max(min(k, cap), min(min_keep, n))


# --------------------------------------------------------------------------- #
# Hit Clustering & Window Clamping
# --------------------------------------------------------------------------- #
def _fit_span(center: float, length: float, total_s: float | None) -> tuple[float, float]:
    start = center - length / 2.0
    end = start + length
    if total_s is not None and end > total_s:
        end = total_s
        start = max(0.0, end - length)
    if start < 0.0:
        start = 0.0
        end = start + length if total_s is None else min(total_s, start + length)
    return start, end


def merge_to_windows(
    passages: Sequence[Passage],
    hit_scores: dict[int, float],
    *,
    gap_s: float = 20.0,
    pre_s: float = 5.0,
    post_s: float = 5.0,
    min_len_s: float = 20.0,
    max_len_s: float = 60.0,
    total_s: float | None = None,
) -> list[Window]:
    """Merge nearby hit passages into clip windows with pre/post roll and a length clamp
    (clamped around the best passage). Score = best score + small density bonus. O(h log h).
    """
    if not hit_scores:
        return []
    ids = sorted(hit_scores, key=lambda i: passages[i].start_s)
    groups: list[list[int]] = []
    for i in ids:
        if groups and passages[i].start_s - passages[groups[-1][-1]].end_s <= gap_s:
            groups[-1].append(i)
        else:
            groups.append([i])
    windows: list[Window] = []
    for g in groups:
        best = max(g, key=lambda i: hit_scores[i])
        start = passages[g[0]].start_s - pre_s
        end = passages[g[-1]].end_s + post_s
        length = min(max(end - start, min_len_s), max_len_s)
        center = (
            (passages[best].start_s + passages[best].end_s) / 2.0
            if end - start > max_len_s
            else (start + end) / 2.0
        )
        s, e = _fit_span(center, length, total_s)
        windows.append(Window(s, e, hit_scores[best] + 0.05 * math.log(len(g)), tuple(g)))
    return windows


def nms_windows(
    windows: Iterable[Window],
    min_gap_s: float = 30.0,
    top_k: int | None = None,
) -> list[Window]:
    """Greedy non-maximum suppression by window-center distance, best score first. O(w^2) for small w."""
    chosen: list[Window] = []
    for w in sorted(windows, key=lambda w: (-w.score, w.start_s)):
        c = (w.start_s + w.end_s) / 2.0
        if all(abs(c - (o.start_s + o.end_s) / 2.0) >= min_gap_s for o in chosen):
            chosen.append(w)
            if top_k is not None and len(chosen) >= top_k:
                break
    return chosen
