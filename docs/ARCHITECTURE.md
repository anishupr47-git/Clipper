# AutoClipper Architecture & Contributor Guide (`docs/ARCHITECTURE.md`)

Welcome to the AutoClipper codebase! AutoClipper is a **100% local, privacy-first, hardware-adaptive clipping studio**. It turns long videos into finished, captioned, face-tracked, high-retention vertical clips using only local AI models and local hardware acceleration.

This document explains how AutoClipper works under the hood and provides step-by-step guides for extending the platform with custom plugins.

---

## 1. Pipeline Architecture & Data Flow

AutoClipper executes as a strictly sequential, stage-isolated pipeline with explicit VRAM reclamation between heavy AI workloads.

```mermaid
flowchart TD
    subgraph Ingestion
        A["Source (YouTube / MP4 / Batch)"] --> B["Ingest Stage"]
        B -->|Audio Extraction| C["Work Directory (work/vid/)"]
    end

    subgraph Analysis ["Analysis & Signal Mining"]
        C --> D["ASR / Transcription (Faster-Whisper on GPU)"]
        D -->|transcribe.json (Unload Whisper)| E["Signal Reranker (Heatmap / Energy / Scene)"]
        E --> F["LLM Candidate Extraction (qwen2.5 via Ollama)"]
        F -->|candidates.json (Unload Ollama)| G["Candidate Ranking & Filtering"]
    end

    subgraph Framing ["Framing & Visual Composition"]
        G --> H["Face Tracking (YuNet / Facecam ROI)"]
        H --> I["Framing Strategy (Dual-Stack / Full-Canvas / Track / Blur)"]
    end

    subgraph Rendering ["Compositing & NVENC Render"]
        I --> J["Subtitle Styling (ASS Karaoke / Custom Style)"]
        J --> K["Hook Banner & CTA Outro Overlay"]
        K --> L["FFmpeg Hardware Encoding (NVENC / AMF / QSV / x264)"]
    end

    subgraph Packaging ["Output & Metadata"]
        L --> M["Package Stage (output/vid/)"]
        M --> N["clip_N.mp4 + .srt + .vtt + upload_metadata.json + report.md"]
    end
```

---

## 2. Intermediate Disk Artifacts & SQLite Cache

Each stage produces an explicit disk artifact. If the inputs and configuration for a stage have not changed, AutoClipper skips the stage via content-addressed SHA-256 caching:

| Stage | Input Artifacts | Output Artifact | Cache Behavior |
|---|---|---|---|
| `ingest` | Source URL / Video file | `source.mp4`, `audio.wav`, `metadata.json` | Hash of source path/URL |
| `transcribe` | `audio.wav` | `transcribe.json` | Skipped if YouTube native subtitles exist |
| `signals` | `source.mp4`, `audio.wav` | `signals.json` | Audio RMS, scene changes, engagement heat |
| `extract` | `transcribe.json`, `signals.json` | `candidates.json` | Cached by prompt + transcript tokens |
| `framing` | `clip_N` bounds, `source.mp4` | `framing.json` | YuNet face center points + facecam ROI |
| `render` | `framing.json`, `clip.ass` | `clip_N.mp4` | Isolated per clip; fast re-render |

---

## 3. Contributor Plugin Architecture

AutoClipper uses a pluggable interface architecture (`src/autoclipper/plugins/interfaces.py`). Plugins can be registered built-in or loaded dynamically from an external directory without modifying core code.

```mermaid
classDiagram
    class LLMBackend {
        <<interface>>
        +name: str
        +available() bool
        +generate(prompt, schema) str
    }
    class EncoderBackend {
        <<interface>>
        +name: str
        +available() bool
        +ffmpeg_args(quality_profile) list[str]
    }
    class CaptionStylePlugin {
        <<interface>>
        +name: str
        +render_ass(words, width, height) str
    }
    class ExporterPlugin {
        <<interface>>
        +name: str
        +export(clip_path, metadata, output_dir) dict
    }

    LLMBackend <|-- OllamaLLMPlugin
    EncoderBackend <|-- NvencEncoderPlugin
    EncoderBackend <|-- Libx264EncoderPlugin
    CaptionStylePlugin <|-- KaraokeCaptionPlugin
    ExporterPlugin <|-- StandardFolderExporterPlugin
```

---

## 4. Contributor Guide: How to Add a Custom Caption Style in < 15 Minutes

You can add a custom subtitle style by creating a Python file in any plugins directory.

### Step 1: Create Your Plugin File
Create `plugins/neon_glow_captions.py`:

```python
from typing import Any
from autoclipper.plugins.interfaces import CaptionStylePlugin

class NeonGlowCaptionPlugin(CaptionStylePlugin):
    """Custom Cyberpunk Neon Glow caption style."""

    @property
    def name(self) -> str:
        return "neon_glow"

    def render_ass(
        self,
        words: list[dict[str, Any]],
        video_width: int,
        video_height: int,
    ) -> str:
        # 1. Define ASS header with custom fonts and secondary color glow
        header = f"""[Script Info]
Title: Neon Glow Subtitles
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: NeonMain,Montserrat ExtraBold,52,&H0000FFFF,&H00FF00FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,2,2,40,40,220,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        # 2. Iterate through word segments and build ASS dialog lines
        events = []
        for w in words:
            # Word structure: {"w": "Hello", "start": 1.25, "end": 1.75}
            start_fmt = self._fmt_time(w["start"])
            end_fmt = self._fmt_time(w["end"])
            text = w["w"]
            events.append(f"Dialogue: 0,{start_fmt},{end_fmt},NeonMain,,0,0,0,,{{\\k50}}{text}")

        return header + "\n".join(events)

    def _fmt_time(self, s: float) -> str:
        hours = int(s // 3600)
        mins = int((s % 3600) // 60)
        secs = s % 60
        return f"{hours}:{mins:02d}:{secs:05.2f}"
```

### Step 2: Load Your Plugin
Pass your directory to `load_plugins_from_directory("plugins")` or register it in `config.yaml`:
```yaml
config_version: 2
caption_style: "neon_glow"
```

---

## 5. Contributor Guide: How to Add an Alternative LLM Backend

Want to use `llama.cpp`, `LM Studio`, or `vLLM` instead of Ollama?

### Step 1: Implement `LLMBackend`
```python
from typing import Any
import httpx
from autoclipper.plugins.interfaces import LLMBackend

class LMStudioBackend(LLMBackend):
    """Local OpenAI-compatible inference via LM Studio."""

    def __init__(self, endpoint: str = "http://127.0.0.1:1234/v1") -> None:
        self.endpoint = endpoint

    @property
    def name(self) -> str:
        return "lm_studio"

    def available(self) -> bool:
        try:
            r = httpx.get(f"{self.endpoint}/models", timeout=2.0)
            return r.status_code == 200
        except Exception:
            return False

    def generate(self, prompt: str, schema: dict[str, Any] | None = None) -> str:
        payload = {
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
        if schema:
            payload["response_format"] = {"type": "json_object"}
        r = httpx.post(f"{self.endpoint}/chat/completions", json=payload, timeout=120.0)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
```

---

## 6. Contributor Guide: How to Add a Video Encoder

Support Intel QuickSync (QSV), Apple VideoToolbox, or AMD AMF:

```python
import subprocess
from autoclipper.plugins.interfaces import EncoderBackend

class AppleVideoToolboxEncoder(EncoderBackend):
    """Hardware accelerated encoder for Apple Silicon / macOS."""

    @property
    def name(self) -> str:
        return "h264_videotoolbox"

    def available(self) -> bool:
        try:
            out = subprocess.check_output(["ffmpeg", "-encoders"], text=True)
            return "h264_videotoolbox" in out
        except Exception:
            return False

    def ffmpeg_args(self, quality_profile: str = "balanced") -> list[str]:
        bitrate = "6000k" if quality_profile == "best" else "4000k"
        return [
            "-c:v", "h264_videotoolbox",
            "-b:v", bitrate,
            "-pix_fmt", "yuv420p",
        ]
```

---

## 7. Testing & Quality Standards

* **100% Mocked Unit Tests:** Never make live GPU, network, or subprocess calls in unit tests. Mock `OllamaLLM`, `Whisper`, and `ffmpeg`.
* **Execution Speed:** The full unit test suite must run in `< 120s`.
* **Git Law:** Exactly 1 file change per commit, pushed immediately to `main`.
* **Verify Tests:**
  ```bash
  .venv/Scripts/pytest -q
  ```
