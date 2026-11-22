# Running AutoClipper in Docker (`docs/DOCKER.md`)

AutoClipper provides two containerized variants:
1. **NVIDIA GPU (`autoclipper-gpu`):** Hardware-accelerated with CUDA 12 and NVENC video encoding pass-through.
2. **CPU (`autoclipper-cpu`):** Pure CPU execution using `libx264` software encoding and quantized Whisper.

---

## 1. Quickstart with Docker Compose

The easiest way to run AutoClipper is using `docker-compose.yml`:

### For NVIDIA GPU Users (Recommended)
Ensure the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html) is installed on your host.

```bash
docker compose up autoclipper-gpu
```

### For Pure CPU / Non-NVIDIA Users
```bash
docker compose up autoclipper-cpu
```

Once running, open **[http://127.0.0.1:8000](http://127.0.0.1:8000)** in your browser.

---

## 2. Standalone `docker run` Commands

### Running with NVIDIA GPU Acceleration
```bash
docker build -t autoclipper:gpu -f docker/Dockerfile.nvidia .

docker run -d \
  --name autoclipper \
  --gpus all \
  -p 127.0.0.1:8000:8000 \
  -v "$(pwd)/work:/app/work" \
  -v "$(pwd)/output:/app/output" \
  -v autoclipper_cache:/root/.cache \
  --add-host=host.docker.internal:host-gateway \
  -e AUTOCLIPPER_OLLAMA_HOST=http://host.docker.internal:11434 \
  autoclipper:gpu
```

### Running on Pure CPU
```bash
docker build -t autoclipper:cpu -f docker/Dockerfile.cpu .

docker run -d \
  --name autoclipper \
  -p 127.0.0.1:8000:8000 \
  -v "$(pwd)/work:/app/work" \
  -v "$(pwd)/output:/app/output" \
  -v autoclipper_cache:/root/.cache \
  --add-host=host.docker.internal:host-gateway \
  -e AUTOCLIPPER_OLLAMA_HOST=http://host.docker.internal:11434 \
  autoclipper:cpu
```

---

## 3. Persistent Volumes

| Volume Mount | Container Path | Purpose |
|---|---|---|
| `./work` | `/app/work` | Intermediate extracted video cuts and audio files |
| `./output` | `/app/output` | Finished clips, `.vtt`, `.srt`, and metadata |
| `autoclipper_cache` | `/root/.cache` | Faster-Whisper and HuggingFace model cache (avoids re-downloading) |

---

## 4. Connecting to Ollama on the Host

The containers automatically point `AUTOCLIPPER_OLLAMA_HOST` to `http://host.docker.internal:11434`.

On Linux hosts, ensure Ollama is bound to all interfaces or includes the Docker bridge:
```bash
OLLAMA_HOST=0.0.0.0 ollama serve
```
