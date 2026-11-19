# AutoClipper: Windows 11 Setup & Environment Guide
> **Target Machine:** Windows 11, Ryzen 7 9700X, RTX 5060 Ti 16GB VRAM, 32GB+ RAM, 1TB SSD  
> **Source of Truth:** PLAN.md v2.2 (§4, §6.16) & FIX.md (§3.12)

---

## 1. Prerequisites Checklist

| Component | Minimum Version | Verification Command | Purpose |
|---|---|---|---|
| **OS** | Windows 11 (Build 22621+) | `winver` | Native modern OS |
| **Python** | 3.11 or 3.12 | `python --version` | Fast C-extensions, wheel compatibility |
| **NVIDIA Driver** | 570+ branch (Blackwell) | `nvidia-smi` | CUDA 12.8 / RTX 50-series support |
| **UV** | Latest | `uv --version` | Ultra-fast Python package management |
| **FFmpeg** | 7.0+ (GPL with NVENC & libass) | `ffmpeg -version` | Hardware video encoding & subtitle burning |
| **Deno** | Latest | `deno --version` | JavaScript runtime required by yt-dlp |
| **Ollama** | Latest | `ollama --version` | Local LLM inference server |

---

## 2. Python Environment Setup via UV

AutoClipper uses `uv` for hash-pinned dependency management. Python 3.11 or 3.12 is required (avoid 3.13 until all wheels like ctranslate2 and opencv are confirmed).

```powershell
# 1. Create a dedicated virtual environment with Python 3.12
uv venv --python 3.12 .venv

# 2. Activate virtual environment
.venv\Scripts\activate

# 3. Compile hash-pinned lockfile
uv pip compile pyproject.toml --generate-hashes -o requirements.lock

# 4. Synchronize environment
uv pip sync requirements.lock

# 5. Install autoclipper in editable mode without altering synced wheels
uv pip install -e . --no-deps
```

---

## 3. CUDA & GPU Setup (Windows)

For RTX 50-series cards (Blackwell), `ctranslate2 >= 4.6` is required. The CUDA and cuDNN libraries are explicitly managed:

```powershell
# Test ctranslate2 CUDA device availability in PowerShell
python -c "import ctranslate2; print('ctranslate2 version:', ctranslate2.__version__, '| CUDA device count:', ctranslate2.get_cuda_device_count())"
```

If CUDA DLLs are not located automatically, add their site-packages `bin` folders to PATH or register them via `os.add_dll_directory` in Python.

---

## 4. FFmpeg Setup (NVENC + libass)

Download a recent `ffmpeg-master-latest-win64-gpl.zip` or `ffmpeg-n7.1-latest-win64-gpl.zip` from BtbN GitHub releases:
1. Extract to `C:\ffmpeg`.
2. Add the actual binary folder (e.g. `C:\ffmpeg\bin` or `C:\ffmpeg\ffmpeg-master-latest-win64-gpl\bin`) to your Windows User `PATH`.
3. Verify in PowerShell:
   ```powershell
   ffmpeg -encoders | findstr nvenc
   # Expected: h264_nvenc, hevc_nvenc
   ffmpeg -filters | findstr " ass "
   # Expected: ass (libass filter)
   ffmpeg -buildconf | findstr libass
   # Expected: --enable-libass
   ```

---

## 5. Ollama Setup

1. Install Ollama for Windows from the official installer.
2. In Windows System Environment Variables, configure:
   ```powershell
   [System.Environment]::SetEnvironmentVariable('OLLAMA_HOST', '127.0.0.1:11434', 'User')
   [System.Environment]::SetEnvironmentVariable('OLLAMA_NUM_PARALLEL', '1', 'User')
   [System.Environment]::SetEnvironmentVariable('OLLAMA_FLASH_ATTENTION', '1', 'User')
   ```
   *(Optional: If your C: drive has limited space, set `OLLAMA_MODELS` to another drive).*
3. Quit Ollama from the Windows taskbar tray and relaunch it to apply environment variables.
4. Pull the primary model:
   ```powershell
   ollama pull qwen2.5:14b
   ```

---

## 6. yt-dlp & Deno Setup

YouTube now frequently requires a JavaScript runtime to solve web player bot verification tokens:
1. Install Deno via PowerShell:
   ```powershell
   irm https://deno.land/install.ps1 | iex
   ```
2. Verify `deno --version` is accessible on PATH.
3. Keep `yt-dlp` updated weekly: `uv pip install --upgrade "yt-dlp[default]"`.

---

## 7. Model & Asset Downloads

### 7.1 OpenCV YuNet Face Detector
Download `face_detection_yunet_2023mar.onnx` from [OpenCV Zoo](https://github.com/opencv/opencv_zoo) into `assets/models/`:
```powershell
New-Item -ItemType Directory -Force -Path assets\models
# Verify file size > 100 KB and inspect SHA256:
Get-FileHash assets\models\face_detection_yunet_2023mar.onnx -Algorithm SHA256
```

### 7.2 Montserrat Subtitle Typography
Download `Montserrat-ExtraBold.ttf` under the SIL Open Font License into `assets/fonts/`:
```powershell
New-Item -ItemType Directory -Force -Path assets\fonts
```

### 7.3 Faster-Whisper Weights
Faster-Whisper downloads standard `large-v3-turbo` CTranslate2 model conversions into cache on first run ($\approx 1.6$ GB on disk, $\approx 3$–$4$ GB VRAM during transcription).

---

## 8. Source Rights Configuration (`sources.yaml`)

Create `sources.yaml` in the repo root:

```yaml
sources:
  - channel_id: UCxxxxxxxxxxxxxxxxxxxxxx
    name: "Example Creator"
    license: permission        # own | permission | clipping-program | cc-by
    proof: "Signed authorization letter or program terms"
    credit_line: "Source: Example Creator"
```

---

## 9. Build Configuration (`pyproject.toml`)

```toml
[project]
name = "autoclipper"
version = "0.1.0"
requires-python = ">=3.11,<3.13"
dependencies = [
  "pydantic>=2.7", "pydantic-settings>=2.3", "httpx>=0.27", "numpy>=1.26",
  "opencv-python>=4.9", "Pillow>=10", "typer>=0.12", "rich>=13", "pyyaml>=6",
  "yt-dlp[default]", "faster-whisper>=1.1", "ctranslate2>=4.6",
  'nvidia-cublas-cu12; sys_platform != "darwin"',
  'nvidia-cudnn-cu12==9.*; sys_platform != "darwin"',
]

[project.optional-dependencies]
dev = ["pytest>=8", "pytest-timeout", "ruff", "pip-audit"]
review = ["gradio>=4.26"]

[project.scripts]
autoclipper = "autoclipper.cli:app"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/autoclipper"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["slow: full-pipeline integration", "golden: needs local Ollama; not for CI"]
```

---

## 10. First Run Workflow

```powershell
# 1. Run doctor pre-flight diagnostics
autoclipper doctor

# 2. Run test processing
autoclipper run "https://www.youtube.com/watch?v=EXAMPLE_ID" --top 3

# 3. Review generated clips
autoclipper review EXAMPLE_ID

# 4. After uploading manually, mark posted to start the 48h cleanup buffer
autoclipper posted EXAMPLE_ID
```

---

## 11. Windows-Specific Technical Notes

1. **Multiprocessing Spawn Rule:** Whisper runs in an isolated child process via `housekeeping.run_isolated()`. Child scripts must be guarded with `if __name__ == "__main__":` to prevent child process bootstrapping failures.
2. **FFmpeg Relative Paths:** In FFmpeg filter syntax, Windows drive colons (e.g., `C:\...`) conflict with filter argument colons. Always run FFmpeg with `cwd = work_dir` and relative arguments (`ass=captions.ass:fontsdir=fonts`).
3. **Workspace Organization:** Workspaces are flat: `work/<video_id>/`.
