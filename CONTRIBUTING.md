# Contributing to AutoClipper

Thank you for your interest in contributing to AutoClipper! AutoClipper is an open-source, 100% local, hardware-adaptive AI clipping studio that transforms long-form videos into high-retention vertical clips with zero cloud dependencies.

---

## 1. Core Principles & Philosophy

Before writing any code, please familiarize yourself with our immutable rules (from `V3_PLAN.md` §1):

- **100% Local & Zero Cloud Calls:** All processing must run strictly on the user's machine. No third-party SaaS APIs, no analytics, no telemetry, and no accounts.
- **Hardware Adaptive:** AutoClipper runs on modest systems (CPU-only, integrated GPUs) as well as dedicated NVIDIA/AMD/Apple hardware. Never assume high-end GPUs.
- **Preserve Existing Behavior:** Public interfaces, CLI flags, config keys, and output directory layouts must remain backwards-compatible.
- **Consent-First System Changes:** Never install, download, or configure anything on the user's system without explicit, granular consent.
- **Fail Loudly & Helpfully:** Errors must clearly explain what happened, why, and provide actionable steps to resolve the issue.

---

## 2. Development Setup

### Prerequisites
- Python 3.11 or 3.12
- FFmpeg 7+ (accessible via `PATH`)
- Ollama running locally (for end-to-end testing with `qwen2.5:14b` or smaller models)
- Git

### Setup Virtual Environment
```bash
# Clone the repository
git clone https://github.com/anishupr47-git/Clipper.git
cd Clipper

# Create virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Linux/macOS

# Install in editable mode with development dependencies
pip install -e .[dev,ui]
```

---

## 3. Coding Standards & Linter

We enforce clean, modern Python standards:
- **Python 3.11+ syntax:** Use modern typing (`int | None`, `list[dict]`, not `Optional` or `typing.List`).
- **Paths:** Always use `pathlib.Path`. Never use hardcoded backslashes, drive letters, or OS-specific path separators.
- **Subprocess Security:** Never use `shell=True` or string concatenation for shell commands. Always pass argument lists. Use `autoclipper.safety.safe_subprocess_run()` where appropriate.
- **Linting & Formatting:**
  ```bash
  # Check code with Ruff
  python -m ruff check src/
  ```

---

## 4. Testing Requirements

- **Fast, Isolated Unit Tests:** All unit tests must run offline, without requiring a GPU, Ollama, Whisper weights, or network access. Mock all heavy dependencies.
- **Running the Test Suite:**
  ```bash
  pytest tests/unit
  ```
- **Definition of Done for Pull Requests:**
  - [ ] All new code has corresponding unit test coverage.
  - [ ] Full test suite passes 100% green (`pytest tests/unit`).
  - [ ] `ruff check src/` reports zero errors.
  - [ ] No regression of existing behavior or CLI commands.
  - [ ] License recorded in `docs/DEPENDENCIES.md` if any new dependency is introduced.

---

## 5. Submitting Pull Requests & Issues

- **Bug Reports:** Always run `autoclipper doctor` or `autoclipper diag` and include the output in the bug report template.
- **Commit Messages:** Follow the task ID convention: `[<task ID>] <summary>` (e.g. `[1.1] feat: add standalone system profiler`).
- **Human Decisions:** Do not make unilateral decisions regarding branding, bundled FFmpeg licensing, or legal policies. Refer to `docs/QUESTIONS.md`.

Thank you for helping build a truly autonomous, private, and open-source video repurposing studio!
