"""Limited transition engine for AutoClipper.

Provides a fixed, curated list of professional, lightweight transitions:
- CUT: Instant cut with zero duration.
- CROSSFADE: Smooth dissolve/fade between scenes.
- QUICK_ZOOM: Dynamic zoom punch-in transition.
- SWIPE: Clean horizontal slide/wipe.

Strictly bounded to hook-to-body and body-to-outro boundaries (no general transition timeline).
Governed by V3_PLAN.md Phase 9, Task 9.3.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class TransitionType(str, Enum):
    """The fixed, curated set of supported transitions."""

    CUT = "cut"
    CROSSFADE = "crossfade"
    QUICK_ZOOM = "quick_zoom"
    SWIPE = "swipe"


# FFmpeg xfade transition name mappings
XFADE_MAP: dict[TransitionType, str] = {
    TransitionType.CROSSFADE: "fade",
    TransitionType.QUICK_ZOOM: "zoomin",
    TransitionType.SWIPE: "slideleft",
}


@dataclass
class TransitionConfig:
    """Configuration governing hook-body and body-outro transitions."""

    hook_transition: TransitionType = TransitionType.CUT
    outro_transition: TransitionType = TransitionType.CROSSFADE
    duration_s: float = 0.4

    def to_dict(self) -> dict[str, Any]:
        return {
            "hook_transition": self.hook_transition.value,
            "outro_transition": self.outro_transition.value,
            "duration_s": round(self.duration_s, 2),
        }


def parse_transition_type(val: str | TransitionType) -> TransitionType:
    """Validate that the transition string belongs strictly to the allowed list."""
    if isinstance(val, TransitionType):
        return val

    clean = val.lower().strip()
    try:
        return TransitionType(clean)
    except ValueError:
        valid_options = ", ".join(t.value for t in TransitionType)
        raise ValueError(
            f"Unsupported transition '{val}'. AutoClipper strictly limits transitions to: {valid_options}."
        ) from None


def build_transition_video_filtergraph(
    v1_label: str,
    v2_label: str,
    out_label: str,
    transition: TransitionType | str,
    offset_s: float,
    duration_s: float = 0.4,
) -> str:
    """Generate an FFmpeg video filtergraph combining two video streams with the chosen transition."""
    t_type = parse_transition_type(transition)

    if t_type == TransitionType.CUT or duration_s <= 0.0:
        # Simple concatenation without overlap
        return f"[{v1_label}][{v2_label}]concat=n=2:v=1:a=0[{out_label}]"

    xfade_name = XFADE_MAP.get(t_type, "fade")
    safe_offset = max(0.0, offset_s)
    safe_dur = max(0.1, min(2.0, duration_s))

    return (
        f"[{v1_label}][{v2_label}]xfade="
        f"transition={xfade_name}:duration={safe_dur:.2f}:offset={safe_offset:.2f}[{out_label}]"
    )


def build_transition_audio_filtergraph(
    a1_label: str,
    a2_label: str,
    out_label: str,
    duration_s: float = 0.4,
) -> str:
    """Generate an FFmpeg audio crossfade filtergraph between two audio streams."""
    safe_dur = max(0.05, min(2.0, duration_s))
    return f"[{a1_label}][{a2_label}]acrossfade=d={safe_dur:.2f}:c1=tri:c2=tri[{out_label}]"


def get_preset_transitions(preset_name: str) -> TransitionConfig:
    """Return recommended transition configuration for a specific style preset."""
    name = preset_name.lower().strip()
    if name in ("shorts_punchy", "tiktok_viral", "viral", "punchy"):
        return TransitionConfig(
            hook_transition=TransitionType.QUICK_ZOOM,
            outro_transition=TransitionType.SWIPE,
            duration_s=0.30,
        )
    elif name in ("cinematic", "documentary", "podcast"):
        return TransitionConfig(
            hook_transition=TransitionType.CROSSFADE,
            outro_transition=TransitionType.CROSSFADE,
            duration_s=0.50,
        )
    else:
        # Default / minimal
        return TransitionConfig(
            hook_transition=TransitionType.CUT,
            outro_transition=TransitionType.CROSSFADE,
            duration_s=0.40,
        )
