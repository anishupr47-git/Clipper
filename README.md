# AutoClipper

[![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Local Only](https://img.shields.io/badge/cost-$0%2Fmonth-brightgreen.svg)](#)
[![Hardware: NVENC + CUDA](https://img.shields.io/badge/GPU-RTX%20CUDA%20%2B%20NVENC-orange.svg)](#)

> **Local, $0, privacy-first pipeline:** Turn long-form YouTube URLs or local MP4 podcasts into 3 upload-ready 1080x1920 vertical Shorts/Reels/TikTok clips with dynamic word-by-word animated captions, a hook banner, normalized loudness, and copy-paste upload metadata.

---

## What It Does

1. **Ingests & Analyzes:** Downloads 1440p video and extracts YouTube viewer engagement heatmaps.
2. **Transcribes Locally:** Faster-Whisper (`large-v3-turbo`) with batched inference and process-isolated GPU cleanup.
3. **Selects Peak Moments:** Multi-modal fusion combining local LLM reasoning (Qwen2.5-14B via Ollama), engagement heatmaps, audio energy z-scores, and hook heuristics.
4. **Cinematic Vertical Framing:** Face tracking via OpenCV YuNet with scene cut awareness, dynamic mode switching (`TRACK`, `STACK`, `BLUR`), and zero-phase smoothed framing.
5. **Broadcast Subtitles & Banners:** Word-by-word yellow highlighted `.ass` subtitles in platform safe zones plus auto-shrinking hook banner pills.
6. **Hardware NVENC Encoding:** High-speed two-pass EBU R128 loudness normalization and NVENC H.264 rendering ($\le 25$s per clip).
7. **Complete Metadata Package:** Produces upload titles, provocative pinned comments, niche hashtags, contact sheets, and audit reports.

---

## Quick Start (Installation & Execution)

```bash
# 1. Compile hash-pinned lockfile and sync dependencies
uv pip compile pyproject.toml --generate-hashes -o requirements.lock
uv pip sync requirements.lock

# 2. Editable install without altering locked dependencies
uv pip install -e . --no-deps

# 3. Run diagnostic pre-flight check
autoclipper doctor

# 4. Process video into top 3 clips
autoclipper run https://www.youtube.com/watch?v=EXAMPLE_ID --top 3

# 5. Review approved clips before publishing
autoclipper review EXAMPLE_ID
```

---

## 🗺️ Master Documentation Map

AutoClipper maintains a dedicated, comprehensive documentation suite aligned with the single source of truth: **`PLAN.md` (v2.2 final)**.

| Document | Target Audience | Primary Purpose & Contents |
|---|---|---|
| **[`PLAN.md`](PLAN.md)** | **Everyone** | **The Canonical Source of Truth (v2.2 final).** Architecture, contracts, module cards, GPU scheduling, security, and acceptance criteria. |
| **[`FIX.md`](FIX.md)** | Developers & Audits | **Audit and patch specification.** Amendments A1–A7 and clarifications C1–C15. |
| **[`EXECUTION.md`](EXECUTION.md)** | LLMs & Developers | **Step-by-step implementation roadmap.** Pre-flight checklist, phase breakdown (0 to 3), build protocol, module dependency table, and verification commands. |
| **[`MODULES.md`](MODULES.md)** | LLMs & Developers | **Exhaustive per-module API reference.** Exact signatures, algorithms, edge cases, required tests, and dependency graph for all 22 modules. |
| **[`ARCHITECTURE.md`](ARCHITECTURE.md)** | Architects & Devs | **Visual pipeline blueprints.** Mermaid diagrams for 10-stage execution, sequential GPU scheduling, data contracts flow, and disk hierarchy. |
| **[`TESTS.md`](TESTS.md)** | QA & Developers | **Complete 92-case testing catalogue.** Unit tests, fake clock mocks, golden set eval framework, integration pipeline, and `verify_output()` spec. |
| **[`LLM_PLAYBOOK.md`](LLM_PLAYBOOK.md)** | Prompt Engineers | **AI & prompt engineering reference.** Two-stage funnel, 1–5 scoring rubric, multi-modal fusion formula, hook generation, and model benchmarking. |
| **[`HOUSEKEEPING.md`](HOUSEKEEPING.md)** | Systems Engineers | **Resource lifecycle deep-dive.** VRAM reclamation, Windows spawn rules, `cleanup_after_render()`, `sweep()`, and LRU work eviction logic. |
| **[`RENDER_PIPELINE.md`](RENDER_PIPELINE.md)** | Video Engineers | **Visual rendering engine.** Frame-accurate extraction, YuNet face tracking, ASS subtitle styling, hook banner blending, and NVENC encoding. |
| **[`GROWTH_LOOP.md`](GROWTH_LOOP.md)** | Creators & Marketers | **Content strategy & retention manual.** Views equation, daily workflow, posting frequency, `posts.csv` schema, and 15-minute weekly reviews. |
| **[`PROMPTS_GUIDE.md`](PROMPTS_GUIDE.md)** | Prompt Engineers | **Prompt templates & versioning.** Annotated moment extraction prompts, multiline delimiters, 8 hook styles, and adversarial fidelity checking. |
| **[`DSA_REFERENCE.md`](DSA_REFERENCE.md)** | Engineers & Reviewers | **Algorithmic analysis & performance rules.** $O(n \log n)$ peak picking, $O(\log n)$ binary search word indexing, zero-phase EMA, and Merkle cache keys. |
| **[`SETUP.md`](SETUP.md)** | Devs & Operators | **Windows 11 setup guide.** UV venv setup, CUDA cuDNN 9 DLL configuration, FFmpeg NVENC setup, Ollama localhost binding, and assets. |
| **[`SECURITY.md`](SECURITY.md)** | Security & Operators | **Threat model & defensive boundaries.** Prompt injection fences, ASS subtitle sanitization, path traversal defenses, and rate limits. |

---

## Pipeline at a Glance

```mermaid
flowchart TD
    Startup(["Startup"]) --> HK["0. housekeeping.sweep()\n(Enforce 15.0 GB free disk & purge expired clips)"]
    HK --> Ingest["1. Ingest (yt-dlp)\nsource.mkv (1440p) + info.json"]
    
    Ingest --> Heatmap{"Heatmap present?"}
    Heatmap -- Yes --> PeakRange["2a. Heatmap peak windows (peak +/- 45s)"]
    Heatmap -- No --> FullRange["2b. Sliding transcript windows"]
    
    PeakRange --> Transcribe["3. Transcribe (faster-whisper)\nIsolated spawn child -> 100% VRAM release\nwords.json"]
    FullRange --> Transcribe
    
    Transcribe --> Candidates["4. Candidates (Ollama Qwen2.5-14B)\nExtract viral moments + feature fusion -> top 8"]
    Candidates --> Rerank["5. Rerank & Hooks (Ollama)\nListwise judge + 8 hook variants + fidelity check\nllm.unload() -> VRAM < 1500 MB verified"]
    
    Rerank --> Cut["6. Cut (FFmpeg)\nFrame-accurate intermediate cut_{idx}.mp4 (forced 30 fps)"]
    Cut --> Track["7. Track (OpenCV YuNet)\n6 fps sample -> smooth framing (TRACK | STACK | BLUR)"]
    Track --> Render["8. Render (FFmpeg NVENC)\nCropped BGR frames + ASS captions + banner pill + 2-pass loudnorm"]
    
    Render --> Verify["verify_output()\nDimensions, codec, faststart, -14 LUFS"]
    Verify --> Package["9. Package\noutput/<video_id>/clip_*.mp4 + metadata + contact_sheet"]
    Package --> PostCleanup["10. housekeeping.cleanup_after_render()\nDrops cut_*.mp4 & *.raw intermediates\nRetains source.mkv & JSON caches"]
    PostCleanup --> Done(["Finished (Top 3 Upload-Ready Clips)"])
```

---

## Key Architectural Decisions (v2.2)

1. **Source Video Retention (`keep_source=True`):**  
   `cleanup_after_render()` deletes only transient intermediate cuts (`cut_*.mp4`) and raw pixel buffers (`*.raw`). The heavy 1440p `source.mkv`, `clip_N.mp4`, and JSON caches (`words.json`, `candidates.json`) are retained. You can tune prompts, banners, or captions and rerun stages 4–9 in seconds without re-downloading from YouTube or hitting rate-limit bot checks.
2. **Realistic Disk Guard (`min_free_gb=15.0`):**  
   The workspace LRU eviction threshold is set to `15.0 GB` (optimized for developers with $\approx 30$ GB free SSD space), preventing startup sweeps from prematurely evicting active working folders.
3. **Windows Spawn Process Guard:**  
   Because Windows does not support `fork`, all isolated multiprocessing workers are defined as top-level picklable functions, and CLI entry points are guarded by `if __name__ == "__main__":` to eliminate recursive process spawn bombs.
4. **Deterministic VRAM Sequencing:**  
   Whisper executes inside `housekeeping.run_isolated()`. Child process termination guarantees complete GPU/host memory reclamation before Ollama starts. Ollama explicitly unloads its model (`keep_alive: 0`) before NVENC rendering begins.
5. **Mandatory Source Rights Gate:**  
   `sources.yaml` acts as an enforceable allowlist. The pipeline refuses to download or process URLs from channels not explicitly cataloged with permission documentation.

---

## Directory Structure

```
autoclipper/
  pyproject.toml                       # Build configuration & dependencies
  requirements.lock                    # Hashed lockfile (uv pip compile)
  config.yaml                          # Default pipeline configuration
  sources.yaml                         # Allowed channels & permission audit logs
  src/
    autoclipper/
      __init__.py
      __main__.py                      # Package entry point
      models.py                        # Pydantic v2 data contracts
      config.py                        # Configuration loader & settings
      safety.py                        # Sanitization, path guards & rate limiters
      cache.py                         # Content-addressed SHA-256 caching
      housekeeping.py                  # VRAM isolation & disk cleanup engine
      doctor.py                        # Pre-flight environment diagnostics
      ingest.py                        # Video download & metadata extraction
      heatmap.py                       # YouTube engagement peak extraction
      transcribe.py                    # Batched Faster-Whisper ASR
      textindex.py                     # Sentence chunker & binary search index
      llm.py                           # Ollama & OpenAI-compatible LLM client
      candidates.py                    # Stage 4 moment candidate extraction
      features.py                      # Audio energy & heuristic signal fusion
      rerank.py                        # Stage 5 listwise ranking & NMS
      hooks.py                         # Hook variants & adversarial fidelity check
      cut.py                           # Frame-accurate FFmpeg segment extractor
      track.py                         # YuNet face detector & camera smoothing
      captions.py                      # Word-by-word ASS animated subtitle generator
      banner.py                        # Pillow RGBA hook pill renderer
      render.py                        # Multithreaded NVENC compositor
      package.py                       # Output packager & contact sheet builder
      cli.py                           # Typer command line interface
  prompts/
    moments_v1.txt                     # Candidate extraction prompt
    rerank_v1.txt                      # Listwise ranking prompt
    hooks_v1.txt                       # 8-style hook generator
    fidelity_v1.txt                    # Claim fidelity verification prompt
    CHANGELOG.md                       # Versioned prompt eval benchmark log
  assets/
    fonts/
      Montserrat-ExtraBold.ttf         # Open Font License subtitle typography
    models/
      face_detection_yunet_2023mar.onnx # OpenCV Zoo YuNet face detector model
  tests/
    unit/                              # 92 unit test cases
    golden/                            # Benchmark eval set (hit@3 metric)
    fixtures/                          # Test media and mock json fixtures
    conftest.py                        # Pytest fixtures and test harnesses
  work/                                # Intermediate scratch workspaces (gitignored)
  output/                              # Upload-ready clips and metadata (gitignored)
```

---

## Licensing & Attribution

- **Code:** Licensed under the [MIT License](LICENSE).
- **Typography:** Montserrat font licensed under the [SIL Open Font License (OFL)](http://scripts.sil.org/OFL).
- **Face Model:** YuNet ONNX model provided by [OpenCV Zoo](https://github.com/opencv/opencv_zoo) under Apache-2.0.
- **ASR & LLM:** Faster-Whisper (MIT) and Qwen 2.5 (Apache-2.0).
- **Source Video Rights:** Always secure written permission from content creators before clipping and publishing. Include proper source credits in all uploads.
