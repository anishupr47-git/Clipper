# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]
### Added
- Comprehensive Codebase Audit (`docs/AUDIT.md`) detailing module maps, data flows, and platform coupling.
- Test Suite Baseline verification (`docs/BASELINE.md`) recording 174 passed / 2 skipped tests.
- Human decision ledger (`docs/QUESTIONS.md`) and roadmap progress tracker (`docs/PROGRESS.md`).
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) testing Windows and Ubuntu matrices on Python 3.11 and 3.12.
- Contributing guide (`CONTRIBUTING.md`), issue templates, and PR template.
- Dependency license ledger (`docs/DEPENDENCIES.md`).

---

## [0.1.0] - 2026-11-21
### Added
- **10-Stage Autonomous Video Repurposing Pipeline:** Ingestion, transcription, reasoning, section extraction, face tracking, framing, kinetic captions, hook banner, CTA/outro, and NVENC rendering.
- **Lightning Stream Mode:** Direct YouTube timed token parser bypassing Whisper ASR for 0-second transcription when native subtitles exist.
- **Multi-Platform Aspect Ratios:** 9:16 Vertical, 16:9 Landscape, 1:1 Square, and 4:5 Portrait with adaptive safe zones.
- **Kinetic Karaoke Subtitles:** Frame-accurate word-by-word yellow highlight ASS subtitle generator with drop shadow and outline.
- **Hook Banner & CTA Suite:** Pillow-rendered top pill banner with auto-shrinking text, lower-third CTA badges, split-screen bottom video player, and outro appending.
- **100% Automated Social Metadata:** Viral title generation, provocative pinned comments, copy-paste captions with spaced hashtags, and niche hashtag packs.
- **Netflix-Themed Web Application:** In-browser video previews, SSE live log streaming, one-click copy buttons, and `/api/clear` VRAM reclamation.
- **Deterministic VRAM Sequencing:** Isolated subprocess Faster-Whisper execution and explicit Ollama unload (`keep_alive: 0`) before NVENC encoding.
- **Resilient Engineering:** Merkle tree caching with Windows lock retry, token-bucket rate limiting, circuit breaker, and 174 automated unit tests.
