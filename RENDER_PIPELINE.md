# AutoClipper: RENDER_PIPELINE.md
> **Deep-Dive Specification:** Video Geometry, Subtitling, Framing, and NVENC Render Engine  
> **Source of Truth:** PLAN.md v2.2 (§6.9–§6.13, §7.7, §8, Appendix A, Appendix B) & FIX.md (§3.10)

---

## 1. Stage Overview & Pipeline Flow

The rendering subsystem converts candidate timestamps and source footage into platform-native 1080x1920 vertical videos with sub-pixel framing, animated word-level captions, hook banners, and broadcast loudness.

```mermaid
flowchart TD
    Source["source.mkv (1440p)"] --> Cut["1. cut.py\nFrame-accurate segment cut\nForced 30 fps (-vf fps=30)\nPadding: -0.15s, +0.40s"]
    Cut --> CutMP4["cut_{idx}.mp4\n(Reads from frame 0)"]
    
    CutMP4 --> Track["2. track.py\nSample 6 fps + YuNet\nSmooth framing plan\nTRACK | STACK | BLUR"]
    CutMP4 --> Captions["3. captions.py\nGenerate captions.ass\nWord-by-word yellow pop\nt0 offset subtraction"]
    Meta["Meta.hook"] --> Banner["4. banner.py\nPillow RGBA rounded pill\nAuto-shrink, fade-out"]
    
    Track --> Plan["FramePlan"]
    Captions --> ASS["captions.ass"]
    Banner --> RGBA["banner_rgba / ROI"]
    
    CutMP4 --> Render["5. render.py\nOpenCV reader thread\nBounded queue (size 8)\nWriter thread -> NVENC stdin\nTwo-pass loudnorm (TP=-1.5)"]
    Plan --> Render
    ASS --> Render
    RGBA --> Render
    
    Render --> Verify["verify_output()\nFormat, codec, faststart, LUFS"]
    Verify -->|Pass| Package["package.py\nPackaged outputs"]
    Package --> HK["housekeeping.cleanup_after_render()\nDrops cut_*.mp4 & *.raw\nRetains source.*, clip_*.mp4 & *.json"]
```

---

## 2. `cut.py` — Frame-Accurate Segment Extraction

Direct seeking inside complex H.264/HEVC 1440p files during per-frame rendering introduces frame-drop drift and keyframe misalignment. AutoClipper eliminates this by cutting a dedicated intermediate segment per candidate first.

### The Extraction Command (PLAN §6.9, A4)
```bash
ffmpeg -nostdin -y -ss {start} -i source.mkv -t {dur} -vf fps=30 -c:v libx264 -preset veryfast -crf 12 -c:a aac -b:a 256k cut_{idx}.mp4
```

### Architectural Principles
1. **`-ss` before `-i` with Re-encode & `-vf fps=30`:** Placing `-ss` before `-i` fast-seeks to the nearest keyframe, and re-encoding with `-crf 12` ensures frame-accurate boundary cutting. Adding `-vf fps=30` locks constant 30 fps so 60 fps or 25 fps sources do not drift against audio.
2. **Padding Rules (Retention Craft):**
   - `start = max(0.0, cand.start - 0.15)`: Cold open. Eliminates dead air before the first spoken consonant.
   - `end = min(source_duration, cand.end + 0.40)`: Natural cadence. Prevents the final word or sentence from clipping abruptly.
3. **Normalized Frame Timeline:** Every downstream stage (`track.py`, `render.py`) reads `cut_{idx}.mp4` starting strictly at **frame 0**.

---

## 3. `track.py` — Face Detection & Framing Plan

Converts standard 16:9 landscape footage into 9:16 vertical video by tracking human subjects using OpenCV YuNet (`face_detection_yunet_2023mar.onnx`).

### 3.1 Sampling & Detection
- Sample the video at **6 fps** (every 5th frame at 30 fps).
- Downscale sample frames to **640px wide** for fast inference throughput.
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
| Exactly 2 | On $\ge 60\%$ of sampled frames | `STACK` | Two vertical 1080x960 crops (crop height $\approx 3\times$ face height, clamped; left face top, right face bottom) |
| 0 or 3+ | No face or complex crowd | `BLUR` | Centered 16:9 video over cover-scaled 1/4 res blurred background |

### 3.4 Hysteresis
Any framing mode segment shorter than **2.0 seconds** is forcibly merged into its neighboring segment to prevent rapid-switching flicker.

### 3.5 TRACK Smoothing Pipeline
1. **Linear Gap Fill:** Hold at edges; linear interpolation across dropouts.
2. **Median Filter ($k=5$):** Rejects single-frame detection outlier spikes.
3. **Zero-Phase Forward-Backward EMA ($\alpha=0.15$):** Runs an exponential moving average forward, reverses the array, runs backward, and reverses again. Eliminates phase lag completely.
4. **Dead Zone Filter:** Camera center only moves if the subject's face center drifts beyond a $\pm 6\%$ horizontal crop-width dead zone.
5. **Smoothstep Easing:** When moving, interpolate center positions using cubic smoothstep: $S(t) = 3t^2 - 2t^3$.
6. **Frame-Rate Interpolation:** Use `np.interp` to expand 6 fps sample centers to full 30 fps per-frame crop coordinates $c_x$.
7. **Boundary Clamping:** Clamp $c_x$ to $[0, W - \text{crop\_width}]$.

---

## 4. `captions.py` — Word-by-Word ASS Subtitles

Subtitles are generated as Advanced SubStation Alpha (`.ass`) files conforming to the 1080x1920 coordinate plane.

### 4.1 ASS Template Architecture (Appendix A)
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
- **Timeline Alignment:** Words have source-timeline timestamps; `generate_ass(words, t0, out_path)` subtracts the cut start timestamp `t0`.
- **Chunking:** Words are grouped into chunks of **2 to 3 words** (break on punctuation, max 16 characters per line, max 2 lines). Chunk end equals next chunk start to eliminate gap flicker.
- **Dialogue Animation:** One Dialogue per word: shows the full chunk, active word highlighted in yellow (`&H0000FFFF&` in BGR) with an 80ms scale pop `\t(0,80,\fscx100\fscy100)`.
- **Safe Zone:** `MarginV: 480` places subtitles safely above platform UI. Side margins of `90px` avoid right-hand buttons.
- **Safety Stripping:** Every word passes through `safety.ass_escape()`. Emoji characters are stripped.

---

## 5. `banner.py` — Hook Banner Overlay

- **Design:** Pillow-rendered RGBA pill shape with semi-transparent dark charcoal background.
- **Typography:** Montserrat ExtraBold, ALL CAPS, white text, auto-shrink to 2 lines.
- **Placement & ROI Blending:** Blended into the top safe zone ($\ge 220$px from top) only within the pill bounding box ROI.
- **Timeline:** Displayed for `hook_seconds` (default 4.0s) with a 0.15s ramp in and 0.30s linear alpha fade-out.

---

## 6. `render.py` — Frame Pipeline & NVENC Encoding

### 6.1 Two-Pass Loudness Normalization (Appendix B)
- **Pass 1 (Analysis):**
  ```bash
  ffmpeg -nostdin -i cut.mp4 -vn -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null -
  ```
- **Pass 2 (Application):**
  Passed with `linear=true` using measured values: `measured_I`, `measured_TP`, `measured_LRA`, `measured_thresh`, `offset`.

### 6.2 Render Process & Stderr Draining
- OpenCV reader thread pushes frames into bounded queue (`maxsize=8`).
- Writer thread composites framing and overlays, writing raw BGR24 to FFmpeg stdin.
- **Stderr Drain:** FFmpeg stderr is continuously drained with `-loglevel error -nostats` in a background thread to prevent pipe deadlocks.
- **Fonts Isolation:** `assets/fonts` is copied to `work/<video_id>/fonts` prior to encoding, allowing relative `fontsdir=fonts` in filter chains.

### 6.3 Mode Transformations
- **`TRACK` Mode:** Crop window of $H \times \frac{9}{16} \times H$ at center $c_x$, resized to $1080 \times 1920$ with `cv2.INTER_LANCZOS4`.
- **`STACK` Mode:** Two crops of $1080 \times 960$ (height $\approx 3 \times$ face height, clamped) stacked vertically.
- **`BLUR` Mode:** Cover-scale center-crop to 9:16 blurred at 1/4 resolution, foreground 16:9 scaled to 1080px wide and centered.

### 6.4 The NVENC Encoding Command (Appendix B)
Executed with `cwd = work_dir`:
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

## 7. `verify_output()` Specifications (PLAN §13)

Returns `VerifyResult(ok: bool, errors: list[str])`:
1. **Dimensions:** Exactly `1080 x 1920`.
2. **Video Codec:** `h264` (High profile).
3. **Pixel Format:** `yuv420p`.
4. **Frame Rate:** Exactly `30.0 fps`.
5. **Audio Stream:** AAC stereo (`2 channels`), `48000 Hz`.
6. **Duration:** Within configured $[min\_dur, max\_dur]$ bounds ($\pm 0.5$s padding tolerance).
7. **Container Faststart:** Top-level box parser confirms `moov` precedes `mdat`.
8. **Integrated Loudness:** Measured at $-14 \pm 1.0\text{ LUFS}$.
9. **Black / Frozen Frame Check:** FFmpeg `blackdetect` and `freezedetect` verify no uniform black or frozen frames at start.

---

## 8. Post-Package Cleanup Trigger

Executed by the CLI after packaging completes:
```python
housekeeping.cleanup_after_render(
    work_dir=work_dir,
    roots=[cfg.work_dir],
    keep_source=cfg.keep_source,
    dry_run=False
)
```
- Deletes `cut_*.mp4` and `*.raw` intermediates.
- Preserves `source.mkv`, `clip_N.mp4`, and all JSON cache files.
