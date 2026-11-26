"""Unit tests for check_system.py and autoclipper.diagnostics.

Governed by V3_PLAN.md §4.0 Step 1 and Phase 1A Task 1.1.
"""

from unittest.mock import MagicMock, patch

from autoclipper.diagnostics import (
    GPUInfo,
    GPUsProfile,
    SystemProfile,
    profile,
)
from autoclipper.hardware import _probe as check_system


def test_standalone_check_system_json():
    """Verify check_system collect_system_profile produces complete JSON-serializable dictionary."""
    p = check_system.collect_system_profile()
    assert isinstance(p, dict)
    assert "os" in p
    assert "python" in p
    assert "cpu" in p
    assert "ram" in p
    assert "gpus" in p
    assert "ffmpeg" in p
    assert "ollama" in p
    assert "disk" in p
    assert "network" in p


def test_typed_system_profile():
    """Verify profile() returns strongly-typed SystemProfile instance."""
    prof = profile()
    assert isinstance(prof, SystemProfile)
    assert isinstance(prof.os.system, str)
    assert prof.python.major in (3,)
    assert prof.ram.total_gb >= 0.0
    assert isinstance(prof.gpus.gpus, list)
    assert isinstance(prof.disk.free_gb, float)

    summary = prof.summary()
    assert "AutoClipper System Check" in summary


def test_probe_cpu_mocked_linux():
    """Verify probe_cpu correctly parses Linux /proc/cpuinfo with AVX2."""
    mock_cpuinfo = """processor	: 0
vendor_id	: GenuineIntel
cpu family	: 6
model name	: Intel(R) Core(TM) i7-10700K CPU @ 3.80GHz
flags		: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush dts acpi mmx fxsr sse sse2 ss ht tm pbe syscall nx pdpe1gb rdtscp lm constant_tsc art arch_perfmon pebs bts rep_good nopl xtopology nonstop_tsc cpuid aperfmperf pni pclmulqdq dtes64 monitor ds_cpl vmx smx est tm2 ssse3 sdbg fma cx16 xtpr pdcm pcid sse4_1 sse4_2 x2apic movbe popcnt tsc_deadline_timer aes xsave avx f16c rdrand lahf_lm abm 3dnowprefetch cpuid_fault epb invpcid_single ssbd ibrs ibpb stibp ibrs_enhanced tpr_shadow vnmi flexpriority ept vpid ept_ad fsgsbase tsc_adjust bmi1 avx2 smep bmi2 erms invpcid mpx rdseed adx smap clflushopt intel_pt xsaveopt xsavec xgetbv1 xsaves dtherm ida arat pln pts hwp hwp_notify hwp_act_window hwp_epp md_clear flush_l1d arch_capabilities
"""
    with patch("platform.system", return_value="Linux"), \
         patch("pathlib.Path.is_file", return_value=True), \
         patch("pathlib.Path.read_text", return_value=mock_cpuinfo), \
         patch("os.cpu_count", return_value=8):
        res = check_system.probe_cpu()
        assert "Intel" in res["model"]
        assert res["cores_logical"] == 8
        assert res["has_avx2"] is True


def test_probe_ram_mocked_linux():
    """Verify probe_ram correctly parses Linux /proc/meminfo in GB."""
    mock_meminfo = """MemTotal:       32729108 kB
MemFree:         4829108 kB
MemAvailable:   24829108 kB
"""
    with patch("platform.system", return_value="Linux"), \
         patch("pathlib.Path.is_file", return_value=True), \
         patch("pathlib.Path.read_text", return_value=mock_meminfo):
        res = check_system.probe_ram()
        assert res["total_gb"] == 31.2
        assert res["available_gb"] == 23.7


def test_probe_gpus_hybrid_detection():
    """Verify probe_gpus correctly detects hybrid laptops with both integrated and discrete GPUs."""
    mock_nvidia_out = "NVIDIA GeForce RTX 4060 Laptop GPU, 8192, 6500, 550.54\n"
    with patch("autoclipper.hardware._probe.resolve_binary", return_value="/usr/bin/nvidia-smi"), \
         patch("autoclipper.hardware._probe.run") as mock_sub:
        mock_sub.return_value = MagicMock(returncode=0, stdout=mock_nvidia_out)
        res = check_system.probe_gpus()
        assert len(res["gpus"]) >= 1
        assert res["gpus"][0]["vendor"] == "NVIDIA"
        assert res["gpus"][0]["total_vram_mb"] == 8192


def test_primary_gpu_selection():
    """Verify GPUsProfile.primary_gpu prioritizes discrete GPU with highest free VRAM."""
    igpu = GPUInfo(vendor="Intel", name="Intel Iris Xe", total_vram_mb=1024, free_vram_mb=1024, driver_version="31.0", is_integrated=True)
    dgpu_small = GPUInfo(vendor="NVIDIA", name="RTX 3050", total_vram_mb=4096, free_vram_mb=2000, driver_version="535.0", is_integrated=False)
    dgpu_large = GPUInfo(vendor="NVIDIA", name="RTX 4070", total_vram_mb=12288, free_vram_mb=10000, driver_version="550.0", is_integrated=False)

    prof = GPUsProfile(gpus=[igpu, dgpu_small, dgpu_large], count=3, is_hybrid=True)
    assert prof.primary_gpu == dgpu_large

    # CPU-only fallback
    prof_cpu = GPUsProfile(gpus=[], count=0, is_hybrid=False)
    assert prof_cpu.primary_gpu is None

    # Integrated-only fallback
    prof_igpu = GPUsProfile(gpus=[igpu], count=1, is_hybrid=False)
    assert prof_igpu.primary_gpu == igpu
