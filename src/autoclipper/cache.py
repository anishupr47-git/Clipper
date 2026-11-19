"""Content-addressed Merkle DAG cache for AutoClipper.

Stores JSON envelopes in work/<video_id>/<stage>.json with SHA-256 keys.
Enforces artifact-existence validation and atomic file replacements.
Governed by PLAN.md §8 and A5.
"""

import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any

logger = logging.getLogger(__name__)


def compute_cache_key(
    stage_name: str,
    stage_version: str,
    schema_version: str,
    upstream_keys: list[str],
    config_subset: dict[str, Any],
) -> str:
    """Compute deterministic SHA-256 Merkle cache key from upstream inputs and config."""
    payload = {
        "stage": stage_name,
        "stage_version": stage_version,
        "schema_version": schema_version,
        "upstream_keys": sorted(upstream_keys),
        "config_subset": config_subset,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def get_cache(
    work_dir: Path | str,
    stage_name: str,
    expected_key: str,
    required_artifacts: list[Path] | None = None,
) -> dict[str, Any] | None:
    """Retrieve cached stage output if key matches and all declared artifacts exist."""
    work_path = Path(work_dir)
    cache_file = work_path / f"{stage_name}.json"

    if not cache_file.is_file():
        return None

    try:
        with open(cache_file, "r", encoding="utf-8") as f:
            envelope = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Corrupted cache file %s: %s", cache_file, exc)
        return None

    if envelope.get("cache_key") != expected_key:
        return None

    # Check caller-provided required artifacts
    if required_artifacts:
        for art in required_artifacts:
            art_path = Path(art)
            if not art_path.is_file() or art_path.stat().st_size == 0:
                logger.debug("Cache miss: required artifact %s missing or empty", art_path)
                return None

    # Check envelope-recorded artifacts relative to work_dir
    recorded = envelope.get("artifacts", [])
    if isinstance(recorded, list):
        for item in recorded:
            art_path = work_path / item
            if not art_path.exists() or (art_path.is_file() and art_path.stat().st_size == 0):
                logger.debug("Cache miss: recorded artifact %s missing or empty", art_path)
                return None

    # Cache hit: touch cache file and artifacts so LRU sweep knows they were accessed
    now = time.time()
    try:
        os.utime(cache_file, (now, now))
    except OSError:
        pass

    if required_artifacts:
        for art in required_artifacts:
            try:
                os.utime(art, (now, now))
            except OSError:
                pass

    return envelope.get("data")


def set_cache(
    work_dir: Path | str,
    stage_name: str,
    cache_key: str,
    data: dict[str, Any],
    artifacts: list[Path] | None = None,
) -> None:
    """Atomically write cache envelope to work_dir/<stage_name>.json with Windows lock retry."""
    work_path = Path(work_dir)
    work_path.mkdir(parents=True, exist_ok=True)
    cache_file = work_path / f"{stage_name}.json"

    artifact_names: list[str] = []
    if artifacts:
        for a in artifacts:
            p = Path(a)
            artifact_names.append(p.name)
            now = time.time()
            try:
                os.utime(p, (now, now))
            except OSError:
                pass

    envelope = {
        "stage": stage_name,
        "cache_key": cache_key,
        "created_at": time.time(),
        "artifacts": artifact_names,
        "data": data,
    }

    temp_file = work_path / f"{stage_name}.tmp.{os.getpid()}.{time.time_ns()}.json"
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(envelope, f, indent=2, sort_keys=True, default=str)

    # Windows file replacement retry loop
    last_err: OSError | None = None
    for attempt in range(5):
        try:
            os.replace(temp_file, cache_file)
            last_err = None
            break
        except OSError as e:
            last_err = e
            time.sleep(0.05 * (attempt + 1))

    if last_err is not None:
        if temp_file.exists():
            try:
                temp_file.unlink()
            except OSError:
                pass
        raise last_err
