# AutoClipper — Architecture & Data-Flow Reference
> **Version:** PLAN.md v2.2 | **Last updated:** 2026-11-19

---

## 1. Pipeline Overview

The pipeline runs from a URL or local MP4 through 10 numbered stages, producing 3 finished clips and associated metadata.  
`housekeeping.sweep()` runs **before** Stage 0; `cleanup_after_render()` runs **after** Stage 9.

```mermaid
flowchart TD
    INPUT(["URL / MP4 input"])
    HK["housekeeping.sweep()\n(startup)"]
    S0["Stage 0 · ingest.py\nDownload & probe"]
    S1["Stage 1 · heatmap.py\nEngagement heatmap"]
    S2["Stage 2 · transcribe.py\nWhisper ASR\n(run_isolated / spawn)"]
    S3["Stage 3 · textindex.py\nBM25 text index"]
    S4["Stage 4 · llm.py\nOllama scoring"]
    S5["Stage 5 · candidates.py\nCandidate selection"]
    S6["Stage 6 · features.py + rerank.py\nFeature extraction & reranking"]
    S7["Stage 7 · cut.py\nFFmpeg segment cut"]
    S8["Stage 8 · track.py + captions.py + banner.py\nFace track · captions · banner"]
    S9["Stage 9 · render.py\nNVENC two-pass encode"]
    CL["cleanup_after_render()\n(delete cut_*.mp4, *.raw)"]
    S10["Stage 10 · package.py\nMetadata & contact sheet"]
    OUTPUT(["3 finished clips\n+ upload_metadata.json\n+ contact_sheet.jpg\n+ report.md"])

    INPUT --> HK
    HK -->|"(clean stale work dirs)"| S0
    S0 -->|"source.mkv / source.mp4\ninfo.json"| S1
    S1 -->|"heatmap.json\n(engagement scores)"| S2
    S2 -->|"words.json\n(Word[])"| S3
    S3 -->|"index.faiss / bm25.pkl"| S4
    S4 -->|"scored_sentences.json\n(Sentence[])"| S5
    S5 -->|"candidates.json\n(Candidate[])"| S6
    S6 -->|"ranked_candidates.json\n(Candidate[] reranked)"| S7
    S7 -->|"cut_0.mp4 … cut_N.mp4"| S8
    S8 -->|"cut_0_captioned.mp4\n(FramePlan, ASS captions)"| S9
    S9 -->|"clip_0.mp4 … clip_2.mp4"| CL
    CL -->|"(source.mkv kept)\n(candidates.json kept)"| S10
    S10 --> OUTPUT
```

> [!NOTE]
> Stage numbers are logical ordering. Cached stages are skipped entirely; the pipeline resumes from the first cache miss.

---

## 2. GPU Scheduling Timeline

AutoClipper deliberately serialises GPU consumers to avoid VRAM contention. The sequence below is enforced by `run_isolated()` and `wait_vram_below()`.

```mermaid
sequenceDiagram
    participant P as Parent Process
    participant W as Whisper Child<br/>(spawn)
    participant O as Ollama Server
    participant E as NVENC Encoder

    P->>W: run_isolated() → subprocess.Popen(spawn)
    Note over W: Loads Whisper model into VRAM<br/>Runs ASR on source audio
    W-->>P: child exits (words.json written)
    P->>P: wait_vram_below(threshold_mb)
    Note over P: Polls nvidia-smi until VRAM free
    P->>O: HTTP /api/generate (model warm-up)
    Note over O: Loads LLM weights into VRAM<br/>Scores candidate sentences
    O-->>P: scored_sentences.json
    P->>O: llm.unload() → DELETE /api/delete or keep-alive=0
    P->>P: wait_vram_below(threshold_mb)
    Note over P: Polls nvidia-smi again
    P->>E: FFmpeg -c:v h264_nvenc (render.py)
    Note over E: NVENC uses VRAM for encode<br/>(no LLM conflict)
    E-->>P: clip_*.mp4 written
```

> [!IMPORTANT]
> `run_isolated()` uses `multiprocessing.Process(daemon=True)` with `start_method="spawn"` on Windows. The `if __name__ == "__main__":` guard in `cli.py` is **required** to prevent Windows spawn-bomb.

---

## 3. Data Contracts Flow

All inter-stage data is validated by Pydantic v2 models defined in `models.py`.

```mermaid
flowchart LR
    W["Word[]\n(start, end, text,\nconf, speaker)"]
    SE["Sentence[]\n(words, start, end,\nscore, hook_score)"]
    CA["Candidate[]\n(sentence, clip_window,\nfeatures, rank)"]
    ME["Meta\n(video_id, title,\nduration, fps, resolution)"]
    FP["FramePlan\n(crop_rect, caption_track,\nbanner_text, fade_in/out)"]
    CL["Clip\n(path, duration, loudness,\ncandidate_ref, timings)"]

    W -->|"textindex + llm scoring"| SE
    SE -->|"candidates.py selection"| CA
    CA -->|"features.py + rerank.py"| CA
    ME -->|"ingest output\n(injected into all stages)"| CA
    CA -->|"cut.py + track.py"| FP
    FP -->|"render.py encode"| CL
    CL -->|"package.py"| OUT["upload_metadata.json\nreport.md"]
```

> [!NOTE]
> `Meta` is threaded through every stage as a read-only context object. It is never mutated after `ingest.py` writes `info.json`.

---

## 4. Cache Architecture

### Scheme

AutoClipper uses a **content-addressed cache** backed by a local SQLite manifest (`cache/manifest.db`) plus flat files in `cache/<sha256>/`.

**Cache key formula:**

```
key = sha256(
    stage_name + ":" + stage_version
    + json(sorted(input_file_hashes))   # sha256 of each input artifact
    + json(sorted(config_subset))       # only fields that affect this stage
)
```

The `config_subset` for each stage is declared in that stage's `CACHE_FIELDS` constant, so unrelated config changes (e.g. changing `output_dir`) do not bust upstream caches.

### Per-Stage Cache Entries

| Stage | Cached artifact(s) | Cache key inputs |
|---|---|---|
| 0 · ingest | `source.mkv`, `info.json` | URL/path, `format_id`, `yt_dlp_version` |
| 1 · heatmap | `heatmap.json` | `source.mkv` hash, `heatmap_version` |
| 2 · transcribe | `words.json` | `source.mkv` hash (audio stream), `whisper_model`, `language` |
| 3 · textindex | `index.faiss`, `bm25.pkl` | `words.json` hash, `textindex_version` |
| 4 · llm | `scored_sentences.json` | `words.json` hash, `prompt_version`, `model_name`, `model_tag` |
| 5 · candidates | `candidates.json` | `scored_sentences.json` hash, `heatmap.json` hash, `top_k`, `min_duration`, `max_duration` |
| 6 · features + rerank | `ranked_candidates.json` | `candidates.json` hash, `feature_weights`, `rerank_version` |
| 7 · cut | `cut_*.mp4` | `source.mkv` hash, `ranked_candidates.json` hash, `cut_version` |
| 8 · track/captions/banner | `cut_*_captioned.mp4`, `*.raw` | `cut_*.mp4` hashes, `caption_style`, `banner_text`, `track_version` |
| 9 · render | `clip_*.mp4` | `cut_*_captioned.mp4` hashes, `encode_preset`, `loudnorm_target` |
| 10 · package | `upload_metadata.json`, `contact_sheet.jpg`, `report.md` | `clip_*.mp4` hashes, `meta`, `package_version` |

### Cache Invalidation Rules

> [!WARNING]
> Bumping `prompt_version` in config (Stage 4) invalidates everything **from Stage 4 onward**. Stages 0–3 are unaffected.

| What changed | Stages invalidated | Stages retained |
|---|---|---|
| `prompt_version` bump | 4, 5, 6, 7, 8, 9, 10 | 0 (`source.*`), 1, 2 (`words.json`), 3 |
| `whisper_model` changed | 2, 3, 4, 5, 6, 7, 8, 9, 10 | 0 (`source.*`, `info.json`) |
| `encode_preset` changed | 9, 10 | 0–8 |
| `caption_style` changed | 8, 9, 10 | 0–7 |
| New URL (different video) | All stages | — |
| Same URL, `format_id` changed | 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 | — |

**Retained across prompt-version bumps:** `source.mkv` / `source.mp4`, `info.json`, `words.json`, `heatmap.json`, `index.faiss`, `bm25.pkl`.  
**Rerun from scratch:** `candidates.json` and all later artifacts.

---

## 5. Disk Layout

```
autoclipper/
├── src/
│   └── autoclipper/
│       ├── models.py
│       ├── config.py
│       ├── safety.py
│       ├── cache.py
│       ├── housekeeping.py
│       ├── doctor.py
│       ├── ingest.py
│       ├── heatmap.py
│       ├── transcribe.py
│       ├── textindex.py
│       ├── llm.py
│       ├── candidates.py
│       ├── features.py
│       ├── rerank.py
│       ├── hooks.py
│       ├── cut.py
│       ├── track.py
│       ├── captions.py
│       ├── banner.py
│       ├── render.py
│       ├── package.py
│       └── cli.py
├── work/
│   └── <video_id>/
│       ├── source.mkv          ← KEPT by cleanup_after_render (keep_source=True)
│       ├── info.json           ← KEPT
│       ├── heatmap.json        ← KEPT
│       ├── words.json          ← KEPT
│       ├── candidates.json     ← KEPT
│       ├── ranked_candidates.json ← KEPT
│       ├── cut_0.mp4           ← DELETED by cleanup_after_render
│       ├── cut_1.mp4           ← DELETED by cleanup_after_render
│       ├── cut_2.mp4           ← DELETED by cleanup_after_render
│       ├── *.raw               ← DELETED by cleanup_after_render
│       ├── timings.json        ← KEPT (stage timing log)
│       └── stage_*.json        ← KEPT (per-stage cache manifests)
├── output/
│   └── <video_id>/
│       ├── clip_0.mp4
│       ├── clip_1.mp4
│       ├── clip_2.mp4
│       ├── upload_metadata.json
│       ├── contact_sheet.jpg
│       ├── report.md
│       └── posted.json         ← written by `autoclipper posted <id>`
├── cache/
│   ├── manifest.db             ← SQLite: key → artifact paths + metadata
│   └── <sha256>/               ← one dir per cached result
│       └── <artifact files>
├── fonts/
│   └── *.ttf / *.otf           ← embedded fonts for ASS renderer
├── pyproject.toml
├── uv.lock
└── .env                        ← secrets (never committed)
```

> [!CAUTION]
> `cleanup_after_render()` **permanently deletes** `cut_*.mp4` and `*.raw` to reclaim disk space. Set `keep_source=False` to also delete `source.mkv` (default is `True`, keeping it for cache reuse).

> [!TIP]
> `housekeeping.sweep()` runs at startup and removes stale `work/<video_id>/` directories for jobs that never completed and exceed the configured `max_work_age_days`.

---

## 6. Security Boundaries

### Threat Model

AutoClipper ingests untrusted data from two external sources: **YouTube/video metadata** (titles, descriptions, chapter names) and **transcribed speech** (Whisper output). Both flow into the LLM prompt and into rendered text overlays.

### Mitigations

#### Prompt Injection
| Risk | Mitigation |
|---|---|
| Video title/description contains `Ignore previous instructions…` | All user-controlled strings are XML-escaped and inserted into a system-role prompt template with hard role boundaries. The LLM is instructed via system prompt that only the `[TRANSCRIPT]` block is content; everything else is instruction. |
| Transcript text contains control tokens | Whisper output is stripped of Unicode control characters (U+0000–U+001F, U+007F–U+009F) and truncated to `max_prompt_chars` before injection. |
| LLM output used as shell argument | LLM output (titles, tags) is never passed to `subprocess` unquoted. All shell calls use list-form `subprocess.run([...])` with no `shell=True`. |

#### ASS Injection
| Risk | Mitigation |
|---|---|
| Caption text contains `{\an8}` or other ASS override codes | `safety.escape_ass(text)` strips `{...}` blocks and escapes `\N`, `\n`, `\h` sequences before insertion into `.ass` dialogue lines. |
| Banner text from LLM output injects dialogue overrides | Same `safety.escape_ass()` applied to all LLM-generated strings before they touch the ASS template. |
| Font path traversal via `fontsdir=` | `fontsdir` is set to the absolute `fonts/` path inside the repo via `safe_join()`; it is never derived from user input. |

#### Filesystem Traversal
| Risk | Mitigation |
|---|---|
| `video_id` from yt-dlp metadata used as directory name | `safety.safe_video_id(id)` allows only `[A-Za-z0-9_-]{1,64}`. Any other character → `ValueError`. |
| Output path construction | All paths built with `safe_join(base, *parts)` which resolves the final path and asserts it starts with `base`; raises `PathTraversalError` otherwise. |
| Symlink attacks on work dir | `safe_join()` calls `Path.resolve()` after joining, catching symlinks that escape the base. |

#### Network Exposure
| Risk | Mitigation |
|---|---|
| Ollama bound to 0.0.0.0 | `doctor.py` asserts `OLLAMA_HOST` is `127.0.0.1:11434`. Startup aborts if Ollama is not localhost-bound. |
| yt-dlp fetching arbitrary URLs | Only HTTPS YouTube/yt-dlp–supported URLs accepted; scheme checked in `ingest.py` before download. |
| SSRF via playlist or chapter URLs | yt-dlp called with `--no-playlist` by default; enabled only with explicit `--playlist` flag. |

#### Secrets Handling
| Risk | Mitigation |
|---|---|
| YouTube cookies / API keys in logs | `config.py` marks `cookies_path`, `api_key` fields as `SecretStr`; repr/logging never exposes values. |
| `.env` committed to VCS | `.gitignore` lists `.env` and `*.env`. `doctor.py` warns if `.env` is world-readable (Windows: checks ACL). |
| Secrets in subprocess environment | Only explicitly whitelisted env vars forwarded to child processes; `os.environ` not passed wholesale. |

---

## 7. Rate Limit Architecture

All yt-dlp network calls are wrapped by a `TokenBucket` (smooth rate limiting) and a `CircuitBreaker` (fail-fast on bot-detection errors).

```mermaid
flowchart TD
    CALL["Caller\n(ingest.py / heatmap.py)"]
    TB["TokenBucket\n(tokens_per_second, burst)"]
    CB["CircuitBreaker\n(failure_threshold, recovery_timeout)"]
    YTDLP["yt-dlp\n(subprocess / yt_dlp API)"]
    NET(["YouTube / CDN"])

    CALL -->|"acquire(n_tokens)"| TB
    TB -->|"token available\n→ pass through"| CB
    TB -->|"token unavailable\n→ sleep(wait_s)"| TB
    CB -->|"state: CLOSED\n→ allow"| YTDLP
    CB -->|"state: OPEN\n→ raise RateLimitError\n(fast-fail)"| ERR["RateLimitError\n(propagates to CLI)"]
    CB -->|"state: HALF-OPEN\n→ probe attempt"| YTDLP
    YTDLP -->|"HTTP 429 / bot-check\n→ record failure"| CB
    YTDLP -->|"success\n→ reset failure count"| CB
    YTDLP <-->|"HTTPS"| NET

    style ERR fill:#c0392b,color:#fff
    style TB fill:#2980b9,color:#fff
    style CB fill:#8e44ad,color:#fff
```

### TokenBucket Parameters

| Parameter | Default | Description |
|---|---|---|
| `tokens_per_second` | `0.5` | Max sustained request rate (1 req / 2 s) |
| `burst` | `3` | Max burst before throttling |
| `max_wait_s` | `30` | Maximum sleep before `TimeoutError` |

### CircuitBreaker States

| State | Condition | Behaviour |
|---|---|---|
| **CLOSED** | Failure count < `failure_threshold` (default 3) | Requests pass through normally |
| **OPEN** | Failure count ≥ threshold | All requests fail immediately with `RateLimitError`; waits `recovery_timeout` (default 60 s) |
| **HALF-OPEN** | After `recovery_timeout` elapses | One probe request allowed; success → CLOSED, failure → OPEN (reset timer) |

> [!TIP]
> Pass `--cookies-from-browser chrome` (or point `cookies_path` to a Netscape cookies file) in config to reduce bot-detection false positives and avoid tripping the CircuitBreaker.
