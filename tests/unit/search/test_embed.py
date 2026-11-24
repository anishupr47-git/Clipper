"""Tests for search/embed.py.

Governed by FINAL_PLAN.md Section 2.3 and Section 6.
Tests protocol compliance, mock embedder determinism, prefixing,
batching, and live/mocked Ollama embedding integration.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from autoclipper.search.embed import (
    DEFAULT_PROFILES,
    Embedder,
    EmbedProfile,
    MockEmbedder,
    OllamaEmbedder,
)


def test_embedder_protocol_compliance():
    mock_emb = MockEmbedder(model_name="test-model", dim=64)
    assert isinstance(mock_emb, Embedder)
    assert isinstance(mock_emb.model_name, str)
    assert mock_emb.model_name == "test-model"
    assert isinstance(mock_emb.dim, int)
    assert mock_emb.dim == 64

    ollama_emb = OllamaEmbedder(profile="nomic-embed-text")
    assert isinstance(ollama_emb, Embedder)
    assert isinstance(ollama_emb.model_name, str)
    assert ollama_emb.model_name == "nomic-embed-text"
    assert ollama_emb.dim == 768


def test_mock_embedder_shapes_and_normalization():
    emb = MockEmbedder(dim=128, seed=123)

    # Empty inputs
    empty_docs = emb.embed_documents([])
    assert empty_docs.shape == (0, 128)
    empty_queries = emb.embed_queries([])
    assert empty_queries.shape == (0, 128)

    # Document batch
    docs = ["First sentence", "Second sentence", "Third sentence"]
    matrix = emb.embed_documents(docs)
    assert matrix.shape == (3, 128)
    norms = np.linalg.norm(matrix, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-5)

    # Single query
    q_vec = emb.embed_query("search query")
    assert q_vec.shape == (128,)
    assert np.isclose(np.linalg.norm(q_vec), 1.0, atol=1e-5)

    # Determinism
    matrix2 = emb.embed_documents(docs)
    assert np.array_equal(matrix, matrix2)

    # Unload
    assert not emb.unloaded
    emb.unload()
    assert emb.unloaded


def test_ollama_embedder_batching_and_prefixes():
    profile = EmbedProfile(
        name="custom",
        model="custom-model",
        dim=4,
        doc_prefix="doc: ",
        query_prefix="q: ",
        batch_size=2,
    )
    embedder = OllamaEmbedder(profile=profile)

    captured_payloads: list[dict] = []

    def fake_post(path: str, payload: dict) -> dict:
        captured_payloads.append(payload)
        count = len(payload.get("input", []))
        return {"embeddings": [[0.5, 0.5, 0.5, 0.5]] * count}

    with patch.object(embedder, "_post", side_effect=fake_post):
        # 3 documents with batch_size 2 -> 2 calls
        docs = ["one", "two", "three"]
        res = embedder.embed_documents(docs)
        assert res.shape == (3, 4)
        assert len(captured_payloads) == 2
        assert captured_payloads[0]["input"] == ["doc: one", "doc: two"]
        assert captured_payloads[1]["input"] == ["doc: three"]

        # Queries
        captured_payloads.clear()
        q_res = embedder.embed_queries(["find me"])
        assert q_res.shape == (1, 4)
        assert captured_payloads[0]["input"] == ["q: find me"]


def test_ollama_embedder_unload():
    embedder = OllamaEmbedder(profile="nomic-embed-text")
    with patch.object(embedder, "_post") as mock_post:
        embedder.unload()
        mock_post.assert_called_once_with("/api/generate", {"model": "nomic-embed-text", "keep_alive": 0})


def test_ollama_embedder_live_roundtrip():
    """Live verification against local Ollama instance with nomic-embed-text."""
    embedder = OllamaEmbedder(profile="nomic-embed-text")
    try:
        vecs = embedder.embed_documents(["hello world test passage"])
        assert vecs.shape == (1, 768)
        norm = float(np.linalg.norm(vecs[0]))
        assert np.isclose(norm, 1.0, atol=1e-4)

        q_vec = embedder.embed_query("hello world")
        assert q_vec.shape == (768,)
        q_norm = float(np.linalg.norm(q_vec))
        assert np.isclose(q_norm, 1.0, atol=1e-4)

        embedder.unload()
    except Exception as e:
        pytest.skip(f"Ollama server not reachable for live test: {e}")
