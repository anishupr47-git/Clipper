"""AutoClipper Embedder Protocol & Ollama Implementation.

Governed by FINAL_PLAN.md Section 2.3 and Section 6.
Handles local embedding generation via Ollama /api/embed, prefix application per profile,
L2 normalization, batching, backoff retries, and clean VRAM unloading (keep_alive: 0).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Protocol, Sequence, runtime_checkable

import numpy as np

from autoclipper.search.core import l2_normalize
from autoclipper.security.http_client import http_client

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Protocol & Profile Definitions
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class EmbedProfile:
    """Configuration profile for a specific embedding model family."""

    name: str
    model: str
    dim: int
    doc_prefix: str = ""
    query_prefix: str = ""
    batch_size: int = 64


DEFAULT_PROFILES: dict[str, EmbedProfile] = {
    "bge-m3": EmbedProfile(
        name="bge-m3",
        model="bge-m3",
        dim=1024,
        doc_prefix="",
        query_prefix="",
        batch_size=32,
    ),
    "nomic-embed-text": EmbedProfile(
        name="nomic-embed-text",
        model="nomic-embed-text",
        dim=768,
        doc_prefix="search_document: ",
        query_prefix="search_query: ",
        batch_size=64,
    ),
    "mxbai-embed-large": EmbedProfile(
        name="mxbai-embed-large",
        model="mxbai-embed-large",
        dim=1024,
        doc_prefix="",
        query_prefix="Represent this sentence for searching relevant passages: ",
        batch_size=32,
    ),
}


@runtime_checkable
class Embedder(Protocol):
    """Protocol for embedding providers."""

    @property
    def model_name(self) -> str:
        """Name of the underlying embedding model."""
        ...

    @property
    def dim(self) -> int:
        """Vector dimensionality."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """Embed a sequence of passage documents. Returns (N, D) float32 matrix."""
        ...

    def embed_query(self, query: str) -> np.ndarray:
        """Embed a single search query. Returns (D,) float32 vector."""
        ...

    def embed_queries(self, queries: Sequence[str]) -> np.ndarray:
        """Embed multiple query variants. Returns (V, D) float32 matrix."""
        ...

    def unload(self) -> None:
        """Release embedding model weights from GPU VRAM."""
        ...


# --------------------------------------------------------------------------- #
# Ollama Embedding Provider
# --------------------------------------------------------------------------- #
class OllamaEmbedder:
    """Local embedding generator powered by Ollama /api/embed."""

    def __init__(
        self,
        profile: EmbedProfile | str = "nomic-embed-text",
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 60.0,
        max_retries: int = 3,
    ) -> None:
        if isinstance(profile, str):
            if profile not in DEFAULT_PROFILES:
                raise ValueError(
                    f"Unknown profile '{profile}'. Available: {list(DEFAULT_PROFILES.keys())}"
                )
            self.profile = DEFAULT_PROFILES[profile]
        else:
            self.profile = profile

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    @property
    def model_name(self) -> str:
        return self.profile.model

    @property
    def dim(self) -> int:
        return self.profile.dim

    def _post(self, path: str, payload: dict) -> dict:
        url = f"{self.base_url}{path}"

        delay = 0.5
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                status, _, body = http_client.request_local_ollama(
                    "POST",
                    url,
                    json_body=payload,
                    timeout_s=self.timeout,
                )
                if status >= 400:
                    raise RuntimeError(f"Ollama returned HTTP {status}")
                return json.loads(body.decode("utf-8"))
            except Exception as e:
                last_exc = e
                if attempt < self.max_retries:
                    time.sleep(delay)
                    delay *= 2.0
                else:
                    break
        raise RuntimeError(f"Ollama request to {url} failed after {self.max_retries} attempts: {last_exc}")

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """Batch-embeds documents with doc_prefix and L2-normalization."""
        if not texts:
            return np.empty((0, self.dim), dtype=np.float32)

        prefix = self.profile.doc_prefix
        prefixed = [f"{prefix}{t}" for t in texts]

        all_embs: list[list[float]] = []
        batch_size = max(1, self.profile.batch_size)
        for i in range(0, len(prefixed), batch_size):
            batch = prefixed[i : i + batch_size]
            res = self._post("/api/embed", {"model": self.profile.model, "input": batch})
            embeddings = res.get("embeddings", [])
            if len(embeddings) != len(batch):
                raise ValueError(
                    f"Expected {len(batch)} embeddings from Ollama, got {len(embeddings)}"
                )
            all_embs.extend(embeddings)

        arr = np.asarray(all_embs, dtype=np.float32)
        return l2_normalize(arr)

    def embed_queries(self, queries: Sequence[str]) -> np.ndarray:
        """Batch-embeds queries with query_prefix and L2-normalization."""
        if not queries:
            return np.empty((0, self.dim), dtype=np.float32)

        prefix = self.profile.query_prefix
        prefixed = [f"{prefix}{q}" for q in queries]

        all_embs: list[list[float]] = []
        batch_size = max(1, self.profile.batch_size)
        for i in range(0, len(prefixed), batch_size):
            batch = prefixed[i : i + batch_size]
            res = self._post("/api/embed", {"model": self.profile.model, "input": batch})
            embeddings = res.get("embeddings", [])
            if len(embeddings) != len(batch):
                raise ValueError(
                    f"Expected {len(batch)} embeddings from Ollama, got {len(embeddings)}"
                )
            all_embs.extend(embeddings)

        arr = np.asarray(all_embs, dtype=np.float32)
        return l2_normalize(arr)

    def embed_query(self, query: str) -> np.ndarray:
        """Embeds a single query string into a 1D float32 normalized vector."""
        res = self.embed_queries([query])
        return res[0]

    def unload(self) -> None:
        """Sends keep_alive: 0 to unload model weights from GPU memory."""
        try:
            self._post("/api/generate", {"model": self.profile.model, "keep_alive": 0})
            logger.info("Unloaded embedding model '%s' from GPU memory.", self.profile.model)
        except Exception as e:
            logger.warning("Could not unload embedding model '%s': %s", self.profile.model, e)


# --------------------------------------------------------------------------- #
# Deterministic Mock Embedder (for fast offline tests)
# --------------------------------------------------------------------------- #
class MockEmbedder:
    """Mock embedder providing deterministic embeddings for tests without network calls."""

    def __init__(self, model_name: str = "mock-embed", dim: int = 64, seed: int = 42) -> None:
        self._model_name = model_name
        self._dim = dim
        self._seed = seed
        self.unloaded = False

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dim(self) -> int:
        return self._dim

    def _hash_vector(self, text: str) -> np.ndarray:
        import hashlib
        h = hashlib.sha256(f"{self._seed}:{text}".encode("utf-8")).digest()
        # Generate pseudorandom array from hash
        rng = np.random.default_rng(int.from_bytes(h[:8], "little"))
        v = rng.normal(size=self._dim).astype(np.float32)
        return l2_normalize(v)

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, self._dim), dtype=np.float32)
        vecs = [self._hash_vector(t) for t in texts]
        return np.asarray(vecs, dtype=np.float32)

    def embed_queries(self, queries: Sequence[str]) -> np.ndarray:
        if not queries:
            return np.empty((0, self._dim), dtype=np.float32)
        vecs = [self._hash_vector(q) for q in queries]
        return np.asarray(vecs, dtype=np.float32)

    def embed_query(self, query: str) -> np.ndarray:
        return self.embed_queries([query])[0]

    def unload(self) -> None:
        self.unloaded = True
