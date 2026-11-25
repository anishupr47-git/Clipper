"""Unit tests for Docker and Docker Compose container configurations (Task 6.2)."""

from pathlib import Path

import yaml


def test_dockerfile_cpu_spec():
    cpu_path = Path("docker/Dockerfile.cpu")
    assert cpu_path.is_file(), "docker/Dockerfile.cpu must exist"
    content = cpu_path.read_text(encoding="utf-8")

    assert "python:3.12-slim" in content
    assert "ffmpeg" in content
    assert "EXPOSE 8000" in content
    assert "AUTOCLIPPER_VIDEO_ENCODER=libx264" in content
    assert "AUTOCLIPPER_WHISPER_DEVICE=cpu" in content


def test_dockerfile_nvidia_spec():
    gpu_path = Path("docker/Dockerfile.nvidia")
    assert gpu_path.is_file(), "docker/Dockerfile.nvidia must exist"
    content = gpu_path.read_text(encoding="utf-8")

    assert "nvidia/cuda:" in content
    assert "ffmpeg" in content
    assert "EXPOSE 8000" in content
    assert "NVIDIA_VISIBLE_DEVICES=all" in content
    assert "NVIDIA_DRIVER_CAPABILITIES=compute,utility,video" in content
    assert "AUTOCLIPPER_VIDEO_ENCODER=h264_nvenc" in content


def test_docker_compose_valid_yaml():
    compose_path = Path("docker-compose.yml")
    assert compose_path.is_file(), "docker-compose.yml must exist in root"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))

    services = data.get("services", {})
    assert "autoclipper-gpu" in services
    assert "autoclipper-cpu" in services

    # Verify ports and volumes
    gpu_service = services["autoclipper-gpu"]
    assert "127.0.0.1:8000:8000" in gpu_service["ports"]
    assert any("./work:/app/work" in v for v in gpu_service["volumes"])
    assert any("./output:/app/output" in v for v in gpu_service["volumes"])

    cpu_service = services["autoclipper-cpu"]
    assert "127.0.0.1:8000:8000" in cpu_service["ports"]
    assert any("./work:/app/work" in v for v in cpu_service["volumes"])


def test_docker_documentation_exists():
    doc_path = Path("docs/DOCKER.md")
    assert doc_path.is_file(), "docs/DOCKER.md must exist"
    content = doc_path.read_text(encoding="utf-8")
    assert "docker compose up autoclipper-gpu" in content
    assert "docker compose up autoclipper-cpu" in content
