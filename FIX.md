# FIX.md: Streamer Facecam, Full-Canvas Recording & Interactive Clip Editing Suite

> **Status:** Proposal / Scratchpad awaiting user approval  
> **Target:** Extension to Phase 5 in `V3_PLAN.md` (Tasks 5.5 → 5.7)  
> **Philosophy:** "No code until approved" — 100% local, fast, zero cloud dependencies.

---

## 1. The Core Problem Analysis

### Why Regular Clips Worked vs. Why Streamer Clips Broke:
1. **Clean/Narrative Clips (Movies, Podcasts, Interviews):**
   * The subject is typically centered.
   * Simple 9:16 center-tracking or blurred letterboxing preserves the primary action without cutting off essential context.
2. **Streamer & Gaming Clips (Twitch, YouTube Gaming, Reaction VODs):**
   * **Dual focal points:** The streamer's facecam is pinned in a corner (top-left, bottom-left, etc.), while the game action/crosshair/HUD is across the 16:9 canvas.
   * **The "Blind Crop" Failure:** Standard 9:16 center-cropping either cuts the streamer's head completely in half, cuts off game health/minimap/subtitles, or zooms in so heavily that the clip feels cramped, disorienting, and claustrophobic.
   * **The "Black Gap" Failure:** Stacking an unscaled video or 9:16 CTA introduces massive black dead space.
   * **The "Screen Recording" Expectation:** Users often want the clip to feel like a high-definition screen capture—where the entire original screen is cleanly preserved (no cut-off gameplay), with the streamer's reaction pinned naturally on top.

---

## 2. Proposed Roadmap Tasks for Phase 5

We propose adding three concrete, verifiable tasks to Phase 5 in `V3_PLAN.md`:

### 📌 Task 5.5: Streamer Dual-Cam & Full-Canvas Framing Engine (`framing/streamer.py`)
* **Objective:** Give the rendering pipeline first-class awareness of streamer layouts and full-screen preservation.
* **Layout Presets:**
  1. **Dual-Stack (Streamer Top + Game Bottom):**
     * Automatically crops streamer webcam region (top 35% of 9:16 canvas) and crops active gameplay region (bottom 65%).
     * Eliminates all dead black space; fills the vertical 1080×1920 canvas completely.
  2. **Full-Canvas "Screen Record" Mode (Zero Crop):**
     * Preserves 100% of the original 16:9 footage without cutting any edges, minimap, or subtitles.
     * Fits cleanly in the center of the 9:16 canvas with an animated blurred background or branded ambient backlight fill.
  3. **Picture-in-Picture (PiP Reaction Mode):**
     * Full-height or cropped gameplay in background, with the streamer's facecam floating in a rounded pill/box with a subtle drop shadow and border.
* **Acceptance Criteria (AC):**
  * FFmpeg filtergraph generates Dual-Stack and Full-Canvas clips with zero black gaps.
  * Presets in `data/presets/gaming.json` default to Streamer Dual-Stack framing.

---

### 📌 Task 5.6: In-Browser Precision Editing Drawer (`templates/index.html`)
* **Objective:** Allow creators to customize zoom, pan, focus, and layout directly under each clip card before or after generating.
* **UI Controls (Placed directly below each video player):**
  * **🔍 Zoom Slider (`0.7x` → `2.5x`):**
    * `0.7x - 1.0x`: Zoom out to fit full original screen ("Screen Record" style).
    * `1.0x - 2.5x`: Zoom in to punch into character reactions or specific details.
  * **🎯 Focus & Pan Sliders (X & Y Center):**
    * Pan Left / Center / Right (`0%` to `100%` horizontal anchor).
    * Pan Up / Down (`0%` to `100%` vertical anchor).
  * **📐 Layout Switcher Dropdown:**
    * `[Auto Face Track]` | `[Streamer Dual-Stack]` | `[Full Screen Fit (No Crop)]` | `[PiP Reaction]` | `[Center Blur]`
  * **⚖️ Split-Ratio Slider (Dual-Stack only):**
    * Adjust streamer webcam height (`25%`, `35%`, `50%`) vs gameplay canvas.
  * **👁️ Interactive Crop Preview Box:**
    * Lightweight HTML5 Canvas / SVG showing the exact bounding box overlay on the source frame before re-rendering.
* **Acceptance Criteria (AC):**
  * Creator can adjust sliders and preview the crop box live in <50ms without waiting for a re-render.

---

### 📌 Task 5.7: Fast-Cache Precision Re-Render Endpoint (`webapp.py`)
* **Objective:** Re-render video framing changes in seconds by skipping upstream pipeline stages.
* **Workflow:**
  * Adjusting zoom, pan, or layout re-uses cached ASR transcription and LLM moment cuts.
  * Dispatches an isolated FFmpeg NVENC pass on the specific clip slice only.
  * Turnaround time: **< 4–6 seconds** per 30-second clip on RTX GPU.
* **Acceptance Criteria (AC):**
  * `POST /api/clip/{video_id}/{idx}/reframe` returns updated clip without re-running Whisper or Ollama.

---

## 3. UI Wireframe: Clip Card with Precision Editing Drawer

```text
┌────────────────────────────────────────────────────────┐
│ [01]                                          0:25 / 0:25│
│                      [ VIDEO PLAYER ]                  │
│               (Streamer Facecam Top 35%)               │
│               (Full Gameplay Action Bottom 65%)        │
├────────────────────────────────────────────────────────┤
│ Score: 87% 🔥 High action climax & reaction            │
│ Title: INSANE SPEED BOOST CLUTCH!                      │
├────────────────────────────────────────────────────────┤
│ 🛠️ PRECISION EDITING & FRAMING DRAWER                   │
│ ┌────────────────────────────────────────────────────┐ │
│ │ Layout: [ Streamer Dual-Stack (Webcam + Game)    ▼]│ │
│ │ Zoom:   [───●──────────────────] 1.0x (Full Screen)│ │
│ │ Pan X:  [─────────────●────────] 50% (Center)      │ │
│ │ Split:  [──────●───────────────] 35% Cam / 65% Game│ │
│ │                                                    │ │
│ │ [ Reset to Auto ]              [ ⚡ Apply & Re-Render]│ │
│ └────────────────────────────────────────────────────┘ │
├────────────────────────────────────────────────────────┤
│ [✂️ Trim]   [🎯 Reframe]   [📝 Captions]                 │
│ [📋 Copy Caption]          [📦 Copy All Meta]          │
│ [⬇ Download MP4]           [.SRT]            [.VTT]    │
└────────────────────────────────────────────────────────┘
```

---

## 4. Why This Will Make the Clips "The Best Clips We Clip"

1. **No More Lost Streamers:** Viewers watch gaming and reaction clips *for the creator's face and emotions*. Dual-stack ensures the creator's face is always front and center at the top of TikTok/Shorts.
2. **Zero Information Loss:** "Screen Record" mode preserves the game's kill feed, ammo count, mini-map, and dialogue subtitles so the clip makes total sense to the viewer.
3. **Instant Human Control:** If the auto-tracker gets a weird angle, the creator doesn't have to re-run the whole 10-minute video—they just tweak the slider and hit re-render in 4 seconds.
4. **Professional Studio Quality:** Matches the exact output format used by top TikTok/Reels clip channels (e.g. Kai Cenat, xQc, Jynxzi clips).

---

## 5. Next Steps
Once you approve this scratchpad:
1. We will update `V3_PLAN.md` with Tasks 5.5, 5.6, and 5.7 under Phase 5.
2. We will follow the exact methodology: 1 file change → 1 commit → 1 push to `origin/main` with zero regressions.
