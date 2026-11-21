# AutoClipper Codebase Audit (Task 0.1)

**Date:** 2026-11-21  
**Auditor:** Lead AI Engineer  
**Baseline Commit:** `b4ac877`  
**Governing Document:** `V3_PLAN.md` §7 (Phase 0, Task 0.1)  
**Test Suite Status:** 174 passed, 2 skipped in 81.5s  

---

## 1. Executive Summary & Health Check

AutoClipper v1 is an exceptionally well-engineered personal video clipping engine. It possesses clean data contracts (Pydantic v2), deterministic VRAM sequencing (isolated child processes for Faster-Whisper, explicit Ollama unloading before NVENC), surgical section downloading via `yt-dlp`, a rich multi-modal fusion scoring pipeline, an adaptive ASS karaoke subtitle engine, and a Netflix-themed web interface.

However, as identified in `V3_PLAN.md`, the codebase currently exhibits **strong platform coupling to Windows and NVIDIA hardware**, lacks hardware profiling, has no CPU-only execution path, contains no encoder abstraction beyond a hardcoded NVENC-first fallback, and lacks plugin interfaces.

This audit establishes the ground truth for Phase 0 and maps out every assumption to prepare for **Phase 1A: System Check, Review & Guided Setup Engine**.

---

## 2. Complete Module Map & Public API

The `src/autoclipper/` package contains 27 Python modules:

| Module | Lines | Primary Responsibility | Key Public Functions & Classes |
|---|---|---|---|
| `__init__.py` | 33 | Package initialization & Windows CUDA DLL registration | `_register_cuda_dlls()` |
| `__main__.py` | 13 | Package execution entry point (`python -m autoclipper`) | CLI invocation |
| `models.py` | 165 | Pydantic v2 data contracts | `Word`, `Sentence`, `Candidate`, `Meta`, `Clip`, `FramePlan`, `Ingested`, `WEIGHTS` |
| `config.py` | 135 | Configuration loader with YAML and env overrides | `Config`, `load_config()` |
| `safety.py` | 328 | Input sanitization, path security, circuit breaker, safe subprocess | `validate_video_id()`, `validate_url()`, `safe_join()`, `escape_ass_text()`, `strip_emojis()`, `TokenBucket`, `CircuitBreaker`, `safe_subprocess_run()` |
| `cache.py` | 158 | Content-addressed caching with Merkle keying & atomic replacement | `make_cache_key()`, `get_cached()`, `set_cached()` |
| `housekeeping.py` | 198 | VRAM querying, sweep disk cleanup, process isolation | `query_vram_mb()`, `reclaim_memory()`, `run_isolated()`, `sweep()`, `cleanup_after_render()`, `mark_posted()` |
| `doctor.py` | 184 | Pre-flight environment diagnostics | `diagnose()`, `check_python()`, `check_ffmpeg()`, `check_cuda()`, `check_nvidia_smi()`, `check_ollama()` |
| `ingest.py` | 275 | Source video & metadata ingestion with rate limiting | `ingest()`, `reset_rate_limiter()` |
| `subtitles.py` | 212 | Native YouTube timed-token parser (Lightning Stream Mode) | `fetch_youtube_timed_subtitles()` |
| `heatmap.py` | 98 | YouTube engagement heatmap peak extraction & NMS windowing | `peaks()`, `filter_words_by_peaks()` |
| `transcribe.py` | 198 | Process-isolated Faster-Whisper ASR | `transcribe()`, `_transcribe_worker()` |
| `textindex.py` | 162 | Sentence chunking & binary search word index | `build_sentences()`, `WordIndex` |
| `llm.py` | 175 | Local Ollama client with JSON schema enforcement & VRAM unload | `OllamaLLM`, `StructuredOutputError` |
| `candidates.py` | 198 | Reason-first moment candidate extraction & NMS | `extract_candidates()`, `fuse_and_nms()` |
| `features.py` | 178 | Multi-modal signal fusion (audio RMS, heatmap, heuristics) | `add_features()`, `extract_audio_energy()`, `compute_heuristics()` |
| `rerank.py` | 142 | Listwise LLM judge moment reranking | `rerank()`, `_build_rerank_prompt()` |
| `hooks.py` | 185 | 8-style viral hook generator & adversarial fact checking | `make_meta()`, `generate_hooks()`, `verify_claim_fidelity()` |
| `cut.py` | 165 | Surgical section download / FFmpeg segment extraction | `cut_segment()`, `_cut_from_local_source()`, `_cut_via_ytdlp_section()` |
| `track.py` | 315 | OpenCV YuNet face detection & 7-stage camera smoothing | `plan()`, `smooth_cx()`, `detect_faces_sample()` |
| `captions.py` | 195 | Word-by-word yellow highlighted ASS subtitle generation | `generate_ass()`, `format_ass_time()`, `build_ass_events()` |
| `banner.py` | 168 | Pillow hook pill banner rendering & ROI blending | `render_banner_pill()`, `overlay_banner_frame()` |
| `render.py` | 448 | Multi-aspect video compositor (NVENC/x264, CTA, outro) | `render_clip()`, `_build_filter_complex()`, `_run_encode_with_fallback()`, `_append_outro_cta()` |
| `package.py` | 223 | Output packaging, metadata JSON, contact sheet, posts.csv | `package_clips()`, `generate_contact_sheet()`, `update_posts_csv()` |
| `review.py` | 155 | Gradio review UI & Rich console inspection | `launch_review_ui()`, `build_review_blocks()`, `load_clip_metadata()`, `save_clip_metadata()` |
| `webapp.py` | 315 | FastAPI web application with SSE progress & VRAM release | `app`, `/api/run`, `/api/status`, `/api/clear`, `/api/cancel` |
| `cli.py` | 312 | Typer CLI commands | `run`, `doctor`, `review`, `posted`, `clean`, `stats`, `serve` |

---

## 3. End-to-End Data Flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant CLI as CLI / Web UI
    participant HK as housekeeping
    participant Ingest as ingest & subtitles
    participant ASR as transcribe (Whisper)
    participant Text as textindex
    participant LLM as llm (Ollama)
    participant Audio as features
    participant Cut as cut (yt-dlp/ffmpeg)
    participant Track as track (YuNet)
    participant Render as render (NVENC/x264)
    participant Pkg as package

    User->>CLI: autoclipper run <URL> --aspect 9:16
    CLI->>HK: sweep() (enforce min 15GB disk)
    CLI->>Ingest: ingest(url)
    alt Native YouTube Timed Subtitles Exist
        Ingest->>Ingest: subtitles.fetch_youtube_timed_subtitles() (0s Whisper!)
    else No Subtitles Available
        Ingest->>ASR: transcribe() (spawned isolated child)
        ASR-->>CLI: words: list[Word] (100% VRAM freed on exit)
    end
    CLI->>Text: build_sentences(words)
    CLI->>LLM: extract_candidates(sentences)
    CLI->>Audio: add_features(candidates, audio_path, heatmap)
    CLI->>LLM: rerank(enriched_candidates)
    CLI->>LLM: make_meta(selected_candidates)
    CLI->>LLM: llm.unload() (VRAM reclaimed before render)
    loop For each top clip
        CLI->>Cut: cut_segment(candidate)
        CLI->>Track: plan(cut_file) (6fps YuNet sample + smoothing)
        CLI->>Render: generate_ass() + render_clip(plan, aspect_ratio, CTA)
    end
    CLI->>Pkg: package_clips() -> output/<video_id>/
    CLI->>HK: cleanup_after_render() (purge intermediate cut_*.mp4)
    CLI-->>User: Delivery: clip_*.mp4 + upload_metadata.json
```

---

## 4. Public Interfaces & CLI Commands

### 4.1 CLI Commands (`autoclipper ...`)
1. **`run`**: Core end-to-end pipeline.
   - Flags: `--top` (`-n`), `--aspect` (`-a`), `--captions`, `--banner`, `--cta-text`, `--cta-video`, `--source`, `--unlisted-ok`, `--debug-zones`, `--crf`, `--config`.
2. **`doctor`**: Runs environment pre-flight diagnostics.
3. **`review`**: Launches Gradio web player or console table.
4. **`posted`**: Marks a video as posted in `posts.csv` to activate 48h cleanup buffer.
5. **`clean`**: Enforces minimum free disk headroom (supports `--dry-run`).
6. **`stats`**: Displays pipeline telemetry, free disk headroom, and posts tracked.
7. **`serve`**: Launches FastAPI web UI on `http://127.0.0.1:8000`.

### 4.2 Web API Endpoints (`autoclipper.webapp`)
- `GET /`: Serves Netflix dark-mode HTML interface.
- `POST /api/run`: Starts asynchronous background clipping job.
- `GET /api/status/{job_id}`: Server-Sent Events (SSE) log & progress stream.
- `GET /api/clip/{video_id}/{idx}`: Streams rendered MP4 video.
- `GET /api/thumb/{video_id}/{idx}`: Serves clip thumbnail JPG.
- `GET /api/meta/{video_id}`: Returns `upload_metadata.json`.
- `POST /api/clear`: Flushes PyTorch CUDA cache, forces garbage collection, and unloads Ollama VRAM.
- `POST /api/cancel/{job_id}`: Cooperatively aborts an in-progress render.
- `POST /api/mark-posted/{video_id}`: Marks video published in `posts.csv`.

---

## 5. Configuration Keys & Defaults

From `src/autoclipper/config.py` and `config.yaml`:

| Config Key | Default Value | Environment Variable | Purpose |
|---|---|---|---|
| `model` | `"qwen2.5:14b"` | `AUTOCLIPPER_MODEL` | Ollama LLM model tag |
| `num_ctx` | `16384` | `AUTOCLIPPER_NUM_CTX` | Context window size |
| `temperature` | `0.1` | `AUTOCLIPPER_TEMPERATURE` | LLM temperature |
| `ollama_url` | `"http://127.0.0.1:11434"` | `AUTOCLIPPER_OLLAMA_URL` | Ollama server API endpoint |
| `whisper_model` | `"large-v3-turbo"` | `AUTOCLIPPER_WHISPER_MODEL` | Faster-Whisper model size |
| `whisper_device` | `"cuda"` | `AUTOCLIPPER_WHISPER_DEVICE` | ASR compute device (`cuda` or `cpu`) |
| `whisper_compute_type` | `"float16"` | `AUTOCLIPPER_WHISPER_COMPUTE_TYPE` | Precision (`float16` or `int8`) |
| `min_free_gb` | `15.0` | `AUTOCLIPPER_MIN_FREE_GB` | Minimum SSD disk headroom |
| `posted_grace_hours`| `48.0` | `AUTOCLIPPER_POSTED_GRACE_HOURS` | Grace period before purging posted media |
| `keep_source` | `True` | `AUTOCLIPPER_KEEP_SOURCE` | Retain source video for instant reruns |
| `caption_font` | `"Montserrat ExtraBold"` | `AUTOCLIPPER_CAPTION_FONT` | Subtitle font family |
| `caption_size` | `42` | `AUTOCLIPPER_CAPTION_SIZE` | Subtitle font size |
| `caption_color` | `"&H00FFFFFF"` | `AUTOCLIPPER_CAPTION_COLOR` | ASS primary text color |
| `caption_highlight` | `"&H0000FFFF"` | `AUTOCLIPPER_CAPTION_HIGHLIGHT` | ASS highlighted word color |
| `crf` | `18` | `AUTOCLIPPER_CRF` | NVENC / x264 constant rate factor |
| `preset` | `"p5"` | `AUTOCLIPPER_PRESET` | NVENC encoder quality preset |
| `work_dir` | `"work"` | `AUTOCLIPPER_WORK_DIR` | Scratch workspace directory |
| `output_dir` | `"output"` | `AUTOCLIPPER_OUTPUT_DIR` | Packaged delivery directory |

---

## 6. Hardcoded Platform Assumptions (File & Line Catalog)

Every hardcoded platform assumption identified across the codebase:

### 6.1 Windows-Specific Assumptions
1. **`src/autoclipper/__init__.py:10-31`**:
   - Explicitly calls `os.add_dll_directory` for `site-packages/nvidia/*/bin` on Windows only. Required for CTranslate2 / CUDA DLL loading on Windows, but must remain strictly guarded by `sys.platform == "win32"`.
2. **`src/autoclipper/banner.py:44-45`**:
   - Hardcoded font fallbacks:
     ```python
     Path("C:/Windows/Fonts/arialbd.ttf"),
     Path("C:/Windows/Fonts/seguiui.ttf"),
     ```
   - **Risk:** On Linux and macOS, these paths do not exist. If `Montserrat-ExtraBold.ttf` is missing, `banner.py` falls back to these Windows paths and crashes on non-Windows systems.
   - **Resolution Needed in Task 1.10:** Add cross-platform font lookup (`/usr/share/fonts`, `/System/Library/Fonts`, DejaVuSans).
3. **`src/autoclipper/cache.py:102, 130-142`**:
   - Implements exponential backoff retry loop specifically for Windows `PermissionError` file-locking semantics (`os.replace`). Works on Linux, but explicitly addresses Windows file locking.
4. **`src/autoclipper/safety.py:298-323`**:
   - Implements `sys.platform == "win32"` branch using `subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)])` for recursive process tree termination. On Linux/macOS, it correctly uses `os.killpg(os.getpgid(proc.pid), signal.SIGKILL)`.

### 6.2 NVIDIA / NVENC Hardware Coupling
1. **`src/autoclipper/doctor.py:61-68`**:
   - `doctor.check_ffmpeg()` checks for `"h264_nvenc"` in `ffmpeg -encoders`. If missing, reports:
     `False, "FFmpeg found, but missing h264_nvenc hardware encoder"`
   - **Risk:** Fails pre-flight diagnostics on AMD, Intel, Apple Silicon, or CPU-only systems.
2. **`src/autoclipper/doctor.py:74-84`**:
   - `check_cuda()` queries `ctranslate2.get_cuda_device_count()`. Returns failure if 0.
3. **`src/autoclipper/doctor.py:88-91`**:
   - `check_nvidia_smi()` executes `nvidia-smi`. Hard fails if `nvidia-smi` is unavailable.
4. **`src/autoclipper/housekeeping.py:23-35`**:
   - `query_vram_mb()` executes `nvidia-smi --query-gpu=memory.used`. Returns `0` if `nvidia-smi` fails. Does not query AMD ROCm, Apple Metal, or Intel Level Zero.
5. **`src/autoclipper/render.py:285-335, 417-418`**:
   - Defaults to `vcodec = "h264_nvenc"`. When encoding fails, falls back to `libx264`.
   - **Risk:** On systems without an NVIDIA GPU, every clip render attempts NVENC first, logs a warning on exit failure, and then falls back. There is no auto-detection of AMD (`h264_amf`), Intel (`h264_qsv`), Apple (`h264_videotoolbox`), or direct `libx264`.

---

## 7. Test Suite Coverage & Gaps Analysis

### 7.1 Current Coverage
- Total Unit Tests: **176 collected** (174 passed, 2 skipped due to missing live Ollama during automated unit run).
- Coverage across subsystems:
  - `test_banner.py`: 5 tests (pill rendering, auto-shrink, alpha timeline)
  - `test_cache.py`: 7 tests (deterministic keys, schema invalidation, atomic replace)
  - `test_candidates.py`: 7 tests (reason-first extraction, NMS suppression)
  - `test_captions.py`: 5 tests (ASS formatting, word highlight, text escaping)
  - `test_cli.py`: 7 tests (help, doctor, clean, posted, stats, review, run)
  - `test_config.py`: 4 tests (defaults, YAML load, env overrides)
  - `test_cut.py`: 6 tests (padding math, duration clamping, forced 30fps)
  - `test_doctor.py`: 6 tests (version, disk, sources, assets)
  - `test_eval.py`: 3 tests (IoU, hit@3 golden set metrics)
  - `test_features.py`: 5 tests (energy z-score, heuristics, heatmap overlap)
  - `test_heatmap.py`: 5 tests (peak extraction, window clamping, word filtering)
  - `test_hooks.py`: 7 tests (8 styles, adversarial fidelity, delimiter stripping)
  - `test_housekeeping.py`: 12 tests (vram query, sweep, LRU eviction, process isolation)
  - `test_ingest.py`: 7 tests (url validation, rate limiter, circuit breaker, lightning mode)
  - `test_llm.py`: 5 tests (Ollama calls, schema validation, unload)
  - `test_models.py`: 6 tests (Pydantic validation, serialization)
  - `test_package.py`: 6 tests (metadata json, contact sheet, posts.csv)
  - `test_render.py`: 11 tests (aspect ratios, stacked CTA, outro append, font caching)
  - `test_rerank.py`: 4 tests (listwise judge, anonymization, fallback)
  - `test_review.py`: 3 tests (load/save metadata, flat & nested schemas)
  - `test_safety.py`: 18 tests (video ID, URL smuggling, path traversal, token bucket)
  - `test_textindex.py`: 8 tests (sentence chunking, binary search index)
  - `test_track.py`: 7 tests (Savitzky-Golay smoothing, scene cuts, hysteresis)
  - `test_transcribe.py`: 6 tests (monotonic times, range merge, vram guard)
  - `test_webapp.py`: 5 tests (index, status, cancel, clear endpoints)

### 7.2 Coverage Gaps to Address in Phase 1 & 2
1. **Zero Hardware Profiler Tests:** No tests currently exist for hardware detection, VRAM probing across AMD/Intel/Apple/CPU, or tier recommendation. (Target for Tasks 1.1–1.7).
2. **No Encoder Abstraction Tests:** Encoders are not yet unit-tested with mock availability matrices (`h264_amf`, `h264_qsv`, `h264_videotoolbox`, `libx264`). (Target for Task 1.8).
3. **No Standalone `check_system.py` Tests:** Standalone zero-dependency script does not yet exist. (Target for Task 1.1).
4. **CI Matrix:** Currently only runs locally; no GitHub Actions CI testing across Ubuntu and Windows under Python 3.11 and 3.12. (Target for Task 0.3).

---

## 8. Key Architectural Risks & Bottlenecks

1. **GPU Lockout on Modest Hardware:** If a user with 4 GB–6 GB VRAM attempts to run the pipeline, Ollama (`qwen2.5:14b`, ~9 GB) will OOM or cause severe swap thrashing. The system must adaptively select 3B–7B models.
2. **Doctor Fails Non-NVIDIA Users:** `autoclipper doctor` currently treats `h264_nvenc` and `nvidia-smi` as hard requirements. It will reject AMD, Intel, and CPU-only users immediately.
3. **Font Resolution Brittleness:** If `assets/fonts/Montserrat-ExtraBold.ttf` is removed, the engine falls back to `C:/Windows/Fonts/...`, causing immediate breakage on Linux.
4. **Monolithic Render Command:** `render.py` constructs a single large FFmpeg filtergraph. While functional, encoder flags are tightly coupled to NVENC parameters (`-preset p5`, `-tune hq`).

---

## 9. Audit Conclusion & Gate 0 Readiness

The AutoClipper codebase is stable, thoroughly tested, and architecturally primed for the Phase 1A upgrade. The baseline test suite is 100% green (174 passing). 

Proceeding immediately to **Task 0.2 (Baseline Record)** and **Task 0.3 (CI Setup)**.
