# AutoClipper Roadmap Backlog (`docs/BACKLOG.md`)

This backlog catalogs feature proposals, enhancements, and beginner-friendly contributions for AutoClipper. All work adheres to our 100% local, privacy-first, zero-cloud architecture.

---

## 🌟 Good First Issues (Beginner-Friendly)

Tasks labeled `good-first-issue` have well-defined scopes, isolated interfaces, and step-by-step guides in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md).

### 🏷️ `[good-first-issue]` #1: Add Cyberpunk Neon Subtitle Style Plugin
* **Difficulty:** Easy (< 1 hour)
* **Description:** Create a new `CaptionStylePlugin` implementing a high-contrast Cyberpunk aesthetic (bright cyan primary text with magenta secondary karaoke highlight and subtle dark drop shadow).
* **Starting Files:** `src/autoclipper/plugins/interfaces.py`, `src/autoclipper/plugins/builtins.py`.
* **Acceptance Criteria:**
  - Implements `CaptionStylePlugin` interface (`name = "neon"`).
  - Generates valid ASS subtitle headers with 9:16 vertical resolution scaling.
  - Adds a unit test in `tests/unit/test_plugins.py` verifying generated ASS string.

---

### 🏷️ `[good-first-issue]` #2: Add Intel QuickSync (QSV) Video Encoder Plugin
* **Difficulty:** Easy (< 1 hour)
* **Description:** Add support for Intel CPU/GPU hardware encoding (`h264_qsv`) for creators running Intel Core i5/i7/i9 or Intel Arc graphics.
* **Starting Files:** `src/autoclipper/plugins/interfaces.py`, `src/autoclipper/plugins/builtins.py`.
* **Acceptance Criteria:**
  - Implements `EncoderBackend` with `name = "h264_qsv"`.
  - Probes `ffmpeg -encoders` for `h264_qsv` in `available()`.
  - Returns appropriate `-c:v h264_qsv -global_quality 23` arguments.
  - Unit tested with mocked ffmpeg probe.

---

### 🏷️ `[good-first-issue]` #3: Add Apple Silicon VideoToolbox Encoder Plugin
* **Difficulty:** Easy (< 1 hour)
* **Description:** Add native macOS hardware encoding (`h264_videotoolbox`) for Apple Silicon M1/M2/M3/M4 Macs.
* **Starting Files:** `src/autoclipper/plugins/interfaces.py`, `src/autoclipper/plugins/builtins.py`.
* **Acceptance Criteria:**
  - Implements `EncoderBackend` with `name = "h264_videotoolbox"`.
  - Probes `ffmpeg -encoders` for `h264_videotoolbox` in `available()`.
  - Returns `-c:v h264_videotoolbox -b:v 5000k -pix_fmt yuv420p`.

---

### 🏷️ `[good-first-issue]` #4: Add LM Studio / LocalAI OpenAI-Compatible LLM Plugin
* **Difficulty:** Easy to Medium (1-2 hours)
* **Description:** Allow creators to run local models through LM Studio or llama.cpp server via standard `/v1/chat/completions` REST API instead of Ollama.
* **Starting Files:** `src/autoclipper/plugins/interfaces.py`, `src/autoclipper/llm.py`.
* **Acceptance Criteria:**
  - Implements `LLMBackend` with `name = "lm_studio"`.
  - Connects to `http://127.0.0.1:1234/v1` with configurable timeout.
  - Supports JSON schema enforcement where supported or JSON-mode prompt wrapper.
  - Unit tested with mocked `httpx` transport.

---

### 🏷️ `[good-first-issue]` #5: Add Discord Webhook Exporter Plugin
* **Difficulty:** Easy (1 hour)
* **Description:** An `ExporterPlugin` that posts generated clip metadata and thumbnails to a private local Discord webhook channel when a batch finishes.
* **Starting Files:** `src/autoclipper/plugins/interfaces.py`.
* **Acceptance Criteria:**
  - Implements `ExporterPlugin` with `name = "discord"`.
  - Reads webhook URL from config or environment variable.
  - Formats rich Discord embed containing title, hook, and tags.

---

## 🚀 Post-Launch Roadmap Items (Medium / Advanced)

### 📌 Watch-Folder & Channel Monitoring Daemon (Phase 7)
* Continuously monitor a local drop folder for incoming OBS recordings.
* When a recording completes (`.mp4` file size stops changing), automatically triggers clipping queue.

### 📌 Verified Multilingual Subtitle Translation (Phase 8)
* Integrate offline local translation models (e.g. MarianMT, NLLB-200) to produce dual-language subtitles (English + Spanish, English + Nepali/Hindi).

### 📌 Audio-Ducking & Sound Effects Engine (Phase 9)
* Add background music ducking where music automatically lowers by -12dB whenever speech is active.
* Add CC0 subtle hook sound effects (pops, swooshes) at key markers.
