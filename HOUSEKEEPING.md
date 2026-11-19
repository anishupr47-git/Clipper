# AutoClipper: HOUSEKEEPING.md
> **Deep-Dive Specification:** `src/autoclipper/housekeeping.py`  
> **Source of Truth:** PLAN.md v2.2 (§6.17, §3, §8, §9, §11, §13)

---

## 1. Purpose & Design Philosophy

`housekeeping.py` is the operational spine of AutoClipper. Its purpose is twofold:
1. **Deterministic VRAM & RAM Lifecycle Management:** Guarantee that heavy neural models (Whisper large-v3-turbo and Ollama Qwen2.5-14B) never coexist in GPU memory, reclaiming 100% of GPU/host allocations prior to NVENC rendering.
2. **Strict Disk Safety & Storage Bounding:** Automatically enforce disk quotas without ever touching files outside managed roots, deleting unposted output clips, or prematurely evicting cached source videos needed for prompt iteration.

### Protection Invariants
- **Never Touch Outside Roots:** Every deletion strictly validates `path.resolve().is_relative_to(root.resolve())`. Violations immediately raise a fatal `ValueError`.
- **Never Delete Unposted Clips:** Final MP4s in `output/<video_id>/` are preserved until explicitly flagged via `mark_posted(video_id)` and past the 48-hour grace window.
- **Retain Ingestion Assets by Default (`keep_source=True`):** After rendering completes, `cleanup_after_render()` drops only transient raw buffers and cut clips (`cut_*.mp4`, `*.raw`). The original `source.mkv` and JSON caches (`words.json`, `candidates.json`) remain intact on disk, allowing prompt engineers to tweak prompts and re-execute stages 4–9 without triggering rate-limited, bot-checked YouTube re-downloads.
- **LRU Work Eviction at 15.0 GB:** When free disk falls below `15.0 GB`, `evict_oldest_work()` evicts oldest `work/<video_id>` directories in LRU order (by modification time).

---

## 2. GPU / RAM Functions

### 2.1 `vram_used_mb() -> int | None`
Queries the NVIDIA system management interface for live GPU memory consumption.

- **Algorithm:**
  Executes `nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits` via `subprocess.run` (timeout 5s). Parses the first returned integer.
- **Return Value:** Integer VRAM used in megabytes, or `None` if `nvidia-smi` is unavailable (e.g. CPU-only systems or non-NVIDIA GPUs).
- **Edge Cases:** Missing `nvidia-smi` binary, driver timeout, non-zero exit code $\rightarrow$ logs debug notice and returns `None`.

### 2.2 `wait_vram_below(limit_mb: int = 1500, timeout_s: float = 30.0, poll_s: float = 0.5) -> bool`
Blocks execution until background desktop/compositor baseline VRAM is restored between sequential pipeline stages.

- **Algorithm:**
  1. Queries `vram_used_mb()`.
  2. If `None` (CPU mode), returns `True` immediately.
  3. Loops while `vram > limit_mb` up to `timeout_s`.
  4. Sleeps `poll_s` between iterations.
- **Return Value:** `True` if VRAM dropped below `limit_mb`; `False` if timed out.
- **Transitions Protected:**
  - Whisper child exit $\rightarrow$ Ollama model warm-up
  - Ollama `llm.unload()` $\rightarrow$ NVENC video encoding

### 2.3 `release_in_process() -> None`
In-process memory reclamation prior to thread/process termination.

- **Algorithm:**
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
  1. Creates an isolated process pool:
     ```python
     ctx = multiprocessing.get_context("spawn")
     with ctx.Pool(processes=1, maxtasksperchild=1) as pool:
         async_result = pool.apply_async(fn, args)
         result = async_result.get(timeout=timeout_s)
     ```
  2. The process pool exits, forcing the OS and NVIDIA display driver to release all allocated virtual memory and hardware handles.
  3. Calls `wait_vram_below(limit_mb=1500)`.
  4. Returns `result`.
- **Error Handling:** Propagates child exceptions up to the caller with full stack traces.

---

## 3. Windows Spawn Process Guard (CRITICAL)

> [!WARNING]
> ### Windows Process Spawning Rule
> On Windows, Python **does not support `fork`**. Multiprocessing defaults exclusively to **`spawn`**, which launches a fresh Python interpreter instance and re-imports the main entry module from scratch.
> 
> If child worker functions are lambdas, nested closures, or if the main execution script lacks the `if __name__ == "__main__":` guard, the spawned child will recursively re-execute the pipeline bootstrap, triggering a catastrophic **fork/spawn bomb** that exhausts Windows system handles and crashes the OS.

### Mandatory Rules for Windows Compatibility
1. **Top-Level Picklable Worker Functions:**
   Every function passed to `run_isolated(fn, ...)` (e.g., `_transcribe_worker` in `transcribe.py`) **MUST** be defined at the module top level. It can never be a lambda, generator, or nested function.
2. **Main Guard in CLI Entrypoint:**
   `src/autoclipper/cli.py` and any entry point scripts **MUST** be protected by:
   ```python
   if __name__ == "__main__":
       app()
   ```
3. **Verification Command:**
   ```bash
   python -c "import multiprocessing as mp; print(mp.get_start_method())"
   # Windows prints: spawn
   ```

---

## 4. Disk Functions

### 4.1 `free_gb(path: Path) -> float`
Calculates available disk space on the drive housing `path`.
- **Implementation:** `shutil.disk_usage(path).free / (1024**3)`

### 4.2 `ensure_free(path: Path, need_gb: float) -> None`
Asserts that the required free storage space is present.
- **Raises:** `RuntimeError(f"Insufficient disk space on {path}: {available:.2f} GB free, need {need_gb:.2f} GB")` if `free_gb(path) < need_gb`.

### 4.3 `safe_rm(path: Path, roots: list[Path], dry_run: bool = False) -> int`
The only filesystem deletion primitive permitted in the codebase.
- **Security Check:**
  ```python
  resolved_path = path.resolve()
  is_safe = any(resolved_path.is_relative_to(root.resolve()) for root in roots)
  if not is_safe:
      raise ValueError(f"Path traversal blocked: {path} is outside managed roots {roots}")
  ```
- **Action:**
  - Calculates total bytes to be freed.
  - If `dry_run=False`: calls `path.unlink()` (for files) or `shutil.rmtree(path)` (for directories).
- **Return Value:** Total integer bytes freed.

### 4.4 `cleanup_after_render(work_dir: Path, roots: list[Path], keep_source: bool = True, dry_run: bool = False) -> int`
Invoked immediately after all clips for a video successfully pass `verify_output()`.
- Deletes heavy, single-use intermediates (`cut_*.mp4`, `*.raw`).
- If `keep_source=True` (default), preserves original `source.*` and JSON analysis caches.
- If `keep_source=False`, deletes `source.*` as well.
- Returns total bytes freed.

### 4.5 `mark_posted(output_dir: Path, video_id: str) -> None`
Creates an audit record when the creator uploads a clip to social channels.
- **Action:** Writes `output/<video_id>/posted.json` containing `{"posted_at": time.time(), "video_id": video_id}`.

### 4.6 `cleanup_posted(output_dir: Path, roots: list[Path], grace_hours: float = 48.0, dry_run: bool = False) -> int`
Prunes expired rendered MP4s while preserving analytics, reports, and thumbnails.
- **Algorithm:**
  1. Iterates over subdirectories in `output_dir`.
  2. If `posted.json` does not exist $\rightarrow$ skip directory (unposted safety buffer).
  3. Reads `posted_at`. If `time.time() - posted_at < grace_hours * 3600` $\rightarrow$ skip directory.
  4. If expired: deletes all `clip_*.mp4` files using `safe_rm`.
  5. **Preserves:** `upload_metadata.json`, `contact_sheet.jpg`, `report.md`, `posted.json`.
- **Return Value:** Bytes freed.

### 4.7 `evict_oldest_work(work_root: Path, roots: list[Path], min_free_gb: float = 15.0, dry_run: bool = False) -> int`
Least-Recently-Used (LRU) workspace eviction when disk capacity is constrained.
- **Algorithm:**
  1. Checks `free_gb(work_root)`. If $\ge min\_free\_gb$, returns 0.
  2. Gathers all subdirectories `work/<video_id>`.
  3. Sorts directories ascending by modification time (`dir.stat().st_mtime`).
  4. Sequentially deletes the oldest directory in its entirety via `safe_rm`.
  5. Continues until `free_gb(work_root) >= min_free_gb` or no directories remain.
- **Return Value:** Total bytes freed.

### 4.8 `sweep(work_root: Path, output_dir: Path, min_free_gb: float = 15.0, grace_hours: float = 48.0, dry_run: bool = False) -> int`
Pipeline maintenance command executed at startup and via `autoclipper clean`.
- **Sequence:**
  ```python
  freed = cleanup_posted(output_dir, [output_dir], grace_hours=grace_hours, dry_run=dry_run)
  freed += evict_oldest_work(work_root, [work_root], min_free_gb=min_free_gb, dry_run=dry_run)
  return freed
  ```

---

## 5. `cleanup_after_render()` Retention Matrix

| File Pattern | Description | `keep_source=True` (Default) | `keep_source=False` |
|---|---|:---:|:---:|
| `source.mkv` / `source.mp4` | 1440p raw downloaded video | **KEPT** | **DELETED** |
| `info.json` | yt-dlp metadata & description | **KEPT** | **KEPT** |
| `heatmap.json` | Engagement curve points | **KEPT** | **KEPT** |
| `words.json` | Whisper word-level timestamps | **KEPT** | **KEPT** |
| `candidates.json` | LLM extracted moment candidates | **KEPT** | **KEPT** |
| `timings.json` | Latency & execution benchmarks | **KEPT** | **KEPT** |
| `cut_0.mp4`, `cut_1.mp4`, ... | Lossless frame-accurate clips | **DELETED** | **DELETED** |
| `*.raw` | Intermediate uncompressed buffers | **DELETED** | **DELETED** |

### Why This Design Matters
- Downloading 1440p YouTube video takes 1–4 minutes, triggers YouTube rate limits, and risks IP blocks / bot checks.
- Whisper transcription takes 2–5 minutes on a 60-minute podcast.
- LLM prompt engineering, banner redesigns, caption repositioning, and reframing iterations take seconds.
- By retaining `source.*` and `words.json`, prompt iterations rerun stages 4–9 directly in seconds without touching the network or re-running speech recognition.

---

## 6. LRU Work Eviction Logic

```mermaid
flowchart TD
    Start["sweep() triggered"] --> CheckDisk{"free_gb() < 15.0 GB?"}
    CheckDisk -- No --> Done["No action needed"]
    CheckDisk -- Yes --> ListDirs["Scan work/ directories"]
    ListDirs --> SortMtime["Sort work/<video_id> by st_mtime ascending (oldest first)"]
    SortMtime --> PickOldest["Select oldest work directory"]
    PickOldest --> DeleteDir["safe_rm(oldest_dir)"]
    DeleteDir --> Recheck{"free_gb() >= 15.0 GB?"}
    Recheck -- Yes --> Done
    Recheck -- No --> MoreDirs{"More work dirs?"}
    MoreDirs -- Yes --> PickOldest
    MoreDirs -- No --> Warn["Log warning: Disk below threshold after full eviction"]
```

---

## 7. Required Housekeeping Test Scenarios

All tests implemented in `tests/unit/test_housekeeping.py`:

1. **`test_safe_rm_blocks_path_traversal`:**
   Passes `Path("../../windows/system32")` or `/etc/passwd`; asserts `ValueError` is raised and no deletion occurs.
2. **`test_safe_rm_dry_run`:**
   Creates dummy files in a fixture directory; runs `safe_rm(..., dry_run=True)`; verifies returned byte count matches and files still exist on disk.
3. **`test_cleanup_after_render_keep_source_true`:**
   Creates `source.mkv`, `words.json`, `candidates.json`, `cut_0.mp4`, `frame.raw`. Runs with `keep_source=True`. Verifies `cut_0.mp4` and `frame.raw` are deleted; verifies `source.mkv`, `words.json`, and `candidates.json` still exist.
4. **`test_cleanup_after_render_keep_source_false`:**
   Same fixture as above; runs with `keep_source=False`. Verifies `source.mkv`, `cut_0.mp4`, and `frame.raw` are deleted; verifies JSON files remain.
5. **`test_cleanup_posted_ignores_unposted`:**
   Creates `output/video123/clip_0.mp4` with no `posted.json`. Runs `cleanup_posted()`. Verifies clip is untouched.
6. **`test_cleanup_posted_respects_grace_period`:**
   Creates `posted.json` with timestamp = `now - 24h` (under 48h grace). Runs `cleanup_posted()`. Verifies clip is untouched.
7. **`test_cleanup_posted_deletes_expired`:**
   Creates `posted.json` with timestamp = `now - 72h` (exceeds 48h grace). Runs `cleanup_posted()`. Verifies `clip_0.mp4` is deleted; verifies `upload_metadata.json`, `contact_sheet.jpg`, and `report.md` are preserved.
8. **`test_evict_oldest_work_order`:**
   Creates 3 mock work folders with artificial mtimes: A (oldest), B (middle), C (newest). Simulates low disk space. Runs `evict_oldest_work()`. Verifies directory A is deleted first, followed by B.
9. **`test_run_isolated_execution`:**
   Executes a top-level calculation function via `run_isolated()`. Verifies correct return value, child process isolation, and VRAM verification hook.
