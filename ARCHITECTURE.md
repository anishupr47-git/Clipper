# AutoClipper — Architecture & Data-Flow Reference
> **Version:** PLAN.md v2.2 (final) | **Last updated:** 2026-11-19

---

## 1. Pipeline Overview

The pipeline executes through sequential numbered stages defined in PLAN.md §3, producing 3 finished vertical clips and associated metadata. `housekeeping.sweep()` runs at startup (Stage 0); `housekeeping.cleanup_after_render()` runs after packaging (Stage 10).

```mermaid
flowchart TD
    INPUT(["URL / MP4 input"])
    HK["Stage 0 · housekeeping.sweep()\n(enforce min_free_gb=15.0 & clean expired posted)"]
    S1["Stage 1 · ingest.py\nsource.mkv/mp4 + info.json"]
    S2["Stage 2 · heatmap.py\nHeatmap windows (peak +/- 45s) or sliding windows"]
    S3["Stage 3 · transcribe.py (isolated GPU)\nwords.json (Word[])"]
    S4["Stage 4 · candidates.py (extract + features + fusion)\ntop 8 Candidate[]"]
    S5["Stage 5 · rerank.py + hooks.py\ntop 3 Candidate[] + Meta\n(llm.unload() -> VRAM < 1500 MB)"]
    S6["Stage 6 · cut.py\ncut_0.mp4 … cut_2.mp4 (forced 30 fps)"]
    S7["Stage 7 · track.py\nFramePlan (TRACK | STACK | BLUR)"]
    S8["Stage 8 · render.py\nclip_0.mp4 … clip_2.mp4\n(+ASS captions, banner, 2-pass loudnorm)"]
    S9["Stage 9 · package.py\nupload_metadata.json, contact_sheet.jpg, report.md"]
    S10["Stage 10 · housekeeping.cleanup_after_render()\n(drop cut_*.mp4 & *.raw; retain source.*, clip_*.mp4 & JSON caches)"]
    OUTPUT(["3 finished clips\n+ upload_metadata.json\n+ contact_sheet.jpg\n+ report.md"])

    INPUT --> HK
    HK --> S1
    S1 --> S2
    S2 --> S3
    S3 --> S4
    S4 --> S5
    S5 --> S6
    S6 --> S7
    S7 --> S8
    S8 --> S9
    S9 --> S10
    S10 --> OUTPUT
```

---

## 2. GPU Scheduling Timeline

AutoClipper strictly serializes GPU-heavy tasks to prevent VRAM contention on 16GB cards. Whisper and Ollama never coexist in VRAM.

```mermaid
sequenceDiagram
    participant P as Parent Process
    participant W as Whisper Child (spawn Pool)
    participant O as Ollama Server (127.0.0.1)
    participant E as NVENC Encoder

    P->>W: housekeeping.run_isolated(_transcribe_worker, ...)
    Note over W: Loads Whisper large-v3-turbo (~3-4 GB VRAM)<br/>Transcribes audio -> words.json
    W-->>P: Process exits (100% VRAM/RAM reclaimed by OS)
    P->>P: housekeeping.wait_vram_below(limit_mb=1500)
    Note over P: Confirms desktop/compositor baseline VRAM
    P->>O: Background 1-token warm-up during candidate window setup
    P->>O: POST /api/generate (Stage 4 & Stage 5 LLM calls)
    Note over O: Qwen2.5-14B Q4 (~10-11 GB VRAM)<br/>Extract, rank, hooks, fidelity check
    O-->>P: Top candidates + Meta
    P->>O: llm.unload() -> POST /api/generate with keep_alive: 0
    P->>P: housekeeping.wait_vram_below(limit_mb=1500)
    Note over P: Ollama VRAM released before rendering starts
    P->>E: render.py -> FFmpeg h264_nvenc (<1 GB VRAM)
    Note over E: NVENC hardware encoding + 2-pass loudnorm
    E-->>P: Finished clip_*.mp4
```

> [!IMPORTANT]
> `run_isolated()` uses `multiprocessing.get_context("spawn").Pool(1, maxtasksperchild=1)`. The `if __name__ == "__main__":` guard in `cli.py` and top-level picklable worker functions are required to prevent Windows child-process bootstrapping errors.

---

## 3. Data Contracts Flow

All inter-stage data contracts are validated using Pydantic v2 models defined in `models.py`.

```mermaid
flowchart LR
    W["Word\n(w, s, e)"]
    SE["Sentence\n(idx, s, e, text)"]
    CA["Candidate\n(start, end, text, reason,\nllm, heat, energy, heur, agree, final)"]
    ME["Meta\n(hook, title, pinned_comment, hashtags)"]
    FP["FramePlan\n(fps, mode[], cx[], faces[][])"]
    CL["Clip\n(id, source_id, start, end,\nmeta, framing, path)"]

    W -->|"textindex.py"| SE
    SE -->|"candidates.py"| CA
    CA -->|"rerank.py + hooks.py"| ME
    CA -->|"cut.py + track.py"| FP
    FP -->|"render.py"| CL
    ME -->|"package.py"| CL
```

---

## 4. Cache Architecture

AutoClipper uses a content-addressed Merkle-DAG cache stored directly in `work/<video_id>/<stage>.json`.

**Cache key formula:**
```
key = sha256(
    stage_name + ":" + stage_version + ":" + SCHEMA_VERSION + ":"
    + json(sorted(upstream_stage_keys))
    + json(sorted(config_subset))
)
```

### Cache Invariants (PLAN §3, A5)
1. **Merkle DAG:** `input_hashes` are the upstream stage cache keys, not ephemeral cut file contents.
2. **Artifact-Exists Check:** A stage cache is valid only if its declared output artifacts exist on disk.
3. **Prompt Iteration Resilience:** Bumping `PROMPT_VERSION` invalidates Stages 4–9 while preserving Stage 1 (`source.*`) and Stage 3 (`words.json`).
4. **Intermediate Retention:** `cleanup_after_render()` keeps `work/<id>/clip_N.mp4` and `source.*` (when `keep_source=True`), dropping only `cut_*.mp4` and `*.raw`.

---

## 5. Disk Layout

```
autoclipper/
  pyproject.toml                       # Dependencies and build configuration
  requirements.lock                    # Hashed lockfile (uv pip compile)
  config.yaml                          # Runtime configuration
  sources.yaml                         # Rights allowlist
  src/
    autoclipper/                       # Core package modules (src layout)
  prompts/
    moments_v1.txt                     # Stage 4 extraction prompt
    rerank_v1.txt                      # Stage 5 ranking prompt
    hooks_v1.txt                       # Stage 5 hook generation prompt
    fidelity_v1.txt                    # Stage 5 fidelity check prompt
    CHANGELOG.md                       # Evaluated prompt changelog
  assets/
    fonts/Montserrat-ExtraBold.ttf     # Subtitle font (OFL)
    models/face_detection_yunet_2023mar.onnx # Face detector
  tests/
    unit/                              # Unit tests (92 tests)
    golden/                            # Golden set eval
    fixtures/                          # Test media and json fixtures
    conftest.py                        # Test harness fixtures
  work/
    <video_id>/
      source.mkv                       # KEPT by cleanup_after_render (keep_source=True)
      info.json                        # KEPT
      heatmap.json                     # KEPT
      words.json                       # KEPT
      candidates.json                  # KEPT
      clip_0.mp4 ... clip_2.mp4        # KEPT (stage-8 render artifacts)
      cut_0.mp4 ... cut_2.mp4          # DELETED by cleanup_after_render
      *.raw                            # DELETED by cleanup_after_render
      timings.json                     # KEPT (benchmarks)
  output/
    <video_id>/
      clip_0.mp4 ... clip_2.mp4        # Packaged upload-ready clips
      upload_metadata.json             # Title, tags, comment, credit line
      contact_sheet.jpg                # Review contact sheet
      report.md                        # Run audit report
      posted.json                      # Written by autoclipper posted <id>
    posts.csv                          # Global tracking sheet
```

---

## 6. Security Boundaries

### Threat Model & Mitigations

#### Prompt Injection
- The transcript is fenced with unambiguous multiline delimiters:
  ```text
  <<<TRANSCRIPT
  {body}
  TRANSCRIPT>>>
  ```
- Before prompt construction, literal occurrences of `<<<TRANSCRIPT` and `TRANSCRIPT>>>` are stripped from the body.
- The LLM is restricted to schema-constrained JSON outputs; no model tools or web access are granted.

#### Renderer Injection
- Subtitle strings pass through `safety.ass_escape()`, which strips `\{[^}]*\}` blocks, removes leftover `{`, `}`, `\`, and strips Unicode category `Cf`.
- All FFmpeg subprocess executions use list-form arguments (`shell=False`) with auto-inserted `-nostdin` and `stdin=subprocess.DEVNULL`.
- FFmpeg runs with `cwd = work_dir` using relative filter arguments (`ass=captions.ass:fontsdir=fonts`) to avoid Windows path escaping vulnerabilities.

#### Filesystem Safety
- `safety.validate_video_id()` enforces `re.fullmatch(r'[A-Za-z0-9_-]{11}', s)`.
- Local video IDs are generated as `"L" + base64url(sha256(first_1MB + str(size)))[:10]` (11 chars).
- `safety.safe_join()` normalizes path separators, resolves absolute paths, and asserts `.is_relative_to(root.resolve())`.
- `housekeeping.safe_rm()` verifies paths reside within managed roots and strictly refuses to delete managed roots themselves.

---

## 7. Rate Limiting Architecture

All yt-dlp invocations are wrapped by a `TokenBucket` and `CircuitBreaker`.

```mermaid
flowchart TD
    CALL["Caller (ingest.py)"] --> TB["TokenBucket\n(1 req / 3 s, 20 / hour)"]
    TB --> CB["CircuitBreaker\n(threshold=3, cooldown=1800s)"]
    CB -->|Closed| YTDLP["yt-dlp (with cookiefile)"]
    CB -->|Open| ERR["CircuitOpenError (fail-fast)"]
    YTDLP -->|HTTP 429 / bot block| CB
    YTDLP -->|Success| NET(["YouTube"])
```

- **TokenBucket:** Gates invocations at 1 request per 3 seconds (capacity 1–2) plus an hourly quota of 20 videos/hour.
- **CircuitBreaker:** Trips after 3 consecutive failures matching `is_bot_block()` ("429" or "confirm you're not a bot"). Cooldown is $\ge 30$ minutes.
- **Authentication:** Restriced to throwaway-account `cookies.txt` via `cookiefile`. Browser cookies (`--cookies-from-browser`) are never used.
