# AutoClipper: RENDER_PIPELINE.md
> **Deep-Dive Specification:** Video Geometry, Subtitling, Framing, and NVENC Render Engine  
> **Source of Truth:** PLAN.md v2.2 (§6.9, §6.10, §6.11, §6.12, §6.13, §7.7, §8, Appendix A, Appendix B)

---

## 1. Stage Overview & Pipeline Flow

The rendering subsystem converts candidate timestamps and source footage into platform-native 1080x1920 vertical videos with sub-pixel framing, animated word-level captions, hook banners, and broadcast loudness.

```mermaid
flowchart TD
    Source["source.mkv (1440p)"] --> Cut["1. cut.py\nFrame-accurate segment cut\nPadding: -0.15s, +0.40s"]
    Cut --> CutMP4["cut_{idx}.mp4\n(Reads from frame 0)"]
    
    CutMP4 --> Track["2. track.py\nSample 6 fps + YuNet\nSmooth framing plan\nTRACK | STACK | BLUR"]
    CutMP4 --> Captions["3. captions.py\nGenerate captions.ass\nWord-by-word yellow pop"]
    Meta["Meta.hook"] --> Banner["4. banner.py\nPillow RGBA rounded pill\nAuto-shrink, fade-out"]
    
    Track --> Plan["FramePlan"]
    Captions --> ASS["captions.ass"]
    Banner --> RGBA["banner_rgba.npy / mem"]
    
    CutMP4 --> Render["5. render.py\nOpenCV reader thread\nBounded queue (size 8)\nWriter thread -> NVENC stdin\nTwo-pass loudnorm"]
    Plan --> Render
    ASS --> Render
    RGBA --> Render
    
    Render --> Verify["verify_output()\nFormat, codec, LUFS, atoms"]
    Verify -->|Pass| HK["housekeeping.cleanup_after_render()\nDrops cut_*.mp4 & *.raw\nRetains source.* & *.json"]
    Verify -->|Fail| Dead["Raise Error / Re-encode"]
```

---

## 2. `cut.py` — Frame-Accurate Segment Extraction

Direct seeking inside complex H.264/HEVC 1440p files during per-frame rendering introduces frame-drop drift and keyframe misalignment. AutoClipper eliminates this by cutting a dedicated intermediate segment per candidate first.

### The Extraction Command
```bash
ffmpeg -nostdin -y -ss {start} -i source.mkv -t {dur} -c:v libx264 -preset veryfast -crf 12 -c:a aac -b:a 256k cut_{idx}.mp4
```

### Architectural Principles
1. **`-ss` before `-i` with Re-encode:** Placing `-ss` before `-i` utilizes input seeking to the nearest keyframe, and re-encoding with `-crf 12` ensures frame-accurate boundary cutting without keyframe shudder.
2. **Padding Rules (Retention Craft):**
   - `start = max(0.0, cand.start - 0.15)`: Cold open. Eliminates dead air before the first spoken consonant.
   - `end = cand.end + 0.40`: Natural cadence. Prevents the final word or sentence from clipping abruptly.
3. **Normalized Frame Timeline:** Every downstream stage (`track.py`, `render.py`) reads `cut_{idx}.mp4` starting strictly at **frame 0**. Timestamp drift across variable container formats is completely neutralized.

---

## 3. `track.py` — Face Detection & Framing Plan

Converts standard 16:9 landscape footage into 9:16 vertical video by tracking human subjects using OpenCV YuNet (`face_detection_yunet_2023mar.onnx`).

### 3.1 Sampling & Detection
- Sample the video at **6 fps** (every 5th frame at 30 fps).
- Downscale sample frames to **640px wide** for real-time inference throughput.
- Face score threshold: `confidence >= 0.70`.

### 3.2 Scene Cut Detection
- Compute HSV-histogram correlation between consecutive sampled frames.
- If `correlation < 0.50`, mark a **hard scene cut**.
- **Rule:** Never smooth framing coordinates across a scene cut boundary. Reset smoothing states immediately.

### 3.3 Framing Mode Selection
For each 1-second rolling window within a continuous shot:
| Faces Detected | Area Criteria | Selected Mode | Framing Behavior |
|---|---|:---:|---|
| Exactly 1 | Face area $\ge 1.5\%$ of frame | `TRACK` | Dynamic smooth panning centered on face |
| Exactly 2 | On $\ge 60\%$ of sampled frames | `STACK` | Two vertical 1080x960 crops split top/bottom |
| 0 or 3+ | No face or complex crowd | `BLUR` | Centered 16:9 video over 4x downscaled blurred background |

### 3.4 Hysteresis
Any framing mode segment shorter than **2.0 seconds** is forcibly merged into its neighboring segment. This prevents jarring rapid-switching flicker between modes.

### 3.5 TRACK Smoothing Pipeline
To eliminate camera wobble while maintaining human tracking:
1. **Linear Gap Fill:** Interpolate lost face detections across missed frames ($\le 0.5$s); hold coordinates at shot boundaries.
2. **Median Filter ($k=5$):** Rejects single-frame detection outlier spikes.
3. **Zero-Phase Forward-Backward EMA ($\alpha=0.15$):** Runs an exponential moving average forward in time, then backwards across the reversed array. This provides smooth camera transitions with zero phase lag (impossible in live streaming, but optimal for offline rendering).
4. **Dead Zone Filter:** Camera center only moves if the subject's face center drifts beyond a $\pm 6\%$ horizontal crop-width dead zone.
5. **Smoothstep Easing:** When moving, interpolate center positions using cubic smoothstep: $S(t) = 3t^2 - 2t^3$.
6. **Frame-Rate Interpolation:** Use `np.interp` to expand 6 fps sample centers to full 30 fps per-frame crop coordinates $c_x$.
7. **Boundary Clamping:** Clamp $c_x$ to $[0, W - \text{crop\_width}]$.

---

## 4. `captions.py` — Word-by-Word ASS Subtitles

Subtitles are generated as Advanced SubStation Alpha (`.ass`) files conforming to the 1080x1920 coordinate plane.

### 4.1 ASS Template Architecture
```ini
[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Cap,Montserrat ExtraBold,78,&H00FFFFFF,&H0000FFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,6,2,2,90,90,480,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
Dialogue: 0,0:00:00.40,0:00:00.78,Cap,,0,0,0,,{\c&H0000FFFF&\fscx115\fscy115\t(0,80,\fscx100\fscy100)}NOBODY{\c&HFFFFFF&} actually KNOWS
```

### 4.2 Caption Layout Rules
- **Chunking:** Words are grouped into chunks of **2 to 3 words** (break on punctuation, max 16 characters per line, max 2 lines).
- **One Dialogue Event Per Word:** Every spoken word gets its own timeline entry. The full chunk remains visible on screen, while the currently spoken word is highlighted in bright yellow (`&H0000FFFF&` in BGR notation) with an instantaneous 115% scale pop that eases back to 100% over 80ms (`\fscx115\fscy115\t(0,80,\fscx100\fscy100)`).
- **Platform Safe Zone:** `MarginV: 480` places subtitles safely above TikTok/Reels/Shorts bottom caption UI, search bars, and account tags. Side margins of `90px` prevent text clipping behind engagement buttons.
- **Safety Stripping:** Every word passes through `safety.ass_escape()`. Emoji characters are stripped because Montserrat ExtraBold does not contain emoji glyphs (which would render as empty square missing-glyph boxes).

---

## 5. `banner.py` — Hook Banner Overlay

A top-of-screen hook banner grabs immediate attention during the first 2 seconds of playback.

### 5.1 Design & Rendering Specifications
- **Render Engine:** Pillow (PIL) creates an RGBA image array.
- **Visuals:** Rounded rectangle pill shape with semi-transparent dark charcoal background (`rgba(18, 18, 18, 220)`).
- **Typography:** Montserrat ExtraBold, ALL CAPS, high-contrast white text.
- **Auto-Shrink Logic:** Dynamically calculates text bounding boxes; if text exceeds two lines or safe margins, scales down font size iteratively until it fits cleanly.
- **Safe Zone:** Placed at `top >= 220px` to clear platform header UI (following/for you tabs, search icons).
- **Timeline:** Displayed for `hook_seconds` (default 4.0s) with a smooth 0.3s linear alpha fade-out.

---

## 6. `render.py` — Frame Pipeline & NVENC Encoding

The rendering core balances high-performance memory pipelines with hardware video encoding.

### 6.1 Two-Pass Loudness Normalization (EBU R128)
- **Pass 1 (Analysis):**
  ```bash
  ffmpeg -nostdin -i cut.mp4 -vn -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null -
  ```
  Parses stderr JSON output to retrieve `measured_I`, `measured_TP`, `measured_LRA`, `measured_thresh`, and `offset`.
- **Pass 2 (Application):**
  Fed into the final render filter chain with `linear=true` for true broadcast audio without dynamic range pumping.

### 6.2 Render Thread Architecture
```
[OpenCV Reader Thread]
        |
        v
[Bounded Queue (maxsize=8)]
        |
        v
[Writer / Compositor Thread]
        |-- Crop / Resize / Stack / Blur
        |-- Overlay Hook Banner (Alpha Blend)
        v
[FFmpeg NVENC Subprocess stdin pipe (rawvideo bgr24)]
```

### 6.3 Mode Transformations
- **`TRACK` Mode:**
  Crop window of size $H \times \frac{9}{16} \times H$ positioned at horizontal center $c_x$. Resized to $1080 \times 1920$ using `cv2.INTER_LANCZOS4`.
- **`STACK` Mode:**
  Crops top face into $1080 \times 960$ upper box; crops bottom face into $1080 \times 960$ lower box. Stacked vertically.
- **`BLUR` Mode:**
  Downscales source frame to $270 \times 480$ (1/4 resolution), applies Gaussian blur, upscales to $1080 \times 1920$ as background ($\approx 16\times$ faster than full-resolution blur). Scales foreground 16:9 frame to 1080px wide and centers it vertically.

### 6.4 The NVENC Encoding Command
Run with `cwd=work_dir` and relative paths:
```bash
ffmpeg -nostdin -y -f rawvideo -pix_fmt bgr24 -s 1080x1920 -r 30 -i pipe:0 -i cut_{idx}.mp4 \
  -map 0:v -map 1:a \
  -vf "ass=captions.ass:fontsdir=fonts" \
  -af "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={I}:measured_TP={TP}:measured_LRA={LRA}:measured_thresh={thresh}:offset={off}:linear=true" \
  -c:v h264_nvenc -preset p5 -tune hq -rc vbr -cq 19 -b:v 0 -maxrate 20M -bufsize 40M \
  -profile:v high -pix_fmt yuv420p -r 30 \
  -c:a aac -b:a 192k -ar 48000 -ac 2 -movflags +faststart -shortest clip_{idx}.mp4
```

---

## 7. `verify_output()` Specifications

Every generated clip must pass strict verification before delivery:
1. **Dimensions:** Exactly `1080 x 1920`.
2. **Video Codec:** `h264` (High profile, Level 4.1 or 4.2).
3. **Pixel Format:** `yuv420p`.
4. **Frame Rate:** Exactly `30.0 fps`.
5. **Audio Stream:** AAC stereo (`2 channels`), `48000 Hz`, bitrate $\ge 160\text{kbps}$.
6. **Duration:** Within configured $[min\_dur, max\_dur]$ bounds ($\pm 0.5$s padding tolerance).
7. **Container Faststart:** The `moov` atom **must** precede the `mdat` atom for instant social media playback.
8. **Integrated Loudness:** Measured at $-14 \pm 1.0\text{ LUFS}$ with true peak $\le -1.0\text{ dBTP}$.
9. **Black / Frozen Frame Check:** First 15 frames must not be uniform black or frozen freeze-frames.

---

## 8. Post-Render Cleanup Trigger

```python
if all_clips_verified:
    housekeeping.cleanup_after_render(
        work_dir=work_dir,
        roots=[cfg.work_dir],
        keep_source=cfg.keep_source,  # True by default
        dry_run=False
    )
```
- Deletes `cut_*.mp4` and `*.raw` intermediates.
- Preserves `source.mkv`, `info.json`, `words.json`, and `candidates.json`.
