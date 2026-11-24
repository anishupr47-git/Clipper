<p align="center">
  <img src="assets/logo.png" alt="Clipper Logo" width="480" />
</p>

<p align="center">
  <b>The Sovereign, 100% Local AI Video Clipping and Re-Framing Studio</b><br>
  Transform long-form YouTube videos, podcasts, and livestreams into high-retention vertical clips for TikTok, YouTube Shorts, Instagram Reels, and X.<br>
  <i>Completely Free &bull; Runs 100% Offline &bull; Zero Cloud Subscriptions &bull; Total Data Privacy</i>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Status-Production%20Ready-success?style=flat-square" alt="Status" />
  <img src="https://img.shields.io/badge/Tests-670%2B%20Passing%20(100%25)-brightgreen?style=flat-square" alt="Tests" />
  <img src="https://img.shields.io/badge/Privacy-100%25%20Local%20Offline-blueviolet?style=flat-square" alt="Privacy" />
  <img src="https://img.shields.io/badge/Security-OS%20Keychain%20(Windows%20Credential%20Manager)-blue?style=flat-square" alt="Security" />
  <img src="https://img.shields.io/badge/Cost-%240%20(No%20Monthly%20Fees)-green?style=flat-square" alt="Cost" />
  <img src="https://img.shields.io/badge/Hardware-NVIDIA%20NVENC%20%2B%20CPU-blue?style=flat-square" alt="Hardware" />
  <img src="https://img.shields.io/badge/License-MIT-lightgrey?style=flat-square" alt="License" />
</p>

---

## Overview

```
Long Stream / Video (16:9 Landscape)
        |
        v
[ CLIPPER AI ANALYSIS ENGINE ]
        |
        +---> Detects High-Energy Moments, Shouts, & Highlights
        +---> Identifies Streamer Facecam & Gameplay Action
        +---> Aligns Sentences & Word-Level Timing
        |
        v
[ DYNAMIC VERTICAL COMPOSITOR ]
        |
        +---> Mode 1: Full Canvas (100% of stream visible, zero cropping)
        +---> Mode 2: Facecam Stack (Webcam on top, full gameplay below)
        +---> Mode 3: Interactive Manual Crop (9:16 Cover, 1:1, 4:5, Custom)
        +---> Mode 4: Smart Tracking (Centers dynamic speakers)
        |
        v
[ PACKAGING & MULTI-PLATFORM PUBLISHER ]
        |
        +---> Word-by-Word Karaoke Subtitles with Custom Styles
        +---> Movable WYSIWYG Headline Banners (2x Supersampled PNGs)
        +---> 1-Click Assisted Upload (Explorer Reveal + Clipboard Copy)
        +---> Official Free API Uploaders & Persistent Local Scheduler
```

Clipper is an open-source, local-first artificial intelligence studio designed to turn long videos into viral vertical shorts. 

Most commercial clipping websites charge between 30 and 100 dollars every month, upload your private footage to external cloud servers, place you in long rendering queues, and blindly crop the center of your screen—cutting off essential gameplay maps, text, and context.

Clipper solves this entirely by running directly on your own computer. You get unlimited video processing, full privacy, and specialized framing layouts built specifically for streamers, gamers, and podcasters.

---

## Demonstration

<div align="center">
  <img src="assets/demo.gif" alt="Clipper Full Demonstration" width="90%" />
  <p><i>Full demonstration of Clipper automatically analyzing, framing, and generating ready-to-post clips from start to finish.</i></p>
  <p><a href="assets/demo.mp4"><b>Watch or download the high-definition video directly (assets/demo.mp4)</b></a></p>
</div>

---

## Key Features

### 1. Smart Highlight Discovery
Clipper scans your video for audience engagement signals without needing manual timestamps. It combines speech transcription, audio energy peaks (such as laughter, cheering, and shout reactions), visual scene cuts, and artificial intelligence reasoning to pick the most interesting segments.

### 2. Never Crop Out Context
Traditional editors cut a 9:16 vertical slice right out of the middle of a 16:9 widescreen video. This cuts off car chases, game health bars, mini-maps, and side characters. Clipper introduces verified, non-destructive framing:
* **Full Canvas Mode:** Keeps 100% of your widescreen video visible. The video sits in the center while the top and bottom are filled with a smooth, ambient blurred backdrop.
* **Facecam Stack Mode:** Places the streamer's reaction camera on top (35% of the screen) and the full, uncropped gameplay directly beneath it.
* **Auto Mode:** Intelligently inspects the video and chooses the right layout automatically.

### 3. Facecam Locator Ladder
Streamers place their webcams in different corners. Clipper uses a five-step locator ladder to find the camera anywhere on screen:
1. User-selected position or preset.
2. Saved channel memory profile.
3. Facial detection prioritizing corner quadrants while ignoring central game characters.
4. Movement boundary detection for VTubers and animated avatars.
5. Automatic fallback to full-screen preservation.

### 4. Interactive Manual Crop Tool
Need custom framing or zero black space?
* **8 Drag Handles:** Directly resize and move the crop window over the live video player.
* **Aspect Presets:** One-click presets for `Fill 9:16 (Cover)`, `Fit Whole Frame (Contain)`, `1:1 Square`, `4:5 Portrait`, or `Custom Freeform`.
* **Backdrop Controls:** Choose between ambient blur (-6% brightness), deep black, or custom solid colors.
* **Magnetic Snapping:** Snaps automatically to center (50%) and rule-of-thirds (33.3%, 66.7%).
* **Live Pixel Readout & Upscale Alerts:** Real-time feedback (`Crop 608x1080 at (656, 0) | Scale 1.78x`) with color-coded sharpness warnings (`Crisp <1.5x`, `Slightly Soft >1.5x`, `Soft Crop >2.5x`).
* **Unified Panel Model:** Strict mathematical invariants prevent non-uniform picture stretching or aspect distortion.

### 5. Movable Banners & Server-Rendered WYSIWYG Previews
* **Interactive Drag & Resize:** Position headline text badges anywhere on screen.
* **Design Presets:** `viral_pill` (bold red pill badge), `yellow_highlight` (high-contrast yellow block), `cyber_glow` (neon cyan glow), and `minimal_clean` (subtle dark pill).
* **Live Server Preview:** Instant transparent PNG rendering via `/api/overlays/preview` with 2x supersampling and bundled `Montserrat-ExtraBold`.
* **Multilingual & Complex Scripts:** Full support for Devanagari (Hindi, Nepali) and non-Latin typography.
* **Platform Safe-Zone Physics:** Instant warnings if banner overlaps top 220px or bottom 480px platform interface chrome.

### 6. Kinetic Subtitles in Safe Zones
Clipper creates word-by-word highlighted karaoke subtitles. Captions are positioned safely so they never overlap the video action and are never blocked by TikTok, Instagram, or YouTube Shorts interface buttons. Includes an in-browser word editor to fix typos directly in seconds.

### 7. Instant Re-Framing & Surgical Re-Render
Need to adjust your shot? Clipper preserves extracted cut segments on disk. Tweak zoom, pan sliders, crop boxes, or banners, and re-render only the final compositing stages in 3 to 5 seconds without re-downloading or re-transcribing.

### 8. Studio-Grade Audio Polish
Livestreams often suffer from screaming mic distortion and uneven volume. Clipper includes built-in soft limiting to catch loud spikes before applying loudness normalization (EBU R128 standard at -14 LUFS). Your final clips sound crisp, clear, and consistent.

### 9. Multi-Platform Publishing, Scheduling & 1-Click Assisted Upload
* **1-Click Assisted Upload (Zero Setup):** Don't want to create developer accounts? One click highlights the `.mp4` file in Windows Explorer, copies your formatted title/tags/pinned comment to your clipboard, and launches Creator Studio in your browser.
* **Multi-Platform Official Free APIs:** Direct in-app posting to YouTube Shorts, TikTok, Instagram Reels, and X (Twitter) with dry-run verification and daily quota tracking.
* **Persistent Local Scheduler:** Queue posts for specific dates and times with a persistent scheduler backed by SQLite that survives system reboots and sleep.
* **Sovereign OS Keychain Storage:** Credentials stored securely in Windows Credential Manager / macOS Keychain via Python `keyring`; zero cloud relay, masked status tokens (`...1234`), connection format tester.
* **In-App Token Setup Manual:** Step-by-step interactive walkthrough inside the webapp for obtaining free developer API keys across all 4 platforms.

### 10. Ask Your Stream (Natural-Language Speech Retrieval)
* **Instant Natural-Language Search:** Type what you want to find (*"when he rage quits"*, *"every time he screams"*, *"the car crash"*) and the timeline lights up with matching moments in well under a second.
* **100% Local & Free ($0 Vector DB):** Dense embeddings through local Ollama (`bge-m3` or `nomic-embed-text`) + BM25 keyword postings + RRF fusion + acoustic loudness boost + optional listwise LLM judge.
* **Two Search Modes:** **Find** (*"the best X"*: top-K high precision) and **All** (*"every time X"*: geometric elbow knee cutoff).
* **Clip-Ready Windows:** Search results snap automatically to natural sentence boundaries, ready to preview, open in editor, or clip with one click.
* **Keyboard Navigation:** Press `/` to focus search box, `n`/`N` to cycle through matches.

### 11. Click-to-Trim Timeline & Auto-Trim Assistant
* **Non-Destructive Multi-Segment Model:** A clip becomes an ordered list of kept intervals rather than a single in/out pair. The master source media is never touched.
* **Tactile Shortcuts:** Press `S` to split at playhead, `Delete` / `Backspace` to ripple-delete selected segment, `I` / `O` to set in/out points, and `Ctrl+Z` / `Ctrl+Y` for undo and redo.
* **Anti-Pop Concat Engine:** Video cuts use frame-accurate trims; audio tracks employ a seamless 30ms linear crossfade (`acrossfade=d=0.03:c1=tri:c2=tri`) to eliminate audio pops and clicks across segment joints.
* **Time Remapping:** Subtitles and Faster-Whisper word timestamps are automatically remapped through the segment piecewise function; text inside cut regions is cleanly purged.
* **Auto-Trim Assistant:** Scans candidate clips and highlights recommended cut regions as shaded overlays—catching leading/trailing dead air and hesitation pauses $\ge 0.7$s with zero silent deletion.
* **Platform Limit Warning:** Live duration readout turns bold Signal Vermilion when total edit duration exceeds 60.0s for vertical platforms.

### 12. Trend Scout Engine (Twitch & YouTube Stream Velocity)
* **Velocity Over Vanity:** Discover breakout livestreams across Twitch and YouTube ranked by viewership acceleration ($\Delta\text{Viewers}$ vs channel average, clips/hour, view velocity) rather than raw follower totals.
* **Dedicated "Rising" Tab:** Surfaces small and mid-tier streamers ($100\text{–}2{,}000\text{ viewers}$) experiencing sudden viral spikes ($+200\%\text{–}+800\%$).
* **Twitch `vod_offset` Chat Heatmap:** Applies Gaussian kernel density estimation (KDE) over chat-created clip timestamps to automatically extract high-density viral peaks without manual scrubbing.
* **Strict YouTube Quota Budgeter:** Limits YouTube Data API calls to $\le 4\text{ calls/hour}$ with a 30-minute cache to guarantee zero quota depletion.
* **Creator Ethics & Allowlist Gate:** Channels on your allowlist show green **"Approved"** badges and a direct **"Import Stream"** button. Unlisted channels display **"Needs Permission"** with a one-click polite outreach clearance message generator.

---

## How It Works

```mermaid
flowchart TD
    A["Source Media<br/>(YouTube, Twitch, Kick, or Local File)"] --> B["Local Audio Transcription<br/>(Faster-Whisper on GPU/CPU)"]
    A --> C["Video Feature Extraction<br/>(Face Detection, Scene Cuts, Energy)"]
    
    B --> D["Highlight Ranker<br/>(Local AI Reasoning)"]
    C --> D
    
    D --> E["Boundary Alignment<br/>(Snaps to Natural Pauses)"]
    
    E --> F{"Framing Selector"}
    F -->|"Streamer Cam Detected"| G["Facecam Stack<br/>(Webcam Top + Full Screen Bottom)"]
    F -->|"Gameplay or IRL Action"| H["Full Canvas<br/>(100% Uncropped + Ambient Blur)"]
    F -->|"Single Speaker"| I["Smart Track<br/>(Centered Talking Head)"]
    F -->|"Custom Crop Mode"| J["Interactive Crop<br/>(9:16 Cover, 1:1, or Custom)"]
    
    G --> K["Kinetic Subtitles & Audio Polish<br/>(Safe-Zone Captions + Soft Limiter)"]
    H --> K
    I --> K
    J --> K
    
    K --> L["Movable WYSIWYG Banners<br/>(Preset Styles + Live Server Preview)"]
    L --> M["Finished Deliverables & Assisted Upload<br/>(1-Click Explorer Reveal + Direct API Publishing)"]
```

---

## Layout Comparison

```
+---------------------------+       +---------------------------+       +---------------------------+
|     FULL CANVAS MODE      |       |    FACECAM STACK MODE     |       |    MANUAL CROP (9:16)     |
+---------------------------+       +---------------------------+       +---------------------------+
|   [ Ambient Blur Top ]    |       |   [ Streamer Webcam ]     |       |                           |
|   (Movable Banner Zone)   |       |   (Top 35% of Canvas)     |       |   FULL SCREEN COVER       |
+---------------------------+       +---------------------------+       |   (Focused Game/Action,   |
|                           |       |                           |       |    Zero Black Space)      |
|   100% FULL SCREEN        |       |   100% FULL GAMEPLAY      |       |                           |
|   (Zero Crop, Zero Loss)  |       |   (Uncropped Action)      |       |   [ Movable Banner ]      |
|                           |       |                           |       |                           |
+---------------------------+       +---------------------------+       +---------------------------+
|   [ Captions Safe Zone ]  |       |   [ Captions Safe Zone ]  |       |   [ Captions Safe Zone ]  |
+---------------------------+       +---------------------------+       +---------------------------+
|   [ Platform UI Space ]   |       |   [ Platform UI Space ]   |       |   [ Platform UI Space ]   |
+---------------------------+       +---------------------------+       +---------------------------+
```

---

## Quickstart Guide

### Option 1: One-Click Desktop Launcher (Windows - Recommended)

Effortlessly launch AutoClipper with zero terminal commands:

1. Clone or download this repository:
   ```bash
   git clone https://github.com/anishupr47-git/Clipper.git
   cd Clipper
   ```
2. Double-click **`launch.bat`** in the repository root.
3. The launcher will automatically:
   - Verify/bootstrap your virtual environment and dependencies.
   - Start the local Ollama background engine.
   - Run the **Auto-Diagnostic First-Run Wizard** (probes hardware, pre-caches Whisper, selects the optimal VRAM-safe model tier, and verifies disk space).
   - Guard against port collisions and automatically open the Swiss Hardware Studio at `http://127.0.0.1:8000` in your default browser.

#### Pinned Desktop & Start Menu Shortcut
To create a clean, high-resolution desktop icon with the authentic Swiss geometric Clipper brand mark:
```bash
autoclipper shortcut
# Or directly via PowerShell:
powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1
```

---

### Option 2: Docker Setup (Cross-Platform)

Run Clipper inside an isolated container with all libraries pre-installed:

```bash
# For computers with an NVIDIA Graphics Card
docker compose up autoclipper-gpu

# For computers using standard CPU
docker compose up autoclipper-cpu
```

Once started, open `http://127.0.0.1:8000` in your web browser.

---

### Option 3: Manual Installation (Developers)

```bash
# 1. Clone the repository
git clone https://github.com/anishupr47-git/Clipper.git
cd Clipper

# 2. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate      # On Windows
# source .venv/bin/activate # On macOS or Linux

# 3. Install dependencies in editable mode
pip install -e .

# 4. Run First-Run Setup & Calibration Wizard
autoclipper setup

# 5. Start the web application
uvicorn autoclipper.webapp:app --host 127.0.0.1 --port 8000
```

---

## Command Line Interface (CLI)

For creators who prefer automation scripts or terminal workflows, Clipper provides direct console commands:

```bash
# Process a video link and export the top 3 vertical clips
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --top 3

# Process a local file with full canvas preservation
autoclipper run "C:\Videos\stream.mp4" --framing full_fit --aspect 9:16

# Run completely on CPU without graphics card acceleration
autoclipper run "C:\Videos\podcast.mp4" --cpu

# Run system diagnostic checks
autoclipper doctor

# Run first-run setup wizard or force hardware recalibration
autoclipper setup --reconfigure

# Generate Windows Desktop and Start Menu shortcut with brand icon
autoclipper shortcut
```

---

## Output Organization

All generated files are saved neatly in the `output/` folder organized by video title or ID:

```
output/
  posts.csv                  # Persistent audit log tracking all posted clips and timestamps
  video_identifier/
    clip_0.mp4               # Finalized 1080x1920 vertical video clip
    clip_0_provenance.json   # Exact framing coordinates, SHA-256 hash, and render audit log
    framing_0.json           # Unified Panel Model geometry specification (crop, backdrop, overlays)
    clip_1.mp4               # Second highlight clip
    contact_sheet.jpg        # Visual preview grid of all clips
    report.md                # Markdown summary report with timestamps and retention scores
    upload_metadata.json     # Ready-to-copy titles, descriptions, hashtags, and pinned comments
    posted.json              # Post-upload timestamp triggering 48-hour retention grace buffer
    quick_post_packs/        # Offline 1-click platform text bundles and safe-zone guides
```

---

## Hardware Performance Matrix

Clipper automatically adapts its processing speed based on your computer hardware:

| Hardware Tier | Typical Setup | Transcription Engine | AI Logic Engine | Render Encoder | 60-Minute Video Processing Time |
|---|---|---|---|---|---|
| High-End | NVIDIA RTX 4070 / 4080 / 3080+ | Faster-Whisper (float16) | Qwen 2.5 14B (GPU) | NVENC Hardware Acceleration | Under 4.5 Minutes |
| Mid-Range | NVIDIA RTX 3060 / 4060 / Apple Silicon | Faster-Whisper (float16) | Qwen 2.5 7B (GPU) | NVENC / VideoToolbox | Under 7.5 Minutes |
| Budget GPU | GTX 1660 / RTX 3050 (6GB VRAM) | Faster-Whisper (int8) | Qwen 2.5 1.5B (GPU) | NVENC Fast Profile | Under 12.0 Minutes |
| CPU Only | Intel Core i7 / AMD Ryzen 7 | Faster-Whisper (int8) | Qwen 2.5 1.5B (CPU) | Multi-Threaded libx264 | 20 to 25 Minutes |

---

## Frequently Asked Questions

#### Does Clipper send any of my data to the internet?
No. All transcription, facial analysis, text processing, and video rendering happen entirely on your computer hardware. No video, audio, or metadata ever leaves your machine.

#### Can I clip videos longer than three or four hours?
Yes. Clipper includes an automated fallback system designed for multi-hour streams. Even during long, quiet gaming sessions, it identifies the relative best moments and ensures you always receive high-quality candidate clips.

#### Can I use this for podcasts and talking head videos?
Yes. When Clipper detects two distinct alternating speakers, it switches to a duo-stack view. When it detects a single host, it uses smart tracking with dead-zone stabilization so the camera smoothly follows the speaker without jitter.

#### What are the minimum system requirements?
* Windows 10/11, macOS, or Linux.
* 16 GB of system RAM.
* 15 GB of free disk space.
* An NVIDIA graphics card with at least 6 GB of VRAM is recommended for the fastest rendering speeds, but standard CPU mode is fully supported.

---

## Documentation

* [docs/TOKEN_SETUP_GUIDE.md](docs/TOKEN_SETUP_GUIDE.md) - Step-by-step guide for setting up free API access tokens for YouTube, TikTok, Instagram, and X (plus 1-click Assisted Upload).
* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - Deep dive into code architecture and pipeline stages.
* [docs/BENCHMARKS.md](docs/BENCHMARKS.md) - Real hardware speed measurements and benchmark logs.
* [docs/PRIVACY.md](docs/PRIVACY.md) - Sovereign local data policy.
* [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) - Common solutions for audio and display setups.
* [docs/PROGRESS.md](docs/PROGRESS.md) - Complete roadmap and implementation history.

---

## License

This project is licensed under the [MIT License](docs/COPYRIGHT.md). You are free to use, modify, and distribute it for personal and commercial content creation.
