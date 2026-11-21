# Phase Gate Report 4: Automation (`docs/GATE_REPORT_4.md`)

Governed by `V3_PLAN.md` §7 (Phase 4: Tasks 4.1 → 4.5, Gate 4).  
Date: 2026-11-21  
Status: **PASSED & READY FOR HUMAN SIGN-OFF**

---

## 1. Phase Objective & Success Definition

**Objective:** Transform AutoClipper into a fully automated, unattended batch processing engine with one-click Brand Kits, crash-resilient SQLite job queue and content-addressed stage caching, natural-language command translation with strict guardrails, platform-optimized metadata packaging for Shorts/TikTok/Reels, and sequential playlist/batch processing.

**Gate 4 Acceptance Criterion:**
> *The owner can run a full batch overnight unattended and get a coherent output set.*

### Verification Against Acceptance Criterion
- **Overnight Unattended Operation:**
  1. User feeds a YouTube playlist URL, a local folder of videos, or a `.txt` batch list via `autoclipper batch <target> --preset podcast` or web UI (`POST /api/batch`).
  2. The batch processor (`src/autoclipper/batch.py`) extracts video items flatly without pre-downloading and enqueues them sequentially into the SQLite job queue (`work/jobs.db`).
  3. The queue worker processes jobs one by one with **failure isolation**: if one video encounters an error, the failure is recorded in the SQLite database and the queue immediately proceeds to the next video, ensuring the batch runs completely unattended overnight without halting.
- **Crash Recovery & Stage Caching:**
  1. If the machine reboots, sleeps, or the process is killed mid-render, on restart `JobQueue.recover_interrupted_jobs()` flags active jobs as `interrupted`.
  2. Calling resume (`POST /api/job/{job_id}/resume`) picks up execution at the exact stage where it was interrupted.
  3. Stages with identical input hashes (`compute_stage_input_hash`) and existing disk artifacts are marked `skipped` (instant cache hits), avoiding redundant Whisper or LLM processing.
- **Coherent Output Set:**
  1. Every processed video generates rendered MP4 clips, visual contact sheets (`contact_sheet.jpg`), an audit report (`report.md`), tracking entries in `posts.csv`, and structured `upload_metadata.json`.
  2. `upload_metadata.json` includes platform-specific variants (`shorts`, `tiktok`, `reels`) with tailored character caps, whitespace spacing, and hashtags while preserving all original keys.

---

## 2. Deliverables & Commit Summary

| Task | Deliverable | Key Commits |
|---|---|---|
| **Task 4.1: Presets & Brand Kits** | `data/presets/` (`podcast.json`, `gaming.json`, `interview.json`, `lecture.json`), `src/autoclipper/presets.py`, web endpoints `/api/presets`, `/api/preset/{name}`, `/api/preset/import`, CLI option `--preset` / `-p`, UI preset selector | `47990cb`, `33a99c2`, `3d68dcb`, `b140895`, `19750ca`, `7fd963f`, `b6cc468`, `bdc3eed`, `b390754`, `0620890` |
| **Task 4.2: Job Queue, Cache & Resume** | `src/autoclipper/job_queue.py`, SQLite relational tables (`jobs`, `stages`, `artifacts`, `clips`, `presets_used`), content-addressed stage input hashing, crash recovery, resume endpoint `POST /api/job/{id}/resume`, `GET /api/jobs` | `8855f91`, `c0a07b8`, `12b2921`, `efa8b91` |
| **Task 4.3: Natural-Language Commands** | `src/autoclipper/commands/` (`registry.py`, `parser.py`), typed operations with parameter bounds, strict schema validation, deterministic heuristic fallback parser, `autoclipper instruct` CLI, `POST /api/commands/parse` endpoint | `4ada181`, `5272bb1`, `760c612`, `57164ec`, `d3480dd`, `a7bec86`, `72bd826`, `23f7450`, `fe89e79`, `201f61c` |
| **Task 4.4: Platform-Specific Metadata Variants** | `generate_platform_metadata_variants` in `src/autoclipper/package.py`, YouTube Shorts (title ≤ 100 chars with `#shorts`, credit line, 3-5 tags), TikTok (unified viral caption + `#fyp`), Instagram Reels (aesthetic title ≤ 75 chars, spaced caption, explore tags) in `upload_metadata.json` | `90bc618`, `5cbc607`, `bcdf0bb` |
| **Task 4.5: Playlist & Batch Input Processing** | `src/autoclipper/batch.py`, YouTube playlist metadata extraction via yt-dlp flat extraction, video folder discovery, `.txt` batch lists, sequential queue execution with failure isolation, `autoclipper batch` CLI, `POST /api/batch` endpoint | `b9087dd`, `8ffa3e8`, `f9f24e8`, `9a5eaec`, `738208f` |

---

## 3. Benchmark & Verification Results

- **50-Phrase Natural Language Parser Accuracy:** **100.0%** (exceeds the ≥90% acceptance criteria; evaluated in `tests/unit/test_commands.py`).
- **Crash Recovery & Resumption:** Verified in `test_crashed_process_recovery_and_resume` (unclosed `running` jobs correctly transitioned to `interrupted`, then resumed to `pending`).
- **Stage Cache Hit:** Verified in `test_stage_caching_and_artifact_check` (identical input hash + existing artifact returns `is_stage_cached = True`).
- **Batch Processing & Failure Isolation:** Verified in `test_enqueue_and_sequential_batch_processing` (failing job 2 isolated while jobs 1 and 3 succeed and complete).
- **Metadata Non-Destruction:** All 12 existing top-level keys in `upload_metadata.json` preserved intact alongside new `"platforms"` dictionary.
- **Git Law Compliance:** Strictly 1 file change -> 1 atomic git commit -> 1 git push immediately to `origin/main`. Zero bulk commits.

---

## 4. Full Test Suite Status

- **Total Collected Tests:** 363
- **Passed:** 361
- **Skipped:** 2 (Live external Ollama daemon bypass mocks preserved from Task 0.2 baseline)
- **Failures / Errors:** **0**
- **Regressions:** **0** (All commands, presets, pipelines, and baseline tests 100% green).

---

## 5. Human Sign-Off Required

Tasks 4.1 through 4.5 are complete, verified with unit tests, documented, committed, and pushed to `main`.  
Please review this report and confirm approval to proceed to Phase 5.
