import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoclipper.hardware.profiler import (
    CPUProfile,
    DiskProfile,
    GPUInfo,
    GPUsProfile,
    RAMProfile,
    SystemProfile,
)
from autoclipper.setup.wizard import (
    TIER_0_CPU,
    TIER_1_ENTRY,
    TIER_2_MIDRANGE,
    TIER_3_PERFORMANCE,
    TIER_4_ENTHUSIAST,
    check_existing_ollama_model,
    compute_hardware_hash,
    is_calibration_needed,
    pre_download_whisper,
    pull_ollama_model,
    resolve_recommended_tier,
    run_wizard,
    save_configured_state,
    update_config_preserving_comments,
)


def make_test_profile(
    gpu_name: str | None = "NVIDIA GeForce RTX 5060 Ti",
    vram_mb: int = 16384,
    ram_gb: float = 32.0,
) -> SystemProfile:
    """Helper to construct synthetic SystemProfile fixtures."""
    gpus_list = []
    if gpu_name:
        gpus_list.append(
            GPUInfo(
                vendor="NVIDIA" if "nvidia" in gpu_name.lower() else "Other",
                name=gpu_name,
                total_vram_mb=vram_mb,
                free_vram_mb=vram_mb - 1000,
                driver_version="550.0",
                is_integrated=False,
            )
        )

    return SystemProfile(
        os="Windows",
        python="3.12.7",
        cpu=CPUProfile(model="AMD Ryzen 7", cores_logical=16, has_avx2=True),
        ram=RAMProfile(total_gb=ram_gb, available_gb=ram_gb * 0.7),
        gpus=GPUsProfile(
            count=len(gpus_list),
            is_hybrid=False,
            gpus=gpus_list,
        ),
        disk=DiskProfile(target_path=".", total_gb=500.0, free_gb=100.0, can_write=True, long_paths_enabled=True),
        network={},
        ffmpeg={},
        ollama={},
        assets={},
    )


def test_compute_hardware_hash_deterministic():
    """Verify hardware hash is consistent and changes when specs change."""
    prof1 = make_test_profile(gpu_name="RTX 4080", vram_mb=16384, ram_gb=32.0)
    prof2 = make_test_profile(gpu_name="RTX 4080", vram_mb=16384, ram_gb=32.0)
    prof3 = make_test_profile(gpu_name="RTX 3060", vram_mb=12288, ram_gb=16.0)

    hash1 = compute_hardware_hash(prof1)
    hash2 = compute_hardware_hash(prof2)
    hash3 = compute_hardware_hash(prof3)

    assert hash1 == hash2
    assert hash1 != hash3
    assert len(hash1) == 16


def test_resolve_recommended_tier_matrix():
    """Verify calibration tier mapping across hardware spectrum with minimum 3B baseline."""
    # 1. Tier 4: 16GB+ VRAM & >= 24GB RAM
    p4 = make_test_profile("NVIDIA RTX 4090", 24576, 64.0)
    assert resolve_recommended_tier(p4).tier == 4
    assert resolve_recommended_tier(p4).ollama_model == TIER_4_ENTHUSIAST.ollama_model

    # 2. Tier 3: 12GB VRAM & >= 14GB RAM
    p3 = make_test_profile("NVIDIA RTX 3060 12GB", 12288, 16.0)
    assert resolve_recommended_tier(p3).tier == 3
    assert resolve_recommended_tier(p3).ollama_model == TIER_3_PERFORMANCE.ollama_model

    # 3. Tier 2: 8GB VRAM & >= 12GB RAM
    p2 = make_test_profile("NVIDIA RTX 4060", 8192, 16.0)
    assert resolve_recommended_tier(p2).tier == 2
    assert resolve_recommended_tier(p2).ollama_model == TIER_2_MIDRANGE.ollama_model

    # 4. Tier 1: 6GB VRAM (Strictly 3B minimum, not 1.5B)
    p1 = make_test_profile("NVIDIA GTX 1660", 6144, 16.0)
    t1 = resolve_recommended_tier(p1)
    assert t1.tier == 1
    assert "3b" in t1.ollama_model
    assert "1.5b" not in t1.ollama_model

    # 5. Tier 0: CPU-only / <4GB VRAM (Strictly 3B minimum baseline)
    p0 = make_test_profile(gpu_name=None, vram_mb=0, ram_gb=8.0)
    t0 = resolve_recommended_tier(p0)
    assert t0.tier == 0
    assert "3b" in t0.ollama_model


def test_check_existing_ollama_model_skip():
    """Verify existing model tag in Ollama is detected correctly."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "models": [
            {"name": "qwen2.5:14b-instruct-q4_K_M"},
            {"name": "llama3.2:3b"},
        ]
    }

    with patch("httpx.get", return_value=mock_resp):
        assert check_existing_ollama_model("qwen2.5:14b-instruct-q4_K_M") is True
        assert check_existing_ollama_model("qwen2.5:14b") is True
        assert check_existing_ollama_model("mistral:7b") is False


def test_pull_ollama_model_disk_check_and_skip(tmp_path: Path):
    """Verify disk space check with ensure_free and skip if model is already pulled."""
    # When model is already installed, pull is skipped
    with patch("autoclipper.setup.wizard.check_existing_ollama_model", return_value=True) as mock_check, \
         patch("subprocess.run") as mock_sub:
        res = pull_ollama_model("qwen2.5:14b", required_disk_gb=9.0, target_drive=tmp_path)
        assert res is True
        mock_check.assert_called_once()
        mock_sub.assert_not_called()

    # When model is missing, verify ensure_free is called and subprocess.run is executed
    with patch("autoclipper.setup.wizard.check_existing_ollama_model", return_value=False), \
         patch("shutil.which", return_value="ollama.exe"), \
         patch("autoclipper.setup.wizard.ensure_free") as mock_ensure, \
         patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_sub:
        res = pull_ollama_model("qwen2.5:7b", required_disk_gb=4.7, target_drive=tmp_path)
        assert res is True
        mock_ensure.assert_called_once()
        mock_sub.assert_called_once_with(["ollama", "pull", "qwen2.5:7b"], check=True, timeout=1800)


def test_pre_download_whisper_caching(tmp_path: Path):
    """Verify Whisper pre-download invokes faster_whisper.download_model."""
    with patch("faster_whisper.download_model") as mock_dl, \
         patch("autoclipper.setup.wizard.ensure_free"):
        res = pre_download_whisper("large-v3-turbo", target_drive=tmp_path)
        assert res is True
        mock_dl.assert_called_once_with("large-v3-turbo")


def test_update_config_preserving_comments(tmp_path: Path):
    """Verify update_config_preserving_comments keeps 100% of comments and formatting."""
    cfg_file = tmp_path / "config.yaml"
    initial_content = (
        "# AutoClipper Master Configuration\n"
        "# Custom header comment\n"
        "model: \"qwen2.5:7b\"\n"
        "num_ctx: 8192\n"
        "\n"
        "# Whisper Speech Recognition Settings\n"
        "whisper_model: \"small.en\"\n"
        "language: \"en\"\n"
    )
    cfg_file.write_text(initial_content, encoding="utf-8")

    updates = {
        "model": "qwen2.5:14b-instruct-q4_K_M",
        "whisper_model": "large-v3-turbo",
    }
    update_config_preserving_comments(cfg_file, updates)

    updated_text = cfg_file.read_text(encoding="utf-8")

    # Comments and blank line preserved
    assert "# AutoClipper Master Configuration" in updated_text
    assert "# Custom header comment" in updated_text
    assert "# Whisper Speech Recognition Settings" in updated_text
    assert "\n\n" in updated_text

    # Values updated
    assert 'model: "qwen2.5:14b-instruct-q4_K_M"' in updated_text
    assert 'whisper_model: "large-v3-turbo"' in updated_text
    assert "num_ctx: 8192" in updated_text
    assert 'language: "en"' in updated_text


def test_is_calibration_needed_and_state_persistence(tmp_path: Path):
    """Verify calibration need detection on first-run and upon hardware change."""
    conf_file = tmp_path / ".configured"
    prof_orig = make_test_profile("RTX 4070", 12288, 16.0)

    # 1. Missing file -> calibration needed
    assert is_calibration_needed(conf_file, prof_orig) is True

    # 2. Save configured state
    save_configured_state(conf_file, TIER_3_PERFORMANCE, prof_orig, mode="auto")
    assert conf_file.is_file()

    # 3. Same hardware -> calibration not needed
    assert is_calibration_needed(conf_file, prof_orig) is False

    # 4. Hardware changed (e.g. upgraded to RTX 4090) -> calibration needed!
    prof_upgraded = make_test_profile("RTX 4090", 24576, 32.0)
    assert is_calibration_needed(conf_file, prof_upgraded) is True


def test_run_wizard_auto_yes_flow(tmp_path: Path):
    """Test full non-interactive setup flow with auto_yes=True."""
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("model: \"old\"\nwhisper_model: \"old\"\n", encoding="utf-8")
    conf_file = tmp_path / ".configured"
    prof = make_test_profile("NVIDIA GeForce RTX 5060 Ti", 16384, 32.0)

    with patch("autoclipper.setup.wizard.run_doctor_diagnostics", return_value={"ffmpeg": (True, "OK")}), \
         patch("autoclipper.setup.wizard.pull_ollama_model", return_value=True) as mock_pull, \
         patch("autoclipper.setup.wizard.pre_download_whisper", return_value=True) as mock_whisper:

        success = run_wizard(
            reconfigure=True,
            auto_yes=True,
            config_path=cfg_file,
            configured_path=conf_file,
            sys_profile=prof,
        )

        assert success is True
        mock_pull.assert_called_once()
        mock_whisper.assert_called_once()

        # Check config updated to Tier 4
        cfg_text = cfg_file.read_text(encoding="utf-8")
        assert 'model: "qwen2.5:14b-instruct-q4_K_M"' in cfg_text
        assert 'whisper_model: "large-v3-turbo"' in cfg_text

        # Check .configured written
        data = json.loads(conf_file.read_text(encoding="utf-8"))
        assert data["applied_tier"] == 4
        assert data["mode"] == "auto"
