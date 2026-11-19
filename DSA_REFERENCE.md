# AutoClipper: DSA_REFERENCE.md
> **Data Structures, Algorithmic Complexity & Performance Engineering Reference**  
> **Source of Truth:** PLAN.md v2.2 (§8, §6, §7) & FIX.md (§3.2)

---

## 1. Algorithm Complexity & Implementation Matrix

| Algorithm | Module | Target Complexity | Implementation Strategy |
|---|---|:---:|---|
| **Peak Picking (Heatmap)** | `heatmap.py` | $O(n \log n)$ | Sort bins by engagement value descending; greedy Non-Maximum Suppression (NMS) over timeline centers. |
| **Word Lookup by Time** | `textindex.py` | $O(\log n + k)$ | Precomputed array of monotonic start times; binary search slicing via `bisect_left`. |
| **Sentence Segmentation** | `textindex.py` | $O(n)$ | Single-pass linear scan splitting on punctuation regex, pause duration $> 1.0$s, or max word count $\ge 35$ (with abbreviation guards). |
| **Range Merge & Dedupe** | `transcribe.py` | $O(n \log n)$ | Sort intervals by start timestamp; single-pass interval sweep merging overlapping segments ($s_2 \le e_1$). |
| **Top-K Candidate Selection** | `candidates.py` | $O(n \log k)$ | `heapq.nlargest` or partial sort over composite fusion scores. |
| **Stage Cache Retrieval** | `cache.py` | $O(1)$ | Merkle-DAG content-addressed SHA-256 hash lookup mapping directly to cached JSON files on disk. |
| **Face Trajectory Smoothing** | `track.py` | $O(n)$ | Vectorized NumPy operations: linear gap-fill (hold at edges), sliding median filter ($k=5$), forward-backward EMA ($\alpha=0.15$), dead zone, and cubic smoothstep easing. |
| **Background Blur Acceleration** | `render.py` | $O(1)$ relative | Cover-scale (center-crop to 9:16) then blur at 1/4 resolution, upscale back to 1080x1920 ($\approx 16\times$ cheaper than full-resolution blur). |
| **LRU Directory Eviction** | `housekeeping.py` | $O(d \log d)$ | Scan $d$ work directories, sort ascending by `st_mtime` (refreshed by `os.utime`), greedily delete oldest until free disk $\ge 15.0$ GB. |

---

## 2. Peak Picking Algorithm (`heatmap.py`)

YouTube provides viewer engagement telemetry as an array of bins across video duration with fields `{start_time, end_time, value}`.

```python
def peaks(
    heatmap: list[dict],
    duration: float,
    top_k: int = 6,
    min_value: float = 0.70,
    min_gap: float = 45.0,
    skip_head: float = 0.04
) -> list[tuple[float, float, float]]:
    if not heatmap or len(heatmap) < 20:
        return []

    # 1. Filter out intro noise (first 4% of video)
    head_threshold = skip_head * duration
    valid_bins = [
        b for b in heatmap 
        if b.get("start_time", 0.0) >= head_threshold and b.get("value", 0.0) >= min_value
    ]

    # 2. Sort bins by engagement value descending (stable sort)
    sorted_bins = sorted(valid_bins, key=lambda x: x["value"], reverse=True)

    # 3. Greedy Non-Maximum Suppression (NMS)
    chosen_centers: list[float] = []
    results: list[tuple[float, float, float]] = []

    for b in sorted_bins:
        # Bin center computed accurately from start_time and end_time
        center = (b["start_time"] + b["end_time"]) / 2.0
        # Verify min_gap constraint against all already selected peaks
        if all(abs(center - c) >= min_gap for c in chosen_centers):
            chosen_centers.append(center)
            w_start = max(0.0, center - 45.0)
            w_end = min(duration, center + 45.0)
            results.append((w_start, w_end, float(b["value"])))
            if len(results) >= top_k:
                break

    return results
```

---

## 3. High-Performance Word Indexing (`textindex.py`)

In a 2-hour podcast, Whisper produces $\approx 20,000$ word objects. Performing linear search scans ($O(n)$) inside per-frame rendering loops introduces catastrophic CPU bottlenecks.

```python
import bisect
from autoclipper.models import Word, Sentence

class WordIndex:
    def __init__(self, words: list[Word], sentences: list[Sentence]):
        self.words = words
        self.sentences = sentences
        # Precompute monotonic start timestamps once
        self.starts = [w.s for w in words]
        self.sent_starts = [s.s for s in sentences]

    def slice(self, t0: float, t1: float) -> list[Word]:
        """Words with t0 <= start < t1 in O(log n + k) time."""
        return self.words[bisect.bisect_left(self.starts, t0):bisect.bisect_left(self.starts, t1)]

    def sentence_at(self, t: float) -> int:
        """Finds sentence index containing t in O(log n), clamped."""
        if not self.sentences:
            raise ValueError("no sentences")
        return max(0, min(bisect.bisect_right(self.sent_starts, t) - 1, len(self.sentences) - 1))
```

---

## 4. Range Sweep & Interval Merging (`transcribe.py`)

When transcribing peak heatmap windows, overlapping or adjacent windows must be merged to prevent duplicate Whisper inference passes over the same audio samples.

```python
def merge_ranges(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not ranges:
        return []
    # 1. Sort by start timestamp ascending
    sorted_ranges = sorted(ranges, key=lambda x: x[0])
    merged = [sorted_ranges[0]]

    for current_start, current_end in sorted_ranges[1:]:
        prev_start, prev_end = merged[-1]
        if current_start <= prev_end:
            # Overlapping or contiguous interval: extend boundary
            merged[-1] = (prev_start, max(prev_end, current_end))
        else:
            merged.append((current_start, current_end))

    return merged
```

---

## 5. Vectorized Face Path Smoothing (`track.py`)

Raw face bounding boxes suffer from frame-to-frame detector jitter and false dropouts. `track.py` smooths horizontal crop coordinates ($c_x$) using a multi-stage vectorized signal processing pipeline:

```
[Raw Face Centers] 
       v
1. Linear Gap-Fill (Hold at edges, linear interpolation across gaps)
       v
2. Median Filter k=5 (NumPy sliding 1D window; rejects outlier spikes)
       v
3. Forward-Backward EMA (Zero-phase smoothing, alpha=0.15)
       v
4. Dead Zone Filter (Deadband of +/- 6% crop width)
       v
5. Cubic Smoothstep Easing (S(t) = 3t^2 - 2t^3)
       v
6. 1D Monotonic Interpolation to 30 fps (np.interp)
       v
7. Boundary Clamping [0, W - crop_w]
```

### Zero-Phase EMA Formulation
Standard exponential moving averages (EMA) introduce unavoidable phase lag (the camera pans half a second after the speaker moves). Because AutoClipper operates offline, we run the EMA forward, reverse the sequence, run it backward, and reverse again:
$$y_t = \alpha x_t + (1 - \alpha) y_{t-1}$$
The phase shift cancels out completely, yielding centered, fluid cinematic framing without lagging.

---

## 6. Strict Performance & Resource Rules (PLAN.md §8)

1. **No Nested Linear Scans:** Never iterate over the complete transcript or word list within per-sentence or per-frame loops. Precompute indices once.
2. **Zero Allocations in the Render Loop:** Preallocate output frame buffers (`np.empty((1920, 1080, 3), dtype=np.uint8)`). Re-use memory per frame.
3. **No Python Pixel Manipulation:** Pixel math must execute in compiled C/C++ libraries (NumPy, OpenCV, Pillow). Never write `for y in range(h): for x in range(w):`.
4. **Decoupled Downscaled Sampling:** Face detection runs on 6 fps sampled frames scaled to 640px wide; high-resolution 1080x1920 frames are processed only during the final encode.
5. **Single-Pass Decoding:** Decode each frame of `cut_{idx}.mp4` exactly once sequentially.

---

## 7. Merkle Cache Key Architecture

Cache keys must be deterministic across platforms and process restarts:

```python
import hashlib, json

def compute_cache_key(stage_name: str, stage_version: str, schema_version: str, upstream_keys: list[str], config_subset: dict) -> str:
    canonical = json.dumps([
        stage_name,
        stage_version,
        schema_version,
        sorted(upstream_keys),
        config_subset
    ], sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
```

### Rules (A5)
- Keys form a Merkle DAG based on upstream stage keys, not ephemeral cut file contents.
- A stage cache entry is valid only if its own declared output artifacts exist on disk.
- `SCHEMA_VERSION` change invalidates all caches.
- `PROMPT_VERSION` change invalidates stages 4–9 while preserving stages 1–3 (`source.mkv`, `words.json`).
- `os.utime(work_dir)` runs at the start of every pipeline run to maintain correct LRU eviction order.

---

## 8. Bounded Queue & Pipe Flow (`render.py`)

Piping uncompressed raw video frames between Python and FFmpeg can consume gigabytes of system RAM if not strictly flow-controlled.

```mermaid
sequenceDiagram
    participant OpenCV as OpenCV Reader Thread
    participant Queue as Queue(maxsize=8)
    participant Writer as Writer / Compositor
    participant FFmpeg as FFmpeg stdin Pipe (NVENC)

    OpenCV->>Queue: put(frame) (blocks when full)
    Queue-->>Writer: get()
    Writer->>Writer: Crop + Overlay Banner
    Writer->>FFmpeg: pipe.write(bgr_bytes)
```

- **Queue Depth (`maxsize=8`):** Restricts in-flight memory to $\approx 50\text{ MB}$ ($8 \times 6.22\text{ MB}$), maintaining smooth pipeline throughput without memory blowouts.
- **Backpressure:** If NVENC slows down, `pipe.write()` blocks, which blocks `Writer`, which fills `Queue`, which blocks `OpenCV Reader`. RAM consumption remains strictly bounded.
