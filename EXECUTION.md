# AutoClipper: EXECUTION.md

> **Version:** Aligned with PLAN.md v2.2 (final) & FIX.md (§3.3)  
> **Last updated:** 2026-11-19

---

## Purpose

This file tells any LLM implementer (or sub-agent) **exactly what to do, in what order**, to build AutoClipper end-to-end. Every step cross-references the relevant section of `PLAN.md` so the implementer can read the authoritative spec before writing code.

**Golden rule:** Read the referenced PLAN.md section before implementing it. Never guess at an interface — the plan is the contract.

---

## Pre-flight Checklist

Before writing code, confirm every item below on the target machine:

| # | Requirement | How to verify |
|---|-------------|---------------|
| 1 | Python 3.11 or 3.12 | `python --version` → `3.11.x` or `3.12.x` |
| 2 | `uv` package manager available | `uv --version` |
| 3 | NVIDIA GPU Driver 570+ & CUDA 12.x | `nvidia-smi` |
| 4 | Ollama installed, bound to 127.0.0.1 | `curl http://127.0.0.1:11434/api/tags` |
| 5 | FFmpeg ≥ 7 with `h264_nvenc` and `libass` | `ffmpeg -encoders \| findstr nvenc`; `ffmpeg -filters \| findstr " ass "` |
| 6 | Deno JS runtime (for yt-dlp) | `deno --version` |
| 7 | ≥ 15 GB free disk space (`min_free_gb`) | `Get-PSDrive C` (Windows) |

---

## Repository Layout (src layout per PLAN.md §4)

```
autoclipper/
  pyproject.toml                       # Build config & pinned dependencies
  requirements.lock                    # Hash-pinned lockfile
  config.yaml                          # Runtime configuration
  sources.yaml                         # Allowed channels allowlist
  src/
    autoclipper/
      __init__.py
      __main__.py                      # Python -m entrypoint with main guard
      models.py                        # Pydantic v2 data contracts (§5)
      config.py                        # Settings loader (§6.1)
      safety.py                        # Sanitization, path guards & rate limits (§6.2)
      cache.py                         # Merkle-DAG content-addressed cache (§8, A5)
      housekeeping.py                  # VRAM isolation & disk cleanup engine (§6.17)
      doctor.py                        # Pre-flight environment diagnostics (§6.16)
      ingest.py                        # Video download & metadata extraction (§6.3)
      heatmap.py                       # YouTube engagement peak extraction (§6.4)
      transcribe.py                    # Batched Faster-Whisper ASR (§6.5)
      textindex.py                     # Sentence chunker & binary search index (§6.6)
      llm.py                           # Ollama & local OpenAI-compat client (§6.7)
      candidates.py                    # Moment candidate extraction & fusion (§6.8)
      features.py                      # Audio energy & heuristic extraction (§6.8)
      rerank.py                        # Listwise LLM judge (§6.8)
      hooks.py                         # Hook variants & adversarial fidelity (§6.8)
      cut.py                           # Frame-accurate segment extractor (§6.9)
      track.py                         # YuNet face detector & camera smoothing (§6.10)
      captions.py                      # Word-by-word ASS subtitle generator (§6.11)
      banner.py                        # Pillow RGBA hook pill renderer (§6.12)
      render.py                        # Multithreaded NVENC compositor (§6.13)
      package.py                       # Output packager & contact sheet builder (§6.14)
      cli.py                           # Typer CLI interface (§6.15)
  prompts/
    moments_v1.txt
    rerank_v1.txt
    hooks_v1.txt
    fidelity_v1.txt
    CHANGELOG.md
  assets/
    fonts/Montserrat-ExtraBold.ttf
    models/face_detection_yunet_2023mar.onnx
  tests/
    unit/
    golden/
    fixtures/
    conftest.py
  work/                                # Local workspace (gitignored)
  output/                              # Production clips (gitignored)
```

---

## Dependency Management Workflow

AutoClipper uses `pyproject.toml` with `hatchling` and hash-pinned lockfiles:

```toml
[project]
name = "autoclipper"
version = "0.1.0"
requires-python = ">=3.11,<3.13"
dependencies = [
  "pydantic>=2.7", "pydantic-settings>=2.3", "httpx>=0.27", "numpy>=1.26",
  "opencv-python>=4.9", "Pillow>=10", "typer>=0.12", "rich>=13", "pyyaml>=6",
  "yt-dlp[default]", "faster-whisper>=1.1", "ctranslate2>=4.6",
  'nvidia-cublas-cu12; sys_platform != "darwin"',
  'nvidia-cudnn-cu12==9.*; sys_platform != "darwin"',
]

[project.optional-dependencies]
dev = ["pytest>=8", "pytest-timeout", "ruff", "pip-audit"]
review = ["gradio>=4.26"]          # Phase 3 only

[project.scripts]
autoclipper = "autoclipper.cli:app"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/autoclipper"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["slow: full-pipeline integration", "golden: needs local Ollama; not for CI"]
```

### Installation Commands
```bash
# Generate lockfile
uv pip compile pyproject.toml --generate-hashes -o requirements.lock

# Sync environment
uv pip sync requirements.lock

# Editable install without touching synced dependencies
uv pip install -e . --no-deps
```

---

## Per-Module Build Protocol (verbatim from PLAN.md §10)

Paste this at the top of every implementation session, then give it one module card (section 6) at a time:

```
You are implementing ONE module of AutoClipper. Source of truth: PLAN.md.
Rules:
1. Implement only the module I name. Do not add features, files, or dependencies not in PLAN.md.
2. Follow the signatures and pydantic models in PLAN.md section 5/6 exactly.
3. Write the unit tests FIRST (pytest) from the card's "Tests" list, then the code.
4. Pure functions where possible; side effects (subprocess, network, GPU) isolated behind small wrappers so they can be mocked.
5. Use type hints, docstrings, and `ruff`-clean code. No bare except. No shell=True. No print (use logging).
6. Never invent library APIs. If unsure, write the call, then verify it with `python -c` / `--help` and show the output.
7. Run `pytest -q` and the module's acceptance command; paste the real output. Do not claim success without it.
8. End with: files changed, tests run, known gaps. Stop.
```

---

## Phase 0 — Foundation (Target: Half a Day)

Implement the core infrastructure modules. Write unit tests first for each module.

### Step 0.1: `models.py` (PLAN §5)
- Defines: `SCHEMA_VERSION = "1"`, `Word`, `Sentence`, `Candidate`, `Meta`, `FramePlan`, `Clip`.
- Pydantic v2 mutable models (`Candidate` fields are updated during signal fusion).

### Step 0.2: `config.py` (PLAN §6.1)
- Pydantic Settings loaded from `config.yaml` with environment variable overrides.
- Defaults: `model="qwen2.5:14b"`, `num_ctx=8192`, `min_dur=25.0`, `max_dur=40.0`, `top_n=3`, `whisper_model="large-v3-turbo"`, `min_free_gb=15.0`, `PROMPT_VERSION="v1"`, `keep_source=True`.
- Expose `load_config(config_path=None)` with no import-time side effects.

### Step 0.3: `safety.py` (PLAN §6.2)
- Write tests first (`tests/unit/test_safety.py`).
- Implement: `validate_video_id`, `validate_url`, `local_video_id`, `safe_join`, `run`, `ass_escape`, `TokenBucket`, `CircuitBreaker`.
- `run` auto-inserts `-nostdin` for FFmpeg, runs with `stdin=subprocess.DEVNULL`, terminates process trees with `taskkill /F /T /PID` on Windows (`os.killpg` on POSIX).
- `ass_escape` strips `\{[^}]*\}` blocks, removes `{`, `}`, `\`, and strips Unicode category `Cf`.

### Step 0.4: `cache.py` (PLAN §8, A5)
- Write tests first (`tests/unit/test_cache.py`).
- Implements content-addressed JSON envelope caching in `work/<video_id>/<stage>.json` (no pickle).
- Enforces Merkle DAG dependency keys and artifact-exists validation.

### Step 0.5: `housekeeping.py` (PLAN §6.17)
- Write tests first (`tests/unit/test_housekeeping.py`).
- Implement GPU functions: `vram_used_mb()`, `wait_vram_below()`, `release_in_process()`, `run_isolated()`.
- Implement Disk functions: `free_gb()`, `ensure_free()`, `safe_rm()`, `cleanup_after_render()`, `mark_posted()`, `cleanup_posted()`, `evict_oldest_work()`, `sweep()`.
- `safe_rm()` verifies paths are within roots and refuses to delete managed roots themselves.

### Step 0.6: `doctor.py` (PLAN §6.16)
- Pre-flight diagnostics: FFmpeg NVENC/libass, ctranslate2 CUDA device check, nvidia-smi VRAM check, Ollama localhost probe, Deno JS runtime check, disk free $\ge 15.0$ GB, asset SHA-256 verifications.

### Step 0.7: `cli.py` & `__main__.py` (PLAN §6.15)
- Typer application with commands: `doctor`, `run`, `review`, `posted`, `clean`, `stats`.
- Both `cli.py` and `__main__.py` guarded by `if __name__ == "__main__": app()`.

**Phase 0 Gate:** `autoclipper doctor` all green; `pytest -q` green.

---

## Phase 1 — MVP End-to-End

Build the minimal complete vertical video pipeline:

1. **`ingest.py` (PLAN §6.3):** Ingests URL or local file, enforces `sources.yaml` allowlist, checks `ensure_free`, downloads 1440p video using `TokenBucket` and `CircuitBreaker`.
2. **`heatmap.py` (PLAN §6.4):** Parses engagement peaks using `peaks(heatmap, duration)`; falls back to sliding windows.
3. **`transcribe.py` (PLAN §6.5):** Whisper ASR inside `housekeeping.run_isolated(_transcribe_worker, ...)`. Offsets added back to range timestamps.
4. **`textindex.py` (PLAN §6.6):** Groups sentences and builds binary-search `WordIndex(words, sentences)`.
5. **`llm.py` (PLAN §6.7):** Thin `OllamaLLM` client; `unload()` uses `keep_alive: 0` followed by `wait_vram_below()`.
6. **`candidates.py` (PLAN §6.8):** Slide windows, extract moments via reason-first schema, run `fuse_and_nms()`.
7. **`cut.py` (PLAN §6.9, A4):** Re-encodes intermediate segment at `-crf 12` with `-vf fps=30`.
8. **`render.py` (Phase 1 Center-Crop + Two-Pass Loudnorm):** Reads frames via OpenCV, applies center crop, pipes raw BGR to NVENC with ASS subtitles and two-pass EBU R128 loudnorm (`TP=-1.5`).
9. **`package.py` (PLAN §6.14):** Writes `output/<video_id>/clip_N.mp4`, `upload_metadata.json`, `contact_sheet.jpg`, `report.md`.
10. **Post-Package Cleanup:** CLI calls `housekeeping.cleanup_after_render()`, dropping `cut_*.mp4` and `*.raw` while retaining `source.*` and JSON caches.

**Phase 1 Gate:** `autoclipper run <allowlisted url> --top 3` produces clips passing `verify_output()`; intermediates cleaned; cached rerun completes in $< 10$ seconds.

---

## Phase 2 — Polish

1. **`track.py` (PLAN §6.10):** OpenCV YuNet face detection at 6 fps, HSV scene cut detection, `TRACK`/`STACK`/`BLUR` mode selection, zero-phase EMA smoothing, dead zone filtering.
2. **`captions.py` (PLAN §6.11):** Styled word-by-word yellow highlighted `.ass` subtitles in platform safe zones.
3. **`banner.py` (PLAN §6.12):** Pillow RGBA pill with auto-shrinking text and alpha-blend fade.
4. **Visual QA:** Contact sheet generation and `--debug-zones` overlay check.

**Phase 2 Gate:** Tested across solo speaker, 2-person podcast, and dynamic video: zero jitter, zero flicker, loudness $-14 \pm 1$ LUFS.

---

## Phase 3 — Quality Loop

1. **`features.py` (PLAN §6.8):** Audio energy RMS envelope and hook heuristics.
2. **`rerank.py` (PLAN §6.8):** Listwise LLM judge over anonymized top-8 candidates.
3. **`hooks.py` (PLAN §6.8):** 8-style hook variants + adversarial fidelity check.
4. **Golden Set & Eval (`tests/golden/eval.py`):** Labeled moments across 5–8 videos; target `hit@3 >= 60%`.
5. **Gradio Review UI (`autoclipper review <video_id>`):** Interactive sentence boundary trimming and hook approval.

---

## Module Build Order Table

| Module | File | PLAN Ref | Phase | Dependencies | Tests Required |
|---|---|---|---|---|---|
| Models | `src/autoclipper/models.py` | §5 | Phase 0 | `pydantic` | Serialization, schema version |
| Config | `src/autoclipper/config.py` | §6.1 | Phase 0 | `pydantic-settings`, `pyyaml` | Load YAML, env overrides |
| Safety | `src/autoclipper/safety.py` | §6.2 | Phase 0 | stdlib | Traversal, injection, rate buckets |
| Cache | `src/autoclipper/cache.py` | §8, A5 | Phase 0 | `hashlib`, `json` | Merkle keys, artifact validation |
| Housekeeping | `src/autoclipper/housekeeping.py` | §6.17 | Phase 0 | stdlib (`multiprocessing`, `shutil`) | VRAM wait, safe_rm roots, LRU eviction |
| Doctor | `src/autoclipper/doctor.py` | §6.16 | Phase 0 | `rich`, `httpx` | Pre-flight system probes |
| CLI Skeleton | `src/autoclipper/cli.py` | §6.15 | Phase 0 | `typer` | Spawn guard, argument parsing |
| Ingest | `src/autoclipper/ingest.py` | §6.3 | Phase 1 | `yt-dlp`, `safety`, `housekeeping` | Allowlist, download options |
| Heatmap | `src/autoclipper/heatmap.py` | §6.4 | Phase 1 | stdlib | Peak NMS, boundary clamping |
| Transcribe | `src/autoclipper/transcribe.py` | §6.5 | Phase 1 | `faster-whisper`, `housekeeping` | Word timestamps, range offsets |
| Text Index | `src/autoclipper/textindex.py` | §6.6 | Phase 1 | stdlib (`bisect`) | Sentence splits, binary slicing |
| LLM Client | `src/autoclipper/llm.py` | §6.7 | Phase 1 | `httpx`, `housekeeping` | JSON schema enforcement, unload |
| Candidates | `src/autoclipper/candidates.py` | §6.8 | Phase 1 | `models`, `textindex`, `llm` | Extraction schema, fusion NMS |
| Cut | `src/autoclipper/cut.py` | §6.9 | Phase 1 | `safety` | Frame-accurate cut, 30 fps lock |
| Render (MVP) | `src/autoclipper/render.py` | §6.13 | Phase 1 | `opencv-python`, `numpy`, `safety` | NVENC pipe, 2-pass loudnorm, verify |
| Package | `src/autoclipper/package.py` | §6.14 | Phase 1 | `models`, `safety` | Metadata, contact sheet, posts.csv |
| Track | `src/autoclipper/track.py` | §6.10 | Phase 2 | `opencv-python`, `numpy` | Face tracking, mode selection |
| Captions | `src/autoclipper/captions.py` | §6.11 | Phase 2 | `safety`, `models` | Word pop ASS generation |
| Banner | `src/autoclipper/banner.py` | §6.12 | Phase 2 | `Pillow`, `numpy` | Auto-shrink pill overlay |
| Features | `src/autoclipper/features.py` | §6.8 | Phase 3 | `numpy` | Audio energy, heuristics |
| Rerank | `src/autoclipper/rerank.py` | §6.8 | Phase 3 | `llm`, `models` | Listwise LLM judge |
| Hooks | `src/autoclipper/hooks.py` | §6.8 | Phase 3 | `llm`, `safety` | 8 hook variants, fidelity check |

---

## Common Failure Modes & Verified Fixes

1. **CUDA "No kernel image is available":** Ensure `ctranslate2 >= 4.6` is installed for Blackwell support.
2. **Windows Child Process Bootstrapping Error:** Ensure `if __name__ == "__main__":` protects all entrypoints and worker functions are defined at top-level.
3. **VRAM Not Released:** Confirm `housekeeping.wait_vram_below(limit_mb=1500)` blocks until desktop baseline is achieved.
4. **YouTube Bot Check / 429:** Ensure throwaway `cookies.txt` is passed via `cookiefile`. Circuit breaker trips after 3 failures and cools down for $\ge 30$ minutes.
5. **Disk Space Exhaustion:** Call `housekeeping.ensure_free(path, need_gb)` before downloads and configure `min_free_gb=15.0`.
6. **FFmpeg Windows Filter Escaping:** Execute FFmpeg with `cwd = work_dir` and relative filter arguments (`ass=captions.ass:fontsdir=fonts`).
