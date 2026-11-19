# AutoClipper — Environment Setup & Installation Guide
> Windows 11 · PLAN.md v2.2 §4

---

## 1. Prerequisites

Install **all** of these before creating the Python environment.

| Software | Version | Why needed | Download |
|---|---|---|---|
| **Windows 11** | 22H2 or later | Long-path support, modern PowerShell | already installed |
| **Python** | 3.11 or 3.12 | 3.13 is not yet supported by ctranslate2/faster-whisper (see §2) | [python.org/downloads](https://www.python.org/downloads/) |
| **uv** | ≥ 0.4 | Fast, deterministic dependency resolver + venv manager | `pip install uv` or [docs.astral.sh/uv](https://docs.astral.sh/uv/) |
| **Git** | any recent | Source control, cloning repos | [git-scm.com](https://git-scm.com/) |
| **NVIDIA GPU Driver** | ≥ 525 (CUDA 12.x) | Required for GPU transcription and h264_nvenc encoding | [nvidia.com/drivers](https://www.nvidia.com/drivers/) |
| **CUDA Toolkit** | 12.x (optional) | `nvidia-smi` diagnostic, nvcc not needed at runtime | [developer.nvidia.com/cuda-downloads](https://developer.nvidia.com/cuda-downloads) |
| **FFmpeg** | ≥ 7.0 with h264_nvenc + libass | Video cutting, encoding, caption rendering | see §4 |
| **Ollama** | ≥ 0.3 | Local LLM inference (qwen2.5:14b) | [ollama.com](https://ollama.com/) |
| **yt-dlp** | latest | Downloading source video | see §6 |
| **~30 GB free disk** | — | Models, source video, intermediate files, output clips | — |

> [!IMPORTANT]
> **Enable Windows Long Paths before anything else.** Many Python packages
> embed deep relative paths that exceed the 260-character default.
> Run PowerShell **as Administrator**:
> ```powershell
> New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" `
>   -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force
> ```
> Then restart your terminal.

---

## 2. Python Environment

### Why Python 3.11 or 3.12 — not 3.13

`ctranslate2` (the inference engine used by `faster-whisper`) does **not** publish
pre-built wheels for Python 3.13 as of late 2026. Installing it on 3.13 requires
a local C++ build, which often fails on Windows due to missing MSVC headers.
Stick to **3.11** (most stable, most wheels) or **3.12** (acceptable).

### Install uv

```powershell
pip install uv
# verify
uv --version
```

Or install the standalone binary (no Python needed):
```powershell
# PowerShell (from uv docs)
irm https://astral.sh/uv/install.ps1 | iex
```

### Create the virtual environment

```powershell
cd C:\Users\user\Documents\CLIPPER

# Create venv pinned to Python 3.11 (or 3.12)
uv venv --python 3.11 .venv

# Activate it
.\.venv\Scripts\Activate.ps1
```

If your execution policy blocks activation:
```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

### Generate a hashed lock file and install

```powershell
# Compile requirements with hashes from pyproject.toml
uv pip compile pyproject.toml --generate-hashes -o requirements.lock

# Install from the lock file (reproducible, verified)
uv pip install -r requirements.lock
```

The `--generate-hashes` flag embeds SHA-256 hashes for every wheel and sdist.
pip (and uv) verify these on install, protecting against supply-chain
substitution attacks.

> [!TIP]
> Re-run `uv pip compile` whenever you change `pyproject.toml` and commit
> `requirements.lock` to version control so every developer (or agent)
> installs exactly the same packages.

---

## 3. CUDA / GPU Setup (Windows)

### Background

`faster-whisper` and `ctranslate2` load NVIDIA's cuBLAS and cuDNN DLLs at
runtime. On Linux these are bundled in the wheel. On **Windows** the DLLs live
inside the wheel's `nvidia/*/bin/` directory and Windows does not add them to
`PATH` automatically.

### Install the CUDA wheel packages

These are installed automatically by `uv pip install -r requirements.lock`
because they are listed in `pyproject.toml` (see §9), but here is what they
provide:

| Package | Contents |
|---|---|
| `nvidia-cublas-cu12` | cuBLAS 12.x DLLs |
| `nvidia-cudnn-cu12` | cuDNN 9.x DLLs |

### Make the DLLs visible to Python

**Option A — os.add_dll_directory (recommended, no PATH pollution)**

Add this near the top of `src/autoclipper/__init__.py` (or `housekeeping.py`
startup):

```python
import os, sys
from pathlib import Path

def _add_cuda_dll_dirs() -> None:
    """Add NVIDIA wheel DLL dirs so ctranslate2/cuDNN load on Windows."""
    if sys.platform != "win32":
        return
    site_pkgs = Path(sys.prefix) / "Lib" / "site-packages"
    for vendor in ("nvidia",):
        vendor_dir = site_pkgs / vendor
        if not vendor_dir.is_dir():
            continue
        for sub in vendor_dir.iterdir():
            bin_dir = sub / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))

_add_cuda_dll_dirs()
```

**Option B — add to PATH (simpler, but affects the whole shell session)**

```powershell
# Find the bin dirs (adjust .venv path if needed)
$site = ".\.venv\Lib\site-packages"
$cudaBin   = "$site\nvidia\cublas\bin"
$cudnnBin  = "$site\nvidia\cudnn\bin"
$env:PATH = "$cudaBin;$cudnnBin;$env:PATH"
```

Add these two lines to your shell profile (`$PROFILE`) to make them permanent,
or set them as System Environment Variables in Control Panel.

### Verify CUDA is accessible from Python

```powershell
python - <<'PY'
import ctranslate2
print("CTranslate2 version:", ctranslate2.__version__)
print("CUDA devices:", ctranslate2.get_cuda_device_count())
PY
```

Expected output (with a CUDA 12-capable GPU):
```
CTranslate2 version: 4.6.x
CUDA devices: 1
```

Also verify the driver:
```powershell
nvidia-smi
```

> [!CAUTION]
> If `CUDA devices: 0` is reported even though a GPU is present, the DLLs are
> not being found. Try Option A above, then confirm your driver is ≥ 525 with
> `nvidia-smi`.

---

## 4. FFmpeg Setup

AutoClipper requires FFmpeg **≥ 7.0** built with:
- `h264_nvenc` — hardware H.264 encoding on NVIDIA GPUs
- `libass` — ASS/SSA subtitle rendering for burned-in captions

### Where to get it

The official FFmpeg Windows builds at [ffmpeg.org/download.html](https://ffmpeg.org/download.html)
do **not** include `libass` or NVENC in all variants. Use one of:

| Source | NVENC | libass | Notes |
|---|---|---|---|
| **BtbN/FFmpeg-Builds** (GitHub) | ✅ | ✅ | Recommended. Pick `ffmpeg-master-latest-win64-gpl.zip` |
| **gyan.dev** | ✅ | ✅ | Pick the "full" build, not "essentials" |
| **Compile yourself** | ✅ | ✅ | Only if you need a custom build |

**BtbN install steps:**

```powershell
# 1. Download latest full GPL build
Invoke-WebRequest -Uri "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip" `
  -OutFile "$env:TEMP\ffmpeg.zip"

# 2. Extract
Expand-Archive "$env:TEMP\ffmpeg.zip" -DestinationPath "C:\ffmpeg" -Force

# 3. Add to PATH permanently (system-wide, requires admin) OR user-level:
[System.Environment]::SetEnvironmentVariable(
    "PATH",
    [System.Environment]::GetEnvironmentVariable("PATH","User") + ";C:\ffmpeg\bin",
    "User"
)

# 4. Reload PATH in current session
$env:PATH += ";C:\ffmpeg\bin"
```

### Verify

```powershell
ffmpeg -version | Select-String "ffmpeg version"

# Must show at least one nvenc encoder:
ffmpeg -encoders | findstr nvenc
# Expected: V..... h264_nvenc   NVIDIA NVENC H.264 encoder

# Must show libass for caption rendering:
ffmpeg -encoders | findstr libass
# Expected: (libass shows up in -filters, not -encoders; use:)
ffmpeg -filters | findstr ass
# Expected: ... ass  Burn subtitles
```

> [!NOTE]
> `libass` appears in `ffmpeg -filters` (as the `ass` and `subtitles` filters),
> not in `ffmpeg -encoders`. Both filters must be present for caption rendering.

---

## 5. Ollama Setup

Ollama provides local LLM inference for clip scoring. AutoClipper uses
`qwen2.5:14b` (~9 GB VRAM).

### Install

Download from [ollama.com/download](https://ollama.com/download) and run the
installer. This creates the `ollama` service and CLI.

### Bind to localhost only

> [!IMPORTANT]
> Never bind Ollama to `0.0.0.0`. AutoClipper is a local tool and there is no
> authentication on the Ollama API.

Set these environment variables **before** starting the Ollama service. Add
them to System Environment Variables (Control Panel → System → Advanced →
Environment Variables) **or** to a `.env` file loaded by AutoClipper:

| Variable | Value | Purpose |
|---|---|---|
| `OLLAMA_HOST` | `127.0.0.1:11434` | Restrict to loopback only |
| `OLLAMA_NUM_PARALLEL` | `1` | One request at a time; prevents VRAM exhaustion |
| `OLLAMA_FLASH_ATTENTION` | `1` | Faster inference with flash attention |

```powershell
# Set for current user (persistent across reboots)
[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST",           "127.0.0.1:11434", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_NUM_PARALLEL",   "1",               "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_FLASH_ATTENTION","1",               "User")
```

Restart Ollama after setting these (from the system tray or `Restart-Service Ollama`).

### Pull the model

```powershell
ollama pull qwen2.5:14b
```

This downloads ~9 GB. Verify:

```powershell
ollama list
# Should show: qwen2.5:14b    <hash>    9.0 GB    ...

# Quick smoke test
ollama run qwen2.5:14b "Reply with just: OK"
```

---

## 6. yt-dlp Setup

yt-dlp is used to download source video before processing.

### Install

```powershell
pip install yt-dlp
# or via uv after activating the venv:
uv pip install yt-dlp
```

### Deno / JavaScript extractor requirement

Some sites (e.g. YouTube with certain anti-bot measures) require yt-dlp's
**Jinja2** or **Deno** JS runtime for JavaScript-based extractors. Check the
[yt-dlp README §Dependencies](https://github.com/yt-dlp/yt-dlp#dependencies):

- **Deno** (`deno`): If your target sites need it, install from
  [deno.com](https://deno.com/) and ensure `deno` is on `PATH`.
- Without Deno, most sites still work. yt-dlp will warn if a JS extractor is
  needed.

### Weekly update reminder

yt-dlp tracks streaming site changes aggressively. Set a weekly reminder to
update:

```powershell
pip install -U yt-dlp
# or
uv pip install -U yt-dlp
```

> [!TIP]
> AutoClipper's `autoclipper doctor` command checks the yt-dlp version and
> warns if it has not been updated in more than 7 days.

### Verify

```powershell
yt-dlp --version
```

---

## 7. Model Assets

### 7.1 YuNet Face Detection Model

**File:** `face_detection_yunet_2023mar.onnx`
**Source:** [opencv/opencv_zoo on GitHub](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)

```powershell
# Download
Invoke-WebRequest -Uri "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx" `
  -OutFile "assets\models\face_detection_yunet_2023mar.onnx"
```

**Verify SHA-256:**

```powershell
# PowerShell built-in hash check
Get-FileHash "assets\models\face_detection_yunet_2023mar.onnx" -Algorithm SHA256
```

Compare the output hash against the value listed in the opencv_zoo README for
`face_detection_yunet_2023mar.onnx`. As of the 2023mar release the expected
hash is published on the [releases page](https://github.com/opencv/opencv_zoo/releases).

```powershell
# Or using Python
python -c "
import hashlib, pathlib
data = pathlib.Path('assets/models/face_detection_yunet_2023mar.onnx').read_bytes()
print(hashlib.sha256(data).hexdigest())
"
```

Place the file at:
```
CLIPPER/
  assets/
    models/
      face_detection_yunet_2023mar.onnx
```

### 7.2 Montserrat ExtraBold Font

**License:** SIL Open Font License 1.1 (OFL) — free for commercial and personal use.
**Source:** [Google Fonts — Montserrat](https://fonts.google.com/specimen/Montserrat)

Download steps:
1. Go to [fonts.google.com/specimen/Montserrat](https://fonts.google.com/specimen/Montserrat)
2. Click **Download family**
3. Extract the ZIP
4. Copy `Montserrat-ExtraBold.ttf` (weight 800) to:

```
CLIPPER/
  assets/
    fonts/
      Montserrat-ExtraBold.ttf
```

The font is referenced by `captions.py` and `banner.py` via
`fontsdir=assets/fonts` in the FFmpeg `ass` filter, and loaded by name
`Montserrat-ExtraBold` in ASS style headers.

### 7.3 Whisper large-v3-turbo

**No manual download needed.** `faster-whisper` pulls the model from
Hugging Face on first use and caches it in `~/.cache/huggingface/hub/`.

```python
from faster_whisper import WhisperModel
model = WhisperModel("large-v3-turbo", device="cuda", compute_type="float16")
# First run: downloads ~800 MB to HF cache
```

Requires ~800 MB of VRAM at float16. The model is cached after the first run.

---

## 8. sources.yaml Setup

`sources.yaml` is the **allowlist** of channels/playlists AutoClipper is
permitted to download from. AutoClipper refuses to process any URL whose
channel/uploader is not in this file. This is a deliberate copyright safety
gate: you must affirmatively confirm you have rights before processing.

### Template

```yaml
# sources.yaml — AutoClipper source allowlist
# Add one entry per channel or playlist you have rights to clip.

sources:
  - id: example-channel-id          # Unique slug (URL-safe, no spaces)
    url: https://www.youtube.com/@ExampleChannel
    name: "Example Channel"          # Human-readable label
    license: cc-by                   # See license values below
    credit_line: "Example Channel"   # Attribution text shown in clip description
    max_source_minutes: 60           # Max video duration to process (minutes)
    enabled: true                    # Set false to pause without removing
```

### License field values

| Value | Meaning | Can auto-clip? |
|---|---|---|
| `cc-by` | Creative Commons Attribution | ✅ Yes — credit required |
| `cc-by-sa` | CC Attribution-ShareAlike | ✅ Yes — credit + same license |
| `cc-by-nc` | CC Attribution-NonCommercial | ⚠️ Personal use only |
| `cc0` | Public domain / no rights reserved | ✅ Yes — no credit required |
| `own` | You own the content | ✅ Yes — your own uploads |
| `licensed` | You hold a specific license agreement | ✅ Yes — keep proof of license |
| `unlisted-ok` | Uploader allows clipping (e.g. explicit permission) | ✅ if `--unlisted-ok` flag passed |

> [!CAUTION]
> **Never add a source you do not have rights to clip.** The `license` field
> is not automatically verified. You are responsible for compliance.
> Standard YouTube videos with no CC license must **not** be added.

### How to add a source

1. Find the channel's canonical URL (e.g. `https://www.youtube.com/@Channel`).
2. Add an entry to `sources.yaml` with the correct `license`.
3. Set `credit_line` to the attribution text that will appear in clip metadata.
4. Run `autoclipper doctor` — it validates `sources.yaml` schema.
5. Run `autoclipper run <video_url> --top 3` — the ingest step will confirm
   the channel is allowlisted before downloading.

---

## 9. pyproject.toml Template

Place this at the root of the project (`C:\Users\user\Documents\CLIPPER\pyproject.toml`):

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "autoclipper"
version = "0.1.0"
description = "Automatic short-form clip extraction from long-form video"
readme = "README.md"
license = { text = "MIT" }
requires-python = ">=3.11,<3.13"

dependencies = [
    # Data validation & settings
    "pydantic>=2.0",
    "pydantic-settings>=2.0",

    # HTTP client (yt-dlp API, Ollama)
    "httpx>=0.27",

    # Numerical / vision
    "numpy>=1.26",
    "opencv-python>=4.9",
    "Pillow>=10.0",

    # CLI
    "typer>=0.12",
    "rich>=13.0",

    # Config / data
    "pyyaml>=6.0",

    # Transcription
    "faster-whisper>=1.0",
    "ctranslate2>=4.6",          # Must be >=4.6 for CUDA 12 support

    # Downloader
    "yt-dlp>=2024.1.1",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-cov",
    "pip-audit",
]

[project.scripts]
autoclipper = "autoclipper.cli:app"

[tool.hatch.build.targets.wheel]
packages = ["src/autoclipper"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q --tb=short"

[tool.uv]
# Lock file location (uv >= 0.4)
lock = "requirements.lock"
```

> [!NOTE]
> `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` are **not** listed here because
> they are installed as transitive dependencies of `ctranslate2`. If you need
> to pin them explicitly (e.g. for a specific cuDNN version), add:
> ```toml
> "nvidia-cublas-cu12>=12.0",
> "nvidia-cudnn-cu12>=9.0",
> ```

---

## 10. First Run Checklist

Work through these steps in order. Do not skip to step 3 until step 1 is fully green.

### Step 1 — Run the doctor

```powershell
autoclipper doctor
```

This checks:
- Python version (3.11 or 3.12)
- uv and venv active
- ctranslate2 CUDA device count ≥ 1
- FFmpeg on PATH with h264_nvenc and libass
- Ollama reachable at `127.0.0.1:11434`
- qwen2.5:14b present in `ollama list`
- yt-dlp version freshness (≤ 7 days old)
- YuNet ONNX file present and SHA-256 verified
- Montserrat-ExtraBold.ttf present in `assets/fonts/`
- `sources.yaml` schema valid
- Free disk ≥ 30 GB

**Fix every red item before continuing.** Yellow warnings are non-fatal but
should be resolved soon.

### Step 2 — Add your first source

Edit `sources.yaml` and add a channel you have rights to clip (see §8).

```powershell
# Validate the schema
autoclipper doctor
```

### Step 3 — Process a video

```powershell
autoclipper run "https://www.youtube.com/watch?v=XXXXXXXXXXX" --top 3
```

This will:
1. Verify the channel is in `sources.yaml`
2. Download the video with yt-dlp
3. Generate the engagement heatmap
4. Transcribe with Whisper large-v3-turbo (GPU)
5. Score candidates with qwen2.5:14b via Ollama
6. Cut, track faces, render captions and banner
7. Package `cut_01.mp4`, `cut_02.mp4`, `cut_03.mp4` in the output directory

### Step 4 — Review the clips

Open the output directory and watch each clip. Check:
- Caption timing and accuracy
- Safe zone (no UI overlap at top/bottom)
- Face tracking (subject stays centered)
- Audio loudness (target −14 LUFS)

If the review UI is enabled:
```powershell
autoclipper review
```

### Step 5 — Post and record

Upload clips **manually** to your platform(s). Then record the post:

```powershell
autoclipper posted <video_id>
```

This marks the clips as posted in `posts.csv`, preventing re-processing and
tracking the full lifecycle (pending → posted → archived).

---

## 11. Windows-Specific Gotchas

### 11.1 Multiprocessing: spawn vs fork

Windows uses **spawn** (not fork) for `multiprocessing`. Every worker process
re-imports your module from scratch. If you launch workers at module import
time (outside a `if __name__ == "__main__":` guard), you get an infinite
process spawn loop that crashes your machine.

**Rule:** Every script entry point and every `multiprocessing` or
`concurrent.futures.ProcessPoolExecutor` call **must** be guarded:

```python
# cli.py
def app():
    ...

if __name__ == "__main__":
    app()
```

```python
# Any module spawning workers
def run_parallel(items):
    with ProcessPoolExecutor() as pool:
        return list(pool.map(process_item, items))

if __name__ == "__main__":
    run_parallel(my_items)
```

`transcribe.py` runs Whisper in-process (not subprocess) but loads ctranslate2
which may use threads internally — still guard any driver script.

### 11.2 Path separators in FFmpeg filter strings

FFmpeg filter graphs are **not** Windows path aware. A path like
`C:\Users\user\Documents\CLIPPER\work\captions.ass` will fail because the
backslash is a special character in ASS/FFmpeg filter syntax.

**Solution:** Use `cwd=work_dir` and **relative filenames only** in filter
strings:

```python
import subprocess

subprocess.run(
    ["ffmpeg", "-i", "input.mp4",
     "-vf", "ass=captions.ass:fontsdir=fonts",   # relative paths only
     "output.mp4"],
    cwd=str(work_dir),   # work_dir is a Path; all files relative to it
    check=True,
)
```

Never interpolate absolute Windows paths into `-vf` filter strings.

### 11.3 CUDA DLLs not found

If you see errors like:
```
Could not load library cublas64_12.dll
Could not find: cudnn64_9.dll
```

The NVIDIA wheel DLLs are not on the DLL search path. Fix with
`os.add_dll_directory()` as shown in §3. Confirm the venv's
`Lib/site-packages/nvidia/` directory exists and contains `cublas/bin/` and
`cudnn/bin/`.

### 11.4 Long path names

Windows limits paths to 260 characters by default. AutoClipper work directories
use `{video_id}/{timestamp}/` nesting that can easily exceed this.

Enable long paths once (requires admin, see §1):
```powershell
New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" `
  -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force
```

Also set it in Git:
```powershell
git config --global core.longpaths true
```

### 11.5 PowerShell execution policy

If `.venv\Scripts\Activate.ps1` is blocked:
```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

### 11.6 `findstr` vs `grep`

The verification commands in §4 use `findstr` (Windows built-in). If you use
Git Bash or WSL, substitute `grep` as normal:
```bash
ffmpeg -encoders | grep nvenc
ffmpeg -filters | grep ass
```

### 11.7 Ollama service not starting after env var changes

Ollama reads `OLLAMA_HOST` at **service start**, not at API call time. After
setting environment variables, restart the service:

```powershell
# From an elevated PowerShell
Restart-Service -Name "Ollama"
# or from the system tray: right-click Ollama → Quit, then relaunch
```

---

*End of SETUP.md — cross-reference PLAN.md §4 for the canonical dependency list,
EXECUTION.md for build steps, and SECURITY.md for security hardening.*
