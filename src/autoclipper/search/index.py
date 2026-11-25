"""Search Index Management for AutoClipper ("Ask Your Stream").

Governed by FINAL_PLAN.md Section 2.2 and Section 4.
Handles:
- Chunk-level transcript hashing (chunk_hashes: dict[str, str])
- Windows RAM vector loading (no mmap_mode="r" to prevent OS file lock on os.replace)
- Atomic directory replacement via temporary staging directories
- Passages JSONL persistence, coverage interval calculation, and optional energy series
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from autoclipper.search.core import Passage, Sent, build_passages
from autoclipper.search.embed import Embedder

logger = logging.getLogger(__name__)

CURRENT_SCHEMA_VERSION = 1


@dataclass
class IndexMeta:
    """Metadata recorded with every search index on disk."""

    schema_version: int = CURRENT_SCHEMA_VERSION
    embed_model: str = ""
    dim: int = 0
    profile: str = ""
    chunk_hashes: dict[str, str] = field(default_factory=dict)
    passage_params: dict[str, Any] = field(
        default_factory=lambda: {"target_words": 40, "overlap": 1}
    )
    coverage: list[tuple[float, float]] = field(default_factory=list)
    num_passages: int = 0
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IndexMeta:
        cov: list[tuple[float, float]] = [
            (float(c[0]), float(c[1]))
            for c in data.get("coverage", [])
            if isinstance(c, (list, tuple)) and len(c) >= 2
        ]
        return cls(
            schema_version=int(data.get("schema_version", CURRENT_SCHEMA_VERSION)),
            embed_model=str(data.get("embed_model", "")),
            dim=int(data.get("dim", 0)),
            profile=str(data.get("profile", "")),
            chunk_hashes=dict(data.get("chunk_hashes", {})),
            passage_params=dict(data.get("passage_params", {"target_words": 40, "overlap": 1})),
            coverage=cov,
            num_passages=int(data.get("num_passages", 0)),
            created_at=str(data.get("created_at", "")),
        )


@dataclass
class SearchIndex:
    """In-memory representation of an on-disk search index."""

    index_dir: Path
    meta: IndexMeta
    passages: list[Passage]
    vectors: np.ndarray  # shape (N, D) in RAM
    energy: np.ndarray | None = None  # shape (T,) or None

    @property
    def num_passages(self) -> int:
        return len(self.passages)

    @property
    def dim(self) -> int:
        return self.meta.dim


def hash_chunk_sentences(sents: Sequence[Sent]) -> str:
    """Compute deterministic SHA-256 hash for a sequence of sentences."""
    h = hashlib.sha256()
    for s in sents:
        chunk_repr = f"{s.start_s:.3f}:{s.end_s:.3f}:{s.text}\n"
        h.update(chunk_repr.encode("utf-8"))
    return h.hexdigest()


def compute_coverage(passages: Sequence[Passage]) -> list[tuple[float, float]]:
    """Compute merged [start_s, end_s] coverage intervals from passages."""
    if not passages:
        return []

    sorted_p = sorted(passages, key=lambda p: p.start_s)
    intervals: list[tuple[float, float]] = []
    cur_start = sorted_p[0].start_s
    cur_end = sorted_p[0].end_s

    for p in sorted_p[1:]:
        if p.start_s <= cur_end + 1.0:  # Allow 1s boundary tolerance
            cur_end = max(cur_end, p.end_s)
        else:
            intervals.append((round(cur_start, 2), round(cur_end, 2)))
            cur_start = p.start_s
            cur_end = p.end_s
    intervals.append((round(cur_start, 2), round(cur_end, 2)))
    return intervals


def validate_index(
    index_dir: Path | str,
    expected_model: str,
    expected_dim: int,
    passage_params: dict[str, Any] | None = None,
) -> bool:
    """Check if an existing search index directory matches expected model, dim, and schema."""
    idx_path = Path(index_dir)
    meta_path = idx_path / "meta.json"
    passages_path = idx_path / "passages.jsonl"
    vectors_path = idx_path / "vectors.npy"

    if not (meta_path.is_file() and passages_path.is_file() and vectors_path.is_file()):
        return False

    try:
        meta_data = json.loads(meta_path.read_text(encoding="utf-8"))
        if int(meta_data.get("schema_version", 0)) != CURRENT_SCHEMA_VERSION:
            return False
        if meta_data.get("embed_model") != expected_model:
            return False
        if int(meta_data.get("dim", 0)) != expected_dim:
            return False

        if passage_params is not None:
            curr_params = meta_data.get("passage_params", {})
            if curr_params != passage_params:
                return False

        return True
    except Exception as e:
        logger.warning("Index validation failed for %s: %s", idx_path, e)
        return False


def load_search_index(index_dir: Path | str) -> SearchIndex:
    """Load search index into RAM.

    INVARIANT: vectors.npy is loaded directly into RAM (NO mmap_mode="r") to
    prevent OS kernel file locks from breaking atomic directory swaps on Windows.
    """
    idx_path = Path(index_dir)
    meta_path = idx_path / "meta.json"
    passages_path = idx_path / "passages.jsonl"
    vectors_path = idx_path / "vectors.npy"
    energy_path = idx_path / "energy.npy"

    if not (meta_path.is_file() and passages_path.is_file() and vectors_path.is_file()):
        raise FileNotFoundError(f"Incomplete search index at {idx_path}")

    meta = IndexMeta.from_dict(json.loads(meta_path.read_text(encoding="utf-8")))

    passages: list[Passage] = []
    with passages_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            passages.append(
                Passage(
                    idx=int(item["idx"]),
                    start_s=float(item["start_s"]),
                    end_s=float(item["end_s"]),
                    text=str(item["text"]),
                )
            )

    # Invariant: Load into RAM directly (allow_pickle=False prevents RCE on untrusted .npy)
    vectors = np.load(vectors_path, allow_pickle=False)
    if vectors.shape[0] != len(passages):
        raise ValueError(
            f"Passage count ({len(passages)}) does not match vector count ({vectors.shape[0]})"
        )
    if vectors.shape[1] != meta.dim:
        raise ValueError(f"Vector dim ({vectors.shape[1]}) does not match meta dim ({meta.dim})")

    energy: np.ndarray | None = None
    if energy_path.is_file():
        energy = np.load(energy_path, allow_pickle=False)

    return SearchIndex(
        index_dir=idx_path,
        meta=meta,
        passages=passages,
        vectors=vectors,
        energy=energy,
    )


def build_search_index(
    index_dir: Path | str,
    sentences: Sequence[Sent],
    embedder: Embedder,
    *,
    chunk_id: str = "chunk_0",
    passage_params: dict[str, Any] | None = None,
    energy_series: np.ndarray | None = None,
) -> SearchIndex:
    """Build an on-disk search index atomically using a temporary staging directory."""
    target_dir = Path(index_dir)
    params = passage_params or {"target_words": 40, "overlap": 1}

    # Segment sentences into passages
    passages = build_passages(
        sentences,
        target_words=int(params.get("target_words", 40)),
        overlap=int(params.get("overlap", 1)),
    )

    # Embed passages via embedder
    texts = [p.text for p in passages]
    vectors = embedder.embed_documents(texts)

    # Chunk hash
    c_hash = hash_chunk_sentences(sentences)
    chunk_hashes = {chunk_id: c_hash}
    coverage = compute_coverage(passages)

    meta = IndexMeta(
        schema_version=CURRENT_SCHEMA_VERSION,
        embed_model=embedder.model_name,
        dim=embedder.dim,
        profile=embedder.model_name,
        chunk_hashes=chunk_hashes,
        passage_params=params,
        coverage=coverage,
        num_passages=len(passages),
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )

    # Atomic write to temporary staging directory
    staging_dir = target_dir.parent / f"{target_dir.name}.staging_{uuid.uuid4().hex[:8]}"
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1. meta.json
        (staging_dir / "meta.json").write_text(
            json.dumps(meta.to_dict(), indent=2), encoding="utf-8"
        )

        # 2. passages.jsonl
        with (staging_dir / "passages.jsonl").open("w", encoding="utf-8") as f:
            for p in passages:
                line = json.dumps(
                    {"idx": p.idx, "start_s": p.start_s, "end_s": p.end_s, "text": p.text}
                )
                f.write(f"{line}\n")

        # 3. vectors.npy
        np.save(staging_dir / "vectors.npy", vectors)

        # 4. energy.npy (optional)
        if energy_series is not None:
            np.save(staging_dir / "energy.npy", np.asarray(energy_series, dtype=np.float32))

        # Atomic directory swap
        if target_dir.exists():
            backup_dir = target_dir.parent / f"{target_dir.name}.bak_{uuid.uuid4().hex[:8]}"
            try:
                # Rename target to backup, staging to target
                target_dir.rename(backup_dir)
                staging_dir.rename(target_dir)
                shutil.rmtree(backup_dir, ignore_errors=True)
            except Exception:
                # On Windows rename conflicts, fallback to copy/replace
                if backup_dir.exists() and not target_dir.exists():
                    backup_dir.rename(target_dir)
                shutil.rmtree(target_dir, ignore_errors=True)
                staging_dir.rename(target_dir)
        else:
            staging_dir.rename(target_dir)

    except Exception as e:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise RuntimeError(f"Failed to build atomic search index at {target_dir}: {e}") from e

    return SearchIndex(
        index_dir=target_dir,
        meta=meta,
        passages=passages,
        vectors=vectors,
        energy=energy_series,
    )
