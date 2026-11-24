"""AutoClipper Semantic Search & Retrieval Package.

Governed by FINAL_PLAN.md (Module A: Ask Your Stream).
"""

from autoclipper.search.core import (
    BM25,
    Passage,
    Sent,
    Window,
    build_passages,
    dense_scores,
    elbow_cutoff,
    l2_normalize,
    merge_to_windows,
    nms_windows,
    rrf,
    top_k,
)
from autoclipper.search.core import tokenize as core_tokenize
from autoclipper.search.legacy import (
    SearchHit,
    TranscriptSearchEngine,
    tokenize,
)

__all__ = [
    "BM25",
    "Passage",
    "Sent",
    "Window",
    "build_passages",
    "dense_scores",
    "elbow_cutoff",
    "l2_normalize",
    "merge_to_windows",
    "nms_windows",
    "rrf",
    "core_tokenize",
    "top_k",
    "SearchHit",
    "TranscriptSearchEngine",
    "tokenize",
]
