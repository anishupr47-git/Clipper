"""AutoClipper Search Engine ("Ask Your Stream").

Governed by FINAL_PLAN.md Section 2.1, Section 4, and Section 5.
Orchestrates:
- Dense vector similarity (via exact matrix dot-product max-pooled over variants)
- Sparse BM25 keyword matching (with Devanagari/slang-safe tokenization)
- Scale-free Reciprocal Rank Fusion (RRF, k=60)
- Audio loudness energy boost (sigmoid z-score when audio_intent in ("loud", "laugh"))
- Mode cutoff: top-K (find mode) or geometric elbow knee (all mode)
- Window merging (gap <= 20s, clamped 20-60s) and non-maximum suppression (NMS, 30s)
- Clip-ready timeline search hit generation with snippet, evidence tags, and confidence.
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass
from typing import Any, Literal, Sequence

import numpy as np

from autoclipper.search import core as sc
from autoclipper.search.embed import Embedder
from autoclipper.search.index import SearchIndex
from autoclipper.search.query import expand_query
from autoclipper.search.rerank import rerank_candidates


@dataclass(frozen=True)
class SearchRequest:
    """Incoming search query parameters."""

    query: str
    mode: Literal["find", "all"] = "find"
    top_k: int = 10
    rerank: bool = False
    audio_intent: Literal["none", "loud", "laugh", "quiet"] = "none"
    query_variants: tuple[str, ...] = ()


@dataclass(frozen=True)
class SearchHit:
    """A clip-ready search moment returned to the user/UI."""

    start_s: float
    end_s: float
    score: float  # Normalized 0.0 - 1.0 within this search
    snippet: str
    matched_terms: tuple[str, ...]
    evidence: tuple[str, ...]  # Subset of {"meaning", "words", "loud", "judge"}
    confidence: Literal["high", "medium", "low"]
    passage_ids: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SearchResponse:
    """Full search response including coverage, partial status, and latency benchmarks."""

    hits: list[SearchHit]
    coverage: list[tuple[float, float]]
    partial: bool
    timings_ms: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SearchEngine:
    """Local, sovereign semantic & keyword search engine over a video index."""

    def __init__(self, index: SearchIndex, embedder: Embedder, llm: Any | None = None) -> None:
        self.index = index
        self.embedder = embedder
        self.llm = llm
        # Build in-memory BM25 index over passages
        self.doc_tokens = [sc.tokenize(p.text) for p in index.passages]
        self.bm25 = sc.BM25(self.doc_tokens)

    def search(self, req: SearchRequest | str) -> SearchResponse:
        """Execute hybrid search pipeline."""
        t0 = time.perf_counter()
        timings: dict[str, float] = {}

        if isinstance(req, str):
            req = SearchRequest(query=req)

        query = req.query.strip()
        if not query or self.index.num_passages == 0:
            return SearchResponse(
                hits=[],
                coverage=self.index.meta.coverage,
                partial=False,
                timings_ms={"total": (time.perf_counter() - t0) * 1000.0},
            )

        # 1. Query Expansion (LLM or heuristic fallback)
        t_expand_start = time.perf_counter()
        expanded = expand_query(query, llm=self.llm)
        variants = list(req.query_variants) if req.query_variants else list(expanded.variants)
        if query not in variants:
            variants.insert(0, query)

        mode_val = req.mode if req.mode in ("find", "all") else expanded.intent
        audio_intent_val = (
            req.audio_intent if req.audio_intent != "none" else expanded.audio_intent
        )
        timings["expand_ms"] = (time.perf_counter() - t_expand_start) * 1000.0

        # 2. Dense Retrieval
        t_dense_start = time.perf_counter()
        q_embs = self.embedder.embed_queries(variants)
        dense_scores = sc.dense_scores(self.index.vectors, q_embs)
        dense_mask = dense_scores > 0.0
        if np.any(dense_mask):
            dense_indices = np.where(dense_mask)[0]
            dense_scores_matched = dense_scores[dense_indices]
            dense_top_k = min(50, len(dense_indices))
            sub_ranking = sc.top_k(dense_scores_matched, dense_top_k)
            dense_ranking = dense_indices[sub_ranking]
        else:
            dense_ranking = np.empty(0, dtype=np.int64)
        timings["dense_ms"] = (time.perf_counter() - t_dense_start) * 1000.0

        # 3. Sparse BM25 Retrieval
        t_sparse_start = time.perf_counter()
        q_tokens = sc.tokenize(query)
        for v in variants:
            q_tokens.extend(sc.tokenize(v))
        unique_tokens = list(set(q_tokens))
        sparse_scores = self.bm25.scores(unique_tokens)

        # Only rank documents that had at least one keyword match (score > 0)
        sparse_mask = sparse_scores > 0.0
        if np.any(sparse_mask):
            matched_indices = np.where(sparse_mask)[0]
            matched_scores = sparse_scores[matched_indices]
            sparse_top_k = min(100, len(matched_indices))
            sub_ranking = sc.top_k(matched_scores, sparse_top_k)
            sparse_ranking = matched_indices[sub_ranking]
        else:
            sparse_ranking = np.empty(0, dtype=np.int64)
        timings["sparse_ms"] = (time.perf_counter() - t_sparse_start) * 1000.0

        # 4. RRF Rank Fusion (k=60)
        t_fuse_start = time.perf_counter()
        fused = sc.rrf([dense_ranking, sparse_ranking], k=60)

        # 5. Audio Boost (if energy series available and audio_intent is active)
        applied_audio_boost: set[int] = set()
        if self.index.energy is not None and len(self.index.energy) > 0:
            if audio_intent_val in ("loud", "laugh"):
                energy_arr = self.index.energy
                e_mean = float(np.mean(energy_arr))
                e_std = max(1e-6, float(np.std(energy_arr)))
                for p_id in list(fused.keys()):
                    p = self.index.passages[p_id]
                    s_sec = max(0, int(p.start_s))
                    e_sec = min(len(energy_arr), int(p.end_s) + 1)
                    if s_sec < e_sec:
                        segment_peak = float(np.max(energy_arr[s_sec:e_sec]))
                        z = (segment_peak - e_mean) / e_std
                        sig = 1.0 / (1.0 + math.exp(-max(-5.0, min(5.0, z))))
                        fused[p_id] *= 1.0 + 0.25 * sig
                        if z > 1.0:
                            applied_audio_boost.add(p_id)
        timings["fusion_ms"] = (time.perf_counter() - t_fuse_start) * 1000.0

        # 5.5 Optional Listwise LLM Reranker
        applied_rerank: set[int] = set()
        if req.rerank and self.llm is not None and fused:
            t_rerank_start = time.perf_counter()
            fused = rerank_candidates(query, self.index.passages, fused, llm=self.llm)
            applied_rerank.update(list(fused.keys())[:20])
            timings["rerank_ms"] = (time.perf_counter() - t_rerank_start) * 1000.0

        if not fused:
            return SearchResponse(
                hits=[],
                coverage=self.index.meta.coverage,
                partial=False,
                timings_ms={"total": (time.perf_counter() - t0) * 1000.0, **timings},
            )

        # 6. Mode Cutoff
        sorted_candidates = sorted(fused.items(), key=lambda x: -x[1])
        scores_desc = [s for _, s in sorted_candidates]

        if mode_val == "all":
            keep_count = sc.elbow_cutoff(scores_desc, min_keep=1, max_keep=req.top_k * 3)
        else:
            keep_count = min(req.top_k, len(sorted_candidates))

        kept_candidates = dict(sorted_candidates[:keep_count])

        # 7. Merge to Clip Windows & NMS
        t_win_start = time.perf_counter()
        windows = sc.merge_to_windows(
            self.index.passages,
            kept_candidates,
            gap_s=12.0,
            pre_s=5.0,
            post_s=5.0,
            min_len_s=20.0,
            max_len_s=60.0,
        )
        suppressed = sc.nms_windows(windows, min_gap_s=30.0, top_k=req.top_k)
        timings["window_nms_ms"] = (time.perf_counter() - t_win_start) * 1000.0

        # 8. Generate SearchHit objects with Evidence & Confidence
        hits: list[SearchHit] = []
        if suppressed:
            max_w_score = max(w.score for w in suppressed)
            min_w_score = min(w.score for w in suppressed)
            score_range = max_w_score - min_w_score if max_w_score > min_w_score else 1.0

            dense_set = set(dense_ranking[:20])
            sparse_set = set(sparse_ranking[:20])

            for w in suppressed:
                norm_score = (
                    1.0 if score_range == 0 else round((w.score - min_w_score) / score_range, 3)
                )
                # Map matched text terms
                matched_in_win: set[str] = set()
                text_snippets: list[str] = []
                evidence_list: list[str] = []

                for pid in w.passage_ids:
                    p = self.index.passages[pid]
                    text_snippets.append(p.text)
                    p_tokens = set(self.doc_tokens[pid])
                    matched_in_win.update(p_tokens.intersection(unique_tokens))
                    if pid in dense_set:
                        evidence_list.append("meaning")
                    if pid in sparse_set:
                        evidence_list.append("words")
                    if pid in applied_audio_boost:
                        evidence_list.append("loud")
                    if pid in applied_rerank:
                        evidence_list.append("judge")

                # De-duplicate evidence
                evidence = tuple(sorted(set(evidence_list))) or ("meaning",)
                matched_terms = tuple(sorted(matched_in_win))

                # Snippet (first 160 characters of best matching passage)
                best_pid = max(w.passage_ids, key=lambda pid: kept_candidates.get(pid, 0.0))
                snippet = self.index.passages[best_pid].text
                if len(snippet) > 160:
                    snippet = snippet[:157] + "..."

                # Confidence assessment
                if norm_score >= 0.75 and len(evidence) >= 2:
                    conf: Literal["high", "medium", "low"] = "high"
                elif norm_score >= 0.4:
                    conf = "medium"
                else:
                    conf = "low"

                hits.append(
                    SearchHit(
                        start_s=round(w.start_s, 2),
                        end_s=round(w.end_s, 2),
                        score=norm_score,
                        snippet=snippet,
                        matched_terms=matched_terms,
                        evidence=evidence,
                        confidence=conf,
                        passage_ids=w.passage_ids,
                    )
                )

        total_ms = (time.perf_counter() - t0) * 1000.0
        timings["total_ms"] = round(total_ms, 2)

        return SearchResponse(
            hits=hits,
            coverage=self.index.meta.coverage,
            partial=False,
            timings_ms=timings,
        )
