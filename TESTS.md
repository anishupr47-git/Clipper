# AutoClipper: TESTS.md
> **Complete Testing Specification & Test Catalogue (92 Unit Cases)**  
> **Source of Truth:** PLAN.md v2.2 (§6, §13) & FIX.md (§3.13)

---

## 1. Test Strategy Overview

AutoClipper employs a three-tier test methodology:

```mermaid
flowchart TD
    T1["1. Unit Tests (92 cases)\nFast, isolated, mocked side-effects\npytest -m 'not slow and not golden'"]
    T2["2. Golden Set Evaluation\nhit@3 metric over 5-8 videos\npython tests/golden/eval.py"]
    T3["3. Integration Test\nSynthetic 40s fixture video end-to-end\npytest -m slow"]

    T1 -->|Pass| T2
    T2 -->|hit@3 >= 60%| T3
    T3 --> Delivery(["Ready for Release"])
```

- **Unit Tests:** Deterministic tests covering core algorithms, safety sanitizers, Merkle cache, and resource boundaries. Side-effects (subprocess, network, GPU) are isolated or mocked.
- **Golden Set:** Measures clip selection accuracy against hand-labeled ground truth using local Ollama.
- **Integration Test:** Runs a full pipeline pass on a synthetic 40-second test video.

---

## 2. Unit Test Catalogue (92 Cases Across 9 Modules)

### 2.1 `tests/unit/test_safety.py` (22 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 1 | `test_validate_video_id_valid` | `"dQw4w9WgXcQ"` | Returns `"dQw4w9WgXcQ"` |
| 2 | `test_validate_video_id_too_short` | `"abc123"` | Raises `ValueError` |
| 3 | `test_validate_video_id_too_long` | `"dQw4w9WgXcQ123"` | Raises `ValueError` |
| 4 | `test_validate_video_id_invalid_chars` | `"dQw4w9WgXc!"` | Raises `ValueError` |
| 5 | `test_validate_video_id_newline` | `"dQw4w9WgXcQ\n"` | Raises `ValueError` (C3 regex check) |
| 6 | `test_validate_url_canonical_watch` | `"https://www.youtube.com/watch?v=dQw4w9WgXcQ"` | Returns canonical URL |
| 7 | `test_validate_url_short` | `"https://youtu.be/dQw4w9WgXcQ"` | Returns canonical URL |
| 8 | `test_validate_url_shorts_path` | `"https://www.youtube.com/shorts/dQw4w9WgXcQ"` | Returns canonical URL |
| 9 | `test_validate_url_live_path` | `"https://www.youtube.com/live/dQw4w9WgXcQ"` | Returns canonical URL |
| 10 | `test_validate_url_strips_playlist` | `"https://youtube.com/watch?v=dQw4w9WgXcQ&list=PL123"` | Strips query params, returns canonical |
| 11 | `test_validate_url_rejects_http` | `"http://www.youtube.com/watch?v=dQw4w9WgXcQ"` | Raises `ValueError` |
| 12 | `test_validate_url_rejects_credentials` | `"https://user:pass@youtube.com/watch?v=dQw4w9WgXcQ"` | Raises `ValueError` |
| 13 | `test_validate_url_rejects_port` | `"https://youtube.com:8080/watch?v=dQw4w9WgXcQ"` | Raises `ValueError` |
| 14 | `test_validate_url_smuggling` | `"https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ"` | Raises `ValueError` |
| 15 | `test_safe_join_valid` | `tmp_path, "sub", "file.txt"` | Returns resolved path inside root |
| 16 | `test_safe_join_traversal_dotdot` | `tmp_path, "..", "secret.txt"` | Raises `ValueError` |
| 17 | `test_safe_join_traversal_windows` | `tmp_path, "..\system32"` | Normalizes `\` to `/`, raises `ValueError` |
| 18 | `test_ass_escape_strip_override` | `"{\\an8}Hello world"` | Returns `"Hello world"` (A6) |
| 19 | `test_ass_escape_newlines` | `"Line1\\NLine2"` | Returns `"Line1 Line2"` |
| 20 | `test_ass_escape_unicode_cf` | `"Hello\u200BWorld"` | Strips zero-width space |
| 21 | `test_token_bucket_timing` | Injected fake clock, capacity 2 | `acquire(3)` raises `ValueError`; timing delays |
| 22 | `test_circuit_breaker_trips` | 3 consecutive failures | Trips to OPEN; calls fail fast with `CircuitOpenError` |

---

### 2.2 `tests/unit/test_heatmap.py` (8 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 23 | `test_peaks_empty_heatmap` | `None`, `duration=100.0` | Returns `[]` |
| 24 | `test_peaks_too_few_bins` | 15 bins, `duration=100.0` | Returns `[]` (< 20 bins check) |
| 25 | `test_peaks_skip_head` | Spike at `t=2.0s` in 100s video | Skipped (head 4% threshold) |
| 26 | `test_peaks_min_value_threshold` | Bins all `< 0.70` | Returns `[]` |
| 27 | `test_peaks_center_math` | Bin `start=10.0, end=20.0` | Center accurately computed as `15.0s` |
| 28 | `test_peaks_nms_suppression` | Two peaks 20s apart | Second peak suppressed by `min_gap=45.0` |
| 29 | `test_peaks_boundary_clamping` | Center at `t=10.0s`, duration 100s | Clamped to `[0.0, 55.0]` |
| 30 | `test_peaks_stable_ties` | Identical engagement values | Deterministic, stable ordering |

---

### 2.3 `tests/unit/test_textindex.py` (9 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 31 | `test_build_sentences_punctuation` | Words with `.`, `?`, `!` | Splits cleanly into sentences |
| 32 | `test_build_sentences_pause` | Pause $> 1.0$s between words | Splits into separate sentences |
| 33 | `test_build_sentences_max_words` | 40 words with no punctuation | Splits at 35 words |
| 34 | `test_build_sentences_abbreviations` | `"Mr. Smith", "Dr. Jones"` | Does not split on abbreviation period |
| 35 | `test_build_sentences_numbers` | `"version 3.5 was released"` | Does not split on decimal point |
| 36 | `test_word_index_slice_exact` | `slice(10.0, 20.0)` | Returns words with $10.0 \le \text{start} < 20.0$ |
| 37 | `test_word_index_slice_empty` | Time slice with no speech | Returns `[]` |
| 38 | `test_word_index_sentence_at` | Timestamps at boundaries | Returns containing sentence index |
| 39 | `test_word_index_empty_raises` | `sentence_at` with no sentences | Raises `ValueError` |

---

### 2.4 `tests/unit/test_track.py` (6 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 40 | `test_smooth_cx_jitter` | Synthetic high-frequency noise | Median filter + EMA attenuates jitter |
| 41 | `test_smooth_cx_dropout` | Missing detections for 0.4s | Gap filled without position reset |
| 42 | `test_smooth_cx_deadzone` | Subject drifts within $\pm 4\%$ | Camera center remains stationary |
| 43 | `test_smooth_cx_bounds` | Severe offset past frame width | Clamped to $[0, W - \text{crop\_w}]$ |
| 44 | `test_scene_cut_reset` | Histogram correlation $< 0.5$ | Hard cut; EMA smoothing does not cross cut |
| 45 | `test_mode_hysteresis` | Mode switch lasting 1.2s | Merged into neighbor (kills flicker) |

---

### 2.5 `tests/unit/test_housekeeping.py` (21 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 46 | `test_safe_rm_inside_root` | File inside `work_dir` | Deleted; returns byte count |
| 47 | `test_safe_rm_traversal_blocked` | Path outside roots | Raises `ValueError` |
| 48 | `test_safe_rm_refuses_root` | Passing `work_dir` itself | Raises `ValueError` (cannot delete root) |
| 49 | `test_safe_rm_dry_run` | `dry_run=True` | Returns bytes; files remain on disk |
| 50 | `test_cleanup_after_render_keep_true` | `keep_source=True` | Drops `cut_*.mp4`, keeps `source.*` & JSONs |
| 51 | `test_cleanup_after_render_keep_false`| `keep_source=False` | Drops `source.*` and `cut_*.mp4` |
| 52 | `test_cleanup_after_render_keeps_clips`| `work/clip_0.mp4` | Kept for Stage 8 cache validity (A5) |
| 53 | `test_cleanup_posted_ignores_unposted` | No `posted.json` | Directory untouched |
| 54 | `test_cleanup_posted_handles_corrupted`| Invalid JSON in `posted.json` | Skipped safely without crashing |
| 55 | `test_cleanup_posted_grace_active` | `posted_at = now - 24h` | Clips untouched (< 48h grace) |
| 56 | `test_cleanup_posted_expired` | `posted_at = now - 72h` | Deletes `clip_*.mp4`; keeps reports |
| 57 | `test_evict_oldest_work_order` | Folders A (old), B (new) | Deletes A first by mtime |
| 58 | `test_evict_oldest_work_threshold` | Free space $\ge 15.0$ GB | Returns 0; no deletion |
| 59 | `test_run_isolated_top_level_worker` | Top-level picklable function | Executes, returns value, cleans VRAM |
| 60 | `test_run_isolated_unpicklable` | Lambda worker | Raises pickling exception |
| 61 | `test_vram_used_mb_missing_smi` | Mock `FileNotFoundError` | Returns `None` |
| 62 | `test_wait_vram_below_timeout` | VRAM persistently high | Returns `False` upon timeout |
| 63 | `test_ensure_free_sufficient` | Need 5 GB, 20 GB free | Returns normally |
| 64 | `test_ensure_free_insufficient` | Need 50 GB, 10 GB free | Raises `RuntimeError` |
| 65 | `test_mark_posted_writes_json` | Valid video ID | Writes `posted.json` with timestamp |
| 66 | `test_sweep_integration` | Full sweep call | Cleans expired posted and low disk |

---

### 2.6 `tests/unit/test_candidates.py` (7 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 67 | `test_fuse_and_nms_weights_sum` | Default `WEIGHTS` dict | Weights sum to `1.0` |
| 68 | `test_fuse_and_nms_suppression` | Two candidates 20s apart | Lower scoring candidate suppressed |
| 69 | `test_fuse_and_nms_top_k` | 15 candidates | Retains top 8 |
| 70 | `test_extract_reason_first` | Mock LLM response | Reason field parsed before IDs |
| 71 | `test_extract_id_mapping` | Sentence IDs 5 to 10 | Timestamps mapped accurately |
| 72 | `test_extract_score_threshold` | Moments scored 4 and 8 | Moment scored 4 discarded (< 6) |
| 73 | `test_delimiters_stripped` | Body with `<<<TRANSCRIPT` | Delimiters stripped before prompt |

---

### 2.7 `tests/unit/test_cache.py` (7 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 74 | `test_cache_key_deterministic` | Same inputs, different order | Identical SHA-256 key |
| 75 | `test_cache_key_schema_invalidation`| Bump `SCHEMA_VERSION` | Different cache key generated |
| 76 | `test_cache_key_prompt_invalidation`| Bump `PROMPT_VERSION` | Stage 4+ invalidated; Stage 1–3 unchanged |
| 77 | `test_cache_hit_valid_artifacts` | JSON exists + file exists | Returns cached dict |
| 78 | `test_cache_miss_missing_artifact` | JSON exists, file deleted | Returns `None` (artifact check) |
| 79 | `test_cache_set_atomic_replace` | Write cache envelope | Atomic replace without file lock crash |
| 80 | `test_cache_no_pickle_used` | Inspect cache file | Valid JSON; no pickle markers |

---

### 2.8 `tests/unit/test_transcribe.py` (6 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 81 | `test_merge_ranges_overlapping` | `[(0, 30), (20, 50)]` | Merged to `[(0, 50)]` |
| 82 | `test_merge_ranges_disjoint` | `[(0, 30), (45, 90)]` | Returns unchanged |
| 83 | `test_range_offset_restored` | Range `[100, 130]` | Returned words offset by `+100.0s` |
| 84 | `test_monotonic_word_times` | Word list | All $s \le e$ and $s_{i+1} \ge s_i$ |
| 85 | `test_zero_negative_durations` | Word list | All $e - s \ge 0.0$ |
| 86 | `test_vram_guard_called` | Worker exit | `wait_vram_below()` confirmed after child exit |

---

### 2.9 `tests/unit/test_cut.py` (7 Cases)
| # | Test Function | Input / Fixture | Expected Behavior |
|---|---|---|---|
| 87 | `test_cut_padding_math` | Cand `[10.0, 20.0]` | Start `9.85s`, end `20.40s` (-0.15 / +0.40) |
| 88 | `test_cut_start_zero_clamp` | Cand `[0.05, 10.0]` | Start clamped to `0.0s` |
| 89 | `test_cut_duration_clamp` | Cand at video end | End clamped to `source_duration` |
| 90 | `test_cut_forced_30fps_flag` | Inspect FFmpeg args | Contains `-vf fps=30` |
| 91 | `test_cut_crf12_reencode` | Inspect FFmpeg args | Contains `-crf 12 -preset veryfast` |
| 92 | `test_cut_subprocess_call` | Mocked `safety.run` | Command executes with list args |

---

## 3. Golden Set Evaluation Framework

- **Metric:** `hit@3` measured per video:
  $$\text{hit@3} = \frac{\text{Videos with at least 1 clip having } \text{IoU} \ge 0.50 \text{ with ground truth}}{\text{Total Evaluation Videos}}$$
- **Execution:** `python tests/golden/eval.py`.
- **Policy:** Never merge a prompt or model change that lowers `hit@3`.

---

## 4. Integration Test (`pytest -m slow`)

Generates a synthetic 40-second test video with audio and verifies full pipeline execution:
```bash
pytest -m slow
```

---

## 5. `verify_output()` Faststart & Verification Spec

```python
def check_faststart(path: Path) -> bool:
    """Parses top-level MP4 boxes to confirm 'moov' precedes 'mdat'."""
    with open(path, "rb") as f:
        moov_pos = -1
        mdat_pos = -1
        pos = 0
        while True:
            header = f.read(8)
            if len(header) < 8:
                break
            size, box_type = struct.unpack(">I4s", header)
            box_str = box_type.decode("latin1", errors="ignore")
            if box_str == "moov" and moov_pos == -1:
                moov_pos = pos
            elif box_str == "mdat" and mdat_pos == -1:
                mdat_pos = pos
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
            elif size == 0:
                break
            pos += size
            f.seek(pos)
    return moov_pos != -1 and mdat_pos != -1 and moov_pos < mdat_pos
```
