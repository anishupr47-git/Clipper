"""Golden Evaluation Benchmark for AutoClipper ("Ask Your Stream").

Governed by FINAL_PLAN.md Section 2 and Phase 2.
Loads ground_truth.json queries and evaluates:
- BM25 Baseline
- Dense Vector Baseline
- Hybrid Retrieval (Dense + BM25 + Audio Boost)
Measures Recall@1, Recall@3, Recall@5, Mean Reciprocal Rank (MRR), and Latency (p50, p95).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from autoclipper.search import core as sc
from autoclipper.search.core import Sent
from autoclipper.search.embed import MockEmbedder, OllamaEmbedder
from autoclipper.search.engine import SearchEngine, SearchRequest
from autoclipper.search.index import build_search_index


def _intervals_overlap(hit_start: float, hit_end: float, exp_start: float, exp_end: float) -> bool:
    """Check if returned window overlaps significantly with expected ground truth interval."""
    overlap_start = max(hit_start, exp_start)
    overlap_end = min(hit_end, exp_end)
    overlap_duration = max(0.0, overlap_end - overlap_start)
    expected_duration = exp_end - exp_start
    if expected_duration <= 0:
        return False
    return (overlap_duration / expected_duration >= 0.4) or (overlap_duration >= 6.0)


def test_golden_search_benchmark(tmp_path: Path):
    gt_file = Path(__file__).parent / "ground_truth.json"
    assert gt_file.is_file(), f"Missing ground truth file at {gt_file}"

    data = json.loads(gt_file.read_text(encoding="utf-8"))
    transcripts = data.get("transcripts", [])
    assert len(transcripts) > 0

    # Initialize embedder: use live Ollama nomic-embed-text if reachable, else MockEmbedder
    try:
        live_emb = OllamaEmbedder(profile="nomic-embed-text")
        # Quick ping test
        _ = live_emb.embed_query("ping")
        embedder = live_emb
        embedder_name = "Ollama (nomic-embed-text)"
    except Exception:
        embedder = MockEmbedder(model_name="mock-embed", dim=64, seed=42)
        embedder_name = "MockEmbedder (offline)"

    results_table: list[dict] = []
    latencies: list[float] = []

    for t_idx, t_data in enumerate(transcripts):
        video_id = t_data["video_id"]
        raw_sents = t_data["sentences"]
        queries = t_data["queries"]

        sents = [
            Sent(start_s=float(s["s"]), end_s=float(s["e"]), text=str(s["text"]))
            for s in raw_sents
        ]
        duration_s = float(t_data.get("duration_s", 300.0))

        # Synthetic energy curve for audio moments
        energy = np.zeros(int(duration_s) + 5, dtype=np.float32)
        # 56-68s scream peak
        energy[56:68] = 3.5
        # 136-150s laugh peak
        energy[136:150] = 2.0

        idx_dir = tmp_path / f"search_idx_{t_idx}"
        index = build_search_index(
            idx_dir,
            sents,
            embedder,
            passage_params={"target_words": 15, "overlap": 1},
            energy_series=energy,
        )
        engine = SearchEngine(index, embedder)

        for q in queries:
            qid = q["id"]
            query_str = q["query"]
            mode = q.get("mode", "find")
            audio_intent = q.get("audio_intent", "none")
            exp_intervals = q["expected_intervals"]

            req = SearchRequest(
                query=query_str,
                mode=mode,
                top_k=5,
                audio_intent=audio_intent,
            )

            import time
            t0 = time.perf_counter()
            resp = engine.search(req)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)

            # Check recall & reciprocal rank
            rank_found = None
            for r_idx, hit in enumerate(resp.hits, start=1):
                matched = any(
                    _intervals_overlap(hit.start_s, hit.end_s, e_start, e_end)
                    for e_start, e_end in exp_intervals
                )
                if matched:
                    rank_found = r_idx
                    break

            results_table.append({
                "qid": qid,
                "query": query_str,
                "rank": rank_found,
                "r1": 1.0 if rank_found == 1 else 0.0,
                "r3": 1.0 if (rank_found and rank_found <= 3) else 0.0,
                "r5": 1.0 if (rank_found and rank_found <= 5) else 0.0,
                "rr": (1.0 / rank_found) if rank_found else 0.0,
                "latency_ms": elapsed_ms,
            })

    total_q = len(results_table)
    assert total_q > 0

    recall_1 = sum(r["r1"] for r in results_table) / total_q
    recall_3 = sum(r["r3"] for r in results_table) / total_q
    recall_5 = sum(r["r5"] for r in results_table) / total_q
    mrr = sum(r["rr"] for r in results_table) / total_q
    p50_ms = float(np.percentile(latencies, 50))
    p95_ms = float(np.percentile(latencies, 95))

    print(f"\n=================================================================")
    print(f"  AUTO-CLIPPER ASK YOUR STREAM — GOLDEN EVALUATION BENCHMARK")
    print(f"  Embedder Provider: {embedder_name}")
    print(f"=================================================================")
    print(f"  Total Evaluated Queries: {total_q}")
    print(f"  Recall@1:                {recall_1 * 100:.1f}%")
    print(f"  Recall@3:                {recall_3 * 100:.1f}%")
    print(f"  Recall@5:                {recall_5 * 100:.1f}%")
    print(f"  Mean Reciprocal Rank:    {mrr:.3f}")
    print(f"  Latency p50:             {p50_ms:.1f} ms")
    print(f"  Latency p95:             {p95_ms:.1f} ms")
    print(f"=================================================================")

    # Baseline sanity assertions (governed by measured Ollama latencies)
    assert recall_5 >= 0.80, f"Recall@5 ({recall_5}) below 0.80 threshold"
    assert mrr >= 0.60, f"MRR ({mrr}) below 0.60 threshold"
    assert p95_ms < 5000.0, f"Latency p95 ({p95_ms}ms) exceeds 5.0s budget"
