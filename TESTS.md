# AutoClipper — TESTS.md
> Testing reference for PLAN.md v2.2 §13. Last updated: 2026-11-19.

---

## 1. Test Strategy Overview

AutoClipper uses **three testing tiers**, applied progressively across the four build phases.

### Tier Definitions

| Tier | Scope | Speed | Marker | Phase Introduced |
|------|-------|-------|--------|-----------------|
| **Unit** | Single function / class in isolation; all I/O mocked or faked | < 1 s each | *(no marker — always run)* | Phase 0 |
| **Golden** | End-to-end LLM+fusion ranking on hand-labeled moments | ~minutes | `@pytest.mark.golden` | Phase 3 |
| **Integration** | Full pipeline on a real 30–60 s fixture video | ~minutes | `@pytest.mark.slow` | Phase 1 |

### How Tiers Map to Phases

```
Phase 0 (Foundation)  → Unit tests for safety, cache, housekeeping, config
Phase 1 (MVP)         → Unit tests for all remaining modules
                        Integration test smoke run (fixture video)
Phase 2 (Polish)      → Unit tests for track, captions, render
Phase 3 (Quality)     → Golden set eval; full integration suite
Phase 4 (Optional)    → No new test tiers; extend existing suites
```

### Design Principles

- **Tests first** for safety-critical modules: `safety.py`, `housekeeping.py`. Write tests *before* the implementation.
- **No real network calls** in unit tests. Mock `yt-dlp`, Ollama, and FFprobe.
- **No GPU required** for unit or golden tests. Transcription and heatmap use pre-computed fixture data.
- **Determinism**: seed all RNG in fixtures (`random.seed(42)`, `numpy.random.seed(42)`).
- **CI-safe**: unit + integration tests must pass on a CPU-only runner with FFmpeg ≥ 7 installed.

---

## 2. Unit Tests Catalogue

### 2.1 `safety.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| safety | `test_safe_join_traversal_dot_dot` | Rejects `../` path traversal | `safe_join("/root", "../etc/passwd")` | Raises `ValueError` |
| safety | `test_safe_join_traversal_encoded` | Rejects URL-encoded `%2F..%2F` traversal | `safe_join("/root", "%2F..%2Fetc")` | Raises `ValueError` |
| safety | `test_safe_join_traversal_windows_backslash` | Rejects Windows `..\\` traversal | `safe_join("/root", "..\\system32")` | Raises `ValueError` |
| safety | `test_safe_join_valid_path` | Accepts normal child path | `safe_join("/root/work", "clip_01")` | Returns `/root/work/clip_01` |
| safety | `test_validate_video_id_valid` | Accepts clean alphanumeric YouTube ID | `validate_video_id("dQw4w9WgXcQ")` | Returns `"dQw4w9WgXcQ"` |
| safety | `test_validate_video_id_unicode_injection` | Rejects Unicode lookalike characters | `validate_video_id("dQw4\u04359WgXcQ")` | Raises `ValueError` |
| safety | `test_validate_video_id_null_byte` | Rejects null bytes in ID | `validate_video_id("abc\x00def")` | Raises `ValueError` |
| safety | `test_validate_video_id_too_long` | Rejects IDs longer than 11 chars | `validate_video_id("a" * 20)` | Raises `ValueError` |
| safety | `test_validate_url_legit` | Accepts genuine YouTube URL | `validate_url("https://www.youtube.com/watch?v=abc123")` | Returns URL unchanged |
| safety | `test_validate_url_smuggling_subdomain` | Rejects `youtube.com.evil.com` URL smuggling | `validate_url("https://youtube.com.evil.com/watch?v=x")` | Raises `ValueError` |
| safety | `test_validate_url_smuggling_path` | Rejects `evil.com/youtube.com` path smuggling | `validate_url("https://evil.com/youtube.com/watch?v=x")` | Raises `ValueError` |
| safety | `test_validate_url_no_scheme` | Rejects scheme-less URL | `validate_url("youtube.com/watch?v=abc")` | Raises `ValueError` |
| safety | `test_sanitize_ass_no_override` | Strips `{\\an8}` ASS override tags | `sanitize_ass_text("{\\an8}Hello world")` | `"Hello world"` |
| safety | `test_sanitize_ass_nested_override` | Strips nested override blocks | `sanitize_ass_text("{\\pos(100,200)\\b1}Text{\\r}")` | `"Text"` |
| safety | `test_sanitize_ass_clean_text` | Leaves text without overrides untouched | `sanitize_ass_text("Hello world")` | `"Hello world"` |
| safety | `test_sanitize_ass_injection_newline` | Removes embedded newlines / `\N` escape | `sanitize_ass_text("Line1\\NLine2")` | Raises `ValueError` or returns `"Line1 Line2"` per spec |
| safety | `test_token_bucket_allows_burst` | Bucket allows up to `capacity` tokens at once | Bucket(rate=10, capacity=5); drain 5 tokens at t=0 | All 5 acquired immediately |
| safety | `test_token_bucket_refill_fake_clock` | Tokens refill at correct rate with fake clock | Drain to 0; advance fake clock by 0.5 s; try to acquire 5 tokens at rate=10 | Exactly 5 tokens available |
| safety | `test_token_bucket_blocks_over_limit` | Cannot acquire more than capacity in one burst | Bucket(rate=10, capacity=5); try to acquire 6 | Raises `RateLimitError` or returns False |
| safety | `test_circuit_breaker_opens_after_threshold` | Opens after N consecutive failures | CB(threshold=3); call `record_failure()` 3× | `is_open()` → `True` |
| safety | `test_circuit_breaker_half_open_after_timeout` | Transitions to half-open after cool-down | Open CB; advance fake clock past `reset_timeout`; call `allow_request()` | Returns `True` (half-open) |
| safety | `test_circuit_breaker_closes_on_success` | Closes on success in half-open state | Half-open CB; call `record_success()` | `is_open()` → `False` |

---

### 2.2 `heatmap.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| heatmap | `test_find_peaks_basic` | Returns correct peak positions | 1-D array `[0,1,3,1,0,2,1]` | Peaks at indices 2 and 5 |
| heatmap | `test_nms_removes_nearby_peaks` | NMS suppresses peaks within `min_dist` | Peaks at `[1.0, 1.1, 5.0]`; `min_dist=0.5` | Returns `[1.0, 5.0]` |
| heatmap | `test_nms_keeps_higher_score_on_tie_position` | NMS keeps higher-scoring peak when positions overlap | Two peaks at same position with scores 0.8 and 0.6 | Keeps score 0.8 |
| heatmap | `test_nms_stable_on_equal_scores` | NMS is deterministic when scores are equal | Two equal-score peaks within `min_dist` | Always removes the same one (earlier index) |
| heatmap | `test_heatmap_none_fallback` | Returns uniform distribution when heatmap is `None` | `compute_peaks(heatmap=None, duration=60.0)` | Returns evenly-spaced candidates covering full duration |
| heatmap | `test_heatmap_all_zeros_fallback` | Treats all-zero heatmap as `None` | `compute_peaks(heatmap=np.zeros(60))` | Returns fallback candidates |
| heatmap | `test_heatmap_sparse_single_peak` | Handles single non-zero spike | Array of zeros with one peak at index 30 | Returns exactly one candidate near t=30 |
| heatmap | `test_heatmap_ties_stability` | Multiple runs of same input give same output order | Run `compute_peaks` twice on tied array | Identical result both times |

---

### 2.3 `textindex.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| textindex | `test_sentence_split_on_punctuation` | Splits at `.`, `?`, `!` | `"Hello. World! OK?"` | 3 sentences |
| textindex | `test_sentence_split_on_pause` | Splits when inter-word gap ≥ pause threshold | Words with timestamps: `[..., gap=1.5s, ...]`; threshold=1.0 s | Sentence boundary at gap |
| textindex | `test_sentence_split_on_35_words` | Splits after exactly 35 words even without punctuation | Synthetic 70-word run-on with no punctuation | Two sentences of 35 words each |
| textindex | `test_sentence_split_combined` | Punctuation wins over word-count mid-way | 20 words, then `.`, then 20 more | Split at punctuation (not at 35) |
| textindex | `test_word_index_bisect_exact` | Bisect finds exact word by start time | WordIndex with 100 words; query t=word[42].start | Returns index 42 |
| textindex | `test_word_index_bisect_between` | Bisect returns correct word when t falls between words | Query t midway between word[10].end and word[11].start | Returns index 10 or 11 per spec |
| textindex | `test_word_index_bisect_before_first` | Handles t < first word start | Query t=0.0 on index starting at 1.0 s | Returns 0 (clamp to first) |
| textindex | `test_word_index_bisect_after_last` | Handles t > last word end | Query t=9999.0 | Returns last index |
| textindex | `test_sentence_ids_unique` | Every sentence gets a unique ID | Build index from fixture transcript | All sentence IDs are distinct strings |

---

### 2.4 `track.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| track | `test_tracker_jitter_bounded` | Per-frame bounding-box delta stays ≤ `max_jump` | Synthetic detections with ±5 px Gaussian jitter | All consecutive bbox deltas ≤ `max_jump` |
| track | `test_tracker_dropout_interpolation` | Tracker interpolates or holds during detection gap | 30 frames of detections; frames 10–15 missing | Output has valid bbox for all 30 frames |
| track | `test_tracker_jump_suppressed` | Large sudden jump in detection is dampened | Insert a 400 px jump at frame 20 | Output delta at frame 20 ≤ `max_jump` |
| track | `test_tracker_no_per_frame_jump_exceeds_threshold` | Invariant: no per-frame output jump > threshold | Random walk detections for 100 frames | `max(|out[i+1]-out[i]|) <= threshold` for all i |
| track | `test_tracker_scene_cut_reset` | Tracker resets state on scene-cut signal | 30 smooth frames, then scene cut flag, then 30 more frames | Position discontinuity allowed at cut; smoothing resumes after |
| track | `test_tracker_initial_frame_no_history` | First frame works with no prior state | Single detection at frame 0 | Returns that detection unchanged |

---

### 2.5 `housekeeping.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| housekeeping | `test_safe_rm_rejects_outside_root` | `safe_rm` refuses paths outside the work root | `safe_rm("/root/work", "/etc/passwd")` | Raises `ValueError`; file not deleted |
| housekeeping | `test_safe_rm_rejects_traversal_symlink` | `safe_rm` refuses symlink escape | Symlink inside root pointing outside; `safe_rm(root, symlink)` | Raises `ValueError` |
| housekeeping | `test_safe_rm_deletes_inside_root` | `safe_rm` deletes valid child path | Temp file inside root; `safe_rm(root, file)` | File deleted; no exception |
| housekeeping | `test_dry_run_computes_bytes` | `dry_run=True` returns byte count without deleting | Temp dir with 3 files totalling 1024 bytes | Returns 1024; all files still exist |
| housekeeping | `test_dry_run_no_deletion` | Dry run makes no filesystem changes | Temp dir with files; `cleanup(..., dry_run=True)` | Directory contents identical before and after |
| housekeeping | `test_cleanup_after_render_keep_source_true` | Keeps `source.mkv`, `words.json`, `candidates.json` when `keep_source=True` | Temp work dir with all render outputs | `source.mkv`, `words.json`, `candidates.json` present after cleanup |
| housekeeping | `test_cleanup_after_render_keeps_other_json` | Never deletes `upload_metadata.json` during render cleanup | Temp work dir with `upload_metadata.json` | File still present |
| housekeeping | `test_cleanup_after_render_removes_source_mkv` | Removes `source.mkv` when `keep_source=False` | Temp work dir; `keep_source=False` | `source.mkv` absent after cleanup |
| housekeeping | `test_cleanup_after_render_always_deletes_cut_mp4` | Always removes `cut_0.mp4` (and `cut_*.mp4`) | Temp work dir with `cut_0.mp4`, `cut_1.mp4` | Both absent after cleanup regardless of `keep_source` |
| housekeeping | `test_cleanup_after_render_always_deletes_raw` | Always removes `*.raw` audio/video intermediates | Temp work dir with `audio.raw`, `video.raw` | Both absent after cleanup |
| housekeeping | `test_cleanup_posted_ignores_unposted_dirs` | Skips clip dirs without `upload_metadata.json` | Temp clips dir with one unposted subdir | Subdir untouched |
| housekeeping | `test_cleanup_posted_ignores_within_grace` | Skips recently-posted clips within grace period | Posted clip modified 1 hour ago; grace=24 h | Dir untouched |
| housekeeping | `test_cleanup_posted_deletes_expired_clip_mp4` | Deletes `clip_*.mp4` from expired posted dirs | Posted clip older than grace; `clip_01.mp4` present | `clip_01.mp4` deleted |
| housekeeping | `test_cleanup_posted_keeps_upload_metadata` | Always retains `upload_metadata.json` even after cleanup | Expired posted dir | `upload_metadata.json` still present |
| housekeeping | `test_evict_oldest_work_deletes_oldest` | Evicts the oldest work dir first | 3 work dirs with different mtimes; free space < 15 GB | Oldest dir removed first |
| housekeeping | `test_evict_oldest_work_stops_when_enough_space` | Stops evicting once free space ≥ 15 GB | 5 dirs; removing first two restores space | Only two dirs removed |
| housekeeping | `test_evict_oldest_work_no_action_when_enough_space` | Does nothing when free space ≥ 15 GB | 15 GB free; 3 work dirs | No dirs deleted |
| housekeeping | `test_run_isolated_executes_worker` | `run_isolated` runs top-level picklable function and returns value | `run_isolated(lambda: 42)` or top-level `def worker(): return 42` | Returns `42` |
| housekeeping | `test_run_isolated_propagates_exception` | Exception inside worker propagates to caller | Worker that raises `RuntimeError("boom")` | Caller receives `RuntimeError("boom")` |
| housekeeping | `test_run_isolated_top_level_picklable_only` | Rejects non-picklable (lambda) on Windows spawn | Pass a lambda on Windows | Raises `PicklingError` or equivalent |

---

### 2.6 `candidates.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| candidates | `test_fusion_weights_sum_to_one` | Fusion coefficients sum to 1.0 | Read `WEIGHTS` constant | `sum(WEIGHTS.values()) == 1.0` |
| candidates | `test_fusion_score_range` | Fused score stays in [0, 1] | Random valid per-signal scores × 100 candidates | All `fused_score` values in [0.0, 1.0] |
| candidates | `test_fusion_respects_weights` | Higher LLM score → higher fused score (all else equal) | Two candidates identical except `llm=0.9` vs `llm=0.1` | Candidate with `llm=0.9` wins |
| candidates | `test_nms_removes_overlap` | NMS removes candidate whose window overlaps winner by ≥ IoU threshold | Two candidates: [0,30] and [15,45]; `iou_threshold=0.3` | Only one survives |
| candidates | `test_nms_keeps_non_overlapping` | NMS retains non-overlapping candidates | [0,30] and [60,90] | Both survive |
| candidates | `test_nms_top_k_limit` | Returns at most `top_k` candidates | 20 non-overlapping candidates; `top_k=5` | Returns exactly 5 |
| candidates | `test_nms_empty_input` | Handles empty input gracefully | `[]` candidates | Returns `[]` |

---

### 2.7 `cache.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| cache | `test_cache_key_deterministic` | Same inputs → same cache key every run | Same video ID + config dict called twice | Identical hex digest |
| cache | `test_cache_key_different_inputs` | Different inputs → different keys | `video_id="A"` vs `video_id="B"` | Different digests |
| cache | `test_cache_hit_returns_cached` | Cache hit returns stored value without recomputing | Store result; retrieve with same key | Returns stored value; compute function not called again |
| cache | `test_cache_miss_calls_compute` | Cache miss calls the compute function | Query a key never stored | Compute function called once; result stored |
| cache | `test_schema_version_bump_invalidates` | Bumping `SCHEMA_VERSION` causes cache miss | Store with version N; bump to N+1; query | Cache miss (old entry treated as stale) |
| cache | `test_cache_key_includes_schema_version` | Cache key encodes `SCHEMA_VERSION` | Compute key at version 1 and version 2 | Different digests |
| cache | `test_concurrent_writes_safe` | Concurrent writes don't corrupt cache | 10 threads write different keys simultaneously | All keys readable with correct values after |

---

### 2.8 `transcribe.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| transcribe | `test_word_times_monotonic` | Word start times are non-decreasing | Run transcription on `words_fixture.json` stub | `words[i].start <= words[i+1].start` for all i |
| transcribe | `test_no_negative_durations` | No word has `end < start` | Same fixture | `words[i].end >= words[i].start` for all i |
| transcribe | `test_offset_math_range` | Transcribing a [t_start, t_end] range offsets correctly | Fixture audio with known words at t=10–20; transcribe range [10, 20] | Returned word times relative to t_start = 0 |
| transcribe | `test_offset_math_no_overlap` | Words do not bleed outside requested range | Transcribe [10, 20] from fixture | No word with `start < 0` or `end > 10` |
| transcribe | `test_empty_audio_returns_empty` | Empty audio returns empty word list | Zero-length audio array | `[]` |
| transcribe | `test_vram_guard_called` | VRAM guard (`wait_vram_below`) invoked before model load | Monkeypatch `wait_vram_below`; run transcription | Monkeypatched function called at least once |

---

### 2.9 `cut.py`

| Module | Test Name | What It Verifies | Fixture / Input | Expected Output |
|--------|-----------|-----------------|----------------|----------------|
| cut | `test_validate_clip_duration_too_short` | Rejects clip shorter than `min_dur` | Clip with `end - start < min_dur` | Raises `ClipValidationError` |
| cut | `test_validate_clip_duration_too_long` | Rejects clip longer than `max_dur` | Clip with `end - start > max_dur` | Raises `ClipValidationError` |
| cut | `test_validate_clip_valid_range` | Accepts clip within `[min_dur, max_dur]` | Clip within bounds | No exception |
| cut | `test_trim_clamps_to_source_bounds` | Trim never produces negative start or start > source duration | Trim request that underflows/overflows source | Start ≥ 0.0; end ≤ source_duration |
| cut | `test_trim_pads_symmetrically` | Padding added symmetrically around candidate window | Candidate [10.0, 20.0]; padding 2.0 s | Cut range [8.0, 22.0] |
| cut | `test_trim_pads_clamped_at_boundaries` | Padding clamped when near start/end of source | Candidate [1.0, 10.0] from 12 s source; padding=2.0 | Start clamped to 0.0 |
| cut | `test_ffmpeg_command_no_shell_injection` | FFmpeg subprocess args are a list, not a shell string | Build `cut_clip()` command | `subprocess.Popen` called with `list`, not `str` |

---

## 3. Golden Set Eval

### 3.1 Purpose
The golden set measures ranking quality end-to-end (LLM + fusion + NMS) against hand-labeled ground-truth moments. It is the acceptance gate for Phase 3.

### 3.2 Building the Golden Set

**Target:** 20–30 labeled moments from 5–8 source videos (diverse topic, length, speaker style).

**Labeling workflow:**
1. Run the full pipeline on each video at a fixed `PROMPT_VERSION`.
2. Open each candidate in the Gradio review UI (Phase 3).
3. For each moment, record in `tests/golden/labeled_moments.json`:
   ```json
   {
     "video_id": "dQw4w9WgXcQ",
     "moments": [
       { "label": "hook_at_punchline", "start": 42.1, "end": 72.3, "quality": "A" },
       ...
     ]
   }
   ```
4. Aim for ≥ 3 "A" quality moments per video; include at least 2 "near miss" moments (quality "B") to test discrimination.
5. **Freeze the labels** — do not re-label after eval starts.

### 3.3 Metric: hit@3 (IoU ≥ 0.5)

For each labeled moment *m*, check whether any of the pipeline's **top-3** ranked candidates overlaps *m* with Intersection-over-Union ≥ 0.5. 

```
IoU(a, b) = overlap_duration / union_duration

hit@3 = (# labeled moments with at least one top-3 candidate at IoU ≥ 0.5)
        ────────────────────────────────────────────────────────────────────
                        total labeled moments
```

### 3.4 Running the Eval

```bash
# From the repo root:
pytest tests/golden/test_golden.py -m golden -v

# Or run the standalone eval script:
python tests/golden/eval.py --labels tests/golden/labeled_moments.json \
                             --results_dir ./eval_results \
                             --top_k 3 \
                             --iou_threshold 0.5
```

The eval script outputs a per-video breakdown and an aggregate `hit@3` score.

### 3.5 Pass Threshold

**Target ≥ 60% hit@3.**

If the eval falls below 60%:
1. Inspect failures: are they fusion weight issues, LLM misses, or bad NMS suppression?
2. Bump `PROMPT_VERSION` and re-run if the LLM is the culprit.
3. Retune fusion weights (`candidates.py` `WEIGHTS`) from `posts.csv` engagement data.
4. Do **not** re-label the golden set to inflate the score.

---

## 4. Integration Test

### 4.1 Purpose
Smoke-test the full pipeline from ingest through `cleanup_after_render` on a known fixture video, without touching the network or a real GPU (use mocked or pre-cached stages where needed).

### 4.2 Fixture

- **File:** `tests/fixtures/clip_30s.mp4` — a 30–60 second public-domain video clip.
- **Words fixture:** `tests/fixtures/words_fixture.json` — pre-computed transcript so transcription is skipped (or mocked).
- Must be committed to the repo. Keep it ≤ 10 MB.

### 4.3 What the Integration Test Verifies

```python
@pytest.mark.slow
def test_full_pipeline(tmp_path, fixture_video):
    ...
```

| Check | Expected |
|-------|----------|
| Pipeline completes without exception | ✅ |
| At least one `clip_*.mp4` produced in work dir | ✅ |
| Each clip passes `verify_output()` (see §5) | ✅ |
| `cut_*.mp4` and `*.raw` removed after `cleanup_after_render()` | ✅ |
| `source.mkv`, `words.json`, `candidates.json` retained (keep_source=True) | ✅ |
| Cache rerun completes in < 10 s (second identical run) | ✅ |
| Phase timings logged (each stage has a `duration_s` entry in log) | ✅ |

### 4.4 Running the Integration Test

```bash
pytest -m slow -v
```

---

## 5. `verify_output()` Spec

`verify_output(path, min_dur, max_dur)` uses `ffprobe` to validate every rendered clip before it is accepted for posting.

### 5.1 Video Stream Checks

| Property | Required Value | ffprobe field |
|----------|---------------|---------------|
| Width × Height | 1080 × 1920 (portrait) | `width`, `height` |
| Codec | H.264 | `codec_name == "h264"` |
| H.264 Profile | High | `profile == "High"` |
| Pixel format | `yuv420p` | `pix_fmt` |
| Frame rate | 30 fps | `r_frame_rate == "30/1"` |

### 5.2 Audio Stream Checks

| Property | Required Value | ffprobe field |
|----------|---------------|---------------|
| Codec | AAC | `codec_name == "aac"` |
| Sample rate | 48 000 Hz | `sample_rate == "48000"` |
| Channels | 2 (stereo) | `channels == 2` |

### 5.3 Duration Check

```
min_dur - PADDING_S  ≤  clip_duration  ≤  max_dur + PADDING_S
```
where `PADDING_S = 0.5` (half a second tolerance for encoder rounding).

### 5.4 Container / Fast-Start Check

The `moov` atom must appear **before** `mdat` in the MP4 container (required for progressive streaming / TikTok upload):

```bash
ffprobe -v quiet -show_entries format_tags=major_brand \
        -of json "clip.mp4"
# and check atom order:
python -c "
import struct, sys
with open(sys.argv[1],'rb') as f:
    data = f.read(65536)
moov = data.find(b'moov')
mdat = data.find(b'mdat')
assert moov < mdat, 'moov must precede mdat (faststart missing)'
" clip.mp4
```

### 5.5 Loudness Check

Measured with `ffmpeg -af loudnorm=print_format=json`:

```
Target integrated loudness: −14 LUFS
Tolerance: ±1 LUFS  (i.e., −15 LUFS ≤ I ≤ −13 LUFS)
```

### 5.6 No Frozen / Black Frames at Start

Run `ffprobe -f lavfi` blackdetect and freezedetect on the first 2 seconds:
- **No black frame** in the first 0–2 s window.
- **No frozen frame** (identical consecutive frames) in the first 0–2 s window.

### 5.7 `verify_output()` Return Value

```python
def verify_output(path: Path, min_dur: float, max_dur: float) -> VerifyResult:
    ...

@dataclass
class VerifyResult:
    ok: bool
    errors: list[str]   # human-readable failure reasons; empty if ok=True
```

Raise `ClipVerificationError(result.errors)` if `not result.ok`.

---

## 6. Test File Structure

```
tests/
├── conftest.py                   # Shared fixtures: tmp_path extensions, fake clock,
│                                 #   fixture video path, monkeypatch helpers
├── fixtures/
│   ├── clip_30s.mp4              # 30–60 s public-domain video (≤ 10 MB)
│   └── words_fixture.json        # Pre-computed transcript for clip_30s.mp4
├── unit/
│   ├── test_safety.py            # §2.1 — 21 test cases
│   ├── test_heatmap.py           # §2.2 — 8 test cases
│   ├── test_textindex.py         # §2.3 — 9 test cases
│   ├── test_track.py             # §2.4 — 6 test cases
│   ├── test_housekeeping.py      # §2.5 — 21 test cases
│   ├── test_candidates.py        # §2.6 — 7 test cases
│   ├── test_cache.py             # §2.7 — 7 test cases
│   ├── test_transcribe.py        # §2.8 — 6 test cases
│   └── test_cut.py               # §2.9 — 7 test cases
└── golden/
    ├── labeled_moments.json      # Hand-labeled ground truth (see §3.2)
    ├── test_golden.py            # hit@3 eval pytest wrapper
    └── eval.py                   # Standalone eval script (see §3.4)
```

### `conftest.py` — Key Fixtures

```python
import pytest, time

@pytest.fixture
def fake_clock(monkeypatch):
    """Controllable fake clock for TokenBucket / CircuitBreaker tests."""
    t = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: t[0])
    return t   # test advances time via t[0] += seconds

@pytest.fixture
def work_root(tmp_path):
    """Temporary work root with standard AutoClipper subdirectory layout."""
    (tmp_path / "clips").mkdir()
    (tmp_path / "work").mkdir()
    return tmp_path

@pytest.fixture
def fixture_video():
    return Path(__file__).parent / "fixtures" / "clip_30s.mp4"

@pytest.fixture
def words_fixture():
    import json
    p = Path(__file__).parent / "fixtures" / "words_fixture.json"
    return json.loads(p.read_text())
```

---

## 7. Running Tests

### 7.1 Install Test Dependencies

```bash
uv pip install pytest pytest-timeout pytest-xdist
```

### 7.2 Unit Tests (fast, always run)

```bash
# Run all unit tests (excludes slow and golden):
pytest tests/unit/ -q

# Run with coverage:
pytest tests/unit/ --cov=src/autoclipper --cov-report=term-missing -q

# Run a single module's tests:
pytest tests/unit/test_safety.py -v

# Run in parallel (faster on multi-core CI):
pytest tests/unit/ -n auto -q
```

### 7.3 Integration Tests (slow, require FFmpeg)

Mark integration tests with:

```python
# In the test file:
import pytest
pytestmark = pytest.mark.slow
```

Register the marker in `pyproject.toml`:

```toml
[tool.pytest.ini_options]
markers = [
    "slow: marks tests as slow (full pipeline integration); deselect with -m 'not slow'",
    "golden: marks golden-set evaluation tests",
]
```

Run:

```bash
# Run integration tests only:
pytest -m slow -v

# Run everything including slow:
pytest -m "slow or not slow" -v

# Skip slow in CI:
pytest -m "not slow and not golden" -q
```

### 7.4 Golden Set Eval

```bash
# As a pytest suite:
pytest tests/golden/test_golden.py -m golden -v --timeout=300

# As a standalone script (more detailed output):
python tests/golden/eval.py \
    --labels  tests/golden/labeled_moments.json \
    --results_dir ./pipeline_outputs \
    --top_k 3 \
    --iou_threshold 0.5
```

The script prints:

```
video_id         | labeled | hits | hit@3
dQw4w9WgXcQ      |    5    |   4  | 80.0%
...
─────────────────────────────────────────
TOTAL            |   25    |  16  | 64.0%  ✅  (target ≥ 60%)
```

### 7.5 Full Test Matrix

```bash
# Phase 0 gate (foundation only):
pytest tests/unit/test_safety.py tests/unit/test_cache.py \
       tests/unit/test_housekeeping.py -q

# Phase 1 gate (all units + integration):
pytest tests/unit/ -q && pytest -m slow -v

# Phase 3 gate (quality loop — all tiers):
pytest tests/unit/ -q
pytest -m slow -v
pytest -m golden -v --timeout=300
```

### 7.6 Recommended CI Pipeline

```yaml
# .github/workflows/test.yml (or equivalent)
steps:
  - name: Unit tests
    run: pytest tests/unit/ -q --timeout=30

  - name: Integration tests
    run: pytest -m slow -v --timeout=180
    if: github.event_name == 'push'

  - name: Golden eval
    run: pytest -m golden -v --timeout=300
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
```

---

*End of TESTS.md — PLAN.md v2.2 §13.*
