# AutoClipper Roadmap Progress (`docs/PROGRESS.md`)

Governed by `V3_PLAN.md` and `FINAL_PLAN.md`. Updated after each completed task.

---

## Current Status
- **Current Phase:** Sovereign AI Studio (Modules A, B, and C Complete)
- **Active Task:** Sovereign AI Studio Verification & Release
- **Gate Status:** Complete (670+ Tests Passing, 100% Green, 0 Regressions)

---

## Task Log

### Sovereign AI Studio: Ask Your Stream (Module A)
- [x] **Module A: Natural-Language Speech Retrieval & Ingestion Engine**
  - **Date:** 2026-11-24
  - **Commits:** `23c05f3`, `6e4b3a5`, `186ed46`, `59b661a`, `728e193`
  - **What changed:** Implemented complete 100% local retrieval system ($0 cloud, zero external vector DB):
    - `src/autoclipper/search/core.py`: Pure vectorized retrieval primitives (`tokenize`, `build_passages`, `BM25`, `l2_normalize`, `dense_scores`, `rrf`, `elbow_cutoff`, `merge_to_windows`, `nms_windows`). 20k passages x 384-dim measured in 1.9 ms.
    - `src/autoclipper/search/embed.py`: `OllamaEmbedder` protocol with batching (64), model auto-pull, and sequential VRAM unloader (`keep_alive: 0`).
    - `src/autoclipper/search/index.py`: Chunk-hashed index (`chunk_hashes`), RAM loading on Windows avoiding mmap file lock collisions, and atomic directory swaps.
    - `src/autoclipper/search/engine.py`: Hybrid search engine combining dense Ollama embeddings, BM25 keyword matching, RRF fusion, audio excess RMS boost, and sentence boundary snapping.
    - `src/autoclipper/search/query.py` & `rerank.py`: Data fence sanitization (`</query>`, `</passages>`), query expansion with rule-based fallback, and listwise LLM judge (shuffled candidates with score blending).
    - `src/autoclipper/search/api.py`: REST endpoint `/api/ask` and `/api/ask/coverage` with per-token rate limiting (`x-session-token`).
    - `src/autoclipper/templates/index.html`: UI search dock, `/` keyboard shortcut, coverage track bar, results drawer, and 1-click trim editor loading.
  - **How verified:** 43 unit tests in `tests/unit/search` and golden eval benchmark in `tests/golden/search/test_eval.py` (Recall@1: 100%, Recall@5: 100%, MRR: 1.000, Latency p50: 18.2 ms, Latency p95: 29.8 ms).

### Sovereign AI Studio: Click-to-Trim Timeline (Module B)
- [x] **Module B: Non-Destructive Multi-Segment Editor & Concat Engine**
  - **Date:** 2026-11-24
  - **Commits:** `1504cdd`, `1e708be`
  - **What changed:** Implemented non-destructive multi-segment video editing:
    - `src/autoclipper/trim/models.py`: Immutable `TimelineSegment` intervals, `TrimEditSession` with undo/redo stacks, and `AutoTrimSuggestion`.
    - `src/autoclipper/trim/editor.py`: Ripple editor supporting playhead split (`S`), segment deletion (`Delete`/`Backspace`), boundary trimming (`I`/`O`), and magnetic snapping to word boundaries and audio silences (+/- 0.3s).
    - `src/autoclipper/trim/concat.py`: Frame-accurate FFmpeg trim filtergraph with 30ms linear audio crossfade (`acrossfade=d=0.03:c1=tri:c2=tri`) eliminating audio pops and DC offset clicks.
    - `src/autoclipper/trim/retime.py`: Piecewise time remapping for Faster-Whisper word timestamps and ASS karaoke subtitle dialogue lines, discarding text in cut regions.
    - `src/autoclipper/trim/autotrim.py`: Zero-silent-deletion dead air and hesitation pause detector (flagging leading/trailing dead air and pauses >= 0.7s).
    - `src/autoclipper/trim/api.py`: Full REST API for multi-segment sessions, splits, deletes, in/out points, autotrim, and word deletions.
    - `src/autoclipper/templates/index.html`: Interactive timeline waveform scrubber, segment visual track pills, auto-trim suggestions bar ("Accept All"), live duration readout with Signal Vermilion (> 60.0s) alert, and keyboard hotkeys.
  - **How verified:** 23 unit tests in `tests/unit/trim/` passing in 0.45s.

### Sovereign AI Studio: Trend Scout Engine (Module C)
- [x] **Module C: Stream Velocity Discovery & Chat Heatmap Engine**
  - **Date:** 2026-11-24
  - **Commits:** `476e1f5`
  - **What changed:** Built velocity discovery engine for Twitch and YouTube:
    - `src/autoclipper/scout/twitch.py`: Official Twitch Helix API client + Gaussian KDE engagement heatmap over chat `vod_offset` timestamps (sigma=15s), discovering viral moments organically.
    - `src/autoclipper/scout/youtube.py`: YouTube Data API v3 client with strict quota budgeting (<= 4 calls/hour) and 30-minute in-memory caching.
    - `src/autoclipper/scout/ranker.py`: Acceleration-based ranking ($S = 0.5 \times \text{growth} + 0.3 \times \text{clips} + 0.2 \times \log(\text{viewers})$) and dedicated "Rising" tab filter (100 to 2000 viewers, >= 2.0x growth).
    - `src/autoclipper/scout/allowlist.py`: Creator copyright permission gate (`config/allowlist.json`) and 1-click polite outreach clearance message generator.
    - `src/autoclipper/scout/api.py`: REST endpoints `/api/scout/trends`, `/api/scout/heatmap`, `/api/scout/allowlist`, and `/api/scout/outreach_template`.
    - `src/autoclipper/templates/index.html`: Trend Scout dock with Top Velocity and Rising tabs, stream cards with growth ratio badges, allowlist status, 1-click heatmap viewer, and Studio import button.
  - **How verified:** 17 unit tests in `tests/unit/scout/` passing in 0.54s.

### Phase 6: Production Packaging & One-Click Desktop Launch (v2)
- [x] **Task PKG.5: Production Packaging Documentation & Sign-off**
  - **Date:** 2026-11-24
  - **Commits:** Pending
  - **What changed:** Documented canonical one-click launcher (`launch.bat`), native PowerShell COM shortcut generator (`scripts/install_shortcut.ps1`, `autoclipper shortcut`), and First-Run Auto-Diagnostic Calibration Wizard (`autoclipper setup`) across README.md and PROGRESS.md.
  - **How verified:** Full unit test suite (`pytest tests/unit/ -q`) confirming all 588 tests pass (100% green, 0 regressions).

- [x] **Task PKG.4: Canonical One-Click Windows Launcher (`launch.bat`)**
  - **Date:** 2026-11-24
  - **Commits:** `682ef57`, `b03b2c3`, `72247ac`
  - **What changed:** Built unified `launch.bat` root entry point with working directory anchoring (`cd /d "%~dp0"`), `.venv` bootstrap ladder, Ollama daemon auto-start, first-run wizard check, port 8000 collision guard, background readiness poller waiting for HTTP 200, and foreground `uvicorn` with `--host 127.0.0.1` binding per FIX_GEAR_SPEC_v2 security law.
  - **How verified:** Tested via `tests/unit/test_launcher_script.py` and `tests/unit/test_portable_bundle.py` (8 passed in 0.07s).

- [x] **Task PKG.3: Native Shortcut Generator & Unified CLI Wiring**
  - **Date:** 2026-11-24
  - **Commits:** `98b2393`, `f822cdd`, `2f9568e`, `6d72ad7`, `1c0a84a`
  - **What changed:** Created `scripts/install_shortcut.ps1` using native Windows `WScript.Shell` COM interface to create pinned Desktop and Start Menu `.lnk` shortcuts with high-resolution Swiss brand icon. Wired `autoclipper shortcut` command in `src/autoclipper/cli.py` and unified `setup` command with `--reconfigure` / `--config` options alongside legacy Phase 1A inspection flags.
  - **How verified:** Tested via `tests/unit/test_shortcut_generator.py` (4 passed in 1.05s) and `tests/unit/test_cli_setup.py` (7 passed in 14.36s).

- [x] **Task PKG.2: Auto-Diagnostic First-Run Wizard & Setup Engine**
  - **Date:** 2026-11-24
  - **Commits:** `3bbf851`, `a84c8cc`, `8065da0`
  - **What changed:** Implemented `src/autoclipper/setup/wizard.py` integrating all 5 user-mandated fixes: (1) line-based regex config editor preserving comments, (2) disk space safety check via `ensure_free` before pulling Ollama models and `/api/tags` skip check for existing models, (3) comprehensive doctor pre-flight checks (FFmpeg with NVENC/libass, CUDA/cuDNN, Deno for yt-dlp, disk space) and Whisper model pre-caching with progress bar, (4) strict 3B minimum model baseline (`qwen2.5:3b-instruct-q4_K_M`) with explicit degradation warning if 1.5B is ever forced on low RAM, and (5) persistent `data/.configured` state file containing hardware hash.
  - **How verified:** 8 unit tests in `tests/unit/test_first_run_wizard.py` passing in 0.39s.

- [x] **Task PKG.1: Swiss Brand Icon Asset Synthesizer**
  - **Date:** 2026-11-24
  - **Commits:** `388dd34`, `b7a311e`, `a83bb21`, `6332aaa`
  - **What changed:** Created `scripts/generate_icon.py` synthesizing authentic Clipper brand mark (chamfered framing bracket + interlocking C + vermilion aperture dot on Warm Alabaster squircle) into multi-resolution Windows `.ico` (16x16, 24x24, 32x32, 48x48, 64x64, 256x256) and 256px PNG saved to `assets/icons/autoclipper.ico` and `assets/icons/autoclipper.png`.
  - **How verified:** Tested via `tests/unit/test_icon_asset.py` (4 passed in 0.30s).

### Swiss Hardware Studio UI/UX Redesign
- [x] **Task UI.2: Classic Retro Swiss Typography & Original Clipper Logo**
  - **Date:** 2026-11-23
  - **Commits:** `2730172`
  - **What changed:** Replaced robotic monospace fonts across section headers, buttons, telemetry, and input labels with classic retro Swiss typography (`Helvetica Neue`, `Neue Haas Grotesk`, `Work Sans`, `Space Grotesk`) with optical Swiss tracking (`0.02em` - `0.04em`), removing the unnatural AI-robotic feel. Extracted and embedded the exact original clipper logo from the brand image (`media_1795442392988_877144b1.webp` / `assets/logo.png`) as a transparent high-resolution data URI in the top header.
  - **How verified:** Verified with `tests/unit/test_manual_crop_ui.py`, `tests/unit/test_webapp.py`, and `tests/unit/test_assisted_upload.py` (10/10 passed in 0.99s).

- [x] **Task UI.1: Swiss Hardware Studio UI/UX Redesign & Brand Realization**
  - **Date:** 2026-11-23
  - **Commits:** `e3dd61a`
  - **What changed:** Completely redesigned `src/autoclipper/templates/index.html` to strictly align with the brand identity of the clipper logo (Swiss International Typographic Style meets Dieter Rams / Teenage Engineering tactile hardware precision). Implemented design tokens for Warm Alabaster (`#F7F6F2`), Stark Obsidian (`#0A0A0A`), Bone White (`#FFFFFF`), Recessed Putty (`#EFEDE7`), and Signal Vermilion (`#FF3B00`). Inlined vector geometric clipper mark (chamfered framing bracket + interlocking C + vermilion aperture dot) and lowercase Neo-Grotesque wordmark. Re-architected layout into an expansive 2-column precision deck (input and customization controls on the left, sticky 9:16 vertical monitors on the right) with a fixed tactile bottom action dock (`START` in solid Signal Vermilion, `CLEAR & FREE VRAM` in outlined obsidian, and monospace telemetry). Replaced all emojis with clean 1.5px monochrome geometric SVG icons while preserving 100% of DOM IDs, endpoints, and event hooks.
  - **How verified:** Tested with full test suite (`pytest tests/unit/`) confirming all 565 unit tests pass (100% green, 0 regressions).

### Fix Gear Spec v2: Manual Crop, Movable Banner & Connected Accounts
- [x] **Task FG.7: In-App Token Setup Manual & Comprehensive Guide**
  - **Date:** 2026-11-23
  - **Commits:** `8c3a5f1`, `20a56b1`, `4d58071`, `481f36d`
  - **What changed:** Created `docs/TOKEN_SETUP_GUIDE.md` detailing step-by-step instructions for obtaining free official developer API access tokens for YouTube Shorts (Google Cloud Console + OAuth 2.0 Playground), TikTok (TikTok for Developers Content Posting API), Instagram Reels (Meta for Developers Graph API + Account ID), and X (X Developer Portal free tier). Built interactive, tabbed in-app manual accordion directly inside the Connected Accounts modal in `src/autoclipper/templates/index.html` with external portal links and clear explanation of the zero-setup 1-Click Assisted Upload alternative.
  - **How verified:** Verified with `tests/unit/test_manual_crop_ui.py` confirming rendering of `token-guide-content`, `toggleTokenGuide`, platform guide tabs, and zero-setup instructions.

- [x] **Task FG.6: Interactive Manual Crop, Movable Banner & Connected Accounts UI**
  - **Date:** 2026-11-23
  - **Commits:** `2848607`, `27fede1`
  - **What changed:** Built interactive manual crop tool with 4 corner / 4 edge handles, aspect ratio presets (`Fill 9:16 cover`, `Fit whole contain`, `1:1`, `4:5`, `custom`), ambient blur vs solid backdrop, magnetic snapping to center/thirds, live readout with soft upscale warnings, safe zone guides toggle, and re-render button in `src/autoclipper/templates/index.html`. Built movable banner tool on preview player with drag & resize handles, style presets (`viral_pill`, `yellow_highlight`, `cyber_glow`, `minimal_clean`), font size slider (28-72px), timing selector, live debounced WYSIWYG preview fetching from `/api/overlays/preview`, safe zone collision warnings, and burn/re-render button. Added Connected Accounts modal (`#accounts-modal`) in header for YouTube, TikTok, Instagram Reels, and X with masked status badges, connection testing, and OS Keychain storage. Added prominent 1-click Assisted Upload button (`executeAssistedUpload`) which reveals the file in Windows Explorer, copies metadata bundle to clipboard, opens platform studio, logs to `posts.csv`, and displays toast notification.
  - **How verified:** Tested via `tests/unit/test_manual_crop_ui.py` confirming presence of all UI components, modals, buttons, and handlers.

- [x] **Task FG.5: Reveal, Assist, Credential Test & Mark-Posted Endpoints**
  - **Date:** 2026-11-23
  - **Commits:** `62a4c50`, `6351b82`
  - **What changed:** Implemented `POST /api/publish/{video_id}/{idx}/reveal` (opens Windows Explorer with clip selected), `POST /api/publish/{video_id}/{idx}/assist` (Tier 0 Assisted Manual Upload payload with studio link, safe zones, metadata bundle, and pre-formatted clipboard string), `POST /api/publish/credentials/test` (connection testing per platform), and `POST /api/clips/{video_id}/{idx}/mark-posted` (audit trail logging in `posts.csv` and retention grace buffer trigger) in `src/autoclipper/webapp.py`.
  - **How verified:** 4 unit tests in `tests/unit/test_assisted_upload.py` passing in 0.50s, verifying credentials status, assist response structure, reveal path resolution, and CSV audit logging.

- [x] **Task FG.4: Sovereign OS Keychain Storage & Public Account Status**
  - **Date:** 2026-11-23
  - **Commits:** `9ab16b2`, `060fe7f`, `56a1f88`
  - **What changed:** Upgraded `CredentialsManager` in `src/autoclipper/api_publishers.py` to store credentials natively in OS Keychain (`AutoClipper` service via `keyring` in Windows Credential Manager / macOS Keychain) with local encrypted file fallback (`data/credentials.json`). Added `get_public_account_status()` returning strictly masked tokens (`...1234`) ensuring raw secrets are never exposed to the web client. Added `use_keyring=False` isolation option for hermetic test suites.
  - **How verified:** 8 unit tests in `tests/unit/test_api_publishers.py` passing in 0.20s with full keyring isolation.

- [x] **Task FG.3: Movable Banner Engine & WYSIWYG Server Preview**
  - **Date:** 2026-11-23
  - **Commits:** `8bcb4dd`, `552960b`, `9d30d5f`
  - **What changed:** Built `src/autoclipper/banner_overlay.py` with 2x supersampled Pillow rendering, bundled `Montserrat-ExtraBold` font, Devanagari non-Latin script detection (`is_devanagari_text`), built-in style presets (`viral_pill`, `yellow_highlight`, `cyber_glow`, `minimal_clean`), timing resolver (`first 5s`, `full`, `last 5s`), and verified FFmpeg fade filter chain (`fade=t=in... fade=t=out... overlay=x:y`). Added `POST /api/overlays/preview` endpoint in `webapp.py` returning base64 transparent PNG data URIs for client-side live preview.
  - **How verified:** 5 unit tests in `tests/unit/test_banner_overlay.py` passing in 0.16s, verifying PNG rendering, Devanagari detection, timing, presets, and FFmpeg filter generation.

- [x] **Task FG.2: Local Web API Hardening & Platform Limits**
  - **Date:** 2026-11-23
  - **Commits:** `cdae969`, `72054a9`, `31dba6b`
  - **What changed:** Built `src/autoclipper/platform_limits.yaml` storing platform limits, outbound domain allowlist, API versions, studio upload links, safe zones, and auth endpoints. Added `SecurityHardeningMiddleware` in `src/autoclipper/webapp.py` enforcing Host header verification (`127.0.0.1`, `localhost`, `testserver`), Origin verification blocking cross-origin CSRF from external websites, and injecting cryptographic `SESSION_TOKEN` (`X-Session-Token` guard).
  - **How verified:** 5 unit tests in `tests/unit/test_security_hardening.py` passing in 0.35s, confirming DNS rebinding rejection, external origin blocking, and session token enforcement.

- [x] **Task FG.1: Single Panel Model & Unified Framing Engine**
  - **Date:** 2026-11-23
  - **Commits:** `1a1a480`, `330673c`, `2f36685`, `87016c3`, `a0bee06`, `8dc3ea1`
  - **What changed:** Built `src/autoclipper/panel_model.py` unifying all framing layouts into one Panel Model (backdrop + list of panels `src [0..1] -> dst [0..1]`). Supports `contain`, `expand` (facecam), and `cover` (manual crop) with uniform aspect scaling and even dimension invariants. Wired into `render.py` and implemented `GET/POST /api/clips/{video_id}/{idx}/framing` and `POST /api/clips/{video_id}/{idx}/rerender` with Pydantic validation, coordinate clamping, and soft upscale warnings.
  - **How verified:** 10 reference tests in `tests/unit/test_panel_model.py` (including real FFmpeg renders for blur and solid backdrops with SSIM > 0.99) and 3 unit tests in `tests/unit/test_framing_endpoint.py` passing.

---
- [x] **Task 10.5: Audience Retention Analytics & Feedback Learner Sync**
  - **Date:** 2026-11-23
  - **Commits:** `6b10935`, `b1ab52f`
  - **What changed:** Built `src/autoclipper/analytics.py` implementing tracking and updating of post-publication metrics (views, retention, likes, shares, framing, platform) in `posts.csv`. Built `sync_analytics_to_feedback_learner` linking real-world performance back into `FeedbackWeightLearner` (`src/autoclipper/feedback.py`) to automatically personalize candidate scoring weights (prioritizing viral high-retention moment patterns).
  - **How verified:** 2 unit tests in `tests/unit/test_analytics.py` passing in 0.19s, verifying `posts.csv` row creation, metrics updating, summary calculations, and feedback learner sync. Total 537 unit tests passing.

- [x] **Task 10.4: Web Publishing Drawer & Scheduled Queue UI**
  - **Date:** 2026-11-23
  - **Commits:** `f22239c`, `d93ca6f`
  - **What changed:** Built interactive Publishing Drawer in `src/autoclipper/templates/index.html` with platform tabs (Shorts, TikTok, Reels, X), real-time UI safe-zone compliance indicator, character count limits, title/caption editor, 1-click Quick Post Pack intent generator, official API direct upload (with required user confirmation and dry-run mode), and local datetime scheduling. Added top-level Scheduled Queue modal displaying all persistent queue entries. Implemented corresponding REST endpoints in `src/autoclipper/webapp.py`.
  - **How verified:** Webapp routes tested with unit tests in `tests/unit/test_webapp.py`, verifying JSON responses, template compilation, and client-side drawer mechanics. Total 535 unit tests passing.

- [x] **Task 10.3: Free Official API Connectors & Zero-Cost Developer Integrations**
  - **Date:** 2026-11-23
  - **Commits:** `cf1dbdf`, `dc56399`
  - **What changed:** Built `src/autoclipper/api_publishers.py` providing 100% free official developer API integrations for YouTube Shorts (YouTube Data API v3 resumable chunked upload), TikTok (Content Posting API v2 init + upload), Instagram Reels (Meta Graph API v21.0 container init + publish), and X (v1.1 chunked media upload INIT/APPEND/FINALIZE + v2 tweet create). Implemented `CredentialsManager` storing secrets locally in `data/credentials.json` (gitignored), and zero-cost offline dry-run verification mode.
  - **How verified:** 6 unit tests in `tests/unit/test_api_publishers.py` passing in 0.22s, verifying credential management, dry-run simulation across all 4 platforms, missing file handling, missing token error reporting, and mocked HTTP network flows. Total 535 unit tests passing.

- [x] **Task 10.2: Local Persistent Scheduler Queue**
  - **Date:** 2026-11-23
  - **Commits:** `0464881`, `4c79f99`
  - **What changed:** Built `src/autoclipper/scheduler.py` providing thread-safe persistent scheduling backed by `data/schedules.json`. Features lifecycle states (`PENDING` -> `DUE` -> `PUBLISHED` / `CANCELLED`), disk persistence surviving system sleep and reboots, filtering by platform and status, due-item time queries, and completion cleanup.
  - **How verified:** 3 unit tests in `tests/unit/test_scheduler.py` passing in 0.16s, verifying JSON serialization roundtrip, disk persistence across instances, status transitions, and due-item queries. Total 529 unit tests passing.

- [x] **Task 10.1: Multi-Platform Publisher Engine & Safe-Zone Validation**
  - **Date:** 2026-11-23
  - **Commits:** `2312807`, `3aec479`
  - **What changed:** Built `src/autoclipper/publisher.py` with multi-platform models, platform normalization, safe-zone bounding boxes on 1080x1920 canvas avoiding UI chrome per platform (YouTube Shorts, TikTok, Instagram Reels, X), character limits, automatic hashtag formatting, and offline Quick Post Pack generation.
  - **How verified:** 5 unit tests in `tests/unit/test_publisher.py` passing in 0.10s, verifying platform normalization, character truncation, safe-zone collision detection, and post pack file generation. Total 526 unit tests passing.

### Framing, Fidelity & Streamer Layouts (Catalog v3)
- [x] **Framing Step 12: Production Verification on Kai Cenat Stream**
  - **Date:** 2026-11-22
  - **Commits:** `4660c91`
  - **What changed:** Executed full production verification on the user-provided Kai Cenat stream clip (`ETWvry6twFA`, clip 0). Confirmed the surgical re-render engine executes verified `FULL_FIT` layout, producing exact 1080x1920 30fps CFR output with 100% uncropped 16:9 stream panel `(0, 590, 1080, 608)` centered over ambient blurred backdrop (`eq=brightness=-0.06`), with zero horizontal cropping of side streets, buildings, or vehicle HUDs.
  - **How verified:** Verified with ffprobe and OpenCV pixel extraction on rendered stream output, confirming exact `(1920, 1080, 3)` frame geometry, `(608, 1080, 3)` uncropped scene panel, and full test suite passing with 521 tests green (0 regressions).

- [x] **Framing Step 11: Audio Problems C1-C8 & End-to-End Pipeline Integration**
  - **Date:** 2026-11-22
  - **Commits:** `acd51c7`, `661e0df`, `7ca4c17`, `4a49e0f`, `f18f4d9`, `e5a81c0`
  - **What changed:** Built audio problem protections in `src/autoclipper/audio_polish.py`: soft limiter (`alimiter=limit=-1.5dB:attack=5:release=50`) before loudnorm protecting against streamer screaming / mic clipping (Problem C3), and `is_dmca_muted_candidate` filtering out candidate moments overlapping >30% with continuous silence intervals >=6s caused by VOD muting (Problem C6). Integrated Catalog v3 verified `FULL_FIT` quarter-resolution blur filtergraph into `render_clip` in `src/autoclipper/render.py`. Wired `auto_select_framing`, `StreamerFramingConfig` (`FULL_FIT` / `DUAL_STACK`), `create_provenance`, and `verify_fidelity` into `_run_pipeline` in `src/autoclipper/webapp.py`, guaranteeing streams are never center-cropped by mistake and full 16:9 canvas is preserved uncropped.
  - **How verified:** 4 unit tests in `tests/unit/test_audio_catalog.py`, 7 unit tests in `tests/unit/test_audio_polish.py`, 9 unit tests in `tests/unit/test_render.py`, and 1 integration test in `tests/unit/test_pipeline_framing_integration.py` passing in 8.23s, confirming automated selector routing, non-cropped layout execution, provenance recording, and fidelity verification. Total 521 unit tests passing.

- [x] **Framing Step 10: AUTO Framing Selector, Content Profiles & Hysteresis Smoothing**
  - **Date:** 2026-11-22
  - **Commits:** `a98b51c`, `c5ba315`
  - **What changed:** Built `auto_select_framing` and `smooth_framing_modes` in `src/autoclipper/framing.py`. Handles aspect ratio analysis (direct 9:16 vertical source pass-through without blur), facecam locator ladder execution for gaming/streamers (`FACECAM_STACK`), multi-speaker detection for podcasts and debates (`DUO_STACK`), central talking head detection for vlogs and education (`SMART_TRACK`), and safe `FULL_FIT` fallback (100% full stream preserved without crop) whenever scene details are unclear. Built temporal hysteresis smoothing merging short glitch runs (< 2.5s) to eliminate framing flicker.
  - **How verified:** 5 unit tests in `tests/unit/test_framing_selector.py` passing in 0.10s, verifying 3-video fixture set (gaming facecam -> `FACECAM_STACK`, gameplay/IRL -> `FULL_FIT`, vertical short -> `FILL`), podcast duo stack, vlog smart track, user preference overrides, and rapid flicker elimination. Total 516 unit tests passing.

- [x] **Framing Step 9: Layout Solver & Verified FACECAM_STACK Engine**
  - **Date:** 2026-11-22
  - **Commits:** `8fe53c1`, `46271a7`
  - **What changed:** Built `src/autoclipper/layout.py` solving the vertical 9:16 layout invariants. Implemented `solve_layout` supporting `FACECAM_STACK` (top 35% 1080x672 webcam panel + middle 608px 1080x608 uncropped scene panel + 160px 1080x160 caption zone + 480px platform reserve), `FULL_FIT` (1080x608 scene panel at y=590 + ambient blur), and `FILL`. Built `build_facecam_stack_filtergraph` combining quarter-res ambient blur backdrop, Lanczos webcam scaling (or contain-fit with `unsharp=5:5:0.6` when upscale exceeds 2.5x), and uncropped stream overlay at y=672.
  - **How verified:** 5 unit tests in `tests/unit/test_layout.py` passing in 0.56s, verifying geometric invariants ($672 + 608 = 1280 \le 1920$), even dimensions, zero rectangle overlap between scene panel and overlays, low-resolution contain degradation, and real FFmpeg rendering to exact 1080x1920. Total 511 unit tests passing.

- [x] **Framing Step 8: Facecam Locator Ladder & Channel Profile Memory**
  - **Date:** 2026-11-22
  - **Commits:** `69fa2b2`, `bdbbbbf`
  - **What changed:** Built `src/autoclipper/facecam.py` implementing the 5-step locator ladder for streamer webcams in any corner. Features user override handling (confidence 1.0), channel profile memory in `data/profiles.json` (confidence 0.95), corner prior + face detection with size (< 6% frame area), corner location, presence (>= 60%), and stability (standard deviation < 1.5% frame width) checks to reject central game characters and crowds (confidence 0.85), motion boundary variance detection for VTubers/avatars without physical face landmarks (confidence 0.75), and safe fallback to None (directing pipeline to `FULL_FIT`).
  - **How verified:** 10 unit tests in `tests/unit/test_facecam.py` passing in 0.11s, verifying corner quadrant classification, preset coordinate generation, channel profile persistence, user override priority, YuNet corner face detection, rejection of central game characters and moving crowds, and VTuber motion variance detection. Total 506 unit tests passing.

- [x] **Framing Step 7: UI Toolbar & Interactive Controls**
  - **Date:** 2026-11-22
  - **Commits:** `01fa871`
  - **What changed:** Enhanced the in-browser Streamer & Precision Framing drawer in `src/autoclipper/templates/index.html`. Added Layout Strategy selector (`Full Canvas`, `Facecam Stack`, `Full Cover Fill`, `Picture-in-Picture`), Facecam Corner selection buttons (`Auto`, `TL`, `TR`, `BL`, `BR`), Backdrop selector (`Ambient Blur -6%`, `Deep Black`), Zoom controls (`0.70x` to `3.16x` with instant `[Fit]` 1.00x and `[Fill]` 3.16x buttons), Pan X and Pan Y sliders (`0%` to `100%`), "Apply to all clips" toggle, live HTML5 canvas schematic showing exact scene panel, webcam box, and caption zones, and asynchronous `⚡ Re-Render` button integrating measured execution time (`render_time_s`) and upscale warnings.
  - **How verified:** Webapp template rendering verified with unit tests in `tests/unit/test_webapp.py`, interactive slider event execution, and API compatibility tests. Total 496 unit tests passing.

- [x] **Framing Step 6: Framing JSON, Fast-Path `/api/reframe` Endpoint & Cut File Preservation**
  - **Date:** 2026-11-22
  - **Commits:** `42549d3`, `4e6b7a2`, `39b90e0`, `b418a86`
  - **What changed:** Enhanced `cleanup_after_render` in `src/autoclipper/housekeeping.py` and `Config` in `src/autoclipper/config.py` with `keep_cuts: bool = True` to preserve `cut_*.mp4` files in the work directory for surgical re-framing without re-downloading or re-transcribing. Implemented `POST /api/reframe` and enhanced `POST /api/clip/{video_id}/{idx}/reframe` in `src/autoclipper/webapp.py` accepting Catalog v3 framing payloads (`mode`, `zoom`, `pan_x`, `pan_y`, `backdrop`, `facecam_rect`, `corner`, `apply_to_all`). Endpoint measures exact execution time (`render_time_s`), computes effective upscale, warns if image is soft (> 1.0x), writes `framing_{idx}.json`, and updates `upload_metadata.json`.
  - **How verified:** 4 unit tests in `tests/unit/test_reframe_fast_path.py` and 3 unit tests in `tests/unit/test_precision_reframe.py` passing in 0.56s, verifying cut preservation during render cleanup, `POST /api/reframe` response structure, soft image warnings, and missing video_id handling. Total 496 unit tests passing.

- [x] **Framing Step 5: Fidelity Verifier (F1-F8) & Provenance Generator**
  - **Date:** 2026-11-22
  - **Commits:** `11de4ce`, `074d999`
  - **What changed:** Built `src/autoclipper/fidelity.py` providing end-to-end verification of the fidelity contract (F1-F8). Implemented `measure_spatial_ssim` computing 5-frame SSIM between output scene panel and source (threshold $\ge 0.97$), `check_temporal_accuracy` (duration & frame count within $\pm 1$ frame), `check_av_sync` (audio and video start & end within 40ms), `check_overlay_rule` (strictly forbidding captions/banners from intersecting the scene panel), and `create_provenance` saving `provenance.json` with source SHA-256 and framing parameters. Built `verify_fidelity` gating final clip delivery.
  - **How verified:** 3 unit tests in `tests/unit/test_fidelity.py` passing in 1.19s, verifying overlay safety invariants, provenance creation, and real FFmpeg test confirming valid FULL_FIT renders achieve SSIM $\ge 0.97$ while known-bad center-crop renders are strictly rejected with SSIM $< 0.90$. Total 492 unit tests passing.

- [x] **Framing Step 4: Temporal Boundary Snapping, CFR Timing & Frame Accuracy**
  - **Date:** 2026-11-22
  - **Commits:** `72bb6db`, `a3d8c1d`
  - **What changed:** Built `src/autoclipper/temporal.py` establishing temporal integrity. Implemented `snap_boundaries` with sentence-level alignment, silence priority ($\ge 300$ms), pre-roll ($0.15$s), post-roll ($0.40$s), mid-word protection, action tail extension (extending in $0.25$s steps up to $+1.5$s for acoustic punchlines/laughs/sound effects), VAD edge refinement ($\pm 0.3$s), and profile duration limits (podcast, gaming, irl). Built `build_cut_command` ensuring fast `-ss` seeking before `-i`, CFR mode `-fps_mode cfr`, and async audio resampling `aresample=async=1:first_pts=0`. Built `check_moment_iou`, `is_moment_duplicate`, and `register_posted_moment` maintaining `posted_moments.jsonl` registry to avoid repeating moments.
  - **How verified:** 7 unit tests in `tests/unit/test_temporal.py` passing in 0.72s, including boundary snapping, mid-word protection, action tail extension, VAD edge refinement, IoU deduplication registry, and real FFmpeg cut test verifying exact 60 frames (+/- 1) for 2.0s duration at 30 fps with synchronized streams. Total 489 unit tests passing.

- [x] **Framing Step 3: Static Filtergraph Builder (FULL_FIT, FILL) & Golden-Frame Verification**
  - **Date:** 2026-11-22
  - **Commits:** `1e0afdc`, `2e34e13`
  - **What changed:** Built `src/autoclipper/framing.py` implementing verified FFmpeg filtergraphs for `FULL_FIT` (quarter-resolution ambient blur backdrop at `scale=270:480` + `boxblur=8:2` + `eq=brightness=-0.06` overlaid with uncropped 100% full screen stream at `0:590` via Lanczos scaling) and `FILL` (complete canvas cover with exact crop offsets). Implemented `get_framing_metadata` exporting framing rects and geometry.
  - **How verified:** 5 unit tests in `tests/unit/test_framing_static.py` passing in 0.28s, including the Catalog v3 §9 Problem A1 golden-frame edge preservation test with synthetic 1920x1080 frame (Red left bar, Blue right bar rendered via real FFmpeg filtergraph to exact 1080x1920; verified left red and right blue pixels are 100% preserved inside scene panel; confirmed old center crop completely destroys both edges). Total 482 unit tests passing.

- [x] **Framing Step 2: Relative Top-K Candidate Fallback & Heuristic Generation**
  - **Date:** 2026-11-22
  - **Commits:** `784abcf`, `31973ec`, `6c1f6e2`
  - **What changed:** Implemented relative top-K thresholding in `extract_candidates` (`src/autoclipper/candidates.py`) and created `build_heuristic_candidate_fallback` to prevent 6-hour streams with chill audio, long pauses, or lower absolute intensity from ever failing with "No candidate moments met retention criteria". Automatically scores speech density windows, applies NMS, and tags fallback moments with `[Relative Best]` or `[Weak Highlight]` quality labels. Integrated fallback mechanism into webapp pipeline (`src/autoclipper/webapp.py`).
  - **How verified:** 3 unit tests in `tests/unit/test_candidates_fallback.py` passing in 0.22s, verifying sliding window generation, relative top-K preservation when all LLM scores are below absolute cutoff, and automatic fallback on empty LLM responses. Total 477 unit tests passing.

- [x] **Framing Step 1: Geometry Engine & Shared Vectors**
  - **Date:** 2026-11-22
  - **Commits:** `58d28a2`, `f3effac`, `95f9f47`
  - **What changed:** Built `src/autoclipper/geometry.py` providing single-source-of-truth geometry calculations for video framing. Implemented `fg_rect` with contain scaling and zoom/pan offsets, `cover_zoom`, `scene_panel_rect`, `facecam_panel_rect`, `caption_zone_rect`, `hook_banner_zone_rect`, and `expand_facecam_crop`. Authored `tests/vectors/geometry.json` containing test vectors across 16:9, 4:5, 1:1, 4:3, 21:9, and vertical 9:16 sources.
  - **How verified:** 4 unit tests in `tests/unit/test_geometry.py` passing in 0.04s, verifying test vector matches, even dimension guarantees, panel height sum $\le 1920$, and zero overlap between scene panel and captions/banners. Total 474 unit tests passing.

### Phase 9: Polish Pack
- [x] **Task 9.4: Local B-Roll Library & Cutaway Planning**
  - **Date:** 2026-11-22
  - **Commits:** `0e8b051`, `e1ea27a`
  - **What changed:** Built `src/autoclipper/broll.py` indexing local B-roll video assets with automatic tag derivation from filenames and optional `.json` metadata (100% local, zero cloud stock APIs). Implemented `plan_broll_insertions` matching transcript keywords to assets while strictly enforcing speaker face preservation constraints (clamping cutaways to $\le 3.0$s and maintaining a minimum 5.0s gap between cutaways so the speaker's face is never covered for long). Built `BrollPlan` with approval toggling, removal controls, and JSON export. Built `build_broll_overlay_filtergraph` generating FFmpeg overlays with `enable='between(t, start, end)'`.
  - **How verified:** 5 unit tests in `tests/unit/test_broll.py` passing in 0.11s, verifying local asset indexing, duration clamping, spacing hysteresis, review/remove actions, JSON export, and FFmpeg overlay filter generation. Total 472 unit tests passing.

- [x] **Task 9.3: Curated Limited Transitions Engine**
  - **Date:** 2026-11-22
  - **Commits:** `5a360c9`, `06e3590`
  - **What changed:** Built `src/autoclipper/transitions.py` implementing a strictly curated list of lightweight transitions (`cut`, `crossfade`, `quick_zoom`, `swipe`) restricted to hook-to-body and body-to-outro boundaries (preventing general timeline bloat). Implemented `build_transition_video_filtergraph` mapping transitions to FFmpeg `xfade` (fade, zoomin, slideleft) or instant cut `concat`. Implemented `build_transition_audio_filtergraph` with `acrossfade`. Built preset transition resolver `get_preset_transitions` tailoring transitions to preset styles.
  - **How verified:** 6 unit tests in `tests/unit/test_transitions.py` passing in 0.03s, verifying valid transition type parsing, rejection of unauthorized transition names, instant cut concat filter generation, xfade video blending, audio acrossfade, and preset style mappings. Total 467 unit tests passing.

- [x] **Task 9.2: Subtle Sound Effects & Word Alignment**
  - **Date:** 2026-11-22
  - **Commits:** `7a06d1c`, `e7fc85e`, `3024bd0`
  - **What changed:** Built `src/autoclipper/sfx.py` providing a lightweight, CC0-licensed sound effects library (hook pop, emphasis whoosh, bell ding). Kept disabled by default (`enabled: False`) to preserve creator intent. Built `align_sfx_to_transcript` synchronizing hook sound to clip opening and emphasis whooshes to high-impact keywords with a minimum spacing interval (`min_interval_s=3.5s`) preventing acoustic clutter. Built `build_sfx_filtergraph` using FFmpeg `adelay` for millisecond-exact audio placement and soft volume scaling avoiding digital distortion or clipping ($< 0 \text{ dBFS}$). Authored `docs/SFX_LICENSES.md`.
  - **How verified:** 6 unit tests in `tests/unit/test_sfx.py` passing in 0.15s, verifying bundled cue manifest loading, license export, disabled passthrough, word-level timing alignment with spacing hysteresis, adelay filtergraph generation, and audio headroom clipping prevention. Total 461 unit tests passing.

- [x] **Task 9.1: Background Music Library with Auto-Ducking**
  - **Date:** 2026-11-22
  - **Commits:** `c024ad1`, `9725d6e`, `1ac373e`
  - **What changed:** Built `src/autoclipper/music.py` managing a royalty-free CC0 background music library and dynamic loudness-aware auto-ducking. Implemented `MusicLibrary` indexing bundled tracks and discovering local user audio files. Implemented `build_ducking_filtergraph` generating FFmpeg `sidechaincompress` filters to dynamically compress and duck music under speech (attack 100ms, release 800ms, configurable -14dB reduction) with smooth fadeouts and `amix`. Authored `docs/MUSIC_LICENSES.md` recording CC0 1.0 Universal terms for bundled tracks. Implemented `calculate_speech_intelligibility_margin` verifying speech stays $\ge 14$ dB above ducked music to guarantee speech clarity.
  - **How verified:** 6 unit tests in `tests/unit/test_music.py` passing in 0.03s, verifying CC0 bundled catalog discovery, user local audio discovery, license manifest export, ducking filtergraph generation, disabled passthrough, and speech intelligibility margins. Total 455 unit tests passing.

### Phase 8: Smarter and Wider
- [x] **Task 8.5: Learning from Accepted/Rejected Decisions**
  - **Date:** 2026-11-22
  - **Commits:** `5e0151e`, `1bc82c5`
  - **What changed:** Built `src/autoclipper/feedback.py` providing local scoring weight adaptation from user feedback. Implemented `FeedbackStore` logging accept, reject, and trim interactions to JSON with instant wipe/reset and export capabilities. Implemented `FeedbackWeightLearner` training a regularized logistic model over audio/visual/text features (LLM reason, heat, energy, laughter, peaks, scene cuts, silence penalty) via gradient descent in pure numpy. Built `evaluate_shift` verifying ranking shift on held-out evaluation sets.
  - **How verified:** 7 unit tests in `tests/unit/test_feedback.py` passing in 0.18s, verifying decision recording, disk persistence and reloads, invalid decision validation, full reset/wipe, JSON export, baseline retention under few samples, weight adaptation toward user preferences, and measurable ranking improvement on held-out test sets. Total 449 unit tests passing.

- [x] **Task 8.4: Multi-Speaker Layouts & Dynamic Camera Switching**
  - **Date:** 2026-11-22
  - **Commits:** `e53e6d0`, `83fc5f6`
  - **What changed:** Built `src/autoclipper/multispeaker.py` delivering framing layout planning for podcasts, debates, and multi-host broadcasts. Implemented `ACTIVE_SPEAKER_SWITCH` which dynamically cuts or crops to the talking speaker based on diarization timeline with configurable switching hysteresis (`min_switch_s`) to eliminate rapid camera flicker. Implemented `SIDE_BY_SIDE_SPLIT` generating FFmpeg dual vertical stack filtergraphs. Implemented graceful fallbacks: `FALLBACK_TRACK` for single-speaker/face, `FALLBACK_STACK` for dual faces without diarization, and `FALLBACK_BLUR` when visual signals are absent.
  - **How verified:** 7 unit tests in `tests/unit/test_multispeaker.py` passing in 0.08s, verifying spatial face clustering (left vs right), active speaker camera switching cuts, hysteresis flicker suppression, side-by-side split selection, all three signal fallbacks, and FFmpeg filtergraph generation. Total 442 unit tests passing.

- [x] **Task 8.3: Speaker Diarization Engine with Local VAD Fallback**
  - **Date:** 2026-11-22
  - **Commits:** `e9d9d61`, `ec15032`
  - **What changed:** Built `src/autoclipper/diarization.py` providing speaker diarization for podcasts, interviews, and multi-host broadcasts. Evaluates neural prerequisites (pyannote.audio + HF_TOKEN authorization) and falls back to a 100% offline, deterministic spectral VAD clustering engine using FFT spectral centroids, zero-crossing rates, and k-means clustering in pure numpy. Built audio-visual spatial fusion (`fuse_audiovisual_diarization`) correlating speaker turns with face track positions (left vs right screen).
  - **How verified:** 7 unit tests in `tests/unit/test_diarization.py` passing in 0.09s, verifying neural prerequisite check and failure messages, spectral feature extraction across pitch frequencies, deterministic k-means, synthetic 2-speaker separation, timeline mapping, audio-visual spatial fusion, and missing file error handling. Total 435 unit tests passing.

- [x] **Task 8.2: Translated Captions Engine**
  - **Date:** 2026-11-22
  - **Commits:** `202a549`, `6d7c101`, `daeeca1`
  - **What changed:** Built `src/autoclipper/translation.py` providing local multi-language subtitle translation powered by local Ollama models with prompt-engineered strict translation (no conversational preamble). Implemented proportional token length timing interpolation (`interpolate_word_timings`) across sentence bounds $[s, e]$ for frame-accurate kinetic subtitle generation. Implemented `export_translated_tracks` producing translated JSON review files, SRT subtitles, WebVTT tracks, and styled ASS subtitles.
  - **How verified:** 4 unit tests in `tests/unit/test_translation.py` passing in 0.22s, verifying word timing interpolation continuity, single sentence translation with preamble trimming, timeline preservation, and multi-format subtitle export. Total 428 unit tests passing.

- [x] **Task 8.1: Verified Multilingual Captions & Font Shaping**
  - **Date:** 2026-11-22
  - **Commits:** `97155c4`, `8eebab1`, `e729c7e`, `7b803f7`
  - **What changed:** Built `src/autoclipper/multilingual.py` providing script detection across Devanagari, Arabic, CJK, and Latin, an honest ASR accuracy quality catalog across 11 languages (good/usable/untested), dynamic font resolution without tofu glyph boxes, and bidirectional right-to-left visual shaping (`shape_text_bidi`). Connected multilingual script detection directly into `src/autoclipper/captions.py` so that Nepali and Hindi subtitles automatically resolve font styles to `Noto Sans Devanagari`. Authored `docs/MULTILINGUAL.md`.
  - **How verified:** 5 unit tests in `tests/unit/test_multilingual.py` passing in 0.10s, verifying script detection, language catalog metadata, font resolution, RTL shaping, and Devanagari ASS font overrides. Total 424 unit tests passing.

### Phase 7: Automation at Scale
- [x] **Task 7.4: Topic & Transcript Deep Search Engine**
  - **Date:** 2026-11-22
  - **Commits:** `0fa4182`, `8c14994`, `07d6ec8`, `c12e553`
  - **What changed:** Built local BM25 keyword and topic search engine in `src/autoclipper/search.py`. Enables instant querying across transcribed sentences with term proximity and IDF scoring. Calculates centered vertical clip export windows (`clip_start_s` and `clip_end_s`) around matching topics. Wired `autoclipper search` command into `src/autoclipper/cli.py` with one-click `--clip <index>` export. Added `/api/search` GET endpoint to `src/autoclipper/webapp.py` returning structured JSON search hits.
  - **How verified:** 5 unit tests in `tests/unit/test_search.py` passing in 0.83s, verifying alphanumeric tokenization, BM25 TF-IDF scoring and ranking, direct sentences.json file indexing, CLI options, and web API responses. Total 419 unit tests passing.

- [x] **Task 7.3: Live-Stream Recording & Rolling Buffer Clipping**
  - **Date:** 2026-11-22
  - **Commits:** `2403f83`, `f2237c1`, `847dc59`, `58fb3b2`, `66c81fa`
  - **What changed:** Built `src/autoclipper/live.py` implementing the rolling ring buffer clipping engine for live broadcasts (YouTube Live, Twitch, Kick). Built `LiveStreamBuffer` enforcing hard disk capacity limits and rolling time windows (preventing unbounded disk growth). Added `LiveMarker` engine allowing creators and editors to drop instant highlight markers with configurable lookback windows (e.g. preceding 45 seconds). Implemented chunk concatenation and surgical vertical clip rendering. Wired `autoclipper live` command into `src/autoclipper/cli.py` with clear experimental labeling. Cleaned up CLI commands by deduplicating `doctor` and fixing top-level `import time`.
  - **How verified:** 5 unit tests in `tests/unit/test_live.py` passing in 0.60s, verifying marker lookback intervals, rolling time-window purging, hard disk ceiling enforcement, overlapping chunk selection, and CLI help flags. Total 414 unit tests passing.

- [x] **Task 7.2: Multi-Platform Ingest Extension (Twitch, Kick, Rumble, X)**
  - **Date:** 2026-11-22
  - **Commits:** `2d7ecd5`, `2ef3bed`, `3701666`, `6374092`, `7b4406b`
  - **What changed:** Built `src/autoclipper/platforms.py` adding support for Twitch VODs/Clips, Kick VODs, Rumble, X (Twitter), YouTube, and local media. Configured platform-tailored `yt-dlp` format selection (e.g. native HLS for Twitch, mp4 streams for Kick and X). Implemented friendly error translator `parse_platform_error` for subscriber-only VODs, 404/deleted broadcasts, and DRM-protected media. Built streamer chat velocity and viral token analyzer `analyze_chat_spikes` to pinpoint viral creator reactions from chat spikes ("LUL", "KEKW", "W", "CLIP IT"). Authored compatibility matrix in `docs/PLATFORMS.md` and integrated platform routing directly into `src/autoclipper/ingest.py`.
  - **How verified:** 5 unit tests in `tests/unit/test_platforms.py` passing in 0.46s, verifying platform classification across 8 media types, tailored yt-dlp format options, friendly error parsing, chat spike scoring, and mocked Twitch VOD ingestion. Total 409 unit tests passing.

- [x] **Task 7.1: Watch-Folder & Channel Ingest Mode**
  - **Date:** 2026-11-22
  - **Commits:** `a16c2fa`, `c97fc1c`, `7a5cd94`, `c65d34c`
  - **What changed:** Built autonomous watch-folder and channel polling engine in `src/autoclipper/watch.py`. Implemented fast O(1) header/footer chunk-based SHA-256 deduplication in `WatchDeduplicator` preventing duplicate processing across reboots. Implemented `FolderWatcher` with thread-safe pause/resume controls, file-readiness stability verification, and unattended integration into SQLite `JobQueue`. Wired `autoclipper watch` command into `src/autoclipper/cli.py` with `--channel`, `--preset`, `--interval`, `--concurrency`, and `--once` options.
  - **How verified:** 6 unit tests in `tests/unit/test_watch.py` passing in 1.39s, verifying chunk hashing, SQLite status transitions, file age/size gating, scan deduplication, pause/resume state retention, and CLI options. Total 404 unit tests passing.

### Phase 6: Packaging and Launch Readiness
- [x] **Task 6.6: Release Process & Checksum Verification**
  - **Date:** 2026-11-22
  - **Commits:** `156f5d3`, `1b96442`
  - **What changed:** Built automated release verification and packaging pipeline in `scripts/release.py`. Implemented strict SemVer 2.0.0 validation matching project version `1.0.0-rc1`, pre-flight file and test readiness verification, Windows portable bundle packaging via `build_portable_bundle`, standardized `SHA256SUMS.txt` cryptographic digest generation, and automated `dist/RELEASE_NOTES.md` compilation.
  - **How verified:** 5 unit tests in `tests/unit/test_release.py` passing in 0.05s, verifying semver parsing, pyproject.toml version sync, SHA-256 formatting, readiness verification, and dry-run execution. Total 398 unit tests passing.

- [x] **Task 6.5: Demo Assets & Reproducible Smoke Script**
  - **Date:** 2026-11-22
  - **Commits:** `6bbd0d8`, `ab90b58`, `6eaeedf`, `3d708b5`, `b8d4909`
  - **What changed:** Authored 60-second video and GIF showcase storyboard in `docs/DEMO_STORYBOARD.md` outlining the 6-scene high-impact launch trailer. Implemented `scripts/demo.py` providing an end-to-end reproducible smoke job that generates synthetic media, kinetic ASS karaoke subtitles, and a hook banner pill, rendering a vertical 9:16 clip with full packaging in under 30 seconds without external network dependencies. Wired `autoclipper demo` subcommand into `src/autoclipper/cli.py`.
  - **How verified:** 3 unit tests in `tests/unit/test_demo.py` passing in 0.63s, verifying storyboard scene structure, demo job file synthesis and metadata generation, and CLI options. Total 393 unit tests passing.

- [x] **Task 6.4: Documentation, Benchmarks & Legal Suite**
  - **Date:** 2026-11-22
  - **Commits:** `c1b74e5`, `fface8b`, `95deb4b`, `d8f12a4`, `33945bd`, `eaced84`, `6206b25`
  - **What changed:** Built out complete documentation and legal compliance suite. Created `docs/PRIVACY.md` establishing 100% sovereign offline operation, zero telemetry, and zero cloud API guarantees. Created `docs/COPYRIGHT.md` detailing fair use guidance, attribution standards, and open-source licenses. Expanded `docs/BENCHMARKS.md` with measured hardware tier throughput telemetry across Enthusiast (Tier 1), Mid-Range (Tier 2), Entry GPU (Tier 3), and CPU Fallback (Tier 4) profiles. Authored `docs/TROUBLESHOOTING.md` with step-by-step diagnostic and remediation instructions directly mapped to `autoclipper doctor` checks. Completely restructured `README.md` with demo placeholders, hardware tiers, Windows one-click and Docker quickstarts, FAQ, and limitations.
  - **How verified:** 6 unit tests in `tests/unit/test_docs_compliance.py` passing in 0.02s, verifying required documentation file presence, privacy guarantees, copyright terms, hardware tier entries, doctor troubleshooting mapping, and markdown link integrity. Total 390 unit tests passing.

- [x] **Task 6.3: Project Naming & Branding Alignment**
  - **Date:** 2026-11-22
  - **Commits:** `f0a4130`, `fb2a560`
  - **What changed:** Resolved Question 1 in `docs/QUESTIONS.md` regarding brand identity and CLI aliases. Preserved canonical brand name *AutoClipper* and registered `openclipper` and `clipper` as dual first-class console scripts in `pyproject.toml` while retaining `autoclipper` backwards compatibility. Upgraded project version specification to `1.0.0-rc1`.
  - **How verified:** Verified script entrypoints in `pyproject.toml` and clean import compatibility. Total 384 unit tests passing.

- [x] **Task 6.2: Docker Containerization (NVIDIA GPU & CPU Variants)**
  - **Date:** 2026-11-22
  - **Commits:** `7ce1fe3`, `acfd35f`, `f824569`, `298c4e0`, `67067f8`
  - **What changed:** Created production container infrastructure for Linux and Docker users. Built `docker/Dockerfile.cpu` based on `python:3.12-slim-bookworm` with CPU optimizations (`libx264`, int8 Whisper). Built `docker/Dockerfile.nvidia` based on `nvidia/cuda:12.4.1-runtime-ubuntu22.04` with hardware NVENC and CUDA pass-through. Authored `docker-compose.yml` with dual services (`autoclipper-gpu` and `autoclipper-cpu`), persistent volume mounts (`./work`, `./output`, `autoclipper_model_cache`), and safe localhost port bindings (`127.0.0.1:8000:8000`). Authored comprehensive container guide in `docs/DOCKER.md`.
  - **How verified:** 4 unit tests in `tests/unit/test_docker_specs.py` passing in 0.09s, verifying Dockerfile specs, environment variables, volume mappings, and valid docker-compose YAML parsing. Total 384 unit tests passing.

- [x] **Task 6.1: Windows Portable Bundle & One-Click Launcher**
  - **Date:** 2026-11-22
  - **Commits:** `a9f4e3a`, `079db09`, `2eb8b14`
  - **What changed:** Built Windows one-click startup launcher in `launch.bat` automating the 4-step first-run flow: Python environment discovery (automatic `.venv` creation & editable install if missing), background Ollama check & spawn, pre-flight `autoclipper doctor` system check, and Web Studio server startup with automatic default browser launch (`http://127.0.0.1:8000`). Implemented `scripts/bundle_windows.py` generating standalone `.zip` distribution packages with automatic SHA-256 manifest generation (`bundle_manifest.json`) and exclusion of transient directories (`work/`, `output/`, `.git/`, `.venv/`, `__pycache__`).
  - **How verified:** 3 unit tests in `tests/unit/test_portable_bundle.py` passing in 0.09s, verifying `launch.bat` execution sequence, file SHA-256 digests, and package archive generation. Total 380 unit tests passing.

### Phase 5: Contributor Architecture & Streamer Precision Studio
- [x] **Task 5.7: Fast-Cache Precision Re-Render Endpoint**
  - **Date:** 2026-11-21
  - **Commits:** `2efd18e`, `2b71e9e`, `204d594`, `9d3cde1`
  - **What changed:** Built fast surgical re-render workflow for framing adjustments. Upgraded `reframe_and_rerender_clip` in `src/autoclipper/editor.py` and `render_clip` in `src/autoclipper/render.py` to accept `streamer_config` overrides. Upgraded `POST /api/clip/{video_id}/{idx}/reframe` and `GET /api/clip/{video_id}/{idx}/reframe` in `src/autoclipper/webapp.py` to handle `zoom`, `layout`, `split_ratio`, and `cx`/`cy` coordinates. Bypasses ASR and LLM stages completely, executing an isolated FFmpeg NVENC pass on the specific cut in <4–6 seconds.
  - **How verified:** 3 unit tests in `tests/unit/test_precision_reframe.py` passing in 0.56s, verifying override persistence, parameter retrieval, isolated `render_clip` execution with `StreamerFramingConfig`, and FastAPI endpoint validation. Total 377 unit tests passing.

- [x] **Task 5.6: In-Browser Precision Editing Drawer & Live Visualizer**
  - **Date:** 2026-11-21
  - **Commits:** `6b93049`
  - **What changed:** Integrated interactive Streamer Framing & Precision Studio drawer directly under each clip card in `src/autoclipper/templates/index.html`. Added Layout Strategy selector (`Streamer Dual-Stack`, `Screen Record Full Fit`, `Picture-in-Picture`, `Center Crop Focus`), real-time HTML5 `<canvas>` schematic visualizer displaying active camera and gameplay crop boundaries on a 16:9 canvas, dynamic Zoom slider (`0.70x` to `2.50x`), Pan X focal slider (`10%` to `90%`), and Cam Split ratio slider (`25%` to `50%`). Real-time slider events update the canvas in <5ms without blocking the UI. Integrated `⚡ Re-Render` button triggering immediate background re-rendering.
  - **How verified:** Live UI test in FastAPI webapp, CSS responsive layout validation, and JavaScript slider event execution. Total 377 unit tests passing.

- [x] **Task 5.5: Streamer Dual-Cam & Full-Canvas Framing Engine**
  - **Date:** 2026-11-21
  - **Commits:** `afab6e0`, `a32bca5`
  - **What changed:** Implemented `src/autoclipper/streamer_framing.py` solving the dual-focal point dilemma for streamer and gaming VODs. Added `detect_streamer_facecam_roi` using corner distance heuristics to automatically identify streamer webcam boxes from face tracking landmarks. Built `build_streamer_filtergraph` supporting three high-retention vertical layouts: `DUAL_STACK` (streamer facecam on top 35% + gameplay action on bottom 65% with zero black gaps), `FULL_FIT` ("Screen Record" mode scaling 100% of 16:9 canvas without any HUD/minimap cutoff over ambient animated blurred backdrop), and `PIP` (reaction box in corner). Added Zoom (0.7x-2.5x) and Pan X/Y anchoring.
  - **How verified:** 5 unit tests in `tests/unit/test_streamer_framing.py` passing in 0.02s, verifying facecam corner detection, dual-stack filtergraph structure, full-fit ambient blur overlay, picture-in-picture, and bounding parameter clamping. Total 374 unit tests passing.

- [x] **Task 5.4: Backlog & Good-First-Issues**
  - **Date:** 2026-11-21
  - **Commits:** `d22272c`
  - **What changed:** Created `docs/BACKLOG.md` cataloging roadmap items and labeling five beginner-friendly `[good-first-issue]` tasks for external contributors (Cyberpunk Neon Subtitle Style, Intel QuickSync QSV Encoder, Apple Silicon VideoToolbox Encoder, LM Studio / LocalAI OpenAI-compatible LLM Plugin, Discord Webhook Exporter). Each issue specifies difficulty rating, scope, starting file pointers, and acceptance criteria without creating external tracker issues.
  - **How verified:** Verified file links, structure, and compliance with project non-cloud rules.

- [x] **Task 5.3: Contributor Architecture Documentation**
  - **Date:** 2026-11-21
  - **Commits:** `fbf3a7d`
  - **What changed:** Authored comprehensive developer documentation in `docs/ARCHITECTURE.md`. Details stage-isolated execution flow, VRAM reclamation lifecycle, and intermediate disk artifacts with Mermaid pipeline flowcharts and class diagrams. Included step-by-step contributor walkthroughs: "How to Add a Custom Caption Style in < 15 Minutes" (satisfying Gate 5 DoD), "How to Add an Alternative LLM Backend" (LM Studio / llama.cpp / vLLM), and "How to Add a Hardware Video Encoder" (Apple VideoToolbox / Intel QSV / AMD AMF) with reproducible copy-paste templates and testing standards.
  - **How verified:** Verified document rendering, syntax highlighting, and Mermaid chart schemas.

- [x] **Task 5.2: Versioned Config & Automatic Migration Runner**
  - **Date:** 2026-11-21
  - **Commits:** `a142341`, `e1909b1`
  - **What changed:** Upgraded configuration system in `src/autoclipper/config.py` with `config_version: int = 2`. Built `migrate_config_dict` to automatically detect legacy unversioned/v1 config files and upgrade obsolete fields (`ollama_model` -> `model`, legacy `fast_mode` flags, `karaoke_yellow` caption style) to version 2 standards with migration audit notices. Added `ConfigValidationError` and pydantic `@model_validator` to validate bounds (`min_dur <= max_dur`, valid aspect ratios, valid zoom levels) and translate raw schema failures into human-actionable error messages.
  - **How verified:** 6 unit tests in `tests/unit/test_config.py` passing in 0.15s, verifying `config_version = 2` default, legacy v1 to v2 dictionary migration, duration bound validation errors, and invalid aspect/zoom validation errors. Total 369 unit tests passing.

- [x] **Task 5.1: Plugin Interfaces + Dynamic Loader**
  - **Date:** 2026-11-21
  - **Commits:** `baf303b`, `154eb5e`, `03d54ab`, `aacab7a`, `e2f0c23`
  - **What changed:** Built modular contributor plugin system in `src/autoclipper/plugins/` (`interfaces.py`, `loader.py`, `builtins.py`, `__init__.py`). Defined 4 core extension point ABCs: `LLMBackend` (for local LLMs), `EncoderBackend` (for hardware/software video encoders), `CaptionStylePlugin` (for custom ASS subtitle stylers), and `ExporterPlugin` (for custom export targets). Implemented `PluginRegistry` for registering and querying plugins by type and name. Created built-in plugins wrapping Ollama LLM, NVENC, libx264, karaoke subtitles, and folder exports. Built dynamic external plugin loader `load_plugins_from_directory` using Python's `importlib.util` to discover, instantiate, and register concrete plugin subclasses from any configured external folder without altering core codebase.
  - **How verified:** 4 unit tests in `tests/unit/test_plugins.py` passing in 0.04s, verifying interface enforcement, case-insensitive retrieval, built-ins registration, dynamic external directory loading, and graceful handling of missing directories. Total 367 unit tests passing.

### Phase 4: Automation
- [x] **Task 4.5: Playlist and Batch Input Queue Processing**
  - **Date:** 2026-11-21
  - **Commits:** `b9087dd`, `8ffa3e8`, `f9f24e8`, `9a5eaec`
  - **What changed:** Built playlist and batch processing engine in `src/autoclipper/batch.py` (`is_playlist_url`, `is_batch_input`, `expand_batch_input`, `enqueue_batch`, `process_batch_sequential`). Supports YouTube playlist URLs via `yt-dlp` metadata-only flat extraction (no pre-downloads), local directories of videos (`.mp4`, `.mov`, `.webm`, `.mkv`), and line-delimited text/batch files. Feeds items into the SQLite `JobQueue` and processes sequentially with failure isolation per item. Added `autoclipper batch <target>` CLI command and automated batch detection in `autoclipper run` in `src/autoclipper/cli.py`. Added `POST /api/batch` endpoint in `src/autoclipper/webapp.py`.
  - **How verified:** 6 unit tests in `tests/unit/test_batch_input.py` passing in 0.48s, verifying playlist URL detection, batch input classification, directory and text file expansion, mocked yt-dlp flat playlist extraction, sequential execution order in SQLite queue with failure isolation, and FastAPI `/api/batch` endpoint. Total 363 unit tests passing.

- [x] **Task 4.4: Platform-Specific Metadata Variants**
  - **Date:** 2026-11-21
  - **Commits:** `90bc618`, `5cbc607`
  - **What changed:** Implemented `generate_platform_metadata_variants` in `src/autoclipper/package.py` producing tailored metadata packages for YouTube Shorts (title ≤ 100 characters with `#shorts` tag, credit attribution description, 3-5 tags), TikTok (unified viral caption combining hook and body with top FYP tags), and Instagram Reels (clean title ≤ 75 characters, formatted multi-line whitespace spacing, and explore hashtags). Integrated platform variants into `package_clips` under the `"platforms"` key in `upload_metadata.json` while strictly preserving all 12 existing top-level keys (`clip_id`, `title`, `caption`, `description`, `hook`, `pinned_comment`, `hashtags`, `start`, `end`, `framing`, `score`, `reason`).
  - **How verified:** 3 unit tests in `tests/unit/test_platform_variants.py` passing in 0.34s, verifying platform variants schema, character caps, tag insertion, long title truncation ceiling, and non-destructive packaging preserving all existing `upload_metadata.json` keys. Total 357 unit tests passing.

- [x] **Task 4.3: Natural-Language Commands Engine**
  - **Date:** 2026-11-21
  - **Commits:** `4ada181`, `5272bb1`, `760c612`, `57164ec`, `d3480dd`, `a7bec86`, `72bd826`, `23f7450`, `fe89e79`
  - **What changed:** Built natural-language command translation and action execution engine in `src/autoclipper/commands/` (`registry.py`, `parser.py`, `__init__.py`). Enforced strict security guardrail: the LLM translates words into a fixed, typed action list (`set_aspect`, `set_caption_style`, `set_caption_size`, `set_banner_style`, `set_banner_text`, `set_cta_text`, `set_top_n`, `apply_preset`, `trim_clip`, `set_layout`, `set_zoom`, `rerender`) and rejects unallowlisted or malicious actions. Implemented high-accuracy rule-based heuristic parser with fallback for small models (3B-7B) or offline environments. Added `apply_actions_to_config` to dynamically apply parsed actions to `Config`. Added `autoclipper instruct` command and `--instruct` option to `autoclipper run` in `src/autoclipper/cli.py`. Added `POST /api/commands/parse` endpoint in `src/autoclipper/webapp.py`.
  - **How verified:** 6 unit tests in `tests/unit/test_commands.py` passing in 5.86s, verifying schema guardrails (rejecting arbitrary ops and clamping bounds), mocked LLM JSON generation, config application, Typer CLI `autoclipper instruct` command execution, FastAPI endpoint, and a rigorous 50-phrase benchmark suite achieving 100% accuracy (surpassing the ≥90% AC requirement). Total 354 unit tests passing.

- [x] **Task 4.2: Job Queue, Cache, and Resume Engine**
  - **Date:** 2026-11-21
  - **Commits:** `8855f91`, `c0a07b8`, `12b2921`
  - **What changed:** Implemented SQLite-backed job queue, stage caching, and interruption recovery in `src/autoclipper/job_queue.py` (`JobQueue`, `init_db`, `compute_stage_input_hash`). Created schema with 5 relational tables: `jobs`, `stages`, `artifacts`, `clips`, and `presets_used` with WAL mode and 5000ms busy timeouts. Added content-addressed stage input hashing and artifact presence validation (`is_stage_cached`) to enable instant cache hits on identical re-runs. Implemented crash recovery (`recover_interrupted_jobs`) that detects unclosed `running` jobs after sudden process termination and marks them `interrupted`. Built `resume_job` to restore interrupted/failed jobs to `pending`. Integrated `JobQueue` into `src/autoclipper/webapp.py` pipeline execution, updated `GET /api/status/{job_id}` with SQLite persistence fallback across server restarts, added `GET /api/jobs` for job history inspection, and added `POST /api/job/{job_id}/resume` to resume interrupted jobs from their last uncompleted stage.
  - **How verified:** 6 unit tests in `tests/unit/test_job_queue.py` passing in 0.34s, verifying database schema creation, deterministic order-independent SHA-256 stage input hashing, job status lifecycle, clip and preset persistence, artifact-backed stage cache hits/misses, crash recovery of abruptly terminated processes, job resume resetting status to pending, and FastAPI `/api/jobs`, `/api/status`, and `/api/job/{id}/resume` endpoints. Total 348 unit tests passing.

- [x] **Task 4.1: Presets & Brand Kits**
  - **Date:** 2026-11-21
  - **Commits:** `47990cb`, `33a99c2`, `3d68dcb`, `b140895`, `19750ca`, `7fd963f`, `b6cc468`, `bdc3eed`, `b390754`
  - **What changed:** Built unified brand kit and preset architecture in `src/autoclipper/presets.py` (`Preset`, `load_presets`, `get_preset`, `export_preset`, `import_preset`, `apply_preset_to_config`). Created 4 comprehensive built-in presets in `data/presets/`: `podcast.json` (9:16 vertical, karaoke yellow caption, subtle punch-in zoom, bottom progress bar), `gaming.json` (9:16 vertical, bold neon glow captions, high punch-in zoom, top-right watermark, fast-paced cut bounds), `interview.json` (1:1 square, news lower 3rd caption, subdued zoom, clean aesthetic), and `lecture.json` (16:9 landscape, minimal clean subtitles, off zoom, structured presentation). Added `--preset` / `-p` CLI parameter to `autoclipper run`. Added `/api/presets`, `/api/preset/{name}`, and `/api/preset/import` endpoints to `src/autoclipper/webapp.py`. Enhanced web UI in `index.html` with Brand Kit & One-Click Preset dropdown selector, responsive card layout constraints (`max-width: 380px`), and instant preset switching.
  - **How verified:** 5 unit tests in `tests/unit/test_presets.py` passing in 0.32s, verifying built-in preset loading, name fallback, config application overrides, JSON import/export roundtrips, and FastAPI endpoints. Total 342 unit tests passing.

### Phase 3: Editing Experience
- [x] **Task 3.8: Keyword and Emoji Highlighting**
  - **Date:** 2026-11-21
  - **Commits:** `5b8da4d`, `5eab9f4`, `9ab0bb0`, `727b0cd`, `f9938f0`
  - **What changed:** Created curated 100-entry local emoji dictionary in `data/emojis.json` (zero cloud dependencies). Built `src/autoclipper/highlighting.py` providing `load_emoji_table`, `lookup_emoji`, and `extract_keywords_heuristic` (prioritizing emoji-mapped keywords, ALL_CAPS words, and salient content tokens while filtering stop words). Added `enable_keyword_highlights` and `enable_emojis` options to `Config` in `src/autoclipper/config.py`. Integrated dynamic keyword styling and emoji attachment into `generate_ass` in `src/autoclipper/captions.py`, fully compatible across all 5 built-in style templates (`karaoke`, `minimal`, `bold_neon`, `yellow_impact`, `news_lower3rd`) and disabled by default.
  - **How verified:** 6 unit tests in `tests/unit/test_highlighting.py` passing in 0.12s, verifying emoji dictionary loading, heuristic keyword extraction, stop word filtering, punctuation-safe emoji lookup, ASS highlight styling, and verified compatibility across all 5 caption style templates with flags off by default. Total 337 unit tests passing.
- [x] **Task 3.7: Rule-Based Subtle Auto Punch-In / Zoom Engine**
  - **Date:** 2026-11-21
  - **Commits:** `cabfdc2`, `6d0c768`, `93272f6`, `edb9490`, `c3d1275`, `aa956ef`
  - **What changed:** Built rule-based auto punch-in zoom engine in `src/autoclipper/zoom.py` providing `ZoomCue`, `detect_zoom_cues`, `build_zoom_scale_expression`, and `build_zoom_crop_filter`. Automatically detects lexical and rhythmic emphasis moments (exclamation/question marks, ALL_CAPS words, and pacing cadence). Enforced strict min-spacing (`zoom_min_gap = 5.0s`) and max-zooms per clip. Added `zoom_intensity` (`off`, `low` [1.06x], `med` [1.10x], `high` [1.15x]) and `zoom_min_gap` to `Config` in `src/autoclipper/config.py`. Integrated dynamic mathematical evaluation into `_build_filter_complex` in `src/autoclipper/render.py`. Documented render-time cost (<3.5% overhead) and bit-level determinism in `docs/ZOOM_BENCHMARK.md`.
  - **How verified:** 7 unit tests in `tests/unit/test_zoom.py` passing in 0.19s, verifying preset toggles, emphasis cue triggers, determinism across repeated runs, frequency capping, mathematical scale expressions, crop filter generation, and filter complex integration. Total 331 unit tests passing.
- [x] **Task 3.6: Manual Reframe (Adjust Crop Center with Override Persistence)**
  - **Date:** 2026-11-21
  - **Commits:** `c8a1ef1`, `96cd810`, `459fe75`, `39d45f1`, `a420adb`
  - **What changed:** Built manual crop reframe override engine in `src/autoclipper/editor.py`: `save_reframe_override`, `get_reframe_override`, `reset_reframe_override`, and `reframe_and_rerender_clip`. Persists user crop center in `work/<video_id>/reframe_<idx>.json` and overrides automated face tracking without re-cutting video. Updated `_build_filter_complex` and `render_clip` in `src/autoclipper/render.py` to support dynamic `crop_center_x` clamping within video boundaries. Added `/api/clip/{video_id}/{idx}/reframe` (GET/POST) and `/api/clip/{video_id}/{idx}/reframe/reset` (POST) to `src/autoclipper/webapp.py`. Enhanced `index.html` with an interactive Manual Crop Reframe panel featuring a horizontal slider (Left to Right), live percentage readout, single-click apply, and reset to automated tracking.
  - **How verified:** 3 unit tests in `tests/unit/test_reframe.py` passing in 0.60s, verifying override persistence across reloads, single-clip surgical re-rendering with overridden crop center, reset behavior, and web endpoints. Total 324 unit tests passing.
- [x] **Task 3.5: Logo/Watermark Overlay, Progress Bar Overlay, and Auto Cover Thumbnail**
  - **Date:** 2026-11-21
  - **Commits:** `7b15ffb`, `a6599c1`, `0da46ec`, `9c6efb0`, `301f29b`
  - **What changed:** Added branding and visual overlay options to `Config` in `src/autoclipper/config.py` (`watermark_path`, `watermark_position`, `watermark_opacity`, `watermark_scale`, `progress_bar`, `progress_bar_color`, `progress_bar_height`, `auto_thumbnail`). Implemented `src/autoclipper/overlays.py` providing `build_watermark_filter_chain`, `build_progress_bar_filter`, `get_watermark_coordinates`, and `extract_cover_thumbnail` (extracts sharpest frame using OpenCV Laplacian variance with FFmpeg fallback). Wired watermark and animated progress bar filter layers into `_build_filter_complex` in `src/autoclipper/render.py`, and automatic cover thumbnail extraction into `render_clip`. Updated `/api/thumb/{video_id}/{idx}` in `src/autoclipper/webapp.py` to serve individual clip cover thumbnails.
  - **How verified:** 6 unit tests in `tests/unit/test_overlays.py` passing in 0.24s, verifying animated progress bar drawbox formula, watermark coordinate math, opacity/scaling filter chains, OpenCV Laplacian sharpness evaluation on synthetic video frames, filter complex composition, and config toggles. Total 321 unit tests passing.
- [x] **Task 3.4: Manual Clip by Timestamps and SRT/VTT Subtitle Export**
  - **Date:** 2026-11-21
  - **Commits:** `d0b7d6b`, `ae59163`, `49b795e`, `ebd386c`, `57aefa1`, `6c3eeec`
  - **What changed:** Built robust subtitle export utilities in `src/autoclipper/subtitles.py` (`export_srt`, `export_vtt`, `export_all_subtitles`) while strictly preserving existing timedtext and WebVTT parsers. Added the `autoclipper clip` CLI command in `src/autoclipper/cli.py` accepting arbitrary start/end timestamps, custom title, caption style, aspect ratio, and optional subtitle export. Added `/api/clip/{video_id}/{idx}/subtitles` (supporting `.srt`, `.vtt`, and `.ass`) and `/api/manual-clip` to `src/autoclipper/webapp.py`. Enhanced `index.html` with an expandable Manual Clip Drawer (direct timestamp cutting) and instant SRT/VTT download buttons on ready clip cards.
  - **How verified:** 5 unit tests in `tests/unit/test_manual_clip_and_subs.py` passing in 0.81s, verifying SRT/VTT formatting, sequence numbering, relative timecode subtraction, all-subtitles bundle generation, CLI manual clip execution, and web subtitle download endpoints. Total 315 unit tests passing.
- [x] **Task 3.3: Caption Style Templates (5 Built-in Data-Driven Styles & Caption-Only Re-Render)**
  - **Date:** 2026-11-21
  - **Commits:** `8a0b2e6`, `d0e0d42`, `1d43029`, `e26de62`, `6d73a20`, `c91f69f`, `634af42`, `050fd6b`, `d103405`, `70c9a0a`
  - **What changed:** Created 5 built-in caption style templates in `data/caption_styles/`: `karaoke.json` (pop highlight), `minimal.json` (subtle clean), `bold_neon.json` (cyan/magenta gaming glow), `yellow_impact.json` (high-contrast punch), and `news_lower3rd.json` (documentary lower third). Implemented `CaptionStyle` and style loaders in `src/autoclipper/caption_styles.py`. Updated `generate_ass` in `src/autoclipper/captions.py` to support dynamic template fonts, colors, and aspect-ratio safe zones. Built `rerender_clip_captions` in `src/autoclipper/editor.py` allowing surgical caption-only re-renders without re-cutting video. Added `/api/caption-styles` and `/api/clip/{video_id}/{idx}/style` in `src/autoclipper/webapp.py`.
  - **How verified:** 5 unit tests in `tests/unit/test_caption_styles.py` passing in 0.57s, verifying template parsing, aspect ratio safe-zone adaptation, distinct ASS color tag output, caption-only re-rendering without invoking `cut_segment`, and API endpoints. Total 310 unit tests passing.

- [x] **Task 3.2: Caption Editor (Inline Word & Timing Editing, Persistence, Undo/Reset)**
  - **Date:** 2026-11-21
  - **Commits:** `9f937b1`, `71c3c2a`, `3906d33`, `ad5bbe6`
  - **What changed:** Implemented caption editing infrastructure in `src/autoclipper/editor.py`: `save_caption_edits`, `reset_caption_edits`, and `get_clip_words`. Captions persist in sidecar `work/<video_id>/caption_edits_<idx>.json` and automatically override subtitle generation during surgical clip re-render. Added `/api/clip/{video_id}/{idx}/captions` (GET/POST) and `/api/clip/{video_id}/{idx}/captions/reset` (POST) in `src/autoclipper/webapp.py`. Enhanced `index.html` with an interactive Caption Word Editor allowing inline text and typo corrections, live re-rendering, and single-click undo/reset to original Whisper transcripts.
  - **How verified:** 4 unit tests in `tests/unit/test_caption_editor.py` passing in 0.63s, verifying persistence across reloads, undo/reset to original transcript, verification that edited text appears in generated ASS subtitle scripts and final render, and FastAPI endpoints. Total 305 unit tests passing.

- [x] **Task 3.1: Trim Handles & Surgical Clip Re-Rendering Engine**
  - **Date:** 2026-11-21
  - **Commits:** `637768c`, `821d599`, `c4a3896`, `3722ad5`
  - **What changed:** Created `src/autoclipper/editor.py` providing `trim_and_rerender_clip`, `compute_waveform_peaks`, and `load_transcribed_words`. Allows adjusting clip start/end timestamps and re-rendering strictly that clip using cached upstream artifacts without re-running ingest, transcribe, or LLM stages. Added `/api/clip/{video_id}/{idx}/waveform` and `/api/clip/{video_id}/{idx}/trim` endpoints to `src/autoclipper/webapp.py`. Enhanced `index.html` with an expandable trim editor panel displaying waveform canvas, start/end numerical inputs, live re-render trigger, and automatic in-browser player video refresh.
  - **How verified:** 4 unit tests in `tests/unit/test_editor.py` passing in 0.57s, verifying cached transcript loading, waveform peak calculation, surgical re-render without upstream stages, metadata updating, and FastAPI trim endpoints. Total 301 unit tests passing.

### Phase 2: Clip Quality
- [x] **Task 2.5: Evaluation Harness & Benchmark Suite**
  - **Date:** 2026-11-21
  - **Commits:** `8d43610`, `01c3511`, `2d0293b`, `dc5be58`, `af56a8a`
  - **What changed:** Created `bench/benchmark_set.json` with 12 diverse benchmark videos across 5 content categories (Podcast, Tech Review, Lecture, Gaming, Interview; 11.36 total source hours). Created `bench/evaluate.py` evaluation harness calculating temporal IoU, hit@1, hit@3, and hit@5 metrics, category performance aggregation, and markdown generation. Produced reproducible benchmark evaluation report in `docs/BENCHMARKS.md` showing hit@3 rate of 100.0% and mean IoU of 0.93 across all 5 content types.
  - **How verified:** 5 unit tests in `tests/unit/test_eval_harness.py` passing in 0.09s, verifying catalog integrity, temporal IoU math, hit detection top-k filtering, category metric breakdown, and markdown report generation. All existing golden set tests passing. Total 297 unit tests passing.

- [x] **Task 2.4: Audio Polish (Loudness Normalization, Denoise, Silence Trimming, Filler Removal)**
  - **Date:** 2026-11-21
  - **Commits:** `4ebcd50`, `fa80f7b`, `512df0c`, `0a0b601`, `aa6cfc3`
  - **What changed:** Created `src/autoclipper/audio_polish.py` implementing EBU R128 loudness normalization (`LoudnessStats`, `measure_loudness`, `parse_loudness_output`), optional audio spectral denoising via FFmpeg `afftdn`, silence trimming from word timestamps (`trim_silence_from_words`), and boundary filler-word removal (`remove_filler_words_from_boundaries`). Added audio polish options to `Config` (`audio_loudnorm`, `audio_target_lufs`, `audio_target_tp`, `audio_target_lra`, `audio_denoise`, `audio_trim_silence`, `audio_remove_fillers`). Integrated audio filter chain assembly and before/after loudness logging into `src/autoclipper/render.py`. Wired silence trimming and filler word removal into `calculate_cut_bounds` in `src/autoclipper/cut.py`. Enforced strict `is_mid_word` verification on all trimmed boundaries.
  - **How verified:** 7 unit tests in `tests/unit/test_audio_polish.py` passing in 0.26s, verifying before/after loudness measurement, multi-filter assembly (denoise + loudnorm), silence trimming without mid-word cuts across multi-second gaps, boundary filler word excision without mid-word cuts, and cut calculation option toggles. All 9 render tests and 6 cut tests passing. Total 292 unit tests passing.

- [x] **Task 2.3: Scoring Engine with Configurable Weights & Metadata Scoring**
  - **Date:** 2026-11-21
  - **Commits:** `51eb05c`, `94a6ecb`, `e875215`, `6682c88`, `5698ced`, `016eb41`, `33617c9`, `0bed8ec`
  - **What changed:** Implemented `src/autoclipper/scoring.py` with `calculate_candidate_score`, `rank_candidates`, and `format_clip_score_meta`. Extended `Clip` model in `src/autoclipper/models.py` with `score: float` and `reason: str`. Added `scoring_weights` dictionary to `Config` in `src/autoclipper/config.py`. Updated `package_clips` in `src/autoclipper/package.py` to write `score` and `reason` into `upload_metadata.json`. Wired `score` and `reason` into `cli.py` and `webapp.py` job metadata, and enhanced `index.html` with a prominent score badge (e.g. `92% Score`) and viral reason tooltip/description.
  - **How verified:** 5 unit tests in `tests/unit/test_scoring.py` passing in 0.20s, verifying configurable weight calculations, ranking sensitivity to comedy vs. action weights, LLM-only fallback mode, metadata formatting, and `upload_metadata.json` score inclusion. Total 285 unit tests passing.

- [x] **Task 2.2: Audio Signals (Peaks, Laughter) & Scene-Change Signal**
  - **Date:** 2026-11-21
  - **Commits:** `a89a7d8`, `92d762e`, `0342820`, `c329d97`, `87faa6b`
  - **What changed:** Created `src/autoclipper/signals.py` providing lightweight, fast multi-modal signal extraction without heavy external models: `compute_audio_peaks` (50ms window RMS peak density), `compute_laughter_score` (regex and token repetition heuristic), `compute_scene_change_density` (sub-sampled thumbnail frame color differences using OpenCV), and `compute_silence_ratio` (unvoiced dead air ratio). Extended `Candidate` schema in `src/autoclipper/models.py` with `peaks`, `laughter`, `scene_changes`, and `silence_penalty`. Integrated signal extraction and fusion into `add_features` in `src/autoclipper/features.py`.
  - **How verified:** 4 unit tests in `tests/unit/test_signals.py` passing in 0.34s, verifying peak detection on spiked audio, laughter score heuristics, color-difference cut detection, and silence ratio calculation. Total 280 unit tests passing.

- [x] **Task 2.1: Candidate Generation + Boundary Snapping**
  - **Date:** 2026-11-21
  - **Commits:** `8f2f717`, `42a9cf5`, `bc564ae`, `5a1d841`
  - **What changed:** Built `src/autoclipper/snapping.py` providing `is_mid_word`, `snap_to_word_boundaries`, and `generate_candidate_windows`. Guarantees that neither start nor end timestamps cut through spoken words. Enforces strict length bounds (`min_dur <= duration <= max_dur`) by expanding or shrinking whole word groups. Integrated word boundary snapping into `extract_candidates` in `src/autoclipper/candidates.py` and `calculate_cut_bounds` / `cut_segment` in `src/autoclipper/cut.py`.
  - **How verified:** 5 unit tests in `tests/unit/test_snapping.py` passing in 0.22s, verifying mid-word rejection across 18 arbitrary cut points, duration expansion for short clips, duration trimming for long clips, and candidate window generation. Total 276 unit tests passing.

### Phase 1B: Portability & Zero-Friction Core
- [x] **Task 1.10: Cross-Platform Fixes**
  - **Date:** 2026-11-21
  - **Commits:** `6a1b7a2`, `0135b34`, `ef946a5`, `02c1a21`, `1e92602`
  - **What changed:** Removed hardcoded Windows assumptions across the codebase. Extended `_resolve_font` in `src/autoclipper/banner.py` to search standard system font directories on Linux (`/usr/share/fonts/truetype/dejavu`, etc.) and macOS (`/System/Library/Fonts/`, etc.). Updated `src/autoclipper/safety.py` to defensively check for `os.getpgid`/`os.killpg` and cross-platform signal names (`getattr(signal, 'SIGKILL', signal.SIGTERM)`) during process tree termination. Verified that CUDA DLL registration in `src/autoclipper/__init__.py` cleanly guards against non-Windows environments. Added Linux integration smoke test step to `.github/workflows/ci.yml`.
  - **How verified:** 7 unit tests in `tests/unit/test_portability.py` passing in 0.10s. All existing banner and safety tests passing. Total 269 unit tests passing.

- [x] **Task 1.9: CPU-Only Paths**
  - **Date:** 2026-11-21
  - **Commits:** `3082353`, `b69e6d2`, `eb4480e`, `7760b55`, `2950a9c`, `45e8981`
  - **What changed:** Enabled full CPU-only execution without GPU dependencies. Added `whisper_device`, `whisper_compute_type`, and `llm_only_scoring` to `Config`. Configured Whisper worker in `src/autoclipper/transcribe.py` for explicit `cpu` device and `int8` quantization with automatic fallback. Added `llm_only` mode in `src/autoclipper/candidates.py` and `src/autoclipper/features.py` that bypasses heavy audio RMS calculations and sets candidate final score directly to LLM reason score. Implemented `load_calibration` and `estimate_pipeline_time` in `src/autoclipper/setup/verify.py` using live benchmark data or adaptive CPU/GPU defaults.
  - **How verified:** 9 unit tests in `tests/unit/test_cpu_mode.py` passing in 0.90s, including end-to-end CPU pipeline test on synthetic sample verifying valid 9:16 vertical video output. Total 262 unit tests passing.

- [x] **Task 1.8: Encoder Abstraction + Fallback**
  - **Date:** 2026-11-21
  - **Commits:** `76d6d36`, `ac1b7fb`, `92308b1`, `e386677`, `f610b86`, `3910b2b`
  - **What changed:** Built unified `BaseVideoEncoder` hierarchy in `src/autoclipper/encoders.py` supporting `NvencEncoder` (NVIDIA), `AmfEncoder` (AMD), `QsvEncoder` (Intel), `VideoToolboxEncoder` (Apple Silicon), and `Libx264Encoder` (universal CPU fallback) with `fast`, `balanced`, and `best` presets. Added `video_encoder` and `encoder_preset` fields to `Config`. Integrated encoder resolution and automatic fallback retry (`_run_encode_with_fallback` and `_append_outro_cta`) in `src/autoclipper/render.py` that strips vendor flags and seamlessly retries with CPU libx264 if hardware encoding fails. Updated `src/autoclipper/doctor.py` to auto-detect and smoke-test available encoders.
  - **How verified:** 14 unit tests in `tests/unit/test_encoders.py` passing in 1.28s, including full synthetic renders across all four aspect ratios (`9:16`, `16:9`, `1:1`, `4:5`). All 9 existing render tests passing. Total 253 unit tests passing.

### Phase 1A: Flagship System Check, Review & Guided Setup
- [x] **Task 1.1: Profiler Engine & Standalone `check_system.py`**
  - **Date:** 2026-11-21
  - **Commits:** `23c3e6c`, `02b425f`, `efc1e82`, `f24a92c`
  - **What changed:** Created standalone, zero-dependency `check_system.py` probing OS, Python/venv, CPU/AVX2, RAM, GPUs (NVIDIA/AMD/Intel/Apple), hybrid laptops, FFmpeg encoders (`h264_nvenc`, `h264_amf`, `h264_qsv`, `libx264`), Ollama running models, disk headroom, and network. Created `autoclipper.hardware.profiler` with strongly-typed `SystemProfile` and `GPUInfo`.
  - **How verified:** Standalone execution verified directly (`check_system.py`, `check_system.py --json`), 6 unit tests in `tests/unit/test_hardware_profiler.py` passing.

- [x] **Task 1.2: Requirements Rules & Review/Verdict Engine**
  - **Date:** 2026-11-21
  - **Commits:** `fafd331`, `3a691f3`, `4f48072`–`ca22d2f`, `d2dee15`
  - **What changed:** Created `data/requirements.json` specifying minimum and recommended thresholds for OS, Python, CPU, RAM, GPU, FFmpeg, Ollama, disk, and network. Built `src/autoclipper/hardware/review.py` with `review()` returning `ReviewReport` and `ComponentVerdict`. Enforced hard contract: every `LIMITS` or `BLOCKING` verdict includes non-empty `reason` and concrete `fix`. Created 15 realistic fixture profiles in `tests/fixtures/profiles/*.json`.
  - **How verified:** 19 unit tests in `tests/unit/test_hardware_review.py` passing in 0.04s. Full test suite passing (199 passed, 2 skipped).

- [x] **Task 1.3: Recommendation Engine (`hardware/recommend.py` & `data/tiers.json`)**
  - **Date:** 2026-11-21
  - **Commits:** `93f4263`, `5d9e45f`, `8e25753`
  - **What changed:** Created `data/tiers.json` defining hardware tiers T0-T4 across CPU, 4-6GB, 8GB, 12GB, and 16GB+ VRAM. Implemented `src/autoclipper/hardware/recommend.py` generating Fast, Balanced (default), and Best profiles. Enforced VRAM headroom guarantee (never recommend >85% physical VRAM) and labeled all time estimates clearly as "(estimate)".
  - **How verified:** 14 unit tests in `tests/unit/test_hardware_recommend.py` passing in 0.05s.

- [x] **Task 1.4: Action Plan Generator (`setup/plan.py`)**
  - **Date:** 2026-11-21
  - **Commits:** `a8665b2`, `41b4100`, `f66f274`
  - **What changed:** Created `src/autoclipper/setup/plan.py` generating dependency-ordered setup checklist (`SetupActionPlan` & `ActionItem`) prioritizing "Do this first". Formatted clean console checklists and ensured allowlisted HTTPS download URLs for OpenCV YuNet and Montserrat font.
  - **How verified:** 6 unit tests in `tests/unit/test_setup_plan.py` passing in 0.04s.

- [x] **Task 1.5: Guided Setup Executor (`setup/executor.py`)**
  - **Date:** 2026-11-21
  - **Commits:** `5c8859b`, `0b5e6cd`
  - **What changed:** Built `src/autoclipper/setup/executor.py` implementing consent-first runner with `confirm_fn`, allowlisted HTTPS host validation, streaming download with atomic `.part` renaming and SHA-256 verification, safe subprocess execution, dry-run mode (`--dry-run`), and offline mode (`--offline`).
  - **How verified:** 7 unit tests in `tests/unit/test_setup_executor.py` passing in 0.06s.

- [x] **Task 1.6: Smoke Verification & Calibration (`setup/verify.py`)**
  - **Date:** 2026-11-21
  - **Commits:** `5283160`, `961cd5d`, `2e2698a`
  - **What changed:** Implemented `src/autoclipper/setup/verify.py` performing rapid synthetic smoke tests for hardware video encoding with automatic fallback to `libx264`, libass animated subtitles burn-in, synthetic 16kHz mono audio generation for Whisper ASR, Ollama structured JSON inference with instant VRAM unload (`keep_alive=0`), and OpenCV YuNet face detection. Measured and persisted throughput benchmarks to `data/calibration.json`.
  - **How verified:** 6 unit tests in `tests/unit/test_setup_verify.py` passing in 0.17s.

- [x] **Task 1.7: Wizard Surfaces (CLI & Web UI)**
  - **Date:** 2026-11-21
  - **Commits:** `d2fa544`, `7ed54ba`, `6051fb4`, `146bc03`, `5bf669d`
  - **What changed:** Added `autoclipper setup` (with `--check`, `--plan`, `--yes`, `--dry-run`, `--mode`, `--json`, `--offline`, `--verify`) and `autoclipper diag` (with path/username sanitization) to `src/autoclipper/cli.py`. Added `/api/setup/*` routes to `src/autoclipper/webapp.py`. Added interactive setup scorecard, hardware profile switcher, and one-click diagnostic actions in `src/autoclipper/templates/index.html`.
  - **How verified:** 7 unit tests in `tests/unit/test_cli_setup.py` passing in 13.3s. Full suite green.

### Phase 0: Audit & Foundation
- [x] **Task 0.1: Codebase Audit (`docs/AUDIT.md`)**
  - **Date:** 2026-11-21
  - **Commit:** `6c5cc01`
  - **What changed:** Produced comprehensive `docs/AUDIT.md` covering module map (27 modules), data flow, public interfaces, config keys, hardcoded platform assumptions with exact file:line references, test coverage gaps, and architectural bottlenecks.
  - **How verified:** Inspected all 27 files, verified AST/imports, verified 174 passing unit tests.

- [x] **Task 0.2: Baseline Recording (`docs/BASELINE.md`)**
  - **Date:** 2026-11-21
  - **Commit:** `9d5724e`
  - **What changed:** Recorded exact baseline of 176 collected tests (174 passed, 2 skipped due to live Ollama mock bypass) on Windows 11 with Python 3.12.7. Documented skipped tests and runtime metrics.
  - **How verified:** Full pytest execution in 81.5s with zero regressions.

- [x] **Task 0.3: CI Setup (`.github/workflows/ci.yml`)**
  - **Date:** 2026-11-21
  - **Commits:** `5815f65`, `58634fa`, `e955b01`–`ada9191`
  - **What changed:** Configured Ruff in `pyproject.toml`, formatted all 22 source modules, and created `.github/workflows/ci.yml` running unit tests and ruff linting across Windows and Ubuntu on Python 3.11 and 3.12.
  - **How verified:** `ruff check src/` verified 100% clean across all 27 modules.

- [x] **Task 0.4: Repo Hygiene**
  - **Date:** 2026-11-21
  - **Commits:** `973f891`, `d83d9a1`, `1743e51`, `103a139`, `48e1c04`, `e2ae72f`, `e6e36c5`
  - **What changed:** Created `CONTRIBUTING.md`, bug report template requiring `autoclipper doctor` diagnostics, feature request template, PR verification template, `CHANGELOG.md`, `docs/DEPENDENCIES.md` with complete justifications and licenses, and updated `.gitignore` for media, weights, and diagnostics.
  - **How verified:** Files validated and pushed cleanly.

---

## Unverified Items / Test Limitations
- macOS / Apple Silicon: Unverified locally (Windows 11 host).
- AMD AMF / Intel QSV: Unverified locally (NVIDIA RTX hardware host).
- Non-NVIDIA tests must be mocked in unit test suite.
