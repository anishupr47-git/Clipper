"""Housekeeping module for AutoClipper.

Deterministic VRAM release, isolated process execution, safe deletion,
and disk storage bounding (min_free_gb enforcement and posted clip pruning).
Governed by PLAN.md §6.17, MODULES.md §2.5, and FIX.md C14.
"""

import gc
import json
import logging
import multiprocessing as mp
import os
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from autoclipper.security.paths import PathSecurityError, safe_join

if TYPE_CHECKING:
    from autoclipper.job_queue import JobQueue

logger = logging.getLogger(__name__)


def vram_used_mb() -> int | None:
    """Query current GPU VRAM utilization in MB via nvidia-smi."""
    try:
        from autoclipper.security.proc import resolve_binary
        from autoclipper.security.proc import run as safe_run

        smi = resolve_binary("nvidia-smi")
        if not smi:
            return None
        res = safe_run(
            [str(smi), "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            timeout=5,
        )
        if res.returncode != 0:
            return None
        first_line = res.stdout.strip().splitlines()[0]
        return int(first_line.strip())
    except (FileNotFoundError, ValueError, IndexError, OSError) as exc:
        logger.debug("nvidia-smi query unavailable: %s", exc)
        return None


def wait_vram_below(limit_mb: int = 1500, timeout_s: float = 30.0, poll_s: float = 0.5) -> bool:
    """Block until VRAM drops below limit_mb, or timeout is reached."""
    start = time.time()
    while time.time() - start < timeout_s:
        used = vram_used_mb()
        if used is None or used <= limit_mb:
            return True
        time.sleep(poll_s)
    return False


def release_in_process() -> None:
    """Reclaim memory in the current process via garbage collection and CUDA cache empty."""
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except (ImportError, Exception):
        pass


def run_isolated(fn: Callable[..., Any], *args: Any, timeout_s: float = 3600.0) -> Any:
    """Run worker in a spawned child process, guaranteeing 100% memory reclamation on death."""
    ctx = mp.get_context("spawn")
    pool = ctx.Pool(processes=1, maxtasksperchild=1)
    try:
        async_res = pool.apply_async(fn, args)
        result = async_res.get(timeout=timeout_s)
    finally:
        pool.close()
        pool.join()
        wait_vram_below(limit_mb=1500, timeout_s=30.0)

    return result


def free_gb(path: Path | str) -> float:
    """Calculate free disk space in Gigabytes (GiB) for the given path's filesystem."""
    p = Path(path).resolve()
    while not p.exists() and p.parent != p:
        p = p.parent
    return shutil.disk_usage(p).free / (1024 ** 3)


def ensure_free(path: Path | str, need_gb: float) -> None:
    """Verify that the target drive has at least need_gb free space; raise RuntimeError if not."""
    avail = free_gb(path)
    if avail < need_gb:
        raise RuntimeError(
            f"Insufficient disk space on {path}: {avail:.2f} GB free, required {need_gb:.2f} GB"
        )


def safe_rm(path: Path | str, roots: list[Path], dry_run: bool = False) -> int:
    """Safely remove a file or directory tree, verifying it resides strictly inside allowed roots.

    Refuses to delete any root directory itself. Returns the count of deleted bytes.
    """
    target = Path(path).resolve()
    resolved_roots = [Path(r).resolve() for r in roots]

    if any(target == r for r in resolved_roots):
        raise ValueError(f"Refusing to delete managed root directory: {target}")

    if not any(target.is_relative_to(r) for r in resolved_roots):
        raise ValueError(f"Path outside managed roots: {target}")

    if not target.exists():
        return 0

    total_bytes = 0
    if target.is_file() or target.is_symlink():
        total_bytes = target.stat().st_size
        if not dry_run:
            target.unlink()
    elif target.is_dir():
        for root_dir, _, files in os.walk(target):
            for f in files:
                fp = Path(root_dir) / f
                try:
                    total_bytes += fp.stat().st_size
                except OSError:
                    pass
        if not dry_run:
            shutil.rmtree(target)

    return total_bytes


def cleanup_after_render(
    work_dir: Path | str,
    roots: list[Path],
    keep_source: bool = False,
    keep_cuts: bool = False,
    dry_run: bool = False,
) -> int:
    """Delete intermediate cuts (cut_*.mp4) and raw pixel buffers (*.raw).

    Retains cut media (if keep_cuts=True), source media (if keep_source=True),
    rendered clips (clip_*.mp4), and JSON envelope caches.
    """
    wp = Path(work_dir).resolve()
    if not wp.exists():
        return 0

    freed = 0
    # 1. Clean cut_*.mp4 if keep_cuts is False
    if not keep_cuts:
        for cut_file in wp.glob("cut_*.mp4"):
            freed += safe_rm(cut_file, roots=roots, dry_run=dry_run)

    # 2. Clean *.raw buffers
    for raw_file in wp.glob("*.raw"):
        freed += safe_rm(raw_file, roots=roots, dry_run=dry_run)

    # 3. Clean source.* if keep_source is False
    if not keep_source:
        for source_file in wp.glob("source.*"):
            freed += safe_rm(source_file, roots=roots, dry_run=dry_run)

    return freed


def mark_posted(output_dir: Path | str, video_id: str) -> None:
    """Record posted marker to begin the post-upload retention grace period buffer."""
    target_dir = safe_join(output_dir, video_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    posted_file = safe_join(target_dir, "posted.json")
    payload = {"video_id": video_id, "posted_at": time.time()}
    with open(posted_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def cleanup_posted(
    output_dir: Path | str,
    roots: list[Path],
    grace_hours: float = 48.0,
    dry_run: bool = False,
) -> int:
    """Purge heavy video clips (clip_*.mp4) for videos posted longer ago than grace_hours.

    Retains upload_metadata.json, contact_sheet.jpg, and report.md indefinitely.
    """
    out_path = Path(output_dir).resolve()
    if not out_path.exists():
        return 0

    freed = 0
    now = time.time()
    grace_seconds = grace_hours * 3600.0

    for sub in out_path.iterdir():
        if not sub.is_dir():
            continue
        try:
            posted_file = safe_join(sub, "posted.json")
        except PathSecurityError:
            continue
        if not posted_file.is_file():
            continue

        try:
            with open(posted_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            posted_at = float(data.get("posted_at", 0))
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            logger.warning("Corrupted posted.json in %s: %s", sub, exc)
            continue

        if now - posted_at >= grace_seconds:
            for clip in sub.glob("clip_*.mp4"):
                freed += safe_rm(clip, roots=roots, dry_run=dry_run)

    return freed


def _get_active_job_dirs(wp: Path, queue: "JobQueue | None" = None) -> set[str]:
    """Return directory names (job IDs and video IDs) for active jobs that must never be evicted."""
    protected: set[str] = {"_uploads", "quarantine"}
    jq = queue
    if jq is None:
        db_path = wp / "jobs.db"
        if db_path.is_file():
            from autoclipper.job_queue import JobQueue
            jq = JobQueue(db_path=db_path)
    if jq is not None:
        try:
            for status in ("pending", "running", "queued"):
                for job in jq.list_jobs(limit=500, status=status):
                    if job.get("id"):
                        protected.add(str(job["id"]))
                    if job.get("video_id"):
                        protected.add(str(job["video_id"]))
        except Exception as exc:
            logger.warning("Could not query active jobs during sweep: %s", exc)
    return protected


def evict_oldest_work(
    work_root: Path | str,
    roots: list[Path],
    min_free_gb: float = 15.0,
    dry_run: bool = False,
    queue: "JobQueue | None" = None,
) -> int:
    """LRU evict oldest inactive working folders until free disk space exceeds min_free_gb."""
    wp = Path(work_root).resolve()
    if not wp.exists():
        return 0

    protected = _get_active_job_dirs(wp, queue=queue)
    freed = 0
    while free_gb(wp) < min_free_gb:
        dirs = [d for d in wp.iterdir() if d.is_dir() and d.name not in protected]
        if not dirs:
            break
        # Sort oldest first by mtime
        dirs.sort(key=lambda d: d.stat().st_mtime)
        try:
            oldest = safe_join(wp, dirs[0].name)
        except PathSecurityError:
            break
        deleted_bytes = safe_rm(oldest, roots=roots, dry_run=dry_run)
        freed += deleted_bytes
        if dry_run:
            break

    return freed


def sweep(
    work_root: Path | str,
    output_dir: Path | str,
    min_free_gb: float = 15.0,
    grace_hours: float = 48.0,
    dry_run: bool = False,
    queue: "JobQueue | None" = None,
) -> int:
    """Startup sweep: purge expired posted video clips and enforce minimum free disk headroom."""
    roots = [Path(work_root).resolve(), Path(output_dir).resolve()]
    freed = 0
    freed += cleanup_posted(output_dir, roots=roots, grace_hours=grace_hours, dry_run=dry_run)
    freed += evict_oldest_work(work_root, roots=roots, min_free_gb=min_free_gb, dry_run=dry_run, queue=queue)
    return freed


def sweep_expired(
    work_root: Path | str,
    output_dir: Path | str,
    *,
    data_dir: Path | str | None = None,
    max_age_days: int = 30,
    dry_run: bool = False,
) -> int:
    """Enforce user-only ACLs on data/ & work/ and purge work/output artifacts older than max_age_days (PV2)."""
    from autoclipper.security.paths import ensure_user_only_dir

    wp = ensure_user_only_dir(work_root)
    op = Path(output_dir).resolve()
    if data_dir is not None:
        ensure_user_only_dir(data_dir)

    roots = [wp, op]
    protected = _get_active_job_dirs(wp)
    cutoff = time.time() - (max_age_days * 86400.0)
    freed = 0

    for root_dir in (wp, op):
        if not root_dir.is_dir():
            continue
        for entry in root_dir.iterdir():
            if not entry.is_dir() or entry.name in protected:
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    freed += safe_rm(entry, roots=roots, dry_run=dry_run)
            except OSError:
                continue
    return freed
