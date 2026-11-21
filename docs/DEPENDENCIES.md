# Dependency & License Ledger (`docs/DEPENDENCIES.md`)

Governed by `V3_PLAN.md` §1.1 ("Pin and justify dependencies. Every new dependency needs a one-line justification in docs/DEPENDENCIES.md with its license.") and §9 ("Licensing and compliance checklist").

---

## 1. Core Runtime Dependencies

| Package | Minimum Version | License | Justification |
|---|---|---|---|
| **`pydantic`** | `>=2.7` | MIT | High-performance, type-safe data validation and schema serialization for all pipeline contracts. |
| **`pydantic-settings`** | `>=2.3` | MIT | Hierarchical configuration management supporting YAML config files and environment variable overrides. |
| **`httpx`** | `>=0.27` | BSD-3-Clause | Robust HTTP client for local Ollama LLM requests and YouTube timed-subtitle extraction. |
| **`numpy`** | `>=1.26` | BSD-3-Clause | Vectorized mathematics for face bounding box smoothing, audio RMS calculations, and image buffers. |
| **`opencv-python`** | `>=4.9` | Apache-2.0 | Video frame decoding, YuNet ONNX face detection inference, and contact sheet visual composites. |
| **`Pillow`** | `>=10.0` | HPND | High-quality 2D drawing of rounded hook banner pills, logo badges, and text auto-shrinking. |
| **`typer`** | `>=0.12` | MIT | Modern, type-annotated CLI engine driving `autoclipper run`, `doctor`, `stats`, and `clean`. |
| **`rich`** | `>=13.0` | MIT | Rich terminal UI rendering, diagnostic tables, and console-mode clip inspection. |
| **`pyyaml`** | `>=6.0` | MIT | Structured configuration file parser reading `config.yaml` and channel permissions in `sources.yaml`. |
| **`yt-dlp`** | `latest` | The Unlicense | Surgical range video downloading (`--download-sections`), YouTube engagement heatmaps, and native subtitles. |
| **`faster-whisper`** | `>=1.1` | MIT | Local, process-isolated Automatic Speech Recognition with word-level timestamps. |
| **`ctranslate2`** | `>=4.6` | MIT | Fast, memory-efficient inference engine powering Faster-Whisper on CPU and GPU. |
| **`nvidia-cublas-cu12`** | `>=12.0` | NVIDIA Software License | GPU linear algebra acceleration for CUDA inference (Windows/Linux only). |
| **`nvidia-cudnn-cu12`** | `==9.*` | NVIDIA Software License | Deep neural network acceleration required by CTranslate2 on NVIDIA hardware. |

---

## 2. Web UI Dependencies (`[ui]`)

| Package | Minimum Version | License | Justification |
|---|---|---|---|
| **`fastapi`** | `>=0.111` | MIT | Async web framework powering the dark-mode dashboard, SSE log streaming, and REST APIs. |
| **`uvicorn`** | `>=0.30` | BSD-3-Clause | Production-ready ASGI server hosting the local web dashboard on `127.0.0.1:8000`. |
| **`python-multipart`** | `>=0.0.9` | Apache-2.0 | Form data and video file upload parser for web interface submissions. |
| **`aiofiles`** | `>=23.0` | Apache-2.0 | Asynchronous disk streaming for video clip preview endpoints. |

---

## 3. Review Interface Dependencies (`[review]`)

| Package | Minimum Version | License | Justification |
|---|---|---|---|
| **`gradio`** | `>=4.26` | Apache-2.0 | Optional interactive web player for trimming clips and tweaking hook banners. |

---

## 4. Development & Testing Dependencies (`[dev]`)

| Package | Minimum Version | License | Justification |
|---|---|---|---|
| **`pytest`** | `>=8.0` | MIT | Test framework running the 174-case offline unit test suite. |
| **`pytest-timeout`** | `latest` | MIT | Safety watchdog preventing infinite subprocess loops during test execution. |
| **`ruff`** | `latest` | MIT / Apache-2.0 | Blazing fast linter and code formatter enforcing consistent Python 3.11+ style. |
| **`pip-audit`** | `latest` | Apache-2.0 | Security vulnerability scanner auditing all installed packages against known CVEs. |

---

## 5. Bundled Assets & External Models

| Asset / Model | Location | License | Justification / Source |
|---|---|---|---|
| **Montserrat ExtraBold** | `assets/fonts/Montserrat-ExtraBold.ttf` | SIL Open Font License 1.1 | High-retention, broadcast-quality font for subtitles and hook pills. |
| **YuNet Face Detector** | `assets/models/face_detection_yunet_2023mar.onnx` | Apache-2.0 | Ultra-lightweight (300 KB) ONNX face detector from OpenCV Zoo. |
| **Qwen 2.5 LLMs** | Ollama (`qwen2.5:3b`, `qwen2.5:7b`, `qwen2.5:14b`, `qwen2.5:32b`) | Apache-2.0 | High-quality open reasoning models for transcript indexing, candidate extraction, and viral hook generation. |
| **Llama 3.2 LLMs** | Ollama (`llama3.2:1b`, `llama3.2:3b`) | Llama 3.2 Community License | Ultra-compact, low-memory LLMs tailored for CPU-only (T0) and low-VRAM (T1) hardware tiers. |
| **Faster-Whisper Models** | Cache (`tiny`, `base`, `small`, `medium`, `large-v3-turbo`) | MIT / Apache-2.0 | Local CTranslate2-optimized speech-to-text models offering word-level timestamp accuracy. |
