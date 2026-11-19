# AutoClipper: MODULES.md
> **Version:** Aligned with PLAN.md v2.2 (final)  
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
    config --> models
    safety --> config
    hk --> config
    hk --> safety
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
    candidates --> config

    features --> models
    features --> config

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
- **Purpose:** Defines immutable Pydantic v2 data contracts used across all stages of the pipeline.
- **File path:** `src/autoclipper/models.py`
- **Public API:**
  ```python
  from pydantic import BaseModel, Field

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
      faces: list[list[tuple[float, float, float, float]]]  # (x, y, w, h) per frame

  class Clip(BaseModel):
      id: str
      source_id: str
      start: float
      end: float
      meta: Meta
      framing: str
      path: str | None = None
  ```
- **Algorithm / Implementation Details:** Pure Pydantic v2 classes with strict type checking, serialization, and deserialization. Any change in field types or names increments `SCHEMA_VERSION`.
- **Key Edge Cases:** Fractional timestamps with floating-point precision, empty candidate texts, empty face detection lists.
- **Required Tests:** Serialization/deserialization to/from JSON; negative start/end assertion tests; schema validation error checks.
- **Dependencies:** `pydantic >= 2.0`
- **Windows-specific notes:** None.

---

### 2.2 `config.py`
- **Purpose:** Loads and validates typed application configuration from `config.yaml` with environment variable overrides.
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
      rate_limit_requests_per_s: float = 0.333  # 1 request / 3s
      rate_limit_capacity: int = 5
      work_dir: Path = Path("work")
      output_dir: Path = Path("output")
      assets_dir: Path = Path("assets")

  def load_config(config_path: Path | str = "config.yaml") -> Config: ...
  ```
- **Algorithm / Implementation Details:** Read YAML dictionary, overlay with `AUTOCLIPPER_` environment variables, validate via `pydantic-settings`.
- **Key Edge Cases:** Missing YAML file defaults to safe defaults; invalid numeric ranges (`min_dur > max_dur`) raise `ValidationError`.
- **Required Tests:** YAML loading, env var override, validation checks.
- **Dependencies:** `pydantic-settings`, `pyyaml`
- **Windows-specific notes:** Normalize `Path` objects with backslash handling.

---

### 2.3 `safety.py`
- **Purpose:** Provides input sanitization, path traversal defenses, injection guards, subprocess wrappers, and rate-limiting primitives.
- **File path:** `src/autoclipper/safety.py`
- **Public API:**
  ```python
  from pathlib import Path
  import subprocess

  def validate_video_id(s: str) -> str: ...
  def validate_url(url: str) -> str: ...
  def safe_join(root: Path, *parts: str | Path) -> Path: ...
  def run(cmd: list[str], timeout: int = 300, cwd: Path | None = None) -> subprocess.CompletedProcess: ...
  def ass_escape(text: str) -> str: ...

  class TokenBucket:
      def __init__(self, rate_per_s: float, capacity: int): ...
      def acquire(self, n: int = 1) -> None: ...
      def try_acquire(self, n: int = 1) -> bool: ...

  class CircuitBreaker:
      def __init__(self, threshold: int = 3, cooldown_s: float = 1800.0): ...
      def record_failure(self) -> None: ...
      def record_success(self) -> None: ...
      def check(self) -> None: ...  # Raises CircuitBreakerOpenError if open
  ```
- **Algorithm / Implementation Details:**
  1. `validate_video_id`: regex match `^[A-Za-z0-9_-]{11}$`.
  2. `validate_url`: parse URL with `urllib.parse`, ensure scheme `https`, host in `{"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}`, strip queries except `v=`, strip credentials.
  3. `safe_join`: resolve absolute path and verify `.is_relative_to(root.resolve())`.
  4. `run`: subprocess execution with `shell=False`, `-nostdin` for FFmpeg, process-tree timeout termination, redaction of cookie paths in logs.
  5. `ass_escape`: strip `{`, `}`, `\`, replace newlines and control characters with space, collapse whitespace, truncate to max 200 chars.
  6. `TokenBucket`: monotonic clock leaky bucket algorithm.
  7. `CircuitBreaker`: state machine (CLOSED -> OPEN -> HALF-OPEN).
- **Key Edge Cases:** Path traversal via `../`, URL smuggling (`https://youtube.com.evil.com`), malicious ASS tags (`{\r}`, `{\p1}`), sub-process hanging.
- **Required Tests:** Traversal paths, unicode IDs, URL smuggling, ASS override injection, TokenBucket timing with fake clock, CircuitBreaker state transitions.
- **Dependencies:** Standard library (`re`, `urllib.parse`, `subprocess`, `time`, `pathlib`)
- **Windows-specific notes:** Process tree termination on Windows requires `taskkill /F /T /PID` or `os.kill` with `win32process` semantics if `kill()` leaves orphans.

---

### 2.4 `cache.py`
- **Purpose:** Implements content-addressed disk caching for each stage to enable resume and instant prompt-iteration reruns.
- **File path:** `src/autoclipper/cache.py`
- **Public API:**
  ```python
  from pathlib import Path
  from typing import Any

  def compute_cache_key(stage_name: str, stage_version: str, input_hashes: list[str], config_dict: dict[str, Any]) -> str: ...
  def get_cache(work_dir: Path, stage_name: str, cache_key: str) -> dict[str, Any] | None: ...
  def set_cache(work_dir: Path, stage_name: str, cache_key: str, data: dict[str, Any]) -> None: ...
  ```
- **Algorithm / Implementation Details:**
  1. Hash calculation: `sha256(stage_name + stage_version + "".join(sorted(input_hashes)) + json.dumps(config_dict, sort_keys=True))`.
  2. Writes `<work_dir>/<stage_name>_<cache_key[:12]>.json`.
  3. On prompt bump, stages 4–9 produce new cache keys while stages 1–3 hit existing caches.
- **Key Edge Cases:** Concurrent writes handled via atomic write-then-rename; corrupted cache JSON handled by ignoring and invalidating.
- **Required Tests:** Key determinism, dictionary key ordering invariance, cache invalidation when config changes.
- **Dependencies:** `hashlib`, `json`, `pathlib`
- **Windows-specific notes:** Atomic rename on Windows requires `replace()` instead of `rename()` if target exists.

---

### 2.5 `housekeeping.py`
- **Purpose:** Reclaims VRAM/RAM deterministically across stages and bounds disk usage without touching files outside managed roots or evicting retained source videos.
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
- **Algorithm / Implementation Details:**
  1. `vram_used_mb`: executes `nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits`.
  2. `run_isolated`: spawns worker in a separate process via `mp.get_context("spawn").Pool(1, maxtasksperchild=1)`, waits for process exit (which releases 100% VRAM/RAM at OS level), then calls `wait_vram_below()`.
  3. `cleanup_after_render`: if `keep_source=True`, only unlinks `cut_*.mp4` and `*.raw`, preserving `source.*` and `*.json`.
  4. `evict_oldest_work`: sorts `work/<video_id>` directories by modification time (mtime); deletes oldest directories completely until free disk >= `min_free_gb` (15.0 GB).
- **Key Edge Cases:** `nvidia-smi` missing returns `None`; CPU-only machines bypass VRAM waits; `safe_rm` raises `ValueError` if a path escapes roots.
- **Required Tests:** `safe_rm` root restriction; `cleanup_after_render` retention with `keep_source=True/False`; `cleanup_posted` grace period; `evict_oldest_work` LRU order; `run_isolated` execution.
- **Dependencies:** `multiprocessing`, `shutil`, `psutil` or standard `os`/`subprocess`
- **Windows-specific notes:** **MANDATORY:** `fn` must be a module top-level function, and caller scripts must use `if __name__ == "__main__":` to prevent Windows spawn fork-bombs.

---

### 2.6 `doctor.py`
- **Purpose:** Pre-flight diagnostic tool that verifies system dependencies, drivers, models, and configurations before running.
- **File path:** `src/autoclipper/doctor.py`
- **Public API:**
  ```python
  def check_ffmpeg() -> tuple[bool, str]: ...
  def check_nvenc() -> tuple[bool, str]: ...
  def check_cuda_ctranslate() -> tuple[bool, str]: ...
  def check_vram() -> tuple[bool, str]: ...
  def check_ollama(model: str) -> tuple[bool, str]: ...
  def check_ytdlp() -> tuple[bool, str]: ...
  def check_disk(min_free_gb: float = 15.0) -> tuple[bool, str]: ...
  def check_assets() -> tuple[bool, str]: ...
  def check_config_and_sources() -> tuple[bool, str]: ...
  def run_doctor() -> bool: ...
  ```
- **Algorithm / Implementation Details:** Executes lightweight probes (e.g., test 1-second NVENC encode, test ctranslate2 CUDA tensor, probe Ollama `/api/tags`).
- **Key Edge Cases:** Missing binary outputs descriptive fix instructions (e.g., "Install cuDNN 9 DLLs or set PATH").
- **Required Tests:** Mocked success and failure cases for each component.
- **Dependencies:** `rich` for formatting, `httpx`, `hashlib`
- **Windows-specific notes:** Checks DLL availability in Windows System/Python paths.

---

### 2.7 `ingest.py`
- **Purpose:** Downloads or ingests video source and metadata, enforces rights allowlist, and extracts engagement heatmaps.
- **File path:** `src/autoclipper/ingest.py`
- **Public API:**
  ```python
  from dataclasses import dataclass
  from pathlib import Path

  @dataclass
  class Ingested:
      video_id: str
      source_path: Path
      info: dict
      heatmap: list[dict] | None
      duration: float

  def ingest(url_or_path: str, cfg: Config) -> Ingested: ...
  ```
- **Algorithm / Implementation Details:**
  1. Check rights in `sources.yaml` (or allow if `--unlisted-ok` is set).
  2. If local path: validate with `safe_join`, run `ffprobe`, duration check.
  3. If URL: call `yt_dlp.YoutubeDL` with token bucket and circuit breaker.
  4. Download format: `bv*[height<=1440]+ba/b[height<=1440]` merged to `.mkv` or `.mp4`.
  5. Check free disk before starting download (`>= 3x` estimated file size).
- **Key Edge Cases:** 429 Bot detection; live streams rejected; source duration > `max_source_minutes` rejected.
- **Required Tests:** Allowlist rejection test; local file probe test; mock yt-dlp metadata extraction.
- **Dependencies:** `yt-dlp`, `pyyaml`, `safety.py`, `housekeeping.py`
- **Windows-specific notes:** Long path support and safe filenames.

---

### 2.8 `heatmap.py`
- **Purpose:** Extracts and filters peak viewer engagement windows from YouTube heatmap telemetry.
- **File path:** `src/autoclipper/heatmap.py`
- **Public API:**
  ```python
  def peaks(heatmap: list[dict] | None, duration: float, top_k: int = 6, min_value: float = 0.70, min_gap: float = 45.0, skip_head: float = 0.04) -> list[tuple[float, float, float]]: ...
  ```
- **Algorithm / Implementation Details:**
  1. If `heatmap is None` or `len(heatmap) < 20`, return `[]`.
  2. Discard bins where `start_time < skip_head * duration`.
  3. Filter bins where `value >= min_value`.
  4. Sort descending by engagement `value`.
  5. Greedy Non-Maximum Suppression (NMS): accept peak if `abs(center - chosen_center) >= min_gap`.
  6. Return `(center - 45s, center + 45s, value)` clamped to `[0, duration]`.
- **Key Edge Cases:** Empty heatmap, flat heatmap below `min_value`, video shorter than 90s.
- **Required Tests:** NMS deduplication, ties stability, head skipping, edge boundary clamping.
- **Dependencies:** Standard library.
- **Windows-specific notes:** None.

---

### 2.9 `transcribe.py`
- **Purpose:** Transcribes audio to word-level timestamps using Whisper in an isolated process to guarantee zero VRAM leak.
- **File path:** `src/autoclipper/transcribe.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import Word

  def _transcribe_worker(audio_path_str: str, ranges: list[tuple[float, float]] | None, model_name: str, language: str) -> list[dict]: ...
  def transcribe(audio_path: Path, ranges: list[tuple[float, float]] | None, cfg: Config) -> list[Word]: ...
  ```
- **Algorithm / Implementation Details:**
  1. Top-level worker `_transcribe_worker` executes inside `housekeeping.run_isolated()`.
  2. Load `faster_whisper.WhisperModel(model_name, device="cuda", compute_type="float16")`.
  3. Wrap in `BatchedInferencePipeline(batch_size=16)`.
  4. Transcribe with `word_timestamps=True`, `vad_filter=True`, `condition_on_previous_text=False`.
  5. If ranges specified: extract audio ranges via FFmpeg, transcribe each slice, add timestamp offsets.
  6. Fallback chain: CUDA fp16 -> CUDA int8_float16 -> CPU int8.
  7. Worker calls `housekeeping.release_in_process()` before exiting.
- **Key Edge Cases:** CUDA OOM triggers fallback; empty speech ranges; hallucination loops suppressed by `condition_on_previous_text=False`.
- **Required Tests:** Monotonic word timestamps, zero negative duration words, range offset reconstruction.
- **Dependencies:** `faster-whisper`, `ctranslate2 >= 4.6`, `housekeeping.py`
- **Windows-specific notes:** **MANDATORY:** `_transcribe_worker` must be defined at the module top level and picklable by `multiprocessing.spawn`.

---

### 2.10 `textindex.py`
- **Purpose:** Groups transcribed words into sentences and provides $O(\log n + k)$ time-slice queries.
- **File path:** `src/autoclipper/textindex.py`
- **Public API:**
  ```python
  from autoclipper.models import Word, Sentence

  def build_sentences(words: list[Word]) -> list[Sentence]: ...

  class WordIndex:
      def __init__(self, words: list[Word]): ...
      def slice(self, t0: float, t1: float) -> list[Word]: ...
      def sentence_at(self, t: float) -> int: ...
  ```
- **Algorithm / Implementation Details:**
  1. `build_sentences`: split on punctuation (`.`, `?`, `!`), pause duration $> 1.0\text{s}$, or max word count $\ge 35$.
  2. `WordIndex`: precomputes `starts = [w.s for w in words]`.
  3. `slice`: uses `bisect.bisect_left` and `bisect.bisect_right` for $O(\log n + k)$ word retrieval.
- **Key Edge Cases:** Words with identical start times, empty word list, pauses at sentence boundaries.
- **Required Tests:** Split on punctuation, split on pause $> 1.0$s, split on 35 words; binary search slice correctness.
- **Dependencies:** Standard library (`bisect`).
- **Windows-specific notes:** None.

---

### 2.11 `llm.py`
- **Purpose:** Model-agnostic local LLM client supporting schema-constrained generation and deterministic memory unloading.
- **File path:** `src/autoclipper/llm.py`
- **Public API:**
  ```python
  from typing import Protocol, Any

  class LLM(Protocol):
      def generate_json(self, prompt: str, schema: dict, *, system: str | None = None, temperature: float = 0.3, seed: int | None = None) -> dict: ...
      def unload(self) -> None: ...

  class OllamaLLM:
      def __init__(self, host: str = "http://127.0.0.1:11434", model: str = "qwen2.5:14b", num_ctx: int = 8192): ...
      def generate_json(self, prompt: str, schema: dict, *, system: str | None = None, temperature: float = 0.3, seed: int | None = None) -> dict: ...
      def unload(self) -> None: ...

  class OpenAICompatLLM:
      def __init__(self, base_url: str, model: str, api_key: str = "dummy"): ...
      def generate_json(self, prompt: str, schema: dict, *, system: str | None = None, temperature: float = 0.3, seed: int | None = None) -> dict: ...
      def unload(self) -> None: ...
  ```
- **Algorithm / Implementation Details:**
  1. `OllamaLLM` sends `POST /api/generate` with `format=schema`, `stream=False`.
  2. Thread lock / Semaphore(1) ensures single active inference request.
  3. `unload()` sends empty prompt with `keep_alive: 0`, then calls `housekeeping.wait_vram_below()`.
- **Key Edge Cases:** Timeout after 300s, JSON validation retry on schema violation, Ollama offline.
- **Required Tests:** Mocked JSON response, retry on schema violation, unload call verification.
- **Dependencies:** `httpx`, `pydantic`, `housekeeping.py`
- **Windows-specific notes:** Bind strictly to `127.0.0.1`.

---

### 2.12 `candidates.py`
- **Purpose:** Extracts candidate viral moments from transcript windows using the LLM.
- **File path:** `src/autoclipper/candidates.py`
- **Public API:**
  ```python
  from autoclipper.models import Word, Sentence, Candidate
  from autoclipper.config import Config
  from autoclipper.llm import LLM

  def extract(words: list[Word], windows: list[tuple[float, float]] | None, cfg: Config, llm: LLM) -> list[Candidate]: ...
  ```
- **Algorithm / Implementation Details:**
  1. Slide ~6-minute windows (overlap 45s) across sentences (or use heatmap peak windows).
  2. Format transcript with delimiters `<<<TRANSCRIPT ... TRANSCRIPT>>>`.
  3. Prompt LLM with reason-first schema: `reason -> start_id -> end_id -> score`.
  4. Map sentence IDs back to start/end timestamps via `Sentence` metadata.
- **Key Edge Cases:** Model returns IDs outside window range (clamped or rejected); empty candidate list.
- **Required Tests:** Prompt structure, mapping sentence ID to timestamps, boundary clamping.
- **Dependencies:** `models.py`, `textindex.py`, `llm.py`
- **Windows-specific notes:** None.

---

### 2.13 `features.py`
- **Purpose:** Computes objective heuristic and audio signals for candidate moments (audio energy, hook patterns, heat overlap).
- **File path:** `src/autoclipper/features.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import Candidate, Word

  def compute_audio_energy(audio_path: Path, start: float, end: float, global_mean: float, global_std: float) -> float: ...
  def compute_hook_heuristics(text: str, first_word_delay: float) -> float: ...
  def add_features(cands: list[Candidate], words: list[Word], audio_path: Path, heatmap: list[dict] | None) -> list[Candidate]: ...
  ```
- **Algorithm / Implementation Details:**
  1. Calculate RMS energy z-score squashed via sigmoid to $[0.0, 1.0]$.
  2. Compute hook heuristics: interrogative start, bold statement, filler word penalty, speech cadence.
  3. Compute heatmap overlap fraction.
- **Key Edge Cases:** Silence in audio, candidate with no words, missing heatmap.
- **Required Tests:** Sigmoid bounds, heuristic score logic, missing audio fallback.
- **Dependencies:** `numpy`, `scipy` or `ffmpeg` volume probe.
- **Windows-specific notes:** None.

---

### 2.14 `rerank.py`
- **Purpose:** Fuses multi-modal features and executes listwise LLM judge to pick the top $N$ moments.
- **File path:** `src/autoclipper/rerank.py`
- **Public API:**
  ```python
  from autoclipper.models import Candidate
  from autoclipper.llm import LLM
  from autoclipper.config import Config

  def fuse_and_nms(cands: list[Candidate], top_k: int = 8, min_gap: float = 45.0) -> list[Candidate]: ...
  def rerank(cands: list[Candidate], llm: LLM, top_n: int = 3) -> list[Candidate]: ...
  ```
- **Algorithm / Implementation Details:**
  1. Fusion score: `final = 0.45*llm + 0.20*heat + 0.15*energy + 0.10*heur + 0.10*agree`.
  2. Greedy NMS over candidates sorted by final score with `min_gap` threshold.
  3. Send top 8 anonymized candidates (A–H) to LLM listwise judge with 1–5 rubric.
- **Key Edge Cases:** Fewer candidates than `top_n`, identical candidate scores.
- **Required Tests:** Fusion formula math, NMS temporal suppression, position bias mitigation.
- **Dependencies:** `models.py`, `llm.py`
- **Windows-specific notes:** None.

---

### 2.15 `hooks.py`
- **Purpose:** Generates 8 diverse hook variants, executes an adversarial fidelity check, and crafts upload metadata.
- **File path:** `src/autoclipper/hooks.py`
- **Public API:**
  ```python
  from autoclipper.models import Candidate, Meta
  from autoclipper.llm import LLM

  def generate_hook_variants(cand: Candidate, llm: LLM) -> list[str]: ...
  def fidelity_check(hook: str, clip_text: str, llm: LLM) -> bool: ...
  def make_meta(cand: Candidate, llm: LLM) -> Meta: ...
  ```
- **Algorithm / Implementation Details:**
  1. Generate 8 hook variants at temperature 0.8 across styles (curiosity gap, contradiction, stat, etc.).
  2. Enforce constraints: 3–5 words, no emoji, ALL CAPS.
  3. Temperature 0 fidelity check: verify claim is literally supported by clip text; reject hallucinations.
  4. Generate SEO title ($\le 80$ chars), pinned question comment, and 5 hashtags.
- **Key Edge Cases:** All hooks fail fidelity check (fallback to candidate first sentence).
- **Required Tests:** Word count enforcement, emoji stripping, fidelity rejection logic.
- **Dependencies:** `models.py`, `llm.py`, `safety.py`
- **Windows-specific notes:** None.

---

### 2.16 `cut.py`
- **Purpose:** Extracts frame-accurate lossless-ish intermediate video segments for each candidate clip.
- **File path:** `src/autoclipper/cut.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import Candidate

  def cut_segment(source_path: Path, cand: Candidate, out_path: Path, padding_start: float = 0.15, padding_end: float = 0.40) -> Path: ...
  ```
- **Algorithm / Implementation Details:**
  1. Calculate `start = max(0.0, cand.start - padding_start)`, `dur = (cand.end + padding_end) - start`.
  2. Run: `ffmpeg -nostdin -y -ss {start} -i {source_path} -t {dur} -c:v libx264 -preset veryfast -crf 12 -c:a aac -b:a 256k {out_path}`.
  3. Output named `cut_{idx}.mp4`.
- **Key Edge Cases:** Segment start $< 0$, segment end exceeds video duration.
- **Required Tests:** Duration bounds, padding math, output file creation.
- **Dependencies:** `safety.py`
- **Windows-specific notes:** Paths enclosed in quotes or passed as argument lists to avoid backslash escaping issues.

---

### 2.17 `track.py`
- **Purpose:** Analyzes face geometry across sampled frames and generates a robust vertical framing plan (`TRACK`, `STACK`, or `BLUR`).
- **File path:** `src/autoclipper/track.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import FramePlan
  from autoclipper.config import Config

  def plan(cut_path: Path, cfg: Config) -> FramePlan: ...
  ```
- **Algorithm / Implementation Details:**
  1. Sample video at 6 fps, resize width to 640px, detect faces via OpenCV YuNet (`score >= 0.7`).
  2. Scene cut detection: HSV histogram correlation $< 0.5$ triggers hard boundary (no smoothing across cuts).
  3. Mode selection: 1 face $\rightarrow$ `TRACK`; 2 faces $\ge 60\%$ $\rightarrow$ `STACK`; 3+ or no faces $\rightarrow$ `BLUR`.
  4. Hysteresis: segments $< 2.0$s merged into adjacent segments.
  5. `TRACK` smoothing: linear gap fill $\rightarrow$ median filter ($k=5$) $\rightarrow$ zero-phase forward-backward EMA ($\alpha=0.15$) $\rightarrow$ dead zone ($\pm 6\%$) $\rightarrow$ smoothstep easing $\rightarrow$ per-frame `np.interp`.
- **Key Edge Cases:** Sudden face disappearance, rapid camera pans, multi-person talk shows.
- **Required Tests:** Synthetic face sequences (jitter, dropout, jump); mode hysteresis; cut boundary isolation.
- **Dependencies:** `opencv-python`, `numpy`
- **Windows-specific notes:** YuNet ONNX model path resolved safely.

---

### 2.18 `captions.py`
- **Purpose:** Generates styled, animated word-by-word `.ass` subtitle files positioned in safe viewing zones.
- **File path:** `src/autoclipper/captions.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import Word

  def generate_ass(words: list[Word], out_ass_path: Path, font_name: str = "Montserrat ExtraBold", font_size: int = 78) -> Path: ...
  ```
- **Algorithm / Implementation Details:**
  1. Write ASS header with `PlayResX: 1080`, `PlayResY: 1920`.
  2. Group words into 2–3 word chunks (max 16 chars/line, max 2 lines).
  3. Generate one `Dialogue` line per word: display full chunk with active word highlighted via `\c&H0000FFFF&` (yellow BGR) and scale pop `\t(0,80,\fscx100\fscy100)`.
  4. Enforce safe margins: bottom 480px, sides 90px.
  5. Run all text through `safety.ass_escape()`.
- **Key Edge Cases:** Words with special characters or brackets escaped; empty word list.
- **Required Tests:** Tag escaping, word chunking boundary, dialogue start/end continuity.
- **Dependencies:** `safety.py`, `models.py`
- **Windows-specific notes:** ASS text encoding must be UTF-8 without BOM.

---

### 2.19 `banner.py`
- **Purpose:** Renders an animated hook pill banner overlay with auto-shrinking text and alpha-blending.
- **File path:** `src/autoclipper/banner.py`
- **Public API:**
  ```python
  import numpy as np

  def create_banner_overlay(hook_text: str, width: int = 1080, height: int = 1920, top_margin: int = 240) -> np.ndarray: ...
  def apply_banner(frame_bgr: np.ndarray, banner_rgba: np.ndarray, t: float, hook_seconds: float = 4.0, fade_duration: float = 0.3) -> np.ndarray: ...
  ```
- **Algorithm / Implementation Details:**
  1. Pillow draws rounded rectangle (semi-transparent dark background).
  2. Auto-shrink font size to fit text within safe margins in max 2 lines.
  3. Alpha-blend into top safe zone ($\ge 220$px from top).
  4. Display for `hook_seconds` with a 0.3s linear alpha fade-out.
- **Key Edge Cases:** Excessively long hook text wraps or auto-scales; zero duration banner.
- **Required Tests:** Alpha blending array shapes, text wrapping, fade calculation.
- **Dependencies:** `Pillow`, `numpy`, `safety.py`
- **Windows-specific notes:** Font path loading via `safe_join`.

---

### 2.20 `render.py`
- **Purpose:** Orchestrates multi-threaded video cropping, subtitle burning, hook blending, loudness normalization, and NVENC encoding.
- **File path:** `src/autoclipper/render.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import Clip, FramePlan
  from autoclipper.config import Config

  def render(clip: Clip, cut_path: Path, plan: FramePlan, ass_path: Path, banner_rgba: np.ndarray | None, out_path: Path, cfg: Config) -> None: ...
  def verify_output(path: Path, min_dur: float = 25.0, max_dur: float = 40.0) -> bool: ...
  ```
- **Algorithm / Implementation Details:**
  1. Pass 1 loudnorm: run FFmpeg loudnorm analysis, parse JSON output from stderr (`measured_I`, `measured_TP`, `measured_LRA`, `measured_thresh`, `offset`).
  2. Spawn FFmpeg encoder reading raw BGR from `stdin` and audio from `cut_path`.
  3. Reader thread reads OpenCV frames into bounded queue (`maxsize=8`).
  4. Writer thread applies per-frame mode (`TRACK`, `STACK`, or `BLUR`), overlays banner, pipes BGR to FFmpeg.
  5. Encode with `h264_nvenc` (fallback `libx264`).
  6. Execute `verify_output()`: verify 1080x1920, 30fps, H.264 High, -14 LUFS, moov atom before mdat.
  7. When all clips pass, run `housekeeping.cleanup_after_render(work_dir, roots, keep_source=cfg.keep_source)`.
- **Key Edge Cases:** NVENC session limit reached (falls back to libx264); FFmpeg pipe deadlock avoided via bounded queue and separate reader/writer.
- **Required Tests:** Pipeline error propagation, verify_output attribute parsing, cleanup_after_render trigger.
- **Dependencies:** `opencv-python`, `numpy`, `safety.py`, `housekeeping.py`
- **Windows-specific notes:** Execute FFmpeg with `cwd=work_dir` and relative filter paths (`ass=captions.ass:fontsdir=fonts`) to bypass Windows colon/backslash escaping issues in FFmpeg filter syntax.

---

### 2.21 `package.py`
- **Purpose:** Packages finished clips, generates contact sheet grid, writes upload metadata, and produces run reports.
- **File path:** `src/autoclipper/package.py`
- **Public API:**
  ```python
  from pathlib import Path
  from autoclipper.models import Clip

  def generate_contact_sheet(clip_paths: list[Path], out_jpg: Path) -> Path: ...
  def write_metadata(clips: list[Clip], credit_line: str, out_json: Path) -> None: ...
  def write_report(video_id: str, clips: list[Clip], timings: dict, out_md: Path) -> None: ...
  def append_posts_csv(clips: list[Clip], csv_path: Path = Path("posts.csv")) -> None: ...
  def package_run(video_id: str, clips: list[Clip], cfg: Config, timings: dict) -> None: ...
  ```
- **Algorithm / Implementation Details:**
  1. Copies rendered clips to `output/<video_id>/clip_{idx}.mp4`.
  2. Generates `contact_sheet.jpg` (1 tile every 3 seconds per clip via FFmpeg tile filter).
  3. Writes `upload_metadata.json` containing titles, hooks, hashtags, and credit lines.
  4. Appends clip rows to `posts.csv` template.
  5. Writes comprehensive `report.md`.
- **Key Edge Cases:** Missing clips skipped with warning; existing `posts.csv` preserved and appended.
- **Required Tests:** JSON metadata structure, CSV appending without header duplication.
- **Dependencies:** `models.py`, `safety.py`, `config.py`
- **Windows-specific notes:** Use standard newline formatting in CSV writer (`lineterminator='\n'`).

---

### 2.22 `cli.py`
- **Purpose:** Typer CLI providing user-facing commands for inspection, execution, review, and maintenance.
- **File path:** `src/autoclipper/cli.py`
- **Public API:**
  ```python
  import typer

  app = typer.Typer(help="AutoClipper: Local short-form video generation pipeline.")

  @app.command()
  def doctor(): ...

  @app.command()
  def run(url_or_path: str, top: int = 3, force: str | None = None, keep_source: bool = True, unlisted_ok: bool = False): ...

  @app.command()
  def review(video_id: str): ...

  @app.command()
  def posted(video_id: str): ...

  @app.command()
  def clean(dry_run: bool = False): ...

  @app.command()
  def stats(): ...

  if __name__ == "__main__":
      app()
  ```
- **Algorithm / Implementation Details:**
  1. CLI entry point wrapped in `if __name__ == "__main__":`.
  2. `run`: executes `housekeeping.sweep()` -> stages 1 through 10 -> `housekeeping.cleanup_after_render()`.
  3. `posted`: invokes `housekeeping.mark_posted()`.
  4. `clean`: executes `housekeeping.sweep(dry_run=dry_run)`.
- **Key Edge Cases:** Interrupted pipeline leaves cached stages intact for instant resume.
- **Required Tests:** CLI argument parsing, help commands, exit codes.
- **Dependencies:** `typer`, `rich`, all pipeline modules.
- **Windows-specific notes:** **MANDATORY:** `if __name__ == "__main__":` guard is strictly required on Windows to prevent recursive child process spawning when `housekeeping.run_isolated()` creates worker processes.
