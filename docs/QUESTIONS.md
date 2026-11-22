# Decisions Reserved for Human Review (`docs/QUESTIONS.md`)

Governed by `V3_PLAN.md` §10. This document tracks questions that cannot be decided autonomously by the AI agent. Each question includes options, pros/cons, and the agent's recommendation.

---

### Question 1: Final Project Name & Distinctive Branding
- **Context:** AutoClipper is functional but generic. We need a searchable, unique open-source brand (Task 6.3).
- **Options:**
  1. *OpenClipper* (clear, descriptive, open-source focus)
  2. *StudioClipper* / *ClipStudio Local* (highlights studio capability)
  3. *AutoClipper* (keep current name, establish brand continuity)
- **Agent Recommendation:** Option 1 (*OpenClipper*) or retain *AutoClipper* with an `autoclipper` CLI backwards-compatibility alias.
- **Status:** Resolved in Task 6.3. Package name *AutoClipper* retained for brand continuity; dual entrypoint aliases `openclipper` and `clipper` registered in `pyproject.toml` alongside `autoclipper`. Version tagged as `v1.0.0-rc1`.

---

### Question 2: FFmpeg Bundling Strategy & Licensing
- **Context:** `V3_PLAN.md` §6.1 / §9. Bundling FFmpeg simplifies Windows 10-minute setup, but builds can be GPL or LGPL.
- **Options:**
  1. *Zero Bundling (Recommended for Phase 0-5):* Prompt user to install via `winget install Gyan.FFmpeg` or package managers; verify in wizard.
  2. *Bundle LGPL build:* Avoids GPL copyleft propagation into proprietary user workflows.
  3. *Bundle full GPL/non-free build:* Includes complete codec support, but requires source code distribution compliance.
- **Agent Recommendation:** Option 1 during Phases 0–5; explore LGPL redistributable zip in Phase 6.
- **Status:** Open. Does not block setup wizard (the wizard can invoke winget/apt/brew with user consent).

---

### Question 3: Benchmark Test Videos
- **Context:** Golden benchmark eval harness (Task 2.5) requires 10–20 standard videos across content types (podcast, gaming, interview, lecture).
- **Options:**
  1. Human supplies a curated list of CC/public YouTube URLs in `docs/BENCHMARKS.md`.
  2. Use public domain / Creative Commons lecture, podcast, and gameplay streams.
- **Agent Recommendation:** Human supplies preferred URLs during Phase 2; agent provides synthetic/CC0 samples for CI.
- **Status:** Open for Phase 2.

---

### Question 4: Default LLM Models per Tier
- **Context:** `V3_PLAN.md` §4.1 specifies T0–T4 starting recommendations:
  - T0 (CPU): `qwen2.5:1.5b` or `qwen2.5:3b`
  - T1 (4-6GB): `qwen2.5:3b` or `qwen2.5:7b`
  - T2 (8GB): `qwen2.5:7b`
  - T3 (12GB): `qwen2.5:14b` (q4/reduced ctx)
  - T4 (16GB+): `qwen2.5:14b`
- **Agent Recommendation:** Approve this matrix for `data/tiers.json` and validate empirically during calibration.
- **Status:** Ready for human sign-off during Gate 1A.
