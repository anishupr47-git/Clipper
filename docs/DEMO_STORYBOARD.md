# AutoClipper 60-Second Demo Storyboard & Script (`docs/DEMO_STORYBOARD.md`)

> **Demo showcase storyboard and scene timings.**  
> Target: 60-Second High-Impact Video & GIF Showcase for README and Social Launch.

---

## ⏱️ Video Breakdown (Exact Timeline: 0:00 → 1:00)

### Scene 1: The Frustration with Cloud Clippers (0:00 – 0:08)
- **Visual:** Fast montage of typical SaaS clippers with "$49/mo Subscription", "Queue: 42 videos ahead of you", and "Uploading 4.2 GB... 12 minutes remaining".
- **Audio / Voiceover:** *"Tired of paying fifty dollars a month to SaaS clippers that upload your private videos and put your renders in a twenty-minute queue?"*
- **Text Overlay (Pop-in):** ❌ Expensive &bull; ❌ Slow &bull; ❌ Cloud Uploads

---

### Scene 2: Meet AutoClipper — 100% Local (0:08 – 0:18)
- **Visual:** Clean terminal prompt running `launch.bat` or double-clicking the launcher. The browser instantly pops open displaying AutoClipper's sleek Netflix dark-mode studio at `127.0.0.1:8000`.
- **Audio / Voiceover:** *"Meet AutoClipper. The sovereign, 100% local AI clipping studio that runs right on your own machine. Zero cloud APIs, zero subscriptions, zero telemetry."*
- **Text Overlay:** ⚡ 100% Offline &bull; 💻 Local GPU Accelerated &bull; 🔒 100% Private

---

### Scene 3: Multimodal Discovery in Seconds (0:18 – 0:30)
- **Visual:** User pastes a 90-minute YouTube podcast URL. Live SSE event log scrolls with lightning speed: native YouTube subtitle tokens extracted in 2 seconds, audio RMS energy heatmap analyzed, and local Qwen 2.5 scoring viral candidates.
- **Audio / Voiceover:** *"Just drop in any YouTube link or local VOD. AutoClipper parses audio energy spikes, audience heatmaps, and runs local AI to pinpoint high-retention moments instantly."*
- **UI Focus:** Candidate cards appearing with virality scores: **98%**, **94%**, **89%**.

---

### Scene 4: Streamer Dual-Cam & Precision Studio (0:30 – 0:44)
- **Visual:** Side-by-side before/after:
  - *Left (Before):* Standard 16:9 gameplay stream where the streamer's facecam is tiny in the corner.
  - *Right (After):* AutoClipper's **Streamer Dual-Stack** framing with streamer facecam enlarged at the top and full gameplay below.
  - In-Browser Precision Drawer opens: Creator drags the Zoom slider to 1.3x, shifts Pan X, and hits "Re-render" (finishes in 4.2 seconds).
- **Audio / Voiceover:** *"For streamers, AutoClipper automatically separates your facecam and gameplay into high-impact vertical layouts. Tweak framing right inside the browser with instant 4-second GPU re-renders."*
- **Text Overlay:** 🎮 Streamer Dual-Cam &bull; 🎯 Interactive Pan/Zoom Drawer

---

### Scene 5: Kinetic Subtitles & Viral Packaging (0:44 – 0:54)
- **Visual:** Playback of the rendered 9:16 vertical clip with dynamic yellow-bounce karaoke subtitles, top hook pill banner, and loudnorm audio polish.
- Creator clicks the **COPY CAPTION & TAGS** button on the clip card; paste clipboard into TikTok/YouTube Shorts upload window showing formatted title, pinned comment, and hashtags.
- **Audio / Voiceover:** *"Every clip comes with frame-accurate kinetic subtitles, dynamic hook banners, and a complete upload package with viral titles, descriptions, and hashtags ready to copy and post."*

---

### Scene 6: Outro & Get Started (0:54 – 1:00)
- **Visual:** GitHub repo banner with `git clone` command and one-click `launch.bat` highlight.
- **Audio / Voiceover:** *"Take back control of your content. Download the free Windows portable bundle or run Docker today. Link below!"*
- **Call-to-Action:** ⭐ Star on GitHub &bull; Free & Open Source &bull; `autoclipper demo`

---

## 🎬 Reproducible Smoke Job Specification

To verify the studio on any machine without downloading an external video, AutoClipper provides:

```bash
autoclipper demo
# Or standalone:
python scripts/demo.py
```

**What it executes in < 30 seconds:**
1. Generates a 15-second synthetic 1080p video with speech-frequency audio and animated visual elements.
2. Generates word-aligned synthetic speech tokens with high-retention dialogue.
3. Formats kinetic ASS karaoke subtitles with Montserrat typography.
4. Generates a viral hook pill banner (`"WAIT UNTIL THE END!"`).
5. Renders the vertical 9:16 clip (`1080x1920`) using hardware NVENC (or CPU fallback).
6. Packages `upload_metadata.json`, `contact_sheet.jpg`, and `report.md` in `output/demo_showcase/`.
