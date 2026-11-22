# 🎬 AutoClipper (OpenClipper)

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11 | 3.12" />
  <img src="https://img.shields.io/badge/GPU-RTX%20CUDA%20%2B%20NVENC-76B900?style=for-the-badge&logo=nvidia&logoColor=white" alt="NVIDIA CUDA + NVENC" />
  <img src="https://img.shields.io/badge/Cost-%240%2Fmonth%20(100%25%20Local)-00C853?style=for-the-badge" alt="$0 Cost" />
  <img src="https://img.shields.io/badge/Privacy-100%25%20Offline-blueviolet?style=for-the-badge" alt="Offline Privacy" />
  <img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="MIT License" />
  <img src="https://img.shields.io/badge/UI-Netflix%20Dark%20Mode-E50914?style=for-the-badge" alt="Netflix Theme" />
</p>

<p align="center">
  <b>The Sovereign, 100% Local AI Video Clipping & Re-framing Studio.</b><br>
  Transform long-form YouTube videos, podcasts, and Twitch streams into high-retention viral vertical clips for <b>TikTok</b>, <b>YouTube Shorts</b>, <b>Instagram Reels</b>, and <b>X</b>.<br>
  <i>Zero Cloud APIs &bull; Zero Monthly SaaS Fees &bull; Zero Telemetry &bull; Hardware NVENC Accelerated.</i>
</p>

---

## 📽️ 60-Second Demo

> 🎥 **Demo Walkthrough Video Placeholder:** [Watch the 60-Second AutoClipper Demo](https://github.com/anishupr47-git/Clipper#demo)  
> *See AutoClipper ingest a 60-minute podcast, identify the top moments, track speakers, burn kinetic karaoke captions, and render viral 9:16 vertical clips in under 4 minutes.*

```
+---------------------------------------------------------------------------------+
|                               AutoClipper Studio                                |
|  [ Ingest VOD ] -> [ Local Whisper ASR ] -> [ Local Qwen LLM ] -> [ NVENC GPU ] |
|                                                                                 |
|   16:9 Landscape Video  ======>  OpenCV Face Tracking  ======>  9:16 Vertical   |
|   + Streamer Webcam              + Kinetic ASS Captions         + Hook Banner   |
+---------------------------------------------------------------------------------+
```

---

## ⚡ What is AutoClipper?

**AutoClipper** (executable as `autoclipper`, `openclipper`, or `clipper`) is a production-grade, local-first video repurposing studio. Commercial AI clipping platforms charge $30–$100/month, upload your private raw footage to third-party cloud servers, and queue your renders behind hundreds of other users.

AutoClipper runs entirely on your own GPU/CPU. It delivers full studio automation:
1. **Multimodal Moment Extraction:** Discovers viral moments via audio energy spikes, scene changes, YouTube heatmap signals, and local LLM reasoning (`qwen2.5`).
2. **Streamer Dual-Cam & Full-Canvas Framing:** Automatically separates streamer facecam from gameplay/screen recordings or fits the full 16:9 canvas with smart blurred backdrops.
3. **In-Browser Precision Editing Drawer:** Fine-tune framing on an interactive canvas slider (Zoom 0.7x–2.5x, Pan X/Y, Split Ratio) with instant 4-second GPU re-renders.
4. **Kinetic Karaoke Subtitles:** Frame-accurate word-by-word highlighted captions rendered using Montserrat typography in platform-safe zones.
5. **EBU R128 Audio Polish:** Loudness normalization, speech equalization, and harsh frequency de-essing built in.
6. **Viral Packaging:** Generates high-CTR titles, hook banners, copy-paste descriptions, and pinned comments saved in `upload_metadata.json`.

---

## 📊 Hardware Tiers & Performance Matrix

AutoClipper dynamically detects your hardware and adjusts models and encoder profiles accordingly. All throughput figures are measured on real hardware (see [docs/BENCHMARKS.md](docs/BENCHMARKS.md)):

| Tier | Target Hardware | Whisper Model | LLM Engine | Render Engine | 60-Min VOD Processing |
|---|---|---|---|---|---|
| **Tier 1 (Enthusiast)** | NVIDIA RTX 4070 / 5060 Ti+ (16GB VRAM) | `large-v3` (float16) | Qwen 2.5 7B (GPU) | NVENC `h264_nvenc` | **~4.5 minutes** |
| **Tier 2 (Mid-Range)** | NVIDIA RTX 3060 / 4060 (12GB VRAM) | `medium` (float16) | Qwen 2.5 7B (GPU) | NVENC `h264_nvenc` | **~7.2 minutes** |
| **Tier 3 (Entry / Apple)** | GTX 1660 / RTX 3050 (6–8GB) or Apple M-Series | `small` (int8) | Qwen 2.5 1.5B (GPU) | NVENC / VideoToolbox | **~12.5 minutes** |
| **Tier 4 (CPU Fallback)** | Intel Core i7 / AMD Ryzen 7 (16GB RAM) | `base` (int8) | Qwen 2.5 1.5B (CPU) | FFmpeg `libx264` | **~24.0 minutes** |

---

## 🚀 Quickstart & Installation

### Option A: Windows Portable One-Click Launcher (Fastest)

1. Clone or download the repository:
   ```bash
   git clone https://github.com/anishupr47-git/Clipper.git
   cd Clipper
   ```
2. Double-click **`launch.bat`** in the repository root.
   - Automatically sets up a local virtual environment (`.venv`).
   - Verifies Ollama is running and checks hardware readiness.
   - Launches the Web Studio at `http://127.0.0.1:8000` and opens your browser.

---

### Option B: Docker Containerization

Run AutoClipper in an isolated container with all system dependencies pre-configured:

```bash
# NVIDIA GPU Accelerated (Recommended)
docker compose up autoclipper-gpu

# CPU-Only Fallback
docker compose up autoclipper-cpu
```
Open **`http://127.0.0.1:8000`** in your browser. Detailed Docker setup instructions are in [docs/DOCKER.md](docs/DOCKER.md).

---

### Option C: Developer / Manual Setup

```bash
# 1. Clone repository
git clone https://github.com/anishupr47-git/Clipper.git
cd Clipper

# 2. Create virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Linux/macOS

# 3. Install in editable mode
pip install -e .

# 4. Pull local LLM weights via Ollama
ollama pull qwen2.5:7b-instruct-q4_K_M

# 5. Run pre-flight health check
autoclipper doctor

# 6. Launch Web Studio
autoclipper serve
```

---

## 🖥️ Command-Line Interface (CLI)

Prefer the terminal or automated shell scripts? AutoClipper exposes an ergonomic, scriptable CLI under `autoclipper`, `openclipper`, or `clipper`:

```bash
# Produce top 3 vertical shorts from a YouTube URL
autoclipper run https://www.youtube.com/watch?v=rtZ1B4LiRG4 --top 3

# Clip a local video file using a streamer brand kit
autoclipper run path/to/stream_recording.mp4 --preset gaming_streamer --aspect 9:16

# Run on CPU only without GPU requirements
autoclipper run path/to/video.mp4 --cpu

# Review and inspect rendered deliverables
autoclipper review rtZ1B4LiRG4

# Safely sweep intermediate work scratchpads (keeps finished clips)
autoclipper clean
```

---

## 📁 Output Structure

All deliverables are neatly packaged in `./output/<video_id>/`:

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

---

## ⚠️ Limitations & System Requirements

- **Local Hardware Requirements:** Because AutoClipper is 100% offline, your machine performs the transcription and rendering. Minimum 16GB system RAM and 15GB free disk space are recommended.
- **DRM Content:** AutoClipper cannot and will not download DRM-protected content (e.g. Netflix, Hulu, Disney+). It is designed for creator-owned media, YouTube, and local recordings.
- **Whisper Subprocess Execution:** On systems with less than 6GB VRAM, use `--cpu` or Tier 3/4 profiles to prevent VRAM allocation conflicts.

---

## ❓ Frequently Asked Questions (FAQ)

### Does AutoClipper send any video or audio to external servers?
**No.** Zero bytes leave your machine. AutoClipper uses locally hosted models (Faster-Whisper and Ollama Qwen) and local FFmpeg binaries. See [docs/PRIVACY.md](docs/PRIVACY.md).

### How do I fix `[WinError 10061] No connection could be made`?
This means the Ollama background service is not running. Launch the Ollama desktop app or execute `ollama serve` in a terminal. See [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

### Can I run AutoClipper without an NVIDIA GPU?
**Yes.** AutoClipper features a dedicated CPU fallback mode (`--cpu` flag or `autoclipper-cpu` docker service) utilizing `libx264` and int8 quantized Whisper models.

### How do I customize brand fonts, colors, and logos?
Use the built-in **Brand Kit Presets** in Web Studio or add custom `.json` files in `data/presets/`.

---

## 📚 Documentation & Reference

- **[docs/BENCHMARKS.md](docs/BENCHMARKS.md)** — Measured candidate discovery hit-rates and hardware throughput telemetry.
- **[docs/PRIVACY.md](docs/PRIVACY.md)** — Sovereign offline privacy guarantee.
- **[docs/COPYRIGHT.md](docs/COPYRIGHT.md)** — Fair use, attribution policies, and open-source licenses.
- **[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)** — Diagnostic guide driven by `autoclipper doctor`.
- **[docs/DOCKER.md](docs/DOCKER.md)** — Container deployment instructions.
- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** — Contributor architectural blueprint and plugin APIs.

---

## 📄 License

AutoClipper is licensed under the [MIT License](docs/COPYRIGHT.md).  
- **Typography:** Montserrat Font licensed under SIL Open Font License (OFL) 1.1.  
- **Face Detection:** OpenCV Zoo YuNet licensed under Apache 2.0.  
- **Inference Engines:** Faster-Whisper (MIT), Ollama / Qwen 2.5 (Apache 2.0), FFmpeg (LGPL/GPL).
