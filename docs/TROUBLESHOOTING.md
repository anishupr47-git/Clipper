# AutoClipper Troubleshooting Guide (`docs/TROUBLESHOOTING.md`)

> **Diagnostic, Remediation, and Common Error Resolution.**  
> Driven by `autoclipper doctor` diagnostics and `V3_PLAN.md` §6 (Task 6.4).

---

## 1. Quick Diagnostics: The Doctor Engine

Whenever encountering an issue, run the pre-flight diagnostic suite first:

```bash
autoclipper doctor
# Or using the alias:
clipper doctor
```

This runs 9 automated hardware and environment probes and prints exact fix recommendations.

---

## 2. Doctor Diagnostics & Remediation Matrix

### 1. `check_python_version`: Python < 3.11 Detected
- **Symptom:** `FAIL: Python version 3.10.x is unsupported. Requires Python >= 3.11.`
- **Cause:** AutoClipper leverages modern Python typing, task groups, and CTranslate2 performance optimizations.
- **Fix:** Install Python 3.12 (recommended) or 3.11 from [python.org](https://www.python.org/downloads/) or via `winget install Python.Python.3.12`.

---

### 2. `check_ffmpeg`: FFmpeg Not Found or Missing Codecs
- **Symptom:** `FAIL: ffmpeg executable not found on system PATH.` or `libx264 codec missing.`
- **Cause:** FFmpeg is not installed or not added to your system's `PATH`.
- **Fix:**
  - **Windows (Winget):** `winget install Gyan.FFmpeg`
  - **Windows (Scoop):** `scoop install ffmpeg`
  - **Linux (Ubuntu/Debian):** `sudo apt update && sudo apt install -y ffmpeg`
  - **Docker:** Use the official `docker-compose up` images which bundle full FFmpeg with NVENC and libx264.

---

### 3. `check_cuda` & `check_gpu_vram`: GPU / CUDA Not Detected
- **Symptom:** `WARN: CUDA not available. Running in CPU fallback mode.` or `FAIL: Less than 2000MB VRAM available.`
- **Cause:** NVIDIA drivers not installed, PyTorch installed without CUDA wheels, or another heavy process (e.g. game, other LLM) is holding VRAM.
- **Fix:**
  1. Verify GPU drivers: run `nvidia-smi` in terminal.
  2. Free up VRAM: click **CLEAR & FREE VRAM** in Web Studio or close background games.
  3. Reinstall PyTorch with CUDA 12.4 support:
     ```bash
     pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
     ```
  4. AutoClipper will gracefully fallback to CPU mode (`--cpu` flag or `profile: cpu` in `config.yaml`).

---

### 4. `check_ollama`: Ollama Connection Refused (WinError 10061)
- **Symptom:** `[WinError 10061] No connection could be made because the target machine actively refused it.`
- **Cause:** The Ollama desktop service is not running or crashed.
- **Fix:**
  1. Start Ollama: Launch the Ollama app from Start Menu, or run in terminal:
     ```bash
     ollama serve
     ```
  2. Pull the recommended local model:
     ```bash
     ollama pull qwen2.5:7b-instruct-q4_K_M
     # For low-spec / CPU machines:
     ollama pull qwen2.5:1.5b-instruct
     ```
  3. Verify by visiting `http://127.0.0.1:11434` in your browser (should say "Ollama is running").

---

### 5. `check_assets`: Missing Fonts or YuNet Face Model
- **Symptom:** `FAIL: Missing assets: assets/fonts/Montserrat-Bold.ttf or assets/models/face_detection_yunet_2023mar.onnx.`
- **Cause:** Repository assets were not cloned or corrupted.
- **Fix:**
  Run the automated setup executor to fetch verified models and OFL fonts:
  ```bash
  autoclipper setup --verify-assets
  ```

---

### 6. `check_deno`: JavaScript Challenge Handler
- **Symptom:** `WARN: Deno/Node not found on PATH. yt-dlp may fail on complex YouTube JS signatures.`
- **Cause:** YouTube frequently updates JavaScript cipher signatures. `yt-dlp` uses Deno or Node.js to evaluate them locally.
- **Fix:**
  - `winget install DenoLand.Deno` or `winget install OpenJS.NodeJS.LTS`
  - Linux: `curl -fsSL https://deno.land/install.sh | sh`

---

### 7. `check_disk_space`: Low Storage Warning
- **Symptom:** `WARN: Disk space below 10GB threshold.`
- **Cause:** Long video processing generates intermediate raw WAV and decoded MP4 files in `./work/`.
- **Fix:**
  Run the safe cleanup command:
  ```bash
  autoclipper clean
  ```
  This immediately flushes `./work/` while preserving all finished vertical clips in `./output/`.

---

## 3. UI & Web Studio Issues

### Buttons misaligned or drawer not rendering
- **Fix:** Hard refresh your browser using `Ctrl + F5` (Windows) or `Cmd + Shift + R` (Mac) to clear cached CSS.
- Ensure Web Studio is accessed via `http://127.0.0.1:8000`.

### Clip preview doesn't play
- **Fix:** Ensure FFmpeg finished packaging the clip. Check terminal logs for `verify_output: OK`.
