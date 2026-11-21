# 🎬 AutoClipper

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11 | 3.12" />
  <img src="https://img.shields.io/badge/GPU-RTX%20CUDA%20%2B%20NVENC-76B900?style=for-the-badge&logo=nvidia&logoColor=white" alt="NVIDIA CUDA + NVENC" />
  <img src="https://img.shields.io/badge/Cost-%240%2Fmonth%20(100%25%20Local)-00C853?style=for-the-badge" alt="$0 Cost" />
  <img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="MIT License" />
  <img src="https://img.shields.io/badge/UI-Netflix%20Dark%20Mode-E50914?style=for-the-badge" alt="Netflix Theme" />
</p>

<p align="center">
  <b>The Autonomous, 100% Local AI Video Clipping Engine.</b><br>
  Turn long-form YouTube videos, podcasts, and streams into high-retention vertical clips for <b>YouTube Shorts</b>, <b>TikTok</b>, <b>Instagram Reels</b>, and <b>Twitter/X</b>.<br>
  <i>Zero Cloud APIs &bull; Zero Monthly Subscriptions &bull; 100% Private &bull; Hardware NVENC Accelerated.</i>
</p>

---

## ⚡ What is AutoClipper?

AutoClipper is an end-to-end, production-grade video repurposing tool designed to run completely on your own machine. Unlike SaaS clippers that charge monthly subscriptions, upload your video to third-party servers, and impose arbitrary rendering queues, AutoClipper delivers studio-quality clips locally in seconds.

### Why AutoClipper?

- **100% Local & $0/month:** Powered by local Ollama (`qwen2.5:14b`), Faster-Whisper (`large-v3-turbo`), OpenCV YuNet, and FFmpeg NVENC. No OpenAI API keys, no cloud compute bills, and no telemetry.
- **Lightning Stream Mode:** Direct extraction of YouTube timed tokens/subtitles in seconds—saving 100% of Whisper GPU transcription time when native subs exist!
- **Surgical Section Downloads:** Uses `yt-dlp` section cutting to fetch only the exact candidate clip range (+/- 2.0s buffer) in high-compatibility AVC1/H.264 video, eliminating multi-gigabyte source video downloads.
- **Multi-Platform Aspect Ratios:** Render in **9:16 Vertical**, **16:9 Landscape**, **1:1 Square**, or **4:5 Portrait** with platform-safe caption placement.
- **Kinetic ASS Karaoke Subtitles:** Frame-accurate word-by-word yellow highlighted subtitles rendered with Montserrat ExtraBold typography in platform-safe zones.
- **Smart Framing & Face Tracking:** OpenCV YuNet face detection with 7-stage zero-phase smoothing, intelligent face clustering, and auto-switching (`TRACK`, `STACK`, `BLUR`).
- **Stacked CTA & Outro Suite:** Overlay custom call-to-actions, split-screen bottom video loops (e.g., Minecraft parkour, gameplay, or branded motion graphics), and append branded outros with crossfades.
- **Auto Caption & Viral Metadata Generator:** Generates viral titles, attention-grabbing hook banners, copy-paste social captions (complete with emojis and spaced hashtags), pinned comments, and targeted hashtags.
- **One-Click VRAM & Memory Reclamation:** Instant GPU memory release endpoint (`/api/clear`) that deterministically offloads LLM weights and purges CUDA cache.
- **Dual Interfaces:** Modern Netflix-themed Web UI (`http://127.0.0.1:8000`) with live SSE progress logs and interactive clip cards, plus an ergonomic CLI (`autoclipper run`).

---

## 🏗️ Architecture & Pipeline Flow

AutoClipper executes a 10-stage sequential pipeline engineered for maximum throughput and deterministic GPU memory management:

```mermaid
flowchart TD
    Start(["Input: YouTube URL or Local MP4"]) --> HK0["0. Pre-Flight Disk Sweep & Retention Purge"]
    HK0 --> Ingest["1. Ingest & Heatmap Signal Extraction\n(yt-dlp metadata + engagement peaks)"]
    
    Ingest --> SubsCheck{"Native Timed Subs Available?"}
    SubsCheck -- Yes (Lightning Mode) --> DirectSubs["2a. Parse YouTube Timed Tokens\n(0s Whisper execution time)"]
    SubsCheck -- No --> WhisperASR["2b. Isolated Faster-Whisper ASR\n(Dedicated child process -> 100% VRAM release)"]
    
    DirectSubs --> TextIndex["3. Text Index & Sentence Chunking"]
    WhisperASR --> TextIndex
    
    TextIndex --> LLMExtract["4. Local LLM Moment Extraction (Ollama Qwen2.5-14B)\n(Reason-first candidate identification)"]
    LLMExtract --> FeatureFusion["5. Multi-Modal Signal Fusion\n(Audio RMS Energy + Heatmap Peaks + Heuristic Bonuses)"]
    FeatureFusion --> LLMRerank["6. Listwise Judge Reranking & 8-Style Hook Synthesis\n(Deterministic llm.unload() before NVENC)"]
    
    LLMRerank --> SurgicalCut["7. Surgical Section Cut & Transcode\n(yt-dlp range download or FFmpeg keyframe cut)"]
    SurgicalCut --> Tracking["8. OpenCV YuNet Face Detection\n(6 fps sampling + 7-stage Savitzky-Golay/EMA smoothing)"]
    Tracking --> SubtitleGen["9. Dynamic ASS Subtitle & Hook Pill Generation\n(Adaptive safe zones for 9:16, 16:9, 1:1, 4:5)"]
    
    SubtitleGen --> NVENC["10. High-Speed NVENC Composition & EBU R128 Audio Normalization\n(Crop/Stack/Blur + Captions + Pill + Bottom CTA + Outro)"]
    NVENC --> Package["11. Packaging & Automated Metadata\n(upload_metadata.json + contact_sheet.jpg + report.md + posts.csv)"]
    Package --> Complete(["Upload-Ready Clips Delivered"])
```

---

## 🌟 Key Features

### 1. Multi-Platform Aspect Ratios
AutoClipper seamlessly adapts to any content platform:
- **`9:16` Vertical (1080x1920):** TikTok, YouTube Shorts, Instagram Reels.
- **`16:9` Landscape (1920x1080):** YouTube standard, Desktop, Twitter/X.
- **`1:1` Square (1080x1080):** Instagram Feed, LinkedIn, Facebook.
- **`4:5` Portrait (1080x1350):** Instagram Feed, Facebook portrait.

All subtitle styling, font sizes, vertical margins, and face tracking windows automatically adjust per aspect ratio to maintain platform safe zones (avoiding username overlays, like/comment buttons, and title bars).

### 2. Kinetic Karaoke Subtitles & Hook Pill
- **Word-by-Word Highlight:** High-retention yellow highlight animation generated directly into `.ass` subtitle streams.
- **Top Hook Banner Pill:** Pillow-rendered rounded pill banner with auto-shrinking text to keep the hook visible for the opening 3 seconds.
- **Custom Fonts:** Clean Montserrat ExtraBold typography rendered with drop-shadows and outline strokes for 100% readability against any background.

### 3. Stacked CTA & Outro Suite
- **Split-Screen Bottom CTA Video:** Stack a custom video loop (e.g. mobile gameplay or background clip) below the primary speaker with custom split heights.
- **Text CTA Overlay:** Display a targeted call-to-action banner during the final seconds of the clip.
- **Automatic Outro Appending:** Seamlessly splice a branded outro `.mp4` onto the end of each rendered clip with standardized audio sample rates and video resolutions.

### 4. 100% Automated Copy-Paste Social Metadata
Every generated clip is accompanied by an upload package ready for publishing:
- **Viral Title:** Optimized for high click-through rates.
- **Hook Headline:** Punchy ALL-CAPS hook banner.
- **Copy-Paste Caption:** Pre-formatted description with line breaks, call-to-action, and spaced hashtags.
- **Pinned Comment:** Conversation-starting prompt designed to trigger algorithmic comment replies.
- **Targeted Hashtags:** Niche, high-traffic tags matched to the clip content.

### 5. One-Click VRAM & Memory Reclamation
Video rendering and LLM reasoning both demand GPU memory. AutoClipper eliminates Out-Of-Memory (OOM) errors through:
- **Deterministic VRAM Sequencing:** Ollama models are explicitly unloaded (`keep_alive: 0`) before NVENC rendering starts.
- **Process-Isolated Whisper:** Faster-Whisper runs inside an isolated subprocess, ensuring complete GPU reclamation upon exit.
- **Web UI Clear Button (`/api/clear`):** Instantly purge lingering GPU weights and invoke Python/CUDA garbage collection with a single click.

---

## 🚀 Installation & Setup

### Prerequisites

| Component | Minimum Version | Description |
|---|---|---|
| **Operating System** | Windows 10/11 or Linux | Tested thoroughly on Windows 11 |
| **Python** | 3.11 or 3.12 | Recommended via `uv` or standard venv |
| **GPU** | NVIDIA RTX (6 GB+ VRAM) | CUDA Compute Capability $\ge 7.5$ with NVENC |
| **FFmpeg** | FFmpeg 7+ with NVENC | `ffmpeg` and `ffprobe` accessible on system `PATH` |
| **Ollama** | Latest | Running locally with `qwen2.5:14b` model |
| **Deno** | Latest (optional) | Recommended by yt-dlp for JS challenge solving |

### 1. Clone the Repository

```bash
git clone https://github.com/anishupr47-git/Clipper.git
cd Clipper
```

### 2. Set Up Virtual Environment

Using `uv` (recommended for blazing fast dependency resolution):
```bash
# Install uv if not already present
pip install uv

# Create and sync virtual environment
uv venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Linux/macOS

uv pip install -e .
```

Or using standard `pip`:
```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Linux/macOS

pip install -e .
```

### 3. Install Ollama & Pull the Model

Download Ollama from [ollama.ai](https://ollama.ai) and start the server:
```bash
ollama pull qwen2.5:14b
```

### 4. Verify Environment (Pre-Flight Doctor)

Run the built-in diagnostic tool to ensure CUDA, NVENC, FFmpeg, Ollama, and font assets are configured correctly:

```bash
autoclipper doctor
```

Output:
```
✓ Config: config.yaml loaded cleanly
✓ CUDA: NVIDIA GeForce RTX GPU detected
✓ NVENC: h264_nvenc encoder operational
✓ FFmpeg: Version 7.1 detected
✓ Ollama: qwen2.5:14b model loaded and responding
✓ Assets: Montserrat ExtraBold font verified
✓ All diagnostics passed! AutoClipper is ready to clip.
```

---

## 🖥️ Usage

AutoClipper provides two flexible ways to work: a **Modern Web Application** and a **Scriptable CLI**.

### 1. Modern Web Application (Recommended)

Launch the Netflix-styled dark mode dashboard:

```bash
autoclipper serve
```

Then open your browser to **[http://127.0.0.1:8000](http://127.0.0.1:8000)**.

#### Features:
- **One-Click URL Processing:** Paste any YouTube URL or local video path.
- **Aspect Ratio Selector:** Toggle between 9:16, 16:9, 1:1, or 4:5.
- **Custom Bottom Video & Outro:** Select secondary gameplay video or outro clip with a click.
- **Live SSE Event Log:** Real-time visual progress stream showing Ingest, ASR, LLM Reasoning, Tracking, and NVENC rendering.
- **Dynamic In-Browser Players:** Preview generated clips directly in the browser with audio and custom playback speeds.
- **One-Click Metadata Copy:** Copy viral title, description, or hashtags directly to your clipboard.
- **One-Click Clear:** Instantly release GPU VRAM and reset pipeline memory.

---

### 2. Command Line Interface (CLI)

The CLI offers complete programmatic control for automations and terminal workflows:

#### Basic Run (Top 3 Shorts in 9:16 Vertical)
```bash
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --top 3
```

#### Multi-Aspect Ratio Selection
```bash
# Landscape (16:9) for YouTube Longform or Twitter
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --aspect 16:9

# Square (1:1) for Instagram Feed or LinkedIn
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --aspect 1:1

# Portrait (4:5) for Facebook / Instagram Feeds
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --aspect 4:5
```

#### Custom Call-to-Action & Outro
```bash
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 \
  --top 2 \
  --aspect 9:16 \
  --cta-text "Follow @MyChannel for daily clips!" \
  --cta-video path/to/bottom_gameplay.mp4
```

#### Review & Inspector Mode
Inspect generated clips, review metadata, and verify output files:
```bash
autoclipper review rtZ1B4LiRG4
```

#### Mark Video as Published
Starts the 48-hour retention grace buffer before workspace cleanup:
```bash
autoclipper posted rtZ1B4LiRG4
```

#### Disk Storage Sweep & Telemetry
```bash
# Check free headroom and telemetry
autoclipper stats

# Clean workspace storage enforce minimum 15 GB free space
autoclipper clean
```

---

## 📦 Output Structure

When a job completes, all deliverables are packaged into `output/<video_id>/`:

```
output/
  rtZ1B4LiRG4/
    clip_0.mp4               # Rendered 1080x1920 vertical clip #1
    clip_1.mp4               # Rendered 1080x1920 vertical clip #2
    clip_2.mp4               # Rendered 1080x1920 vertical clip #3
    contact_sheet.jpg        # 3x3 frame preview sheet
    report.md                # Markdown audit log with moment timestamps
    upload_metadata.json     # Structured titles, captions, hashtags, & hooks
  posts.csv                  # Global publishing tracking spreadsheet
```

### Sample `upload_metadata.json`

```json
[
  {
    "clip_id": "clip_0",
    "title": "Why Isn't This In House Rules?",
    "caption": "Why Isn't This In House Rules?\n\nWait until you see this... Drop your thoughts in the comments! 👇\n#HouseRulesBattle #ResidentRant #PrisonHumor",
    "description": "Why Isn't This In House Rules?\n\nSource: Gamer's Little Playground\n\n#HouseRulesBattle #ResidentRant #PrisonHumor",
    "hook": "WHY NOT IN HOUSE RULES",
    "pinned_comment": "Is this really a rule or just a rant?",
    "hashtags": [
      "#HouseRulesBattle",
      "#ResidentRant",
      "#PrisonHumor"
    ],
    "start": 295.7,
    "end": 335.8,
    "framing": "TRACK"
  }
]
```

---

## ⚙️ Configuration (`config.yaml`)

All pipeline behaviors can be customized via `config.yaml` or environment variable overrides:

```yaml
# LLM Engine
model: "qwen2.5:14b"
num_ctx: 16384
ollama_url: "http://127.0.0.1:11434"

# Subtitle Styling
caption_font: "Montserrat ExtraBold"
caption_size: 42
caption_color: "&H00FFFFFF"     # White primary text
caption_highlight: "&H0000FFFF" # Vibrant yellow highlight

# Video Rendering
crf: 18
preset: "p5"                    # NVENC high quality preset
min_free_gb: 15.0               # Minimum SSD free space headroom
posted_grace_hours: 48.0        # Grace buffer before posted clips can be purged
keep_source: true               # Retain source video for rapid instant reruns
```

---

## 🧪 Testing & Verification

AutoClipper maintains a comprehensive test suite covering all modules, CLI commands, rendering pipelines, and web endpoints:

```bash
# Run all unit tests
pytest tests/unit

# Run specific subsystem tests
pytest tests/unit/test_render.py
pytest tests/unit/test_webapp.py
pytest tests/unit/test_cli.py
pytest tests/unit/test_review.py
```

**Test Status:** `174 passed, 2 skipped` (100% green).

---

## 🛡️ Privacy, Safety & Copyright

1. **Zero External Calls:** Video bytes and transcription data never leave your computer.
2. **Deterministic VRAM Safety:** GPU resources are isolated and released deterministically, preventing out-of-memory lockups.
3. **Creator Attribution:** Always credit original content creators. AutoClipper automatically formats source channel attribution lines directly in all generated metadata and captions.

---

## 📄 License

Licensed under the [MIT License](LICENSE).  
- Typography: Montserrat Font licensed under the [SIL Open Font License](http://scripts.sil.org/OFL).  
- Face Detection: OpenCV Zoo YuNet licensed under Apache 2.0.  
- Models: Ollama & Qwen 2.5 licensed under Apache 2.0; Faster-Whisper licensed under MIT.
