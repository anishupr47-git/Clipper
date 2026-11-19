# AutoClipper: HOUSEKEEPING.md
> **Deep-Dive Specification:** `src/autoclipper/housekeeping.py`  
> **Source of Truth:** PLAN.md v2.2 (§6.17, §3, §8, §9, §11, §13) & FIX.md (§3.5)

---

## 1. Purpose & Design Philosophy

`housekeeping.py` is the operational spine of AutoClipper. Its purpose is twofold:
1. **Deterministic VRAM & RAM Lifecycle Management:** Guarantee that heavy neural models (Whisper large-v3-turbo and Ollama Qwen2.5-14B) never coexist in GPU memory, reclaiming 100% of GPU/host allocations prior to NVENC rendering.
2. **Strict Disk Safety & Storage Bounding:** Automatically enforce disk quotas without ever touching files outside managed roots, deleting unposted output clips, or prematurely evicting cached source videos needed for prompt iteration.

### Protection Invariants
- **Never Touch Outside Roots & Never Delete Roots:** Every deletion validates `path.resolve().is_relative_to(root.resolve())` and strictly refuses `path.resolve() in {r.resolve() for r in roots}`.
- **Never Delete Unposted Clips:** Final MP4s in `output/<video_id>/` are preserved until explicitly flagged via `mark_posted(video_id)` and past the 48-hour grace window.
- **Retain Ingestion Assets by Default (`keep_source=True`):** After rendering completes, `cleanup_after_render()` drops only transient raw buffers and cut clips (`cut_*.mp4`, `*.raw`). The original `source.mkv`, rendered `clip_N.mp4`, and JSON caches (`words.json`, `candidates.json`) remain intact on disk, allowing prompt engineers to tweak prompts and re-execute stages 4–9 without triggering rate-limited, bot-checked YouTube re-downloads.
- **LRU Work Eviction at 15.0 GB:** When free disk falls below `15.0 GB`, `evict_oldest_work()` evicts oldest `work/<video_id>` directories in LRU order (by modification time, refreshed via `os.utime` at startup).

---

## 2. GPU / RAM Functions

### 2.1 `vram_used_mb() -> int | None`
Queries the NVIDIA system management interface for primary GPU memory consumption.

- **Algorithm:**
  Executes `nvidia-smi -i 0 --query-gpu=memory.used --format=csv,noheader,nounits` via `subprocess.run` (timeout 5s). Parses the first returned integer.
- **Return Value:** Integer VRAM used in megabytes, or `None` if `nvidia-smi` is unavailable.

### 2.2 `wait_vram_below(limit_mb: int = 1500, timeout_s: float = 30.0, poll_s: float = 0.5) -> bool`
Blocks execution until background desktop/compositor baseline VRAM is restored between sequential pipeline stages.

- **Algorithm:**
  1. Queries `vram_used_mb()`.
  2. If `None` (CPU mode), returns `True` immediately.
  3. Loops while `vram > limit_mb` up to `timeout_s`. Sleeps `poll_s` between iterations.
- **Return Value:** `True` if VRAM dropped below `limit_mb`; `False` if timed out.

### 2.3 `release_in_process() -> None`
In-process memory reclamation prior to process exit:
```python
import gc
gc.collect()
try:
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()
except ImportError:
    pass
```

### 2.4 `run_isolated(fn: Callable[..., Any], *args: Any, timeout_s: float = 3600.0) -> Any`
Executes an intensive task in a separate operating system process to guarantee 100% reclamation of CUDA contexts, VRAM allocations, and C-extension heap memory upon process death.

- **Algorithm:**
  ```python
  ctx = multiprocessing.get_context("spawn")
  pool = ctx.Pool(processes=1, maxtasksperchild=1)
  try:
      async_result = pool.apply_async(fn, args)
      result = async_result.get(timeout=timeout_s)
  except Exception:
      pool.terminate()
      raise
  finally:
      pool.close()
      pool.join()
  wait_vram_below(limit_mb=1500)
  return result
  ```

---

## 3. Windows Spawn Process Guard

> [!WARNING]
> ### Windows Process Spawning Rule
> On Windows, Python defaults to **`spawn`**, which launches a fresh Python interpreter instance and re-imports the main entry module from scratch.
> 
> If the entry script lacks the `if __name__ == "__main__":` guard, spawned child processes will recursively attempt to re-bootstrap the CLI, raising a fatal `RuntimeError` bootstrapping failure in the child process.

### Mandatory Rules for Windows Compatibility
1. **Top-Level Picklable Worker Functions:**
   Every function passed to `run_isolated(fn, ...)` (e.g., `_transcribe_worker` in `transcribe.py`) **MUST** be defined at the module top level. Never use a lambda, generator, or nested closure.
2. **Main Guard in CLI Entrypoint:**
   `src/autoclipper/cli.py` and `src/autoclipper/__main__.py` **MUST** be protected by:
   ```python
   if __name__ == "__main__":
       app()
   ```

---

## 4. Disk Functions

### 4.1 `free_gb(path: Path) -> float`
Calculates available disk space: `shutil.disk_usage(path).free / (1024**3)`.

### 4.2 `ensure_free(path: Path, need_gb: float) -> None`
Raises `RuntimeError(f"Insufficient disk space on {path}: {available:.2f} GB free, need {need_gb:.2f} GB")` if `free_gb(path) < need_gb`.

### 4.3 `safe_rm(path: Path, roots: list[Path], dry_run: bool = False) -> int`
The only filesystem deletion primitive permitted in the codebase.
- **Security Checks:**
  ```python
  resolved = path.resolve()
  resolved_roots = {r.resolve() for r in roots}
  
  # Refuse deleting the root itself
  if resolved in resolved_roots:
      raise ValueError(f"Refusing to delete managed root: {resolved}")
      
  # Assert path is inside at least one managed root
  if not any(resolved.is_relative_to(r) for r in resolved_roots):
      raise ValueError(f"Path traversal blocked: {path} is outside managed roots {roots}")
  ```
- **Action:** If `dry_run=False`, unlinks files or calls `shutil.rmtree` on directories. Returns total bytes freed.

### 4.4 `cleanup_after_render(work_dir: Path, roots: list[Path], keep_source: bool = True, dry_run: bool = False) -> int`
Invoked after packaging completes.
- Deletes transient intermediates (`cut_*.mp4`, `*.raw`).
- Preserves `source.*` (when `keep_source=True`), `clip_N.mp4`, and all JSON analysis caches.
- If `keep_source=False`, deletes `source.*` as well. Returns bytes freed.

### 4.5 `mark_posted(output_dir: Path, video_id: str) -> None`
Writes `output/<video_id>/posted.json` containing `{"posted_at": time.time(), "video_id": video_id}`.

### 4.6 `cleanup_posted(output_dir: Path, roots: list[Path], grace_hours: float = 48.0, dry_run: bool = False) -> int`
Prunes expired rendered MP4s while preserving analytics and reports.
- Corrupted `posted.json` files are skipped safely.
- If `time.time() - posted_at > grace_hours * 3600`, deletes `clip_*.mp4`.
- Preserves `upload_metadata.json`, `contact_sheet.jpg`, `report.md`, and `posted.json`.

### 4.7 `evict_oldest_work(work_root: Path, roots: list[Path], min_free_gb: float = 15.0, dry_run: bool = False) -> int`
Least-Recently-Used (LRU) workspace eviction when disk capacity is constrained:
1. Returns 0 if `free_gb(work_root) >= min_free_gb`.
2. Gathers subdirectories in `work/` and sorts ascending by modification time (`st_mtime`).
3. Note: Each pipeline run touches its active work directory with `os.utime(work_dir)` on startup so `st_mtime` reflects last use.
4. Deletes oldest directory completely via `safe_rm()` until free space reaches `min_free_gb`. Returns total bytes freed.

### 4.8 `sweep(work_root: Path, output_dir: Path, min_free_gb: float = 15.0, grace_hours: float = 48.0, dry_run: bool = False) -> int`
Maintenance command executed at startup and via `autoclipper clean`:
```python
freed = cleanup_posted(output_dir, [output_dir], grace_hours=grace_hours, dry_run=dry_run)
freed += evict_oldest_work(work_root, [work_root], min_free_gb=min_free_gb, dry_run=dry_run)
return freed
```

---

## 5. `cleanup_after_render()` Retention Matrix

| File Pattern | Description | `keep_source=True` (Default) | `keep_source=False` |
|---|---|:---:|:---:|
| `source.mkv` / `source.mp4` | 1440p downloaded video | **KEPT** | **DELETED** |
| `info.json` | yt-dlp metadata & description | **KEPT** | **KEPT** |
| `heatmap.json` | Engagement curve points | **KEPT** | **KEPT** |
| `words.json` | Whisper word-level timestamps | **KEPT** | **KEPT** |
| `candidates.json` | LLM extracted moment candidates | **KEPT** | **KEPT** |
| `clip_0.mp4`, `clip_1.mp4`, ... | Stage 8 rendered clips | **KEPT** | **KEPT** |
| `timings.json` | Latency & execution benchmarks | **KEPT** | **KEPT** |
| `cut_0.mp4`, `cut_1.mp4`, ... | Visually lossless (`-crf 12`) segments | **DELETED** | **DELETED** |
| `*.raw` | Intermediate uncompressed buffers | **DELETED** | **DELETED** |

---

## 6. Required Housekeeping Test Scenarios

All tests implemented in `tests/unit/test_housekeeping.py`:

1. **`test_safe_rm_blocks_path_traversal`:** Traversal outside roots raises `ValueError`.
2. **`test_safe_rm_refuses_root`:** Passing `work_root` directly to `safe_rm` raises `ValueError`.
3. **`test_safe_rm_dry_run`:** Verifies calculated freed bytes without deleting files.
4. **`test_cleanup_after_render_keep_source_true`:** Verifies `cut_*.mp4` and `*.raw` are deleted, while `source.*`, `clip_*.mp4`, and JSON files remain.
5. **`test_cleanup_after_render_keep_source_false`:** Verifies `source.*` is deleted along with cut clips; JSON files remain.
6. **`test_cleanup_posted_ignores_unposted`:** Directories without `posted.json` are untouched.
7. **`test_cleanup_posted_handles_corrupted_json`:** Corrupted `posted.json` is safely skipped without crash.
8. **`test_cleanup_posted_respects_grace_period`:** Directories under 48 hours old are untouched.
9. **`test_cleanup_posted_deletes_expired`:** Deletes expired `clip_*.mp4`, preserving metadata and reports.
10. **`test_evict_oldest_work_order`:** Oldest mtime directory deleted first until 15.0 GB threshold met.
11. **`test_run_isolated_execution`:** Uses top-level picklable function; verifies execution and VRAM check hook.
