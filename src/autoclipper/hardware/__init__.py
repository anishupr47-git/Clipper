"""AutoClipper Hardware Profiling and Device Adaptation Subsystem.

Governed by V3_PLAN.md §4.0 and Phase 1A.
"""

from autoclipper.hardware.profiler import (
    GPUInfo,
    SystemProfile,
    profile,
)

__all__ = [
    "GPUInfo",
    "SystemProfile",
    "profile",
]
