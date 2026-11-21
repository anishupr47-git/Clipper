PLAN.md v3.2: AutoClipper → Open-Source Local Clipping Studio

v3.2 change: every item from the feature checklist is now scheduled in a phase (see the coverage matrix in §13) and a ready-to-paste kickoff prompt is in §14, so an agent can run the whole roadmap without being re-prompted.
v3.1 change: added the flagship System Check, Review & Guided Setup feature (§4.0, Phase 1A). It is built first, right after the audit, before any other new feature.

Audience: any LLM coding agent (Claude Code, Codex, Cursor, Gemini CLI, Aider, etc.) or human contributor.
Owner: Anish Upreti. Status of codebase: working v1 exists (see README). This plan extends it. It does not restart it. Read this whole file before writing any code. Re-read the relevant phase before starting each task.

0. Mission and success definition

Turn AutoClipper into a free, open-source, 100% local, hardware-adaptive clipping studio: a user gives a video (URL or file) and plain-language instructions, and gets finished, captioned, correctly framed clips plus ready-to-post metadata. It must run well on modest machines, not only on big GPUs.

Success = a stranger can: 0. On first run, be told exactly what their machine can do, what to use, and what to install/download, in order, then be guided through it and shown that it works.

Install in ≤ 10 minutes on a typical Windows/Linux machine.
Get good clips in the first session with zero manual fixing on common content (podcast, gaming, interview, lecture).
Fix any bad clip quickly (trim, caption edit) without leaving the app.
Trust it: no telemetry, no cloud calls, honest claims, clear licensing.

Non-goal: being a CapCut/Premiere clone. This is a prompt-driven clipping tool, not a timeline editor.

1. Hard rules (read first, apply always)
1.1 MUST
Inspect before changing. The existing code is the source of truth. Run the test suite and read the modules you will touch before editing.
Preserve behavior. Existing CLI commands, flags, config keys, and output structure (output/<video_id>/..., upload_metadata.json, posts.csv) keep working. If a change must break something, add a migration and note it in CHANGELOG.md.
Work in small tasks. One task ID at a time (see §7). Each task ends with passing tests and a short entry in docs/PROGRESS.md.
Tests with every feature. Mock heavy components (Ollama, Whisper, FFmpeg, GPU) in unit tests. Keep the suite fast and runnable without a GPU.
Validate all LLM output. LLM responses are untrusted input: parse as JSON against a schema, reject/repair/retry, never eval/exec, never pass raw LLM text to a shell.
Fail loudly and helpfully. Errors must say what happened, why, and what the user can do. autoclipper doctor output must be sufficient to diagnose most failures.
Keep everything local. All processing on the user's machine.
Never install or change anything on the user's system without explicit, per-item consent. Show exactly what, why, size, source, and the command before doing it (see §4.0).
Pin and justify dependencies. Every new dependency needs a one-line justification in docs/DEPENDENCIES.md with its license.
Be honest in docs. Only claim what has been tested. Unverified items are labeled "experimental" or "untested".
Ask the human (stop and write the question in docs/QUESTIONS.md) when a decision is ambiguous, irreversible, legal/licensing-related, or needs hardware you can't test on. Do not guess.
1.2 MUST NOT
❌ Build a timeline editor, multi-track editing, effects marketplace, or anything that resembles a general NLE.
❌ Add cloud APIs, accounts, analytics, telemetry, or any outbound call except: downloading user-requested media (yt-dlp), pulling Ollama models, fetching the optional public tiers.json/presets (opt-in, see §4.1), and, from Phase 10 only, opt-in official upload/analytics APIs with user-supplied credentials.
❌ Auto-upload anywhere before Phase 10. From Phase 10 only: opt-in, official APIs only, user-supplied credentials (no scraping, no browser-automation uploads, no credential storage in plain text). Until then: export packs + CSV tracking only.
❌ Rewrite working modules "to be cleaner" without a failing test or a measured reason.
❌ Use shell=True, string-built shell commands, or unsanitized filenames/URLs/paths in subprocess calls. Pass argument lists.
❌ Bind the web UI to anything other than 127.0.0.1 by default.
❌ Bundle GPL/non-free FFmpeg builds or any model/font/asset without recording its license (see §9). When unsure, write the question in docs/QUESTIONS.md.
❌ Invent benchmark numbers, hardware results, or test results. Only report what was actually run.
❌ Commit media files, model weights, secrets, API tokens, or user data.
❌ Add features outside the current phase. Park ideas in docs/BACKLOG.md.
❌ Hardcode paths, Windows-only assumptions, or NVIDIA-only assumptions in new code.
2. Current state (from README; verify against code in Task 0.1)

Exists and must be preserved:

10-stage local pipeline: ingest → ASR → LLM highlight selection → section download → face tracking → framing → ASS karaoke captions → hook banner → CTA/outro → NVENC render → metadata.
Stack: Python 3.11/3.12, Ollama (qwen2.5:14b), Faster-Whisper (large-v3-turbo, process-isolated), OpenCV YuNet, FFmpeg NVENC, yt-dlp (section cutting, native-subtitle shortcut), Pillow (hook pill), Montserrat ExtraBold.
Aspect ratios 9:16, 16:9, 1:1, 4:5; framing modes TRACK / STACK / BLUR; bottom-video split screen; text CTA; outro append with crossfade.
Metadata: title, hook, caption, pinned comment, hashtags, source attribution; report.md, contact_sheet.jpg, posts.csv.
Web UI (Netflix-themed, 127.0.0.1:8000, SSE progress, /api/clear) and CLI (run, serve, doctor, review, posted, stats, clean).
VRAM discipline: Ollama keep_alive: 0 before render; Whisper in subprocess.
config.yaml with env overrides; 174 tests passing, 2 skipped.

Known gaps (this plan fixes them): NVIDIA/NVENC-only, Windows-tested only, no hardware profiler or CPU path, no installer, no clip-quality signals beyond transcript+LLM, no in-app trim/caption editing, no presets, no queue/cache/resume, no plugin boundaries, no CI, no demo/benchmark, generic name.

3. Target architecture
3.1 Principles
Stages are modules with typed inputs/outputs (dataclasses or pydantic models). No stage reaches into another stage's internals.
Backends are interchangeable behind small interfaces: LLMBackend, ASRBackend, Encoder, FaceTracker, CaptionStyle, Exporter.
State is explicit. A job is a directory + a SQLite row. Every stage writes its output artifact and a status, so jobs are resumable and cacheable by content hash.
One config system, versioned, validated, with a migration path.
Capabilities are detected, not assumed (GPU, VRAM, RAM, encoders, models).
3.2 Target layout (adapt names to the existing repo; do not move files without need)
autoclipper/
  core/            # job model, stage runner, cache, queue, config, schema validation
  hardware/        # profiler, tiers, encoder/ASR/LLM selection, time estimates
  setup/           # setup wizard: plan, guided executor, verify, diag (see 4.0)
  ingest/          # yt-dlp, local files, subtitles
  analysis/        # transcription, signals (audio/scene), scoring, LLM selection
  framing/         # face tracking, layouts, manual crop
  captions/        # ASS generation, style templates, editor data model, SRT/VTT
  audio/           # loudness, denoise, silence/filler trim
  render/          # encoder abstraction, compositing, CTA/outro/split
  metadata/        # titles, captions, hashtags, per-platform variants
  commands/        # natural-language → validated action list (§5)
  plugins/         # interfaces + loader + built-in implementations
  web/             # FastAPI app, SSE, static UI
  cli/             # Typer/argparse CLI (keep existing commands)
tests/
  unit/            # mocked, fast, no GPU
  integration/     # tiny real clips; marked, optional
docs/
  AUDIT.md  PROGRESS.md  QUESTIONS.md  BACKLOG.md  DEPENDENCIES.md
  ARCHITECTURE.md  CONTRIBUTING.md  PRIVACY.md  COPYRIGHT.md  BENCHMARKS.md
data/
  requirements.json  tiers.json  presets/  caption_styles/
4. Core designs
4.0 FLAGSHIP FEATURE: System Check, Review and Guided Setup (hardware/, setup/)

This is the first thing every user meets and the feature that makes the project usable by everyone, not only people with big GPUs. Build it first (right after the audit) and treat it as a product, not a throwaway script.

Goal: on any machine, one command or one first-run screen answers four questions:

What do I have? (detect)
Is it enough? (review)
What should I use? (recommend)
What exactly do I install/download, and in what order? (plan), then helps do it safely and proves it works (verify).
Entry points (one engine, three surfaces; no logic duplicated)
check_system.py: standalone, stdlib-only, runs before anything is installed (no pip needed). Prints the review, the recommendation, and the ordered action plan. Also ships inside the installer bundle.
autoclipper setup: interactive CLI wizard. Flags: --check (report only), --plan (print plan only), --yes (accept recommended defaults, still shows what it will do), --dry-run, --json, --offline, --profile fast|balanced|best, --models-dir <path>.
Web UI Setup page: shown automatically on first run, always reachable from Settings. Same report, a button per step, live progress.

All three call the same functions: hardware.profile() → hardware.review() → hardware.recommend() → setup.plan() → setup.execute() → setup.verify().

Step 1: Detect

Collect (never send anywhere; all local):

OS, version, architecture, WSL yes/no, admin/root yes/no
Python version and whether running inside a venv; pip/uv availability
CPU model, physical/logical cores, AVX2 support (matters for CPU inference)
RAM total and currently available
GPU(s): vendor, model, total and currently free VRAM, driver version, CUDA availability, compute capability; detect hybrid laptops (iGPU vs dGPU) and warn if the wrong GPU may be used
FFmpeg/ffprobe: present, version, which encoders exist (h264_nvenc, h264_amf, h264_qsv, h264_videotoolbox, libx264), libass support for subtitles
Ollama: installed, version, running or not, host/port (including a remote host if configured), installed models and their sizes
Whisper/Faster-Whisper models already cached locally
Face model (YuNet) and font files present
Optional helpers: Deno (for yt-dlp challenges), yt-dlp version
Disk: free space on the drive for models, the output folder, and temp; write permission on those paths; Windows long-path setting; non-ASCII/space-containing paths
Network reachability for the specific download sources only (used to choose online vs offline plan; no other traffic)
Power/thermal hints: laptop on battery, small-form-factor warning (informational)

Any probe that fails or is unsupported returns unknown with a reason. Never crash and never guess silently.

Step 2: Review (verdicts)

Rules live in data/requirements.json (minimum and recommended per component), not in code. Each component gets a verdict:

✅ Ready: meets recommended
⚠️ Works with limits: meets minimum; say what will be slower or reduced
❌ Blocking: cannot run; say exactly why and the fix
❔ Unknown: could not detect; say how to check manually

Overall verdict: Ready / Ready with limits / Not ready (N blocking issues). Every ⚠️ and ❌ line includes a plain-language reason and a concrete fix.

Step 3: Recommend ("what to use")

Offer three modes, default Balanced, each shown with: LLM model, Whisper model + compute type, encoder, quality trade-off in plain words, peak VRAM/RAM estimate, estimated processing time per hour of source video (labeled "estimate"), and total download size:

Fast: smallest models, lowest wait
Balanced: best quality that fits comfortably with headroom
Best: highest quality that technically fits (warn about long runtimes or tight memory)

Always explain why in one or two sentences ("You have 8 GB VRAM, so a 7B-class model fits with room for rendering."). Include "close these for better results" advice when free VRAM/RAM is much lower than total (browsers, games, other AI apps).

Step 4: Plan ("what to download and do first")

Produce an ordered, dependency-aware checklist. Each item has: id, title, why it's needed, status (done / missing / outdated), blocking yes/no, size, source URL, exact command, and skip-ability. Typical order:

Python 3.11/3.12 (only when launched through check_system.py)
GPU driver update (informational only; never auto-installed)
FFmpeg 7+ with the needed encoders (bundled build, or package-manager command)
Ollama install (and "start Ollama" if installed but not running)
Pull the chosen LLM model (size shown first)
Download the chosen Whisper model (size shown first)
Face-detection model and fonts (small)
Optional: Deno
Create venv and install the package
Run verification (Step 6)

The plan shows total download size and free-disk check at the top, and the single most important next action highlighted ("Do this first: install FFmpeg").

Step 5: Guided execution (consent-first)
Per-item confirmation (--yes only accepts the recommended plan and still prints each action).
Allowlisted sources only, HTTPS only, checksum verification for every downloaded file (hashes shipped in data/), no curl | sh, no silent sudo/admin elevation, no PATH edits without asking.
System-level installs (FFmpeg, Ollama, drivers): by default print the exact command or link (e.g., winget, apt, brew, or the vendor installer) and let the user run it; offer to run it for them only where safe and with explicit consent.
Check free disk before every download; resumable downloads with progress, pause and retry; clean up partial files.
Bandwidth-aware: show total size before starting, allow choosing a smaller profile, and support offline/pre-downloaded files (--models-dir, --offline prints the manual download list with URLs and expected hashes).
Idempotent and resumable: setup_state.json records progress; re-running skips completed items.
Step 6: Verify ("prove it works")

Run quick smoke tests and show pass/fail per item:

FFmpeg renders a 1-second synthetic clip with the chosen encoder; on failure, auto-test the fallback encoder and report it
Subtitle rendering (libass) test
ASR on a short synthetic/CC0 sample with the chosen Whisper model
LLM test: load the chosen model, request a tiny JSON response, validate it, then unload and confirm VRAM was freed
Face-detector test on a bundled test image
Optional calibration (30 to 60 s) to refine the time estimates; store results locally
Step 7: Save and keep fresh
Write system_profile.json and a readable system_report.md; update config with the chosen models/encoder/mode (never overwriting user-edited values without asking)
Re-run any time with autoclipper setup --check; on startup, if GPU, driver, FFmpeg, or Ollama versions changed, show a one-line notice suggesting a re-check (no nagging)
autoclipper diag produces a sanitized report (no usernames, home paths, or URLs) users can attach to bug reports
Edge cases the wizard must handle

No GPU · unsupported/old GPU · AMD, Intel, Apple Silicon · very low RAM (<8 GB) · low disk · hybrid laptop GPU · WSL · wrong Python version · Ollama installed but not running · remote Ollama host · corporate proxy · no internet · slow/metered connection · antivirus quarantining a download · Windows long paths · non-ASCII or space-containing paths · read-only output folder.

Example console output (target UX; wording may vary)
AutoClipper System Check
------------------------------------------------
OS            Windows 11 (x64)                  ✅
Python        3.12.4 (venv active)              ✅
CPU           8 cores, AVX2                     ✅
RAM           16 GB (11 GB free)                ✅
GPU           NVIDIA RTX ... 8 GB (6.8 GB free) ⚠️  Close other GPU apps for best speed
FFmpeg        not found                         ❌  Blocking
Ollama        installed, not running            ⚠️
Disk          92 GB free on D:                  ✅
------------------------------------------------
Verdict: Not ready (1 blocking issue)

Recommended mode: Balanced
  LLM: 7B-class model (≈4.7 GB download)   Whisper: large-v3-turbo (int8)
  Encoder: h264_nvenc   Est. time: ~X min per hour of video (estimate)
  Why: 8 GB VRAM fits a 7B model with room left for rendering.

Do this first:  1) Install FFmpeg 7+   (winget install ... / link)
Then:           2) Start Ollama  3) Pull model (4.7 GB)  4) Download Whisper (1.6 GB)
Total download: ≈6.5 GB   Free disk after: 85 GB
Proceed step by step? [Y/n]
Testing requirements
Fixture profiles (≥ 12) as JSON, covering: CPU-only low-RAM, CPU-only decent, 4 GB, 6 GB, 8 GB, 12 GB, 16 GB+ NVIDIA, AMD GPU, Intel iGPU, Apple Silicon, hybrid laptop, Ollama-not-running, FFmpeg-missing, low-disk, offline.
Golden-output tests: profile fixture → expected verdicts, recommendation, and ordered plan.
Probes are mocked in unit tests; the executor is tested with a fake downloader (resume, checksum failure, disk-full, consent-declined).
check_system.py is tested to run on a bare Python install with no third-party imports.
4.1 Tier table and selection rules (hardware/)

The recommendation engine in §4.0 uses this table as its starting data. Keep it in data/tiers.json.

Default tier table (ships as data/tiers.json; starting values to be validated by benchmark, never presented as measured until they are):

Tier	Typical hardware	LLM (Ollama)	Whisper	Encoder
T0	CPU only / iGPU, ≥8 GB RAM	small (≈1.5–3B, quantized)	small/base, int8 CPU	libx264
T1	4–6 GB VRAM	≈3B–7B quantized	small/medium, int8	NVENC or libx264
T2	8 GB VRAM	≈7B–8B	large-v3-turbo	NVENC (or vendor equivalent)
T3	12 GB VRAM	up to ≈14B quantized, reduced context	large-v3-turbo	NVENC (or equivalent)
T4	≥16 GB VRAM	14B at full configured context	large-v3-turbo	NVENC (or equivalent)

Rules:

Stages run sequentially with explicit unload between LLM, ASR and render (existing behavior; keep it).
Selection logic must degrade gracefully: if the recommended model isn't installed, offer ollama pull <model> with the size shown first; never auto-download large files without confirmation.
Before recommending any model, record its license in docs/DEPENDENCIES.md (license terms differ by model size; verify per model).
tiers.json is versioned. An opt-in autoclipper update-tiers may fetch a newer file from the project repo; the app must work fully offline with the bundled copy.
4.2 Encoder abstraction (render/)

Single Encoder interface (name, available(), ffmpeg_args(quality_profile)), implementations for NVENC, AMF, QSV, VideoToolbox, libx264. Auto-select by the profiler; allow override in config. A render smoke test (1-second synthetic clip) runs in doctor per encoder. If a hardware encoder fails at runtime, fall back to libx264 with a clear message, never crash.

4.3 Clip scoring (analysis/)

Replace "LLM reads transcript and picks" with multi-signal candidate scoring:

Generate candidate windows (e.g., 20–60 s, snapped to sentence/pause boundaries).
Compute signals per candidate: LLM hook/standalone-value score (JSON-schema constrained), audio energy/peak density, laughter/applause heuristics (lightweight, no big models), speaker-change density (if diarization available; optional), scene-change density, opening-line strength (question/claim/number/emotion), silence ratio (penalty).
Combine with configurable weights (config.yaml), output a ranked list with a visible confidence/score and a one-line reason per clip.
Snap boundaries so clips never start/end mid-word.

Keep the LLM-only mode available as a fallback for low-tier machines.

4.4 Job system (core/)
SQLite (stdlib sqlite3) tables: jobs, stages, artifacts, clips, presets_used.
Stage results cached by content hash of inputs + config subset. Re-running with a changed caption style re-renders only what changed.
Resume after crash/close. Queue with a configurable concurrency limit (default 1 for GPU-bound stages).
Cleanup policy preserved (min free GB, 48 h posted grace buffer).
4.5 Config
Single schema (pydantic or dataclasses + validation), config_version field, automatic migration, helpful validation errors. Env var overrides stay.
Presets/brand kits are YAML/JSON files in data/presets/ (fonts, colors, caption style, CTA text, outro, layout, aspect, platform). Users can share them as plain files.
5. Natural-language control (commands/)

Principle: the LLM translates words into a fixed, validated action list. It never executes anything directly and never invents new action types.

```json
{
  "actions": [
    {"op": "set_aspect", "value": "9:16"},
    {"op": "set_caption_style", "value": "bold_yellow"},
    {"op": "set_caption_size", "value": "+20%"},
    {"op": "trim_clip", "clip_id": "clip_1", "start_delta": 5.0, "end_delta": 0},
    {"op": "set_layout", "clip_id": "clip_2", "value": "STACK"},
    {"op": "set_cta_text", "value": "Follow for more"},
    {"op": "set_top_n", "value": 5},
    {"op": "apply_preset", "value": "podcast"},
    {"op": "rerender", "clip_id": "clip_1"}
  ]
}
```

Rules:

Allowed op values live in one registry (commands/registry.py) with typed parameters and bounds (e.g., caption size within a sane range).
Anything the model outputs that isn't in the registry is rejected; the user is told "I can't do that yet" with the list of supported actions.
Show the parsed action list to the user for confirmation before applying (UI) or with --yes (CLI).
Must work acceptably with small (3B–7B) models: short prompt, few-shot examples, JSON mode, retry once on invalid output, then fall back to a menu.
Every action has a deterministic non-LLM code path, so the UI buttons and CLI flags call the same functions.
6. Security and privacy requirements
Setup/installer safety (§4.0): allowlisted HTTPS sources only; verify checksums for every downloaded file; never pipe remote scripts into a shell; never auto-elevate privileges; never modify PATH or system settings without explicit consent; the executor prints exactly what it will run before running it.
Web UI binds to 127.0.0.1; reject requests with unexpected Host/Origin headers (protect against DNS-rebinding/CSRF from other sites). Any non-localhost binding requires an explicit flag and prints a warning.
Sanitize/validate: URLs (scheme allowlist: http/https), file paths (resolve and confine to allowed directories; prevent path traversal), filenames (strip control characters, limit length), user text rendered into ASS/HTML (escape).
Subprocess: argument lists only, timeouts on all external calls, bounded output capture.
Limit upload size and concurrent jobs. Cap LLM output length and retries.
No telemetry. Diagnostics (autoclipper diag) generate a local file the user may choose to attach to a bug report; strip usernames, absolute home paths, and URLs by default.
docs/PRIVACY.md states exactly what leaves the machine (only the user-initiated downloads listed in §1.2).
docs/COPYRIGHT.md: users are responsible for the rights to content they clip; attribution is generated automatically; recommend fair-use caution and platform policies. Do not provide legal advice.
7. Phases and tasks

Each task has an ID, a goal, and acceptance criteria (AC). Do not start a phase until the previous phase's Gate passes. After each task: run tests, update docs/PROGRESS.md, commit with message [<ID>] <summary>.

Phase 0: Audit and foundation (no behavior change)
0.1 Audit. Read the repo; produce docs/AUDIT.md: module map, data flow, public interfaces, config keys, platform assumptions (NVIDIA/Windows/paths), test coverage gaps, and risks. AC: accurate map, every hardcoded platform assumption listed with file:line.
0.2 Baseline. Run the full test suite on the current environment; record results. AC: baseline recorded; failures documented, not "fixed" silently.
0.3 CI. GitHub Actions: lint (ruff), type-check (mypy or pyright, lenient to start), unit tests on Windows + Ubuntu, Python 3.11 and 3.12. Tests must not require GPU/Ollama/network. AC: green CI badge; heavy deps mocked.
0.4 Repo hygiene. CONTRIBUTING.md, issue templates (bug report requires doctor/diag output), PR template, CHANGELOG.md, docs/DEPENDENCIES.md skeleton, .gitignore for media/models/output.
Gate 0: CI green, AUDIT.md reviewed by the human, no functional change.
Phase 1: System check, guided setup, and portability

Phase 1A (flagship, do this FIRST after Phase 0):

1.1 Profiler engine + standalone check_system.py (§4.0 Step 1). AC: stdlib-only script runs on a bare Python install on Windows and Linux; correct on NVIDIA; graceful unknown elsewhere; never crashes; mocked-probe unit tests.
1.2 Requirements rules + review/verdict engine (§4.0 Step 2; data/requirements.json). AC: every ⚠️/❌ has a reason and a concrete fix; verdicts correct for all fixture profiles.
1.3 Recommendation engine (§4.0 Step 3, §4.1; Fast/Balanced/Best). AC: deterministic profile → recommendation; shows peak memory estimate, time estimate (labeled), and total download size; license recorded for each recommended model in docs/DEPENDENCIES.md.
1.4 Action plan generator (§4.0 Step 4). AC: ordered, dependency-aware plan; highlights "do this first"; correct statuses (done/missing/outdated) on fixtures.
1.5 Guided executor (§4.0 Step 5). AC: per-item consent; HTTPS + allowlist + checksum verification; resumable downloads; disk checks; offline mode prints manual list with hashes; tested with a fake downloader.
1.6 Verify + calibration (§4.0 Step 6). AC: encoder, subtitle, ASR, LLM-JSON (with VRAM-freed check), and face-detector smoke tests; failures give actionable messages; optional calibration refines time estimates.
1.7 Wizard surfaces + diag: autoclipper setup CLI, web UI Setup page (first run + Settings), autoclipper diag (sanitized). AC: all three surfaces produce identical results from the same engine; setup_state.json resume works; startup "re-check suggested" notice works without nagging.
Gate 1A: (a) all ≥ 12 fixture profiles pass golden tests; (b) the human runs the wizard on their own machine and on at least one other machine or VM (a CPU-only or low-spec one if possible) and follows its plan from nothing to a first successful clip; (c) results recorded in docs/BENCHMARKS.md (real numbers only). Stop and report before continuing.

Phase 1B (portability, after Gate 1A):

1.8 Encoder abstraction + fallback (§4.2). AC: libx264 path produces valid output for all four aspect ratios; hardware failure falls back automatically with a clear message; doctor and the wizard smoke-test encoders.
1.9 CPU-only paths. Whisper CPU (int8), small-LLM path, LLM-only scoring fallback. AC: the full pipeline completes on a CPU-only machine on a short sample; time estimates come from the calibration data.
1.10 Cross-platform fixes. Remove Windows-only assumptions found in 0.1; verify Linux; macOS stays "experimental/untested" unless a human verifies. AC: Linux integration smoke test passes in CI.
Gate 1B: pipeline runs end-to-end on (a) the owner's NVIDIA machine and (b) a CPU-only run, both starting from the wizard.
Phase 2: Clip quality
2.1 Candidate generation + boundary snapping. AC: no clip starts/ends mid-word; length constraints honored.
2.2 Audio signals (energy/peaks, laughter heuristics) and scene-change signal. AC: signals computed on a test clip with known events; cheap enough for low tiers (document cost).
2.3 Scoring engine (§4.3) with weights in config, per-clip score + reason in upload_metadata.json and UI. AC: ranking changes sensibly when weights change; LLM-only fallback works.
2.4 Audio polish. Loudness normalization (EBU R128 via FFmpeg loudnorm), optional denoise, silence trimming, optional filler-word removal (from word timestamps). AC: before/after loudness measured; no cut mid-word; toggleable per preset.
2.5 Evaluation harness. bench/ script: run on a fixed set of ~10–20 videos (human supplies a list/links; do not commit media), compare against human-picked timestamps, report overlap/hit-rate and runtime. AC: reproducible report in docs/BENCHMARKS.md.
Gate 2: on at least 3 content types, the human rates ≥ 50% of top-3 clips "usable without editing". If not met, iterate on scoring before proceeding.
Phase 3: Editing experience (still not a timeline)
3.1 Trim handles. Adjust clip start/end in the UI with waveform + transcript context; re-render only that clip (uses cache). AC: trimmed clip re-renders without re-running upstream stages.
3.2 Caption editor. Edit caption text/word timing errors before render; changes persist. AC: edited text appears in the final render; undo/reset works.
3.3 Caption style templates. At least 5 built-in styles as data files (not code): font, size, colors, highlight, outline, shadow, position, safe zone per aspect. AC: switching style re-renders captions only.
3.4 Manual clip by timestamps and SRT/VTT export. AC: works from UI and CLI.
3.5 Logo/watermark overlay, progress bar overlay (optional), auto thumbnail/cover frame. AC: each toggleable per preset.
3.6 Manual reframe. Adjust crop center per clip when tracking is wrong. AC: override persists and re-renders only that clip.
3.7 Auto punch-in / zoom. Rule-based subtle zoom (scale about 1.0 to 1.15, eased) triggered by emphasis cues (audio peaks, punctuation, LLM-marked emphasis words). Intensity in presets (off/low/med/high); respects face-tracking crop and caption safe zones; capped frequency so it never zooms on every sentence. AC: deterministic output for the same input; no jitter; toggleable per preset; render-time cost documented.
3.8 Keyword and emoji highlighting. Pick 1 to 3 keywords/phrases per caption chunk (LLM or heuristic); highlight style comes from the caption template (color/scale/bold). Optional emoji from a curated local table (no cloud). Editor can override or disable. AC: works with all caption templates; off by default in presets that don't enable it.
Gate 3: a new user can fix a bad pick and a caption typo in under 2 minutes using only the UI.
Phase 4: Automation
4.1 Presets/brand kits (§4.5) + built-ins: podcast, gaming, interview, lecture. AC: a preset fully determines style, layout, CTA, outro, aspect; shareable as one file.
4.2 Job queue, cache, resume (§4.4). AC: kill the process mid-render, restart, job resumes; identical re-run is a cache hit.
4.3 Natural-language commands (§5). AC: ≥ 90% of a 50-phrase test set parse to the correct action list on a 7B model; invalid output is rejected safely; tested with mocked LLM and one real-model integration test.
4.4 Platform-specific metadata variants (Shorts/TikTok/Reels: length, hashtag count, caption style). AC: variants in upload_metadata.json; existing keys unchanged.
4.5 Playlist/batch input. AC: processes a list sequentially via the queue.
4.6 Drag-and-drop and multi-file upload in the UI. Drop one or more video files onto the page; validate type with ffprobe, enforce size/path limits, store under a confined uploads dir, feed the queue. AC: rejects non-media and path-traversal names; multiple files queue correctly.
4.7 Clip version history and A/B variants. Every re-render stores a new version in the job DB. Generate variants of one clip (different hook, caption style, or layout) and compare two side by side in the UI; mark a winner. AC: versions listed and restorable; variants respect the disk-cleanup policy; metadata follows the chosen version.
4.8 Project history browser. UI page listing past jobs with search/filter (title, date, source, status), reopen, re-render, delete, mark posted. AC: works across restarts; deleting a job frees disk and removes cache entries safely.
Gate 4: the owner can run a full batch overnight unattended and get a coherent output set.
Phase 5: Contributor Architecture & Streamer Precision Studio
5.1 Plugin interfaces + loader for LLMBackend (Ollama default; llama.cpp/LM Studio as examples), Encoder, CaptionStyle, Exporter. AC: a sample external plugin loads from a folder without editing core code.
5.2 Versioned config + migrations. AC: old configs upgrade automatically; invalid configs produce readable errors.
5.3 docs/ARCHITECTURE.md with a diagram of stages, artifacts, and plugin points; "how to add a caption style / LLM backend / encoder" guides.
5.4 Label good-first-issues in docs/BACKLOG.md (do not create external issues without the human).
5.5 Streamer Dual-Cam & Full-Canvas Framing Engine (src/autoclipper/streamer_framing.py). AC: Dual-Stack (Streamer webcam top + Gameplay bottom), Full-Canvas "Screen Record" (zero-crop with blurred ambient backdrop), and PiP reaction framing with zero black dead space.
5.6 In-Browser Precision Editing Drawer (templates/index.html). AC: Live controls for Zoom (0.7x-2.5x), Pan X/Y, Layout Switcher, and Split-Ratio with real-time visual feedback under each clip card.
5.7 Fast-Cache Precision Re-Render Endpoint (webapp.py). AC: POST /api/clip/{video_id}/{idx}/reframe re-renders framing adjustments in <5s by re-using ASR/LLM cache and isolating the FFmpeg pass.
Gate 5: a new contributor can add a caption style in < 30 minutes following the docs only, and streamer dual-stack / zoom precision editing produces top-tier clips.
Phase 6: Packaging and launch readiness
6.1 Windows portable bundle (embedded Python or installer, bundled FFmpeg after license review, launcher script that runs setup on first run). AC: clean-VM install to first clip ≤ 10 minutes (human-timed).
6.2 Docker image (CPU and NVIDIA variants) with documented run commands. AC: docker run works on Linux per docs.
6.3 Rename and branding (human decision, see §10): pick a distinctive, searchable name; check for conflicts; update package/CLI/docs. Keep autoclipper as a command alias for one release.
6.4 Docs polish: README restructured (what it is, 60-second demo placeholder, install, quickstart, hardware tiers, limitations, FAQ), PRIVACY.md, COPYRIGHT.md, BENCHMARKS.md with real data, troubleshooting guide driven by doctor messages.
6.5 Demo assets (human): 60-second before/after video, GIFs. Agent prepares scripts/storyboard and a reproducible demo job.
6.6 Release process: semantic versioning, tagged releases, signed checksums for bundles.
Gate 6 (public-ready): see §8.
Phases 7 to 10: Post-launch roadmap (fully specified so no re-prompting is needed)

Start these only after Gate 6 and the human's go-ahead. They are ordered by expected value, but the human may reorder them using launch feedback (record the decision in docs/BACKLOG.md). The same rules, DoD, and gates apply. Anything marked experimental must be labeled so in the UI and docs.

Phase 7: Automation at scale
7.1 Watch-folder and channel mode. Watch a folder (and optionally a channel/playlist URL list) and auto-process new items via the queue with a chosen preset. Rate limits, concurrency cap, and a "pause" switch. AC: new file dropped in the folder produces clips unattended; restart-safe; no duplicate processing (hash-based).
7.2 Other ingest platforms (Twitch VODs, Kick, Rumble, X). Test each through yt-dlp, document what works, and add per-platform quirks handling. AC: a tested/untested table in the docs; unsupported cases give a clear message; no DRM circumvention.
7.3 Live-stream recording and clipping (experimental). Record a live stream to a rolling buffer, run lightweight scoring on segments, and let the user mark moments (hotkey/button) or auto-suggest candidates; finalize clips after the stream. AC: records for ≥ 1 hour without unbounded disk growth; marked moments produce correct clips; clearly labeled experimental.
7.4 Search by topic. Local semantic/keyword search over the transcript ("find where he talks about X") using a small local embedding model or keyword + LLM re-rank; results jump to timestamps and can be turned into clips. AC: returns ranked timestamped hits on a test transcript; works on low tiers with a keyword-only fallback.
Gate 7: a week-long soak test (human-run) of watch-folder mode with no crashes or disk blowups; results recorded.
Phase 8: Smarter and wider
8.1 Verified multilingual captions (including Nepali, Hindi, and other South Asian languages). Test ASR accuracy per language on real samples, fix script/font rendering (Devanagari shaping, RTL), bundle OFL-licensed fonts per script, and publish an honest per-language quality table (good / usable / poor). AC: each claimed language has a tested sample and recorded quality notes; languages without verification are labeled untested.
8.2 Translated captions. Translate captions with a local model (license reviewed; the human picks the model, see §10), with a "review before render" step. AC: original and translated tracks can be exported (SRT/VTT) and burned in; quality caveats shown in the UI.
8.3 Speaker diarization. Optional; check model/license/token requirements first (some models need gated downloads). Fall back to VAD + face/audio heuristics when unavailable. AC: works on a 2-speaker sample; the fallback is documented; never required for the base pipeline.
8.4 Multi-speaker layouts. Side-by-side and active-speaker switching using diarization, audio, and face tracking. AC: correct layout choice on a podcast test clip; falls back to TRACK/STACK/BLUR when signals are missing.
8.5 Learning from accepted/rejected clips. Store accept/reject/trim decisions locally and adjust the scoring weights (e.g., simple logistic regression over the signal features); reset and export controls. AC: after N decisions the ranking measurably shifts toward accepted clips on a held-out set; fully local; user can wipe it.
Gate 8: the benchmark (2.5) re-run shows no regression and a measurable gain from learning on at least one content type; multilingual table reviewed by the human.
Phase 9: Polish pack (kept lightweight; still not a timeline)
9.1 Background music with auto-ducking. From a user-provided or CC0 local library; loudness-aware ducking under speech; per-preset toggle. AC: speech stays intelligible (measured loudness difference); licenses of bundled tracks recorded.
9.2 Sound effects. A small CC0 pack triggered by markers (hook pop, emphasis whoosh); off by default. AC: timing aligned to the chosen words; no clipping/distortion.
9.3 Transitions (limited). Only between a clip and its outro/CTA or between hook and body: cut, crossfade, quick zoom, swipe. No general transition timeline. AC: presets pick from this fixed list.
9.4 B-roll from a local library. Match the user's own B-roll folder to transcript keywords (tags/embeddings); insert short overlays or cutaways with a preview/approve step. No cloud stock APIs. AC: never covers a speaker's face for long; every insertion is reviewable and removable.
Gate 9: output quality blind-rated by outside users is not worse than without the polish features (they must improve or stay neutral, never hurt retention-style quality).
Phase 10: Publishing and analytics (all opt-in, official APIs only)
10.1 Local scheduler. Schedule exports/reminders locally (and, if 10.2 is enabled, scheduled uploads); persists across restarts. AC: reliable across sleep/reboot; clear status per clip.
10.2 Direct upload (YouTube first). Official YouTube Data API using user-supplied OAuth credentials; secrets in the OS keychain or an encrypted store; upload only after explicit per-clip or per-batch confirmation. TikTok/Instagram stay export-pack only unless an official, stable API is available and the human approves. AC: a test upload to a private/unlisted video succeeds; tokens never logged; revocation instructions in docs.
10.3 Performance analytics import. Import platform analytics (CSV exports, or the official API if enabled) into local storage, link to posts.csv, show per-clip performance, and optionally feed 8.5 as a signal. AC: local only; missing/partial data handled gracefully.
Gate 10: privacy review (what leaves the machine, where secrets live) signed off by the human before release.
8. Definition of Done (per task) and Public-Ready checklist

Per task:

[ ] Acceptance criteria met and demonstrated
[ ] Unit tests added/updated, suite green, CI green
[ ] No new lint/type errors
[ ] Docs updated (README/ARCHITECTURE/config reference if relevant)
[ ] docs/PROGRESS.md entry: what changed, how verified, what's left
[ ] No unrelated changes in the commit

Public-ready (Gate 6):

[ ] Setup wizard passes all fixture profiles and works on ≥ 3 real machines; a first-time user follows its plan to a first clip without outside help
[ ] Install ≤ 10 min on a clean machine; works on a low-end machine with honest time estimates
[ ] Good clips on ≥ 3 content types, verified on videos not used for tuning
[ ] Trim + caption editor + 5 caption styles + presets working
[ ] Audio polish on by default
[ ] CI green on Windows + Linux; issue templates require diagnostics
[ ] Privacy, copyright, license notices complete; dependency licenses reviewed
[ ] Benchmarks contain only measured numbers
[ ] Demo video + README before/after assets
[ ] Private beta with 5–10 outside users completed; top issues fixed
9. Licensing and compliance checklist
Project license: MIT (existing). Record each dependency's license in docs/DEPENDENCIES.md.
FFmpeg: determine whether any bundled build is LGPL or GPL, document it, and comply (source offer/notices). Escalate to the human before bundling.
Models: record the license per model and size (Whisper, Qwen and any alternates). Do not assume one license covers all sizes.
Fonts: Montserrat (SIL OFL) with license file included.
YuNet (OpenCV Zoo): Apache 2.0 with notice.
yt-dlp: downloading may violate some platforms' terms; document clearly and keep the tool user-directed. Do not add features that circumvent DRM.
No third-party content (sample videos, music, sound effects) committed unless license-verified; prefer self-generated or CC0 test media.
10. Decisions reserved for the human (do not decide yourself)
Final project name and branding.
Whether/when to bundle FFmpeg and which build.
Default LLM per tier after benchmarks (licenses + quality).
Which test videos to use for benchmarks and demos.
Release timing, launch channels, and any monetization/sponsorship.
Any scope change to the "Must not" list.
Order/priority of Phases 7 to 10 after launch feedback.
Translation model, diarization model, and embedding model choices (licenses and quality).
YouTube/other API credentials and whether to ship upload at all.

Write each as a question in docs/QUESTIONS.md with options and your recommendation, then continue with unblocked tasks.

11. Agent working protocol
Start of session: read PLAN.md, docs/PROGRESS.md, docs/QUESTIONS.md, docs/AUDIT.md. State which task ID you are doing.
Plan the task in 3–6 bullets before editing; list files you expect to touch.
Implement the smallest change that meets the AC. Prefer adding over rewriting.
Test: run unit tests; add tests first for bug fixes and parsers. Mock GPU/LLM/FFmpeg in unit tests; provide an optional integration test marked @pytest.mark.integration using tiny synthetic clips (generate with FFmpeg testsrc/sine).
Verify honestly: if you can't run something (no GPU, no network, no macOS), say so in PROGRESS.md and mark it unverified.
Commit [<ID>] <summary>; update PROGRESS.md.
Run autonomously within a phase. After finishing a task, start the next task in the same phase without asking. Stop only at a gate, on a blocking question in QUESTIONS.md, or when a requirement can't be met. At each gate, write a docs/GATE_REPORT_<n>.md (what was built, ACs met with evidence, tests/CI status, real benchmark numbers, known issues, questions for the human) and wait for approval.
If a requirement conflicts with reality (library missing, API changed, AC impossible): stop, document in QUESTIONS.md, propose alternatives. Do not silently weaken the AC.
Code standards
Python 3.11+, type hints on public functions, ruff formatting/linting.
Small functions, explicit errors (custom exception types), structured logging (no print in library code).
Paths via pathlib; no hardcoded OS-specific separators or drive letters.
Timeouts and cleanup (try/finally) around subprocess, GPU, and temp files; always release VRAM between stages.
Deterministic where possible (seeded randomness, stable ordering) so tests and caches are reliable.
12. Milestone summary
Milestone	Contents	Outcome
M0	Phase 0	Audited, CI-protected baseline
M1	Phase 1 (1A wizard first, then 1B portability)	Tells every user what to use and what to install/download, guides and verifies it; runs on modest machines
M2	Phase 2	Clips measurably better, benchmarked
M3	Phase 3	Users can fix anything in-app
M4	Phase 4	Presets, queue, resume, plain-language control
M5	Phase 5	Contributor-ready architecture
M6	Phase 6	Installable, documented, beta-tested, launch-ready
M7	Phase 7	Watch-folder/channel mode, more platforms, live clipping (experimental), topic search
M8	Phase 8	Verified multilingual + translation, diarization, multi-speaker layouts, learning from feedback
M9	Phase 9	Music, SFX, limited transitions, local B-roll
M10	Phase 10	Scheduler, YouTube upload, analytics (opt-in)

First actions for any agent reading this: (1) Task 0.1 audit, (2) Tasks 0.2 to 0.4, (3) immediately build the flagship System Check, Review & Guided Setup (Phase 1A, §4.0) before any other feature. Do not write feature code until docs/AUDIT.md exists.

13. Feature coverage matrix (every item from the checklist)

Legend: ✅ already exists (preserve it) · task ID = where it gets built.

Area	Feature	Status / Task
Ingest	YouTube URL, local file, section download, native subtitles	✅ preserve
Ingest	Other platforms (Twitch, Kick, Rumble, X)	7.2
Ingest	Drag-and-drop upload	4.6
Ingest	Playlist / batch input	4.5
Ingest	Channel mode and watch folder	7.1
Ingest	Live-stream recording and clipping	7.3 (experimental)
Analysis	Transcription, LLM highlights, top-N	✅ preserve
Analysis	Audio signals (energy, laughter, applause)	2.2
Analysis	Scene-change detection	2.2
Analysis	Visible virality/confidence score per clip	2.3
Analysis	Manual clip by timestamps	3.4
Analysis	Search by topic	7.4
Analysis	Speaker diarization	8.3
Analysis	Learning from accepted/rejected clips	8.5
Framing	Aspect ratios, face tracking, TRACK/STACK/BLUR, split-screen	✅ preserve
Framing	Manual crop/reframe	3.6
Framing	Auto punch-in/zoom	3.7
Framing	Multi-speaker podcast layouts	8.4
Captions	Karaoke captions, hook banner, safe zones, font/colors	✅ preserve
Captions	Multiple style templates	3.3
Captions	Caption text editor	3.2
Captions	Keyword/emoji highlighting	3.8
Captions	SRT/VTT export	3.4
Captions	Translated captions	8.2
Captions	Verified non-English (Nepali, Hindi, etc.)	8.1
Editing	Text CTA overlay, outro append	✅ preserve
Editing	Trim handles	3.1
Editing	Silence/filler removal	2.4
Editing	Loudness normalization, noise reduction	2.4
Editing	Logo/watermark, progress bar, auto thumbnail	3.5
Editing	Background music with ducking	9.1
Editing	Sound effects	9.2
Editing	Transitions (limited set)	9.3
Editing	Auto B-roll (local library)	9.4
Metadata	Title/caption/hashtags/pinned comment/hook/attribution/report/CSV/posted	✅ preserve
Metadata	Platform-specific variants	4.4
Metadata	Scheduler	10.1
Metadata	Direct upload (YouTube first)	10.2
Metadata	Performance analytics	10.3
Workflow	Web UI, CLI, config, preview and copy	✅ preserve
Workflow	Natural-language commands	4.3
Workflow	Brand kits and presets	4.1
Workflow	Job queue, resumable jobs, caching	4.2
Workflow	Version history and A/B variants	4.7
Workflow	Project history browser	4.8
System	NVENC, VRAM unload, isolated Whisper, doctor, cleanup, tests	✅ preserve
System	Hardware profiler, review, model recommendation, guided setup	1.1 to 1.7
System	Fallback encoders (AMD, Intel, Apple, CPU)	1.8
System	CPU-only mode (ASR and LLM)	1.9
System	Linux/macOS support	1.10
System	Time-estimate display	1.6
Distribution	MIT license, README	✅ preserve
Distribution	Installer and Docker	6.1, 6.2
Distribution	Plugin system	5.1
Distribution	CI	0.3
Distribution	Issue templates and contributing guide	0.4
Distribution	Demo video and GIFs	6.5
Distribution	Benchmark results	2.5
Distribution	Distinctive project name	6.3

Rule: if you finish a phase and any row assigned to it is not done or not verified, the phase is not done.

14. Kickoff prompt (paste this to any coding agent)
You are the lead engineer on this repository. Read PLAN.md fully, then docs/PROGRESS.md and docs/QUESTIONS.md if they exist.

Follow PLAN.md exactly:
1. Start with Task 0.1 (audit) and write docs/AUDIT.md. Do not write feature code before it exists.
2. Work through the tasks in order: Phase 0, then Phase 1A (the System Check, Review and Guided Setup wizard) FIRST, then the remaining phases in order.
3. Within a phase, continue from task to task without asking me. Stop only at a gate, when blocked, or when a decision is reserved for me (PLAN.md §10). At each gate write docs/GATE_REPORT_<n>.md and wait for my approval.
4. Obey every MUST and MUST NOT in PLAN.md §1. Preserve existing behavior and tests. Add tests for every feature. Never invent benchmark numbers or claim anything you did not run. Log unverified items in docs/PROGRESS.md.
5. Commit after each task as "[<task ID>] <summary>" and update docs/PROGRESS.md.
6. If something in PLAN.md conflicts with reality, write the problem and options in docs/QUESTIONS.md and continue with unblocked tasks.

Begin now with Task 0.1.
