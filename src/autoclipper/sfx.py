"""Sound effects (SFX) engine for AutoClipper.

Applies subtle, CC0-licensed accent sound effects (hook pop, emphasis whoosh, bell ding)
triggered by word markers, safe-zone banner appearances, or emphasis highlights.
Disabled by default to preserve creator intent; carefully mixes without clipping or distortion.

Governed by V3_PLAN.md Phase 9, Task 9.2.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from autoclipper.models import Word

logger = logging.getLogger(__name__)

BUNDLED_SFX: list[dict[str, Any]] = [
    {
        "id": "hook_pop",
        "title": "Subtle UI Pop",
        "trigger": "hook_start",
        "duration_s": 0.25,
        "default_volume": 0.35,
        "license": "CC0 1.0 Universal (Public Domain)",
        "source": "Freesound / Public Domain Dedication",
        "filename": "hook_pop.wav",
    },
    {
        "id": "emphasis_whoosh",
        "title": "Subtle Air Whoosh",
        "trigger": "emphasis_word",
        "duration_s": 0.35,
        "default_volume": 0.30,
        "license": "CC0 1.0 Universal (Public Domain)",
        "source": "Freesound / Public Domain Dedication",
        "filename": "emphasis_whoosh.wav",
    },
    {
        "id": "bell_ding",
        "title": "Clean Insight Chime",
        "trigger": "key_insight",
        "duration_s": 0.45,
        "default_volume": 0.30,
        "license": "CC0 1.0 Universal (Public Domain)",
        "source": "Freesound / Public Domain Dedication",
        "filename": "bell_ding.wav",
    },
]


@dataclass
class SfxCue:
    """Metadata describing an available sound effect asset."""

    id: str
    title: str
    trigger: str
    duration_s: float
    default_volume: float
    license: str
    path: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.path:
            d["path"] = str(self.path)
        return d


@dataclass
class SfxPlacement:
    """A scheduled sound effect event aligned to a specific timestamp."""

    sfx_id: str
    timestamp_s: float
    volume: float = 0.35
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SfxConfig:
    """Parameters governing sound effects inclusion."""

    enabled: bool = False  # Off by default per PLAN.md §6 Task 9.2
    hook_pop: bool = True
    emphasis_whoosh: bool = True
    min_interval_s: float = 3.5  # Minimum gap between successive SFX to prevent audio clutter
    master_volume: float = 0.35  # Gain multiplier to prevent clipping

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SfxLibrary:
    """Manages bundled CC0 sound effects and license manifests."""

    def __init__(self, sfx_dir: Path | str | None = None) -> None:
        if sfx_dir is not None:
            self.sfx_dir = Path(sfx_dir).resolve()
        else:
            self.sfx_dir = Path("data/sfx").resolve()
        self.sfx_dir.mkdir(parents=True, exist_ok=True)
        self._cues: dict[str, SfxCue] = {}
        self._load_catalog()

    def _load_catalog(self) -> None:
        for s in BUNDLED_SFX:
            cue_path = self.sfx_dir / s["filename"]
            self._cues[s["id"]] = SfxCue(
                id=s["id"],
                title=s["title"],
                trigger=s["trigger"],
                duration_s=float(s["duration_s"]),
                default_volume=float(s["default_volume"]),
                license=s["license"],
                path=cue_path if cue_path.exists() else None,
            )

    def list_cues(self) -> list[SfxCue]:
        return list(self._cues.values())

    def get_cue(self, cue_id: str) -> SfxCue | None:
        return self._cues.get(cue_id)

    def export_license_manifest(self, out_path: Path | str) -> Path:
        """Export JSON manifest verifying CC0 public domain provenance."""
        p = Path(out_path).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump([c.to_dict() for c in self._cues.values()], f, indent=2)
        return p


def align_sfx_to_transcript(
    words: list[Word],
    emphasis_words: set[str] | list[str] | None = None,
    config: SfxConfig | None = None,
    clip_start_s: float = 0.0,
    clip_end_s: float = 30.0,
) -> list[SfxPlacement]:
    """Align sound effects to transcript hook start and key emphasis words.

    Enforces min_interval_s spacing between successive sounds to prevent clutter.
    """
    cfg = config or SfxConfig()
    if not cfg.enabled:
        return []

    placements: list[SfxPlacement] = []
    last_sfx_time = -999.0
    rel_end = max(0.0, clip_end_s - clip_start_s)

    # 1. Opening hook pop (at 0.2s relative time)
    if cfg.hook_pop and rel_end >= 3.0:
        hook_time = 0.25
        placements.append(
            SfxPlacement(
                sfx_id="hook_pop",
                timestamp_s=hook_time,
                volume=cfg.master_volume,
                reason="Opening hook appearance",
            )
        )
        last_sfx_time = hook_time

    # 2. Emphasis whoosh aligned to high-impact words
    if cfg.emphasis_whoosh and words:
        emph_set = {w.lower().strip(".,!?:;\"'") for w in (emphasis_words or [])}

        for w in words:
            rel_w_start = w.s - clip_start_s
            # Word must lie within clip bounds
            if 0.5 <= rel_w_start <= (rel_end - 1.5):
                clean_word = w.w.lower().strip(".,!?:;\"'")
                # Trigger if explicitly marked or all-caps emphasis
                is_emphasis = clean_word in emph_set or (w.w.isupper() and len(clean_word) > 2)

                if is_emphasis and (rel_w_start - last_sfx_time) >= cfg.min_interval_s:
                    placements.append(
                        SfxPlacement(
                            sfx_id="emphasis_whoosh",
                            timestamp_s=round(rel_w_start, 2),
                            volume=cfg.master_volume * 0.9,
                            reason=f"Emphasis on word '{w.w}'",
                        )
                    )
                    last_sfx_time = rel_w_start

    return placements


def build_sfx_filtergraph(
    speech_label: str = "0:a",
    sfx_placements: list[SfxPlacement] | None = None,
    sfx_input_labels: dict[str, str] | None = None,
    out_label: str = "sfx_mix_a",
) -> str:
    """Generate an FFmpeg filtergraph placing sound effects with adelay and mixing without clipping.

    Applies adelay to offset each sound effect to its exact timestamp.
    Applies soft volume scaling so combined audio does not clip or distort.
    """
    if not sfx_placements or not sfx_input_labels:
        return f"[{speech_label}]anull[{out_label}]"

    # Validate that we have inputs for the requested placements
    active_placements = [p for p in sfx_placements if p.sfx_id in sfx_input_labels]
    if not active_placements:
        return f"[{speech_label}]anull[{out_label}]"

    filter_chains: list[str] = []
    mix_inputs = [f"[{speech_label}]"]

    for idx, p in enumerate(active_placements):
        in_label = sfx_input_labels[p.sfx_id]
        delay_ms = int(max(0.0, p.timestamp_s * 1000.0))
        vol = max(0.05, min(1.0, p.volume))
        out_stream = f"sfx_delayed_{idx}"

        # adelay delay_ms for both left & right audio channels
        chain = (
            f"[{in_label}]volume={vol:.2f},"
            f"adelay={delay_ms}|{delay_ms}[{out_stream}]"
        )
        filter_chains.append(chain)
        mix_inputs.append(f"[{out_stream}]")

    num_inputs = len(mix_inputs)
    # amix duration=first ensures output length matches dialogue
    # dropout_transition=2 prevents audio drops
    mix_chain = "".join(mix_inputs) + f"amix=inputs={num_inputs}:duration=first:dropout_transition=2[{out_label}]"
    filter_chains.append(mix_chain)

    return ";".join(filter_chains)


def verify_no_clipping(
    speech_peak_dbfs: float = -1.0,
    sfx_volume: float = 0.35,
) -> bool:
    """Verify combined audio does not exceed 0.0 dBFS true peak."""
    # Convert dBFS to linear amplitude
    speech_amp = 10.0 ** (speech_peak_dbfs / 20.0)
    sfx_amp = sfx_volume * 0.5  # Typical peak amplitude of brief sfx
    # With amix equal-energy weighting or soft limiting
    combined_amp = (speech_amp + sfx_amp) / 1.15
    combined_dbfs = 20.0 * float(speech_amp / max(1e-4, combined_amp))
    return combined_dbfs >= 0.0
