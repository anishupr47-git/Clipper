"""Tests for search/index.py.

Governed by FINAL_PLAN.md Section 2.2 and Section 4.
Verifies chunk hashing, RAM vector loading, atomic directory replacement,
coverage interval calculation, and index validation.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from autoclipper.search.core import Sent
from autoclipper.search.embed import MockEmbedder
from autoclipper.search.index import (
    CURRENT_SCHEMA_VERSION,
    build_search_index,
    compute_coverage,
    hash_chunk_sentences,
    load_search_index,
    validate_index,
)


def _sample_sentences() -> list[Sent]:
    return [
        Sent(0.0, 4.0, "Welcome back to the stream everyone today we play."),
        Sent(4.5, 9.0, "Look at that incredible gameplay moment happening right now."),
        Sent(9.5, 14.0, "He screams and throws the controller in total rage!"),
        Sent(15.0, 20.0, "Chat is spamming laughing emojis all over the place."),
        Sent(25.0, 30.0, "And now we move on to the next round of the tournament."),
    ]


def test_chunk_hashing():
    sents1 = _sample_sentences()
    h1 = hash_chunk_sentences(sents1)
    h2 = hash_chunk_sentences(sents1)
    assert h1 == h2
    assert isinstance(h1, str)
    assert len(h1) == 64

    # Modifying one character changes the hash
    sents_mod = [Sent(0.0, 4.0, "Welcome back to the stream everyone today we win.")] + sents1[1:]
    assert hash_chunk_sentences(sents_mod) != h1


def test_compute_coverage():
    from autoclipper.search.core import Passage

    # Disjoint intervals
    p1 = Passage(0, 0.0, 10.0, "first")
    p2 = Passage(1, 10.5, 20.0, "second (touches p1 within 1s)")
    p3 = Passage(2, 50.0, 60.0, "third (gap)")

    cov = compute_coverage([p1, p2, p3])
    assert len(cov) == 2
    assert cov[0] == (0.0, 20.0)
    assert cov[1] == (50.0, 60.0)


def test_build_and_load_search_index(tmp_path: Path):
    idx_dir = tmp_path / "search_index"
    sents = _sample_sentences()
    embedder = MockEmbedder(model_name="test-embed", dim=32)
    energy = np.linspace(0.1, 1.0, 30, dtype=np.float32)

    # Build
    idx = build_search_index(
        idx_dir,
        sents,
        embedder,
        chunk_id="chunk_0",
        passage_params={"target_words": 15, "overlap": 1},
        energy_series=energy,
    )

    assert idx.num_passages > 0
    assert idx.vectors.shape == (idx.num_passages, 32)
    assert idx.energy is not None
    assert len(idx.energy) == 30

    # Load
    loaded = load_search_index(idx_dir)
    assert loaded.meta.schema_version == CURRENT_SCHEMA_VERSION
    assert loaded.meta.embed_model == "test-embed"
    assert loaded.meta.dim == 32
    assert "chunk_0" in loaded.meta.chunk_hashes
    assert loaded.num_passages == idx.num_passages
    assert loaded.vectors.shape == (idx.num_passages, 32)
    # Vectors must be in RAM (ndarray, NOT np.memmap)
    assert type(loaded.vectors) is np.ndarray
    assert loaded.energy is not None
    assert np.allclose(loaded.energy, energy)


def test_atomic_replacement_on_existing_index(tmp_path: Path):
    idx_dir = tmp_path / "search_index"
    sents = _sample_sentences()
    embedder = MockEmbedder(model_name="test-embed", dim=16)

    # Build first version
    build_search_index(idx_dir, sents[:2], embedder, passage_params={"target_words": 10, "overlap": 1})
    loaded1 = load_search_index(idx_dir)
    passages_count1 = loaded1.num_passages

    # Overwrite atomically with second version
    build_search_index(idx_dir, sents, embedder, passage_params={"target_words": 10, "overlap": 1})
    loaded2 = load_search_index(idx_dir)
    passages_count2 = loaded2.num_passages

    assert passages_count2 > passages_count1


def test_validate_index(tmp_path: Path):
    idx_dir = tmp_path / "search_index"
    sents = _sample_sentences()
    embedder = MockEmbedder(model_name="test-embed", dim=16)

    # Missing directory -> False
    assert not validate_index(idx_dir, "test-embed", 16)

    # Valid build
    build_search_index(
        idx_dir, sents, embedder, passage_params={"target_words": 20, "overlap": 1}
    )
    assert validate_index(idx_dir, "test-embed", 16)
    assert validate_index(
        idx_dir, "test-embed", 16, passage_params={"target_words": 20, "overlap": 1}
    )

    # Wrong model -> False
    assert not validate_index(idx_dir, "other-model", 16)

    # Wrong dim -> False
    assert not validate_index(idx_dir, "test-embed", 32)

    # Wrong passage params -> False
    assert not validate_index(
        idx_dir, "test-embed", 16, passage_params={"target_words": 50, "overlap": 2}
    )
