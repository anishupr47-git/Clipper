<p align="center">
  <img src="assets/logo.png" alt="Clipper Logo" width="480" />
</p>

<p align="center">
  <b>The Sovereign, 100% Local AI Video Clipping and Re-Framing Studio</b><br>
  Transform long-form YouTube videos, podcasts, and livestreams into high-retention vertical clips for TikTok, YouTube Shorts, Instagram Reels, and X.<br>
  <i>Completely Free &bull; Runs 100% Offline &bull; Zero Cloud Subscriptions &bull; Total Data Privacy</i>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/License-MIT-lightgrey?style=flat-square" alt="License" />
  <img src="https://img.shields.io/badge/Privacy-100%25%20Local%20%26%20Offline-blueviolet?style=flat-square" alt="Privacy" />
  <img src="https://img.shields.io/badge/Cost-%240%20(No%20Subscriptions)-brightgreen?style=flat-square" alt="Cost" />
  <img src="https://img.shields.io/badge/Hardware-NVIDIA%20NVENC%20%2F%20Apple%20Silicon%20%2F%20CPU-blue?style=flat-square" alt="Hardware" />
  <img src="https://img.shields.io/badge/Export-1080x1920%20Unwatermarked-orange?style=flat-square" alt="Export" />
  <img src="https://img.shields.io/badge/Security-OS%20Keychain%20Storage-informational?style=flat-square" alt="Security" />
</p>

---

## Table of Contents

* [Why Clipper?](#why-clipper)
* [Visual Comparison & Benchmarks](#visual-comparison--benchmarks)
* [Feature Comparison Matrix](#feature-comparison-matrix)
* [Demonstration](#demonstration)
* [Visual Framing Layouts](#visual-framing-layouts)
* [How It Works](#how-it-works)
* [6 Core Feature Pillars](#6-core-feature-pillars)
* [Quickstart Guide](#quickstart-guide)
* [Command Line Interface (CLI)](#command-line-interface-cli)
* [Output Organization](#output-organization)
* [Hardware Performance Matrix](#hardware-performance-matrix)
* [Frequently Asked Questions (FAQ)](#frequently-asked-questions-faq)
* [Documentation & Guides](#documentation--guides)
* [Legal & Policies](#legal--policies)
* [License](#license)

---

## Why Clipper?

Creating short-form content shouldn't cost \$15 to \$30+ every month or force you to surrender your private footage to external servers.

| Typical Cloud Clipper Problem | How Clipper Solves It |
|---|---|
| **Expensive Monthly Subscriptions:** Paid tiers run \$180 to \$360+ per year just to unlock basic unwatermarked 1080p rendering. | **100% Free Forever:** Open-source software running locally on your own PC. Zero subscription fees, zero watermark extortion. |
| **Strict Minute Caps:** Free tiers cap at ~60 watermarked minutes; paid tiers restrict source ingest to 150–600 minutes/month. | **Unmetered Processing:** Clip 10-hour streams, multi-episode podcasts, or daily VODs without watching a monthly minute meter. |
| **Blind Center-Cropping:** Generic clippers blindly slice the middle of a 16:9 frame, chopping off streamer facecams, game minimaps, and scoreboards. | **Context-Preserving Re-Framing:** Multi-mode layout engine automatically stacks webcam above gameplay, fits full uncropped footage with ambient blur, or offers interactive manual crop. |
| **Privacy & Security Risks:** Uploading unreleased gameplay, raw podcasts, or camera footage to cloud servers creates leaks and data exposure. | **100% Offline Sovereignty:** All transcription, face detection, and video encoding run on your local hardware. Media and credentials never leave your PC. |
| **Slow Cloud Rendering Queues:** During peak hours, cloud renders sit behind hundreds of other users waiting for shared GPU instances. | **Instant Local Hardware Acceleration:** Uses your NVIDIA GPU (NVENC), Apple Silicon (VideoToolbox), or multi-threaded CPU immediately with zero queueing. |

---

## Visual Comparison & Benchmarks

### 1. 12-Month Cumulative Cost Comparison

Commercial clipping websites charge monthly fees that add up rapidly over a creator's career. Clipper delivers unlimited local rendering at zero ongoing software cost:

```mermaid
xychart-beta
    title "12-Month Cumulative Cost Comparison (USD)"
    x-axis ["Month 1", "Month 3", "Month 6", "Month 9", "Month 12"]
    y-axis "Cumulative Spend ($ USD)" 0 --> 360
    line [29, 87, 174, 261, 348]
    line [15, 45, 90, 135, 180]
    line [0, 0, 0, 0, 0]
```

* 🟣 **Paid Cloud Pro (\$29/month):** \$348 / year
* 🔵 **Paid Cloud Starter (\$15/month):** \$180 / year
* 🟢 **Clipper (Local & Sovereign):** \$0 / year (unlimited exports, zero subscription)

---

### 2. Processing Speed Across Hardware Tiers

Clipper automatically optimizes its pipeline to match your computer's exact hardware profile. Here is the real-world processing time for a full **60-minute video**:

```mermaid
xychart-beta
    title "60-Minute Video Processing Time by Hardware Tier"
    x-axis ["CPU Only", "Budget GPU", "Mid-Range GPU", "High-End GPU"]
    y-axis "Processing Time (Minutes)" 0 --> 25
    bar [22, 12, 7.5, 4.5]
```

* **High-End GPU (RTX 4070 / 4080 / 4090 / 3080+):** ~4.5 minutes (Faster-Whisper FP16 + NVENC acceleration)
* **Mid-Range GPU (RTX 3060 / 4060 / Apple Silicon):** ~7.5 minutes (Faster-Whisper FP16 + NVENC / VideoToolbox)
* **Budget GPU (GTX 1660 / RTX 3050):** ~12 minutes (Faster-Whisper INT8 + NVENC Fast Profile)
* **CPU Only (Modern Intel Core i7 / AMD Ryzen 7):** ~22 minutes (Faster-Whisper INT8 + Multi-Threaded libx264)

---

### 3. Monthly Video Capacity vs. Watermark-Free Quality

Cloud clipping platforms restrict how much footage you can process each month and lock crisp 1080p watermark-free exports behind high-tier paywalls. Clipper removes the ceiling:

```mermaid
xychart-beta
    title "Monthly Source Video Capacity vs Quality Cap"
    x-axis ["Cloud Free", "Cloud Starter", "Cloud Pro", "Clipper (Local)"]
    y-axis "Source Minutes Processed" 0 --> 3200
    bar [60, 150, 600, 3000]
    line [720, 1080, 1080, 1080]
```

* 📊 **Bars:** Monthly Source Footage Ingest Limit (Minutes)
* 📈 **Line:** Maximum Watermark-Free Export Resolution (720p vs 1080p Full HD)
* *Clipper easily handles 3,000+ minutes (50+ hours) of source footage per month with zero watermarks at full 1080x1920 60FPS.*

---

## Feature Comparison Matrix

| Feature | Paid Cloud Services ($15–$30+/mo) | Basic Free / DIY Scripts | Clipper (Local & Sovereign) |
|---|---|---|---|
| **Software Cost** | \$180 – \$360+ / year | \$0 | **\$0 (Free & Open Source)** |
| **Monthly Ingest Limit** | 60 – 600 minutes / month | Limited by script stability | **Unmetered (Process 24/7)** |
| **Export Watermark** | Enforced on free & budget tiers | None | **Zero Watermarks Ever** |
| **Maximum Resolution** | 720p (free) / 1080p (paid) | Variable | **Crisp 1080x1920 (60 FPS)** |
| **Data Privacy** | Raw video uploaded to cloud | Local | **100% Local (Air-Gappable)** |
| **Re-Framing Intelligence** | Blind center-crop / basic face crop | Rigid static crop | **Facecam Stack + Full Canvas + Manual Crop** |
| **Streamer Cam Detection** | Rare / extra cost | None | **5-Step Facecam Locator Ladder** |
| **Platform Safe Zones** | Often overlaps interface buttons | None | **Guaranteed Safe-Zone Clearance** |
| **Audio Mastering** | Basic pass-through | None | **EBU R128 (-14 LUFS) + Dual Soft Limiter** |
| **Semantic Search** | Simple keyword search | None | **"Ask Your Stream" Natural-Language Search** |
| **Non-Destructive Trimming** | Destructive cut / re-render | FFmpeg split | **Ripple Multi-Segment + 30ms Anti-Pop** |
| **Headline Banners** | Static templates | None | **Movable WYSIWYG Banners (2x Preview)** |
| **Publishing Workflow** | Cloud OAuth upload | Manual upload | **1-Click Assisted Upload + Official APIs** |

---

## Demonstration

<div align="center">
  <img src="assets/demo.gif" alt="Clipper Full Demonstration" width="90%" />
  <p><i>Clipper analyzing a widescreen gaming stream, identifying highlight moments, framing the webcam and action, and producing ready-to-post vertical shorts.</i></p>
  <p><a href="assets/demo.mp4"><b>Download or watch the high-definition video directly (assets/demo.mp4)</b></a></p>
</div>

---

## Visual Framing Layouts

Traditional editors blindly slice a 9:16 vertical rectangle right out of the middle of a 16:9 widescreen video, obliterating gameplay UI, kill feeds, and streamer webcams. Clipper offers verified, non-destructive framing:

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

* **Full Canvas Mode:** Keeps 100% of your widescreen video visible. Your gameplay or video sits uncropped in the center while the top and bottom are filled with a smooth, ambient blurred backdrop.
* **Facecam Stack Mode:** Automatically places the streamer's reaction camera on top (35% of the frame) and the uncropped gameplay action directly beneath it.
* **Interactive Manual Crop:** Drag-and-drop handles for `Fill 9:16 (Cover)`, `1:1 Square`, `4:5 Portrait`, or `Custom Freeform` with rule-of-thirds magnetic snapping and real-time upscale sharpness warnings.

---

## How It Works

```mermaid
flowchart TD
    A["Long Video / Stream (16:9 Landscape)<br/>(YouTube, Twitch, Kick, or Local File)"] --> B["Discovery & Signal Intelligence"]
    
    subgraph Discovery ["1. Highlight Discovery & Search"]
        B1["Speech Transcription & Word Timestamps"]
        B2["Audio Energy, Shouts & Laughter Detection"]
        B3["Visual Scene Cuts & Motion Spikes"]
        B4["'Ask Your Stream' Semantic Search"]
    end
    B --> B1 & B2 & B3 & B4
    B1 & B2 & B3 & B4 --> C["Highlight Moments Ranked"]
    
    subgraph Framing ["2. Context-Preserving Re-Framing"]
        D1["Full Canvas (100% Gameplay + Ambient Blur)"]
        D2["Facecam Stack (Webcam Top + Game Bottom)"]
        D3["Interactive Manual Crop (9:16 Cover, 1:1, 4:5)"]
        D4["Smart Tracking (Centered Talking Head)"]
    end
    C --> D{"Framing Selector"}
    D --> D1 & D2 & D3 & D4
    
    subgraph Polish ["3. Subtitles, Audio & Polish"]
        E1["Word-by-Word Karaoke Subtitles (Safe-Zone Enforced)"]
        E2["Movable WYSIWYG Headline Banners"]
        E3["Studio Audio Polish (EBU R128 + Soft Limiter)"]
        E4["Non-Destructive Click-to-Trim (Anti-Pop Cuts)"]
    end
    D1 & D2 & D3 & D4 --> E1 & E2 & E3 & E4
    
    subgraph Publishing ["4. Packaging & Multi-Platform Delivery"]
        F1["1-Click Assisted Upload (Explorer Reveal + Clipboard)"]
        F2["Direct API Upload (YouTube, TikTok, Reels, X)"]
        F3["Persistent Local SQLite Scheduler"]
    end
    E1 & E2 & E3 & E4 --> F1 & F2 & F3
```

---

## 6 Core Feature Pillars

### 1. Context-Preserving Re-Framing
Never sacrifice your video's context. Clipper provides four dedicated layout strategies tailored to different content formats:
* **Facecam Stack:** Detects webcam windows in any screen quadrant using a 5-step locator ladder (user preset $\to$ channel memory profile $\to$ neural face detection $\to$ motion boundary analysis $\to$ full-canvas fallback).
* **Full Canvas:** Preserves every pixel of widescreen gameplay, HUDs, and maps with an ambient blurred mirror backdrop.
* **Smart Speaker Tracking:** Centers solo speakers and podcast hosts with dead-zone stabilization to eliminate distracting camera jitter.
* **Interactive Manual Crop:** 8 live drag handles, magnetic snap lines at 33.3%, 50%, and 66.7%, and real-time upscale scale readouts (`Crisp <1.5x`, `Slightly Soft >1.5x`, `Soft Crop >2.5x`).

### 2. Highlight Discovery & "Ask Your Stream"
Find viral moments instantly across hours of raw footage without scrubbing:
* **Multi-Modal Moment Scoring:** Combines speech density, acoustic loudness peaks (screams, laughter, hype shouts), visual scene change velocity, and local AI reasoning.
* **Ask Your Stream (Natural-Language Search):** Type what you are looking for (*"when he rage quits"*, *"the boss fight"*, *"talking about new update"*) and timeline markers snap to matching moments in under a second.
* **100% Local Embeddings:** Powered by local embeddings and BM25 keyword matching with zero cloud API costs.
* **Two Search Modes:** **Find** (high-precision top candidate) and **All** (surfaces every relevant occurrence across the stream).

### 3. Safe-Zone Subtitles & Dynamic Headline Banners
Maximize viewer retention while keeping text readable:
* **Word-by-Word Karaoke Highlighting:** Synchronized word-level captions with customizable font families, high-contrast outlines, and vibrant accent colors.
* **Strict Platform Safe Zones:** Subtitles and banners are strictly positioned within the safe viewing zone, avoiding overlap with TikTok, Reels, and Shorts overlay icons (likes, comments, share buttons, account handles).
* **Movable WYSIWYG Headline Banners:** Drag-and-drop headline cards (`viral_pill`, `yellow_highlight`, `cyber_glow`, `minimal_clean`) rendered at 2x supersampling with real-time browser preview.
* **Multilingual Typography:** Built-in font rendering engine supporting Latin, Devanagari (Hindi, Nepali), and global character sets.

### 4. Non-Destructive Click-to-Trim Timeline
Fine-tune your clips with professional editing speed:
* **Multi-Segment Ripple Editing:** Cut dead air or tangents without touching your original source files. An edit is stored as an ordered sequence of kept intervals.
* **Tactile Keyboard Shortcuts:** Split at playhead (`S`), delete segment (`Delete` / `Backspace`), set in/out points (`I` / `O`), and instant undo/redo (`Ctrl+Z` / `Ctrl+Y`).
* **30ms Anti-Pop Audio Crossfades:** Every video cut is frame-accurate, and every audio seam applies a seamless 30ms linear crossfade to prevent clicks, pops, or audio glitches.
* **Auto-Trim Assistant:** Scans candidate clips and highlights recommended cut zones for dead air and awkward pauses $\ge 0.7$ seconds.

### 5. Studio-Grade Audio Polish
Livestreams are notoriously uneven, with quiet whispers followed by ear-splitting microphone clipping. Clipper balances your audio automatically:
* **Dual-Stage Soft Limiter:** Smoothly tames aggressive loudness spikes, shout reactions, and microphone clipping before distortion occurs.
* **EBU R128 Loudness Normalization:** Standardizes integrated loudness to -14 LUFS, ensuring your vertical shorts match platform loudness standards on mobile feeds.
* **Speech Clarity Optimization:** Cleans muddy dialogue so subtitles and speech remain crisp over background game audio or music.

### 6. 1-Click Publishing & Persistent Local Scheduler
Turn rendered clips into published posts without friction:
* **1-Click Assisted Upload (Zero Setup Required):** Don't want to deal with developer API keys? One click highlights the `.mp4` file in Windows Explorer, copies your optimized title, description, hashtags, and pinned comment to your clipboard, and launches the platform's upload page in your default browser.
* **Official Multi-Platform APIs:** Direct in-app posting to YouTube Shorts, TikTok, Instagram Reels, and X with dry-run verification and daily quota tracking.
* **Persistent Local Scheduler:** Queue posts for specific dates and times with a reboot-safe local SQLite schedule queue.
* **OS Keychain Security:** All platform credentials and access tokens are stored directly in your operating system's native keychain (Windows Credential Manager / macOS Keychain); tokens never touch the cloud.

---

## Quickstart Guide

### Option 1: 1-Click Desktop Launcher (Windows - Recommended)

Launch Clipper with zero terminal commands:

1. Clone or download this repository:
   ```bash
   git clone https://github.com/anishupr47-git/Clipper.git
   cd Clipper
   ```
2. Double-click **`launch.bat`** in the repository root.
3. The launcher will automatically:
   - Check and configure your local Python environment.
   - Start the local AI background engine.
   - Calibrate your hardware profile (probes GPU VRAM and sets optimal model tiers).
   - Guard against port collisions and open the Clipper Studio in your default browser at `http://127.0.0.1:8000`.

#### Desktop & Start Menu Shortcut
To create an authentic desktop and start menu shortcut with the official high-resolution icon:
```bash
autoclipper shortcut
# Or directly via PowerShell:
powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1
```

---

### Option 2: Docker Setup (Cross-Platform)

Run Clipper inside an isolated container with all system dependencies pre-bundled:

```bash
# For computers with an NVIDIA Graphics Card
docker compose up autoclipper-gpu

# For computers using standard CPU
docker compose up autoclipper-cpu
```

Once running, navigate to `http://127.0.0.1:8000` in your web browser. See [docs/DOCKER.md](docs/DOCKER.md) for full container configuration details.

---

### Option 3: Developer Setup (Manual)

For developers and power users:

```bash
# 1. Clone repository
git clone https://github.com/anishupr47-git/Clipper.git
cd Clipper

# 2. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # macOS / Linux

# 3. Install in editable mode
pip install -e .

# 4. Run hardware calibration wizard
autoclipper setup

# 5. Start web studio server
uvicorn autoclipper.webapp:app --host 127.0.0.1 --port 8000
```

---

## Command Line Interface (CLI)

For creators who prefer terminal automation or automated batch scripts:

| Command | Purpose |
|---|---|
| `autoclipper run <source> [options]` | Execute end-to-end pipeline: Ingest $\to$ Transcribe $\to$ Highlights $\to$ Framing $\to$ Render. |
| `autoclipper serve` | Launch the AutoClipper web studio on `http://127.0.0.1:8000`. |
| `autoclipper doctor` | Run pre-flight hardware, library, and environment diagnostics. |
| `autoclipper setup` | Run first-run hardware calibration wizard or force recalibration. |
| `autoclipper clip <source> [options]` | Manually clip video by start/end timestamps with framing, subtitles, and metadata. |
| `autoclipper ask <source> <query>` | Query video transcript with natural-language semantic and keyword search. |
| `autoclipper shortcut` | Install official Windows Desktop and Start Menu shortcuts. |
| `autoclipper batch <file>` | Process a queue of videos or playlist sequentially. |

### Practical CLI Examples

```bash
# Process a YouTube stream and export the top 3 vertical highlights
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --top 3

# Process a local MP4 file using full canvas framing (100% visible)
autoclipper run "C:\Videos\gameplay.mp4" --framing full_fit --aspect 9:16

# Run end-to-end on CPU without requiring an NVIDIA graphics card
autoclipper run "C:\Videos\podcast.mp4" --cpu

# Search a long livestream for specific moments
autoclipper ask "C:\Videos\stream.mp4" "when he died in the lava"

# Run system diagnostic checks
autoclipper doctor
```

---

## Output Organization

All generated files are structured neatly in the `output/` directory organized by job ID or video title:

```
output/
  posts.csv                  # Persistent log of all published clips and platform timestamps
  <video_identifier>/
    clip_0.mp4               # Final rendered 1080x1920 vertical video clip
    clip_0_provenance.json   # Exact framing geometry, SHA-256 hash, and render parameters
    framing_0.json           # Framing specification (crop window, backdrop mode, overlays)
    clip_1.mp4               # Second highlight clip
    contact_sheet.jpg        # Visual preview grid of all generated clips
    report.md                # Markdown summary report with timestamps and retention scores
    upload_metadata.json     # Ready-to-copy titles, descriptions, hashtags, and pinned comments
    quick_post_packs/        # 1-click platform text bundles and safe-zone guides
```

---

## Hardware Performance Matrix

Clipper automatically selects the optimal transcription and AI reasoning models based on your hardware:

| Hardware Tier | Recommended Setup | Transcription Engine | AI Logic Engine | Render Encoder | 60-Minute Video Render Time |
|---|---|---|---|---|---|
| **High-End GPU** | NVIDIA RTX 4070 / 4080 / 4090 / 3080+ (12GB+ VRAM) | Faster-Whisper (float16) | Qwen 2.5 14B (GPU) | NVENC Hardware Acceleration | **Under 4.5 Minutes** |
| **Mid-Range GPU** | NVIDIA RTX 3060 / 4060 / Apple Silicon (8GB VRAM) | Faster-Whisper (float16) | Qwen 2.5 7B (GPU) | NVENC / VideoToolbox | **Under 7.5 Minutes** |
| **Budget GPU** | NVIDIA GTX 1660 / RTX 3050 (4–6GB VRAM) | Faster-Whisper (int8) | Qwen 2.5 1.5B (GPU) | NVENC Fast Profile | **Under 12.0 Minutes** |
| **CPU Only** | Intel Core i7 / AMD Ryzen 7 (16GB RAM) | Faster-Whisper (int8) | Qwen 2.5 1.5B (CPU) | Multi-Threaded libx264 | **20 to 25 Minutes** |

---

## Frequently Asked Questions (FAQ)

#### Does Clipper upload my video or private data to the cloud?
No. All transcription, face detection, text reasoning, and video rendering run 100% offline on your own machine. Your footage, transcripts, and account credentials never leave your computer.

#### Can I process streams that are 3, 4, or 5+ hours long?
Yes. Clipper includes an automated adaptive ranking engine designed specifically for multi-hour streams. Even during long, quiet gaming sessions, it identifies the relative best moments and ensures you receive high-quality candidate clips.

#### Can I use Clipper for podcasts and talking head videos?
Yes. When Clipper detects two distinct alternating speakers, it can automatically arrange them in a duo-stack view. When tracking a solo speaker, it applies smart centering with dead-zone stabilization to keep the speaker framed smoothly without jitter.

#### Are there any watermarks or export limits?
None. Clipper is free, open-source software under the MIT license. Every clip is exported in full unwatermarked 1080x1920 at 60 FPS. You can render as many videos as your hard drive can store.

#### What are the minimum system requirements?
* **Operating System:** Windows 10/11, macOS, or Linux.
* **System Memory (RAM):** 16 GB recommended (8 GB minimum for CPU mode).
* **Disk Space:** 15 GB of free space for models and temporary workspace.
* **GPU (Optional but recommended):** NVIDIA GPU with 4GB+ VRAM for fast rendering, or Apple Silicon Mac. Standard CPU rendering is fully supported.

---

## Documentation & Guides

* [docs/TOKEN_SETUP_GUIDE.md](docs/TOKEN_SETUP_GUIDE.md) - Complete walkthrough for obtaining free official API access tokens for YouTube, TikTok, Instagram, and X (plus 1-Click Assisted Upload).
* [docs/PRIVACY.md](docs/PRIVACY.md) - Sovereign local data privacy policy.
* [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) - Solutions for common audio, display, and hardware questions.
* [docs/DOCKER.md](docs/DOCKER.md) - Complete Docker and container deployment guide.
* [docs/MULTILINGUAL.md](docs/MULTILINGUAL.md) - Multilingual transcription and complex script font styling guide.
* [CONTRIBUTING.md](CONTRIBUTING.md) - Guidelines for contributing to Clipper.

---

## Legal & Policies

* [Terms of Use & Disclaimers](TERMS_OF_USE.md)
* [Privacy Policy](PRIVACY.md)
* [Creator Consent & Responsible Clipping Policy](CREATOR_CONSENT_POLICY.md)
* [Copyright & DMCA Policy](COPYRIGHT_AND_DMCA.md)

---

## License

This project is licensed under the [MIT License](docs/COPYRIGHT.md). You are free to use, modify, and distribute it for personal and commercial content creation.
