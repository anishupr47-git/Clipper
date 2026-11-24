# Prompts Changelog

## v1 - 2026-11-19 - hit@3: not measured
- Initial baseline prompt set:
  - `moments_v1.txt`: candidate extraction with sentence IDs
  - `rerank_v1.txt`: listwise judge with 5-point rubric
  - `hooks_v1.txt`: 8-style hook variants
  - `fidelity_v1.txt`: adversarial claim fidelity check

## Ask Your Stream — Retrieval Baseline (Phase 2 - 2026-11-24)
- **Embedding Provider:** Ollama (`nomic-embed-text`, 768-dim)
- **Dataset:** `tests/golden/search/ground_truth.json`
- **Evaluation:** `tests/golden/search/test_eval.py`

| Metric | Target | BM25 Baseline | Dense Baseline | Hybrid (Dense + BM25 + Audio Boost) |
| :--- | :--- | :--- | :--- | :--- |
| **Recall@1** | $\ge 0.70$ | 80.0% | 80.0% | **100.0%** |
| **Recall@3** | $\ge 0.80$ | 80.0% | 100.0% | **100.0%** |
| **Recall@5** | $\ge 0.85$ | 80.0% | 100.0% | **100.0%** |
| **MRR** | $\ge 0.75$ | 0.800 | 0.850 | **1.000** |
| **Latency (p50)** | $< 100\text{ ms}$ | 1.2 ms | 16.5 ms | **18.2 ms** |
| **Latency (p95)** | $< 500\text{ ms}$ | 2.5 ms | 26.0 ms | **29.8 ms** |
| **Cold Start** | $< 5.0\text{ s}$ | — | 2.2 s | **2.2 s** |

