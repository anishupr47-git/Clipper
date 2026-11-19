# AutoClipper: MODULES.md
> **Version:** Aligned with PLAN.md v2.2 (final) & FIX.md (§3.7)  
> **Target Environment:** Windows 11 (Ryzen 7 9700X, RTX 5060 Ti 16GB, 32GB+ RAM, 1TB SSD) & Cross-Platform

---

## 1. Module Dependency Graph

```mermaid
flowchart LR
    subgraph Foundation ["Phase 0: Foundation"]
        models["models.py"]
        config["config.py"]
        safety["safety.py"]
        cache["cache.py"]
        hk["housekeeping.py"]
        doctor["doctor.py"]
    end

    subgraph Pipeline ["Phase 1 & 2: Pipeline Stages"]
        ingest["ingest.py"]
        heatmap["heatmap.py"]
        transcribe["transcribe.py"]
        textindex["textindex.py"]
        llm["llm.py"]
        candidates["candidates.py"]
        features["features.py"]
        rerank["rerank.py"]
        hooks["hooks.py"]
        cut["cut.py"]
        track["track.py"]
        captions["captions.py"]
        banner["banner.py"]
        render["render.py"]
        package["package.py"]
    end

    subgraph UI ["Interface"]
        cli["cli.py"]
    end

    %% Dependencies
    cache --> config
    doctor --> config
    doctor --> hk
    doctor --> safety

    ingest --> safety
    ingest --> hk
    ingest --> config
    ingest --> models

    heatmap --> config
    heatmap --> models

    transcribe --> hk
    transcribe --> safety
    transcribe --> models
    transcribe --> config

    textindex --> models

    llm --> config
    llm --> hk
    llm --> models

    candidates --> models
    candidates --> textindex
    candidates --> llm
    candidates --> features
    candidates --> config

    features --> models

    rerank --> models
    rerank --> llm
    rerank --> config

    hooks --> models
    hooks --> llm
    hooks --> safety
    hooks --> config

    cut --> safety
    cut --> models
    cut --> config

    track --> models
    track --> config

    captions --> safety
    captions --> models
    captions --> config

    banner --> safety
    banner --> config

    render --> safety
    render --> hk
    render --> models
    render --> config

    package --> models
    package --> safety
    package --> config

    cli --> ingest
    cli --> heatmap
    cli --> transcribe
    cli --> textindex
    cli --> llm
    cli --> candidates
    cli --> features
    cli --> rerank
    cli --> hooks
    cli --> cut
    cli --> track
    cli --> captions
    cli --> banner
    cli --> render
    cli --> package
    cli --> hk
    cli --> doctor
    cli --> config
```

---

## 2. Detailed Module Specifications

### 2.1 `models.py`
- **Purpose:** Defines Pydantic v2 data contracts used across all stages of the pipeline.
- **File path:** `src/autoclipper/models.py`
- **Public API:**
  ```python
  from pydantic import BaseModel

  SCHEMA_VERSION: str = "1"

  class Word(BaseModel):
      w: str
      s: float
      e: float

  class Sentence(BaseModel):
      idx: int
      s: float
      e: float
      text: str

  class Candidate(BaseModel):
      start: float
      end: float
      text: str
      reason: str
      llm: float            # 0.0 - 1.0
      heat: float = 0.0     # 0.0 - 1.0 heatmap overlap
      energy: float = 0.0   # 0.0 - 1.0 audio energy z-score squashed
      heur: float = 0.0     # 0.0 - 1.0 hook heuristics
      agree: float = 0.0    # 0.0 - 1.0 self-consistency agreement
      final: float = 0.0

  class Meta(BaseModel):
      hook: str
      title: str
      pinned_comment: str
      hashtags: list[str]

  class FramePlan(BaseModel):
      fps: float
      mode: list[str]       # "TRACK" | "STACK" | "BLUR" per frame
      cx: list[float]       # crop center X per frame
      faces: list[list[tuple[float, float, float, float]]]  # per frame

  class Clip(BaseModel):
      id: str
      source_id: str
      start: float
      end: float
      meta: Meta
      framing: str
      path: str | None = None
  ```
- **Algorithm Details:** Pure Pydantic v2 classes with mutable state for `Candidate` score updates during fusion. Schema bump changes `SCHEMA_VERSION`.
- **Dependencies:** `pydantic >= 2.7`

---

### 2.2 `config.py`
- **Purpose:** Loads typed configuration from `config.yaml` with environment variable overrides without import-time side effects.
- **File path:** `src/autoclipper/config.py`
- **Public API:**
  ```python
  from pydantic_settings import BaseSettings
  from pathlib import Path

  class Config(BaseSettings):
      model: str = "qwen2.5:14b"
      num_ctx: int = 8192
      min_dur: float = 25.0
      max_dur: float = 40.0
      top_n: int = 3
      window_s: float = 360.0
      overlap_s: float = 45.0
      min_gap_s: float = 45.0
      whisper_model: str = "large-v3-turbo"
      language: str = "en"
      hook_seconds: float = 4.0
      fps: float = 30.0
      max_source_minutes: float = 240.0
      min_free_gb: float = 15.0
      posted_grace_hours: float = 48.0
      keep_source: bool = True
      vram_baseline_mb: int = 1500
      rate_limit_requests_per_s: float = 0.333
      rate_limit_capacity: int = 2
      PROMPT_VERSION: str = "v1"
      SCHEMA_VERSION: str = "1"
      app_home: Path = Path(__file__).resolve().parent.parent.parent
      work_dir: Path = Path("work")
      output_dir: Path = Path("output")
      assets_dir: Path = Path("assets")

  def load_config(config_path: Path | str | None = None) -> Config: ...
  ```

---

### 2.3 `safety.py`
- **Purpose:** Input sanitization, path traversal defenses, injection guards, subprocess wrappers, and rate-limiting primitives.
- **File path:** `src/autoclipper/safety.py`
- **Public API:**
  ```python
  from pathlib import Path
  import subprocess, time
  from typing import Callable

  def validate_video_id(s: str) -> str: ...
  def validate_url(url: str) -> str: ...
  def local_video_id(path: Path) -> str: ...
  def safe_join(root: Path, *parts: str | Path) -> Path: ...
  def run(cmd: list[str], timeout: int = 300, cwd: Path | None = None) -> subprocess.CompletedProcess: ...
  def ass_escape(text: str) -> str: ...
  def is_bot_block(text: str) -> bool: ...

  class TokenBucket:
      def __init__(self, rate_per_s: float, capacity: int, *, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep): ...
      def acquire(self, n: int = 1) -> None: ...
      def try_acquire(self, n: int = 1) -> bool: ...

  class CircuitBreaker:
      def __init__(self, threshold: int = 3, cooldown_s: float = 1800.0, *, clock: Callable[[], float] = time.monotonic): ...
      def record_failure(self) -> None: ...
      def record_success(self) -> None: ...
      def check(self) -> None: ...
  ```
- **Key Details:**
  - `validate_video_id`: uses `re.fullmatch(r'[A-Za-z0-9_-]{11}', s)`.
  - `validate_url`: returns canonical `https://www.youtube.com/watch?v=<id>`. Rejects non-https, port, and credentials.
  - `local_video_id`: returns `"L" + base64url(sha256(first_1MB + str(file_size)))[:10]`.
  - `safe_join`: normalizes separators, resolves path, asserts `.is_relative_to()`.
  - `run`: auto-inserts `-nostdin` for FFmpeg, runs with `stdin=subprocess.DEVNULL`, kills process tree via `taskkill /F /T /PID` on Windows (`os.killpg` on POSIX).
  - `ass_escape`: strips `\{[^}]*\}` blocks, removes leftover `{`, `}`, `\`, maps control chars to space, collapses whitespace, caps length, and strips Unicode category `Cf`.

---

### 2.4 `cache.py`
- **Purpose:** Implements Merkle-DAG content-addressed JSON envelope caching in `work/<video_id>/<stage>.json`.
- **File path:** `src/autoclipper/cache.py`
- **Public API:**
  ```python
  from pathlib import Path
  from typing import Any

  def compute_cache_key(stage_name: str, stage_version: str, schema_version: str, upstream_keys: list[str], config_subset: dict[str, Any]) -> str: ...
  def get_cache(work_dir: Path, stage_name: str, expected_key: str, required_artifacts: list[Path]) -> dict[str, Any] | None: ...
  def set_cache(work_dir: Path, stage_name: str, cache_key: str, data: dict[str, Any], artifacts: list[Path]) -> None: ...
  ```
- **Key Rules (A5):** Upstream stage keys form the cache DAG; cache hits require all declared artifacts to physically exist on disk. Includes `os.replace` retry loop for Windows file lock tolerance.

---

### 2.5 `housekeeping.py`
- **Purpose:** Reclaims VRAM/RAM deterministically and bounds disk usage without deleting unposted clips or retained source videos.
- **File path:** `src/autoclipper/housekeeping.py`
- **Public API:**
  ```python
  from pathlib import Path
  from typing import Callable, Any

  def vram_used_mb() -> int | None: ...
  def wait_vram_below(limit_mb: int = 1500, timeout_s: float = 30.0, poll_s: float = 0.5) -> bool: ...
  def release_in_process() -> None: ...
  def run_isolated(fn: Callable[..., Any], *args: Any, timeout_s: float = 3600.0) -> Any: ...

  def free_gb(path: Path) -> float: ...
  def ensure_free(path: Path, need_gb: float) -> None: ...
  def safe_rm(path: Path, roots: list[Path], dry_run: bool = False) -> int: ...
  def cleanup_after_render(work_dir: Path, roots: list[Path], keep_source: bool = True, dry_run: bool = False) -> int: ...
  def mark_posted(output_dir: Path, video_id: str) -> None: ...
  def cleanup_posted(output_dir: Path, roots: list[Path], grace_hours: float = 48.0, dry_run: bool = False) -> int: ...
  def evict_oldest_work(work_root: Path, roots: list[Path], min_free_gb: float = 15.0, dry_run: bool = False) -> int: ...
  def sweep(work_root: Path, output_dir: Path, min_free_gb: float = 15.0, grace_hours: float = 48.0, dry_run: bool = False) -> int: ...
  ```
- **Windows Spawn Rule:** `fn` must be defined at the module top level; `safe_rm` strictly refuses deleting roots.

---

### 2.6 `doctor.py`
- **Purpose:** Pre-flight diagnostic tool checking FFmpeg NVENC, ctranslate2 CUDA device, nvidia-smi VRAM, Ollama localhost, Deno JS runtime, disk free $\ge 15.0$ GB, and asset hashes.
- **File path:** `src/autoclipper/doctor.py`

---

### 2.7 `ingest.py`
- **Purpose:** Downloads or ingests video source, enforces rights allowlist, extracts heatmaps, and verifies disk space.
- **File path:** `src/autoclipper/ingest.py`
- **Order:** `extract_info(download=False)` -> verify `channel_id` against `sources.yaml` -> `ensure_free` (3x expected size) -> `download()`. Local files require `--source NAME` or `--unlisted-ok`.

---

### 2.8 `heatmap.py`
- **Purpose:** Extracts peak engagement windows from YouTube heatmap telemetry.
- **File path:** `src/autoclipper/heatmap.py`
- **Public API:**
  ```python
  def peaks(heatmap: list[dict] | None, duration: float, top_k: int = 6, min_value: float = 0.70, min_gap: float = 45.0, skip_head: float = 0.04) -> list[tuple[float, float, float]]: ...
  ```
- Uses `center = (b["start_time"] + b["end_time"]) / 2.0`. Returns `[]` if `< 20` bins or None.

---

### 2.9 `transcribe.py`
- **Purpose:** Transcribes audio to word-level timestamps using Whisper in an isolated process.
- **File path:** `src/autoclipper/transcribe.py`
- `_transcribe_worker` is top-level picklable, imports `faster_whisper` locally, takes/returns primitive dicts. Range offsets are added back to source timeline.

---

### 2.10 `textindex.py`
- **Purpose:** Groups words into sentences and provides $O(\log n + k)$ time slicing.
- **File path:** `src/autoclipper/textindex.py`
- Guard abbreviations (`Mr.`, `Dr.`, `vs.`, `U.S.`, numbers `3.5`) against false sentence splits.
- `WordIndex(words, sentences)` implements binary search slicing and clamped `sentence_at(t)`.

---

### 2.11 `llm.py`
- **Purpose:** Local LLM client supporting schema-constrained generation and deterministic memory unloading.
- **File path:** `src/autoclipper/llm.py`
- `OllamaLLM`: `POST /api/generate` with `format=<schema>`. Unload sends `keep_alive: 0` followed by `wait_vram_below()`.
- `OpenAICompatLLM`: loopback only (`127.0.0.1` / `localhost`).

---

### 2.12 `candidates.py`
- **Purpose:** Extracts candidate moments from transcript windows and performs signal fusion and NMS.
- **File path:** `src/autoclipper/candidates.py`
- Includes `fuse_and_nms(cands, top_k=8, min_gap=cfg.min_gap_s)` and default `WEIGHTS`.

---

### 2.13 `features.py`
- **Purpose:** Extracts audio energy RMS envelope (computed once) and hook heuristics.
- **File path:** `src/autoclipper/features.py`

---

### 2.14 `rerank.py`
- **Purpose:** Listwise LLM judge over anonymized top-8 candidates using the 5-point rubric.
- **File path:** `src/autoclipper/rerank.py`

---

### 2.15 `hooks.py`
- **Purpose:** Generates 8 diverse hook variants, executes adversarial fidelity check at temperature 0, and builds `Meta`.
- **File path:** `src/autoclipper/hooks.py`
- Fallback: if all 8 variants fail fidelity check, set banner to first 3–5 words and set `hook_fallback=True`.

---

### 2.16 `cut.py`
- **Purpose:** Extracts frame-accurate intermediate video segments at constant 30 fps.
- **File path:** `src/autoclipper/cut.py`
- Command: `ffmpeg -nostdin -y -ss {start} -i source.mkv -t {dur} -vf fps=30 -c:v libx264 -preset veryfast -crf 12 -c:a aac -b:a 256k cut_{idx}.mp4`.

---

### 2.17 `track.py`
- **Purpose:** Face detection via OpenCV YuNet at 6 fps and framing plan (`TRACK`, `STACK`, `BLUR`).
- **File path:** `src/autoclipper/track.py`
- Exposes `smooth_cx(samples, crop_w, frame_w)` for testability.

---

### 2.18 `captions.py`
- **Purpose:** Generates styled word-by-word `.ass` subtitles with yellow highlights.
- **File path:** `src/autoclipper/captions.py`
- Signature: `generate_ass(words: list[Word], t0: float, out_path: Path, ...) -> Path`. Subtracts `t0` cut start offset.

---

### 2.19 `banner.py`
- **Purpose:** Renders an animated hook pill banner overlay with auto-shrinking text and alpha-blending ROI.
- **File path:** `src/autoclipper/banner.py`

---

### 2.20 `render.py`
- **Purpose:** OpenCV reader thread + bounded queue (size 8) -> FFmpeg NVENC encode. Two-pass EBU R128 loudnorm (`TP=-1.5`).
- **File path:** `src/autoclipper/render.py`
- Relative filter paths (`ass=captions.ass:fontsdir=fonts`) with `cwd = work_dir`.
- `verify_output(path) -> VerifyResult`: verifies 1080x1920, 30fps, H.264 High, -14 LUFS, moov before mdat box, and no black/frozen frames.

---

### 2.21 `package.py`
- **Purpose:** Packages finished clips, generates contact sheet, writes `upload_metadata.json`, `report.md`, and row template to `cfg.output_dir / "posts.csv"`.
- **File path:** `src/autoclipper/package.py`

---

### 2.22 `cli.py` & `__main__.py`
- **Purpose:** Typer CLI commands (`doctor`, `run`, `review`, `posted`, `clean`, `stats`).
- **File paths:** `src/autoclipper/cli.py` & `src/autoclipper/__main__.py`
- Guarded by `if __name__ == "__main__": app()`.
