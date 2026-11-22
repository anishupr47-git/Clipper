# AutoClipper Privacy Guarantee (`docs/PRIVACY.md`)

> **100% Local. Zero Cloud APIs. Zero Telemetry.**  
> Governed by `V3_PLAN.md` §1 (Core Principles) and Task 6.4.

---

## 1. Core Commitment

AutoClipper (also known as *OpenClipper* / `clipper`) is engineered from the ground up as a **sovereign, local-first video clipping and AI reframing studio**. We believe your media, viewing habits, transcriptions, and editorial workflows belong exclusively to you.

AutoClipper **never** transmits your videos, transcripts, generated captions, metadata, or hardware telemetry to any cloud server or external third-party API.

---

## 2. Zero Telemetry & Zero Analytics

- **No Remote Telemetry:** AutoClipper contains zero telemetry agents, crash reporters, analytics SDKs (e.g. Google Analytics, Mixpanel, PostHog, Sentry), or hidden background tracking.
- **No Remote Model Endpoints:** Unlike commercial clipping services, AutoClipper does not forward your audio or transcripts to OpenAI, Anthropic, Together AI, or any cloud LLM provider. All inference runs locally via Ollama or llama.cpp on your own GPU/CPU.
- **No "Phone Home" Checks:** AutoClipper does not phone home to verify software licenses, check update pings, or collect usage statistics. Network operations are strictly confined to user-initiated tasks: downloading YouTube videos via `yt-dlp` and downloading open-weights models during initial setup.

---

## 3. Local Ingestion & Storage

- **Local File System Storage:** All downloaded audio, extracted frames, intermediate clips, ASS subtitles, and final rendered videos are stored strictly in your configured local directories:
  - `./work/<video_id>/` (ephemeral intermediate assets, auto-cleaned or wiped on command)
  - `./output/<video_id>/` (final vertical clips and `upload_metadata.json`)
  - `./data/presets/` (locally authored JSON brand kits)
- **Local Browser Studio:** The Web Studio UI binds exclusively to localhost (`127.0.0.1:8000`). It makes zero external CDN calls; all CSS, fonts, and JavaScript assets are bundled locally.
- **Cookie Security:** When authenticating with YouTube or other platforms for age-gated or member-only videos, AutoClipper accepts a local `cookies.txt` file. We strongly recommend using a throwaway account. AutoClipper never reads browser cookie stores directly or exposes cookie contents in logs.

---

## 4. Hardware & Memory Hygiene

- **VRAM Cleanup:** After completing candidate re-ranking, AutoClipper explicitly unloads local LLM models from VRAM via Ollama's `keep_alive: 0` API and empties CUDA cache to prevent GPU lockups.
- **Process Isolation:** AI inference workers (Faster-Whisper and OpenCV YuNet) run in isolated child processes with clean termination, leaving zero residual background memory footprint.
- **Safe Deletion:** The `autoclipper clean` command safely sweeps the `work/` scratchpad directory without touching your source media or exported clips.

---

## 5. Verification & Auditing

You can independently audit AutoClipper's offline operation at any time:
1. Disconnect your internet connection (unplug Ethernet or disable Wi-Fi).
2. Run `autoclipper run <local_video_file.mp4>` or launch Web Studio with `launch.bat`.
3. The entire pipeline—from ASR transcription to LLM scoring, face tracking, karaoke captioning, and NVENC rendering—executes smoothly with 0 network packets sent.
