"""Tests for search/core.py retrieval primitives.

Governed by FINAL_PLAN.md Phase 0.
17 deterministic tests verifying pure retrieval primitives, tokenization,
BM25, dense dot-product, reciprocal rank fusion, elbow cutoff,
window merging, non-maximum suppression, and latency budget.
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from autoclipper.search import core as sc
from autoclipper.search.core import Sent as S


def test_tokenize_english_digits_apostrophes():
    assert sc.tokenize("He didn't RAGE-quit at 3am!") == ["he", "didn't", "rage", "quit", "at", "3am"]


def test_tokenize_keeps_devanagari_words_whole():
    assert sc.tokenize("नमस्ते दुनिया, hello") == ["नमस्ते", "दुनिया", "hello"]


def test_build_passages_covers_every_sentence_and_is_monotonic():
    sents = [S(i * 4, i * 4 + 3.5, "word " * (5 + i % 7)) for i in range(200)]
    ps = sc.build_passages(sents, target_words=40, overlap=1)
    covered = set()
    for p in ps:
        covered.update(i for i, s in enumerate(sents) if s.start_s >= p.start_s and s.end_s <= p.end_s)
    assert covered == set(range(200))
    assert all(a.start_s < b.start_s for a, b in zip(ps, ps[1:]))
    assert [p.idx for p in ps] == list(range(len(ps)))


def test_build_passages_handles_one_huge_sentence_and_empty():
    assert sc.build_passages([]) == []
    ps = sc.build_passages([S(0, 9, "x " * 500), S(9, 12, "short")])
    assert len(ps) >= 1 and ps[0].start_s == 0


# ---- sparse ---------------------------------------------------------------- #
def test_bm25_ranks_the_relevant_doc_first():
    docs = [sc.tokenize(t) for t in [
        "he screams and throws the controller",
        "we talk about the weather today",
        "the car crash was loud and he screams again",
        "chat is asking about the new patch",
    ]]
    bm = sc.BM25(docs)
    order = sc.top_k(bm.scores(sc.tokenize("he screams")), 4)
    assert list(order[:2]) == [0, 2] and order[-1] in (1, 3)


def test_bm25_unknown_terms_score_zero():
    bm = sc.BM25([sc.tokenize("a b c")])
    assert bm.scores(["zzz"]).sum() == 0


# ---- dense ----------------------------------------------------------------- #
def test_top_k_matches_bruteforce_for_many_seeds():
    for seed in range(25):
        rng = np.random.default_rng(seed)
        s = rng.normal(size=500).astype(np.float32)
        k = int(rng.integers(1, 40))
        assert list(sc.top_k(s, k)) == list(np.argsort(-s, kind="stable")[:k])


def test_top_k_edge_cases():
    assert len(sc.top_k(np.array([], dtype=np.float32), 5)) == 0
    assert list(sc.top_k(np.array([1.0, 3.0, 2.0], dtype=np.float32), 10)) == [1, 2, 0]
    assert list(sc.top_k(np.array([1.0, 1.0, 1.0], dtype=np.float32), 2)) == [0, 1]  # ties -> lower index


def test_dense_scores_max_pools_over_query_variants():
    m = sc.l2_normalize(np.eye(3, dtype=np.float32))
    q = sc.l2_normalize(np.array([[1, 0, 0], [0, 1, 0]], dtype=np.float32))
    s = sc.dense_scores(m, q)
    assert np.allclose(s, [1, 1, 0])


# ---- fusion / cutoff ------------------------------------------------------- #
def test_rrf_prefers_items_ranked_well_in_both_lists():
    fused = sc.rrf([[1, 2, 3], [3, 1, 4]])
    order = sorted(fused, key=lambda i: -fused[i])
    assert order[0] == 1 and set(order) == {1, 2, 3, 4}


def test_elbow_finds_the_knee_and_respects_caps():
    scores = [10, 9.8, 9.6, 2.0, 1.9, 1.8, 1.7, 1.6]
    assert 3 <= sc.elbow_cutoff(scores) <= 4
    assert sc.elbow_cutoff(scores, max_keep=2) == 2
    assert sc.elbow_cutoff([5, 5, 5, 5], max_keep=3) == 3          # flat curve: no knee
    assert sc.elbow_cutoff([1.0]) == 1 and sc.elbow_cutoff([]) == 0


# ---- windows --------------------------------------------------------------- #
def _passages():
    return [sc.Passage(i, i * 10.0, i * 10.0 + 8.0, f"p{i}") for i in range(40)]  # 0..398 s


def test_merge_groups_nearby_hits_and_clamps_length():
    ps = _passages()
    w = sc.merge_to_windows(ps, {3: 0.9, 4: 0.5, 5: 0.4, 30: 0.8}, gap_s=12, total_s=400)
    assert len(w) == 2
    assert w[0].passage_ids == (3, 4, 5) and w[1].passage_ids == (30,)
    for x in w:
        assert 20 <= x.end_s - x.start_s <= 60 and 0 <= x.start_s < x.end_s <= 400


def test_merge_clamps_to_stream_edges_and_keeps_min_length():
    ps = _passages()
    first = sc.merge_to_windows(ps, {0: 1.0}, total_s=400)[0]
    last = sc.merge_to_windows(ps, {39: 1.0}, total_s=400)[0]
    assert first.start_s == 0.0 and first.end_s - first.start_s >= 20
    assert last.end_s <= 400.0 and last.end_s - last.start_s >= 20


def test_long_runs_are_centered_on_the_best_passage():
    ps = _passages()
    scores = {i: 0.1 for i in range(5, 25)}
    scores[20] = 1.0
    w = sc.merge_to_windows(ps, scores, gap_s=12, total_s=400)[0]
    assert w.end_s - w.start_s == 60 and w.start_s < 204 < w.end_s


def test_nms_keeps_best_and_drops_close_neighbours():
    a = sc.Window(100, 140, 0.9, (1,))
    b = sc.Window(110, 150, 0.8, (2,))
    c = sc.Window(300, 340, 0.7, (3,))
    kept = sc.nms_windows([c, b, a], min_gap_s=30)
    assert kept == [a, c]
    assert sc.nms_windows([c, b, a], min_gap_s=30, top_k=1) == [a]


# ---- end-to-end with fake embeddings + speed ------------------------------- #
def test_hybrid_pipeline_finds_the_planted_moment():
    rng = np.random.default_rng(7)
    n, d = 3000, 64
    texts = [f"filler talk number {i} about nothing" for i in range(n)]
    texts[1234] = "he screams and rage quits the match"
    ps = [sc.Passage(i, i * 10.0, i * 10.0 + 8.0, t) for i, t in enumerate(texts)]
    emb = rng.normal(size=(n, d)).astype(np.float32)
    target = rng.normal(size=d).astype(np.float32)
    emb[1234] = target + 0.1 * rng.normal(size=d)            # "semantically close" planted vector
    m = sc.l2_normalize(emb)
    q = sc.l2_normalize(target + 0.1 * rng.normal(size=(2, d)))
    dense_rank = sc.top_k(sc.dense_scores(m, q), 20)
    bm = sc.BM25([sc.tokenize(p.text) for p in ps])
    sparse_rank = sc.top_k(bm.scores(sc.tokenize("rage quits")), 20)
    fused = sc.rrf([dense_rank, sparse_rank])
    best = max(fused, key=fused.get)
    assert best == 1234
    wins = sc.nms_windows(sc.merge_to_windows(ps, {i: fused[i] for i in fused}, total_s=n * 10.0), top_k=3)
    assert any(w.start_s <= 12340 <= w.end_s for w in wins)


def test_search_latency_budget_20k_passages():
    rng = np.random.default_rng(1)
    n, d = 20000, 384
    m = sc.l2_normalize(rng.normal(size=(n, d)))
    q = sc.l2_normalize(rng.normal(size=(4, d)))
    docs = [sc.tokenize(" ".join(f"w{int(x)}" for x in rng.integers(0, 3000, size=40))) for _ in range(n)]
    bm = sc.BM25(docs)
    t = time.perf_counter()
    dense = sc.top_k(sc.dense_scores(m, q), 50)
    sparse = sc.top_k(bm.scores(["w1", "w2", "w3"]), 50)
    sc.rrf([dense, sparse])
    ms = (time.perf_counter() - t) * 1000
    print(f"\n    [MEASURED LATENCY] 20k passages x 384 dims, 4 query variants: {ms:.1f} ms")
    assert ms < 500          # generous CI bound
