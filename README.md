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
  <img src="https://img.shields.io/badge/Privacy-100%25%20Local%20Offline-blueviolet?style=flat-square" alt="Privacy" />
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
        +---> Mode 3: Smart Tracking (Centers dynamic speakers)
        |
        v
Ready-to-Post Vertical Shorts (9:16) with Animated Captions & Balanced Audio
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

### 4. Kinetic Subtitles in Safe Zones
Clipper creates word-by-word highlighted karaoke subtitles. Captions are positioned safely so they never overlap the video action and are never blocked by TikTok, Instagram, or YouTube Shorts interface buttons.

### 5. Instant Re-Framing in Under 5 Seconds
Need to adjust your shot? Clipper keeps the extracted video clips on disk. You can open the built-in browser drawer, tweak the zoom slider, adjust horizontal or vertical position, and click Re-Render. The update finishes in three to five seconds without re-downloading or re-transcribing.

### 6. Studio-Grade Audio Polish
Livestreams often suffer from screaming mic distortion and uneven volume. Clipper includes built-in soft limiting to catch loud spikes before applying loudness normalization (EBU R128 standard at -14 LUFS). Your final clips sound crisp, clear, and consistent.

### 7. Interactive Manual Crop & Movable Banners
Need custom framing or headline text? 
* **Manual Crop Tool:** Drag 8 handles directly on the video player with preset ratios (`Fill 9:16`, `Fit Whole`, `1:1`, `4:5`, `Custom`), ambient blur or solid backdrops, magnetic snapping to center and thirds, and live upscale softness warnings.
* **Movable Banner Overlays:** Place draggable, resizable text badges (`viral_pill`, `yellow_highlight`, `cyber_glow`, `minimal_clean`) with live WYSIWYG server-rendered previews, Devanagari/multilingual support, and platform UI safe-zone collision alerts.

### 8. Multi-Platform Publishing, Connected Accounts & 1-Click Assisted Upload
* **1-Click Assisted Upload (Zero Setup):** Don't want to create developer accounts? One click highlights the `.mp4` file in Windows Explorer, copies your formatted title/tags/pinned comment to your clipboard, and launches Creator Studio in your browser.
* **Connected Accounts (OS Keychain):** Connect YouTube Shorts, TikTok, Instagram Reels, and X accounts securely. Tokens are stored locally on your PC in the Windows Credential Manager and never leave localhost.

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
    
    G --> J["Kinetic Subtitles & Audio Polish<br/>(Safe-Zone Captions + Soft Limiter)"]
    H --> J
    I --> J
    
    J --> K["Finished 9:16 Deliverables<br/>(Ready to Upload + Metadata Report)"]
```

---

## Layout Comparison

```
+---------------------------+       +---------------------------+
|     FULL CANVAS MODE      |       |    FACECAM STACK MODE     |
+---------------------------+       +---------------------------+
|   [ Ambient Blur Top ]    |       |   [ Streamer Webcam ]     |
|   (Hook Banner Zone)      |       |   (Top 35% of Canvas)     |
+---------------------------+       +---------------------------+
|                           |       |                           |
|   100% FULL SCREEN        |       |   100% FULL GAMEPLAY      |
|   (Zero Crop, Zero Loss)  |       |   (Uncropped Action)      |
|                           |       |                           |
+---------------------------+       +---------------------------+
|   [ Captions Safe Zone ]  |       |   [ Captions Safe Zone ]  |
+---------------------------+       +---------------------------+
|   [ Platform UI Space ]   |       |   [ Platform UI Space ]   |
+---------------------------+       +---------------------------+
```

---

## Quickstart Guide

### Option 1: One-Click Launcher (Windows - Recommended)

1. Clone or download this repository:
   ```bash
   git clone https://github.com/anishupr47-git/Clipper.git
   cd Clipper
   ```
2. Double-click the file named `launch.bat`.
3. The launcher will automatically set up your environment, verify your models, and open the web studio in your browser at `http://127.0.0.1:8000`.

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

# 4. Pull the local AI model using Ollama
ollama pull qwen2.5:14b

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
```

---

## Output Organization

All generated files are saved neatly in the `output/` folder organized by video title or ID:

```
output/
  video_identifier/
    clip_0.mp4               # Finalized 1080x1920 vertical video clip
    clip_0_provenance.json   # Exact framing coordinates and render audit log
    clip_1.mp4               # Second highlight clip
    contact_sheet.jpg        # Visual preview grid of all clips
    report.md                # Markdown summary report with timestamps
    upload_metadata.json     # Ready-to-copy titles, descriptions, and hashtags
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
