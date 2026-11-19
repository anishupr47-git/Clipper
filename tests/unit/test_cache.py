"""Unit tests for autoclipper.cache module.

Catalogued in TESTS.md §2.7 (cases 74-80).
"""

import json
from pathlib import Path
import pytest
from autoclipper.cache import compute_cache_key, get_cache, set_cache


def test_cache_key_deterministic():
    key1 = compute_cache_key(
        stage_name="candidates",
        stage_version="1.0",
        schema_version="1",
        upstream_keys=["keyA", "keyB"],
        config_subset={"min_dur": 25.0, "max_dur": 40.0, "top_n": 3},
    )
    # Different order of dict keys and upstream list
    key2 = compute_cache_key(
        stage_name="candidates",
        stage_version="1.0",
        schema_version="1",
        upstream_keys=["keyB", "keyA"],
        config_subset={"top_n": 3, "max_dur": 40.0, "min_dur": 25.0},
    )
    assert key1 == key2
    assert len(key1) == 64  # SHA-256 hex string


def test_cache_key_schema_invalidation():
    key1 = compute_cache_key(
        stage_name="candidates",
        stage_version="1.0",
        schema_version="1",
        upstream_keys=[],
        config_subset={},
    )
    key2 = compute_cache_key(
        stage_name="candidates",
        stage_version="1.0",
        schema_version="2",
        upstream_keys=[],
        config_subset={},
    )
    assert key1 != key2


def test_cache_key_prompt_invalidation():
    key1 = compute_cache_key(
        stage_name="candidates",
        stage_version="1.0",
        schema_version="1",
        upstream_keys=["ingest_key"],
        config_subset={"PROMPT_VERSION": "v1"},
    )
    key2 = compute_cache_key(
        stage_name="candidates",
        stage_version="1.0",
        schema_version="1",
        upstream_keys=["ingest_key"],
        config_subset={"PROMPT_VERSION": "v2"},
    )
    assert key1 != key2


def test_cache_hit_valid_artifacts(tmp_path: Path):
    work_dir = tmp_path / "work" / "test_vid"
    work_dir.mkdir(parents=True)
    art_file = work_dir / "cut_0.mp4"
    art_file.write_bytes(b"dummy video content")

    cache_key = "abc123key"
    data = {"clips": [0], "status": "ok"}
    set_cache(work_dir, "cut", cache_key, data, artifacts=[art_file])

    cached = get_cache(work_dir, "cut", cache_key, required_artifacts=[art_file])
    assert cached == data


def test_cache_miss_missing_artifact(tmp_path: Path):
    work_dir = tmp_path / "work" / "test_vid"
    work_dir.mkdir(parents=True)
    art_file = work_dir / "cut_0.mp4"
    art_file.write_bytes(b"dummy video content")

    cache_key = "abc123key"
    data = {"clips": [0]}
    set_cache(work_dir, "cut", cache_key, data, artifacts=[art_file])

    # Delete the artifact
    art_file.unlink()

    cached = get_cache(work_dir, "cut", cache_key, required_artifacts=[art_file])
    assert cached is None


def test_cache_set_atomic_replace(tmp_path: Path):
    work_dir = tmp_path / "work" / "test_vid"
    work_dir.mkdir(parents=True)

    cache_key = "initial_key"
    set_cache(work_dir, "stage", cache_key, {"v": 1})

    # Overwrite with new version
    set_cache(work_dir, "stage", "updated_key", {"v": 2})

    cached = get_cache(work_dir, "stage", "updated_key")
    assert cached == {"v": 2}


def test_cache_no_pickle_used(tmp_path: Path):
    work_dir = tmp_path / "work" / "test_vid"
    work_dir.mkdir(parents=True)

    cache_key = "test_key"
    set_cache(work_dir, "stage", cache_key, {"nested": [1, 2, 3]})

    raw_path = work_dir / "stage.json"
    assert raw_path.is_file()

    # Must be valid UTF-8 JSON and parseable with json.loads
    content = raw_path.read_text(encoding="utf-8")
    loaded = json.loads(content)
    assert loaded["cache_key"] == cache_key
    assert loaded["data"] == {"nested": [1, 2, 3]}
    # No pickle protocol markers
    assert "cos\n" not in content
    assert "\x80" not in content
