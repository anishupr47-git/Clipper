# AutoClipper Test Suite Baseline (Task 0.2)

**Date:** 2026-11-21  
**Environment:** Windows 11 (x64), Python 3.12.7, pytest 9.2.0, pluggy 1.7.0  
**Commit:** `9e68093`  
**Governing Document:** `V3_PLAN.md` §7 (Phase 0, Task 0.2)  

---

## 1. Summary of Results

| Metric | Value |
|---|---|
| **Total Test Items** | 176 |
| **Passed** | 174 |
| **Skipped** | 2 |
| **Failed** | 0 |
| **Errors** | 0 |
| **Duration** | 81.53s |
| **Result** | **100% Green (Zero Failures)** |

---

## 2. Skipped Tests Documentation

As required by `V3_PLAN.md` §1.1 ("Failures documented, not 'fixed' silently"):

1. **`tests/unit/test_ingest.py:17`**
   - **Reason:** `@pytest.mark.skip(reason="Restrictions disabled for testing per user instruction")`
   - **Explanation:** Ingest allowlist enforcement was relaxed during solo developer testing to allow arbitrary YouTube URLs without requiring a pre-populated `sources.yaml`.
2. **`tests/unit/test_ingest.py:63`**
   - **Reason:** `@pytest.mark.skip(reason="Restrictions disabled for testing per user instruction")`
   - **Explanation:** Creator channel permission validation was similarly bypassed for local test clips.

---

## 3. Subsystem Breakdown

| Subsystem | File | Tests | Status |
|---|---|---|---|
| Banner Pill & Overlay | `test_banner.py` | 5 | 5 Passed |
| Merkle & Caching | `test_cache.py` | 7 | 7 Passed |
| Moment Candidates | `test_candidates.py` | 7 | 7 Passed |
| Karaoke Captions | `test_captions.py` | 5 | 5 Passed |
| Command Line Interface | `test_cli.py` | 7 | 7 Passed |
| Configuration | `test_config.py` | 4 | 4 Passed |
| Video Section Cut | `test_cut.py` | 6 | 6 Passed |
| Pre-flight Doctor | `test_doctor.py` | 6 | 6 Passed |
| Golden Evaluation | `test_eval.py` | 3 | 3 Passed |
| Signal Fusion & RMS | `test_features.py` | 5 | 5 Passed |
| Heatmap Telemetry | `test_heatmap.py` | 5 | 5 Passed |
| Hook Variants & Fidelity | `test_hooks.py` | 7 | 7 Passed |
| VRAM & Housekeeping | `test_housekeeping.py` | 12 | 12 Passed |
| Source Ingest | `test_ingest.py` | 9 | 7 Passed, 2 Skipped |
| Ollama LLM Client | `test_llm.py` | 5 | 5 Passed |
| Pydantic Models | `test_models.py` | 6 | 6 Passed |
| Packaging & Reports | `test_package.py` | 6 | 6 Passed |
| Video Renderer & Safe Zones | `test_render.py` | 11 | 11 Passed |
| Rerank Judge | `test_rerank.py` | 4 | 4 Passed |
| Review UI & CLI Inspector | `test_review.py` | 3 | 3 Passed |
| Safety & Sanitization | `test_safety.py` | 18 | 18 Passed |
| Text Index & Sentences | `test_textindex.py` | 8 | 8 Passed |
| Face Track & Framing | `test_track.py` | 7 | 7 Passed |
| Faster-Whisper ASR | `test_transcribe.py` | 6 | 6 Passed |
| Web Application & SSE | `test_webapp.py` | 5 | 5 Passed |

---

## 4. Acceptance Criteria Verification
- [x] Full test suite executed on current environment.
- [x] Exact results recorded with zero silent fixes.
- [x] Skipped tests documented with exact code rationale.
