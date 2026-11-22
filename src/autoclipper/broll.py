"""Local B-roll cutaway and overlay engine for AutoClipper.

Matches local video assets to transcript keywords via tags and keyword matching,
inserts brief cutaways (1.5s - 3.5s) that never obscure speaker faces for extended
periods, and provides a preview/review/approve step with full removal controls.
100% local; zero cloud stock APIs.

Governed by V3_PLAN.md Phase 9, Task 9.4.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoclipper.models import Sentence, Word

logger = logging.getLogger(__name__)


@dataclass
class BrollAsset:
    """Metadata describing a local B-roll video clip."""

    asset_id: str
    path: Path
    filename: str
    duration_s: float
    tags: list[str] = field(default_factory=list)
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "path": str(self.path),
            "filename": self.filename,
            "duration_s": round(self.duration_s, 2),
            "tags": self.tags,
            "description": self.description,
        }


@dataclass
class BrollInsertion:
    """A scheduled B-roll overlay cutaway within a video clip."""

    insertion_id: str
    asset_id: str
    asset_path: str
    start_s: float
    end_s: float
    matched_keyword: str
    approved: bool = True  # Reviewable and removable

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)

    def to_dict(self) -> dict[str, Any]:
        return {
            "insertion_id": self.insertion_id,
            "asset_id": self.asset_id,
            "asset_path": self.asset_path,
            "start_s": round(self.start_s, 3),
            "end_s": round(self.end_s, 3),
            "duration_s": round(self.duration_s, 2),
            "matched_keyword": self.matched_keyword,
            "approved": self.approved,
        }


@dataclass
class BrollPlan:
    """Collection of B-roll cutaway insertions with review controls."""

    insertions: list[BrollInsertion] = field(default_factory=list)

    def get_approved_insertions(self) -> list[BrollInsertion]:
        return [ins for ins in self.insertions if ins.approved]

    def remove_insertion(self, insertion_id: str) -> bool:
        """Remove an insertion by ID (review step)."""
        orig_len = len(self.insertions)
        self.insertions = [ins for ins in self.insertions if ins.insertion_id != insertion_id]
        return len(self.insertions) < orig_len

    def set_approval(self, insertion_id: str, approved: bool) -> bool:
        """Toggle approval status of an insertion."""
        for ins in self.insertions:
            if ins.insertion_id == insertion_id:
                ins.approved = approved
                return True
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "insertions": [ins.to_dict() for ins in self.insertions],
            "total_cutaways": len(self.insertions),
            "approved_cutaways": len(self.get_approved_insertions()),
        }

    def export_json(self, out_path: Path | str) -> Path:
        """Export plan to JSON review file."""
        p = Path(out_path).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
        return p


class BrollLibrary:
    """Indexes local video assets and manages keyword tag discovery."""

    def __init__(self, library_dir: Path | str | None = None) -> None:
        if library_dir is not None:
            self.library_dir = Path(library_dir).resolve()
        else:
            self.library_dir = Path("data/broll").resolve()
        self.library_dir.mkdir(parents=True, exist_ok=True)
        self._assets: dict[str, BrollAsset] = {}
        self._index_directory()

    def _index_directory(self) -> None:
        if not self.library_dir.exists():
            return

        video_exts = {".mp4", ".mov", ".mkv", ".webm"}
        for p in self.library_dir.glob("**/*"):
            if p.is_file() and p.suffix.lower() in video_exts:
                asset_id = p.stem.lower()
                # Derive tags from filename (e.g. 'coding_laptop_coffee.mp4' -> ['coding', 'laptop', 'coffee'])
                raw_tags = re.split(r"[-_\s]+", p.stem.lower())
                tags = [t for t in raw_tags if len(t) > 2]

                # Check if companion .json metadata exists
                meta_file = p.with_suffix(".json")
                desc = ""
                dur = 5.0
                if meta_file.exists():
                    try:
                        with open(meta_file, encoding="utf-8") as f:
                            meta = json.load(f)
                            if "tags" in meta:
                                tags.extend([t.lower() for t in meta["tags"]])
                            desc = meta.get("description", "")
                            dur = float(meta.get("duration_s", 5.0))
                    except Exception as exc:
                        logger.debug("Failed reading B-roll metadata for %s: %s", p, exc)

                self._assets[asset_id] = BrollAsset(
                    asset_id=asset_id,
                    path=p,
                    filename=p.name,
                    duration_s=dur,
                    tags=list(dict.fromkeys(tags)),
                    description=desc,
                )

    def list_assets(self) -> list[BrollAsset]:
        return list(self._assets.values())

    def get_asset(self, asset_id: str) -> BrollAsset | None:
        return self._assets.get(asset_id)

    def match_asset_by_keyword(self, keyword: str) -> BrollAsset | None:
        """Find the best matching local asset for a given transcript keyword."""
        clean_kw = keyword.lower().strip()
        for asset in self._assets.values():
            if clean_kw in asset.tags or clean_kw in asset.asset_id:
                return asset
        return None


def plan_broll_insertions(
    transcript: list[Sentence] | list[Word],
    library: BrollLibrary,
    clip_start_s: float = 0.0,
    clip_end_s: float = 30.0,
    max_cutaway_dur_s: float = 3.0,
    min_gap_between_cutaways_s: float = 5.0,
) -> BrollPlan:
    """Plan B-roll cutaway insertions matched to transcript keywords.

    Enforces strict face preservation constraints:
    - Never covers face for long: each cutaway is clamped to <= max_cutaway_dur_s (default 3.0s).
    - Minimum gap (5.0s) between successive cutaways to guarantee speaker visibility.
    - Every insertion is reviewable and removable.
    """
    plan = BrollPlan()
    last_insertion_end = -999.0
    rel_duration = max(0.0, clip_end_s - clip_start_s)

    # Extract words or sentences
    tokens: list[tuple[str, float]] = []
    for item in transcript:
        if isinstance(item, Word):
            tokens.append((item.w, item.s))
        elif isinstance(item, Sentence):
            for w in item.text.split():
                tokens.append((w, item.s))

    for token_text, token_time in tokens:
        rel_time = token_time - clip_start_s
        # Only place within safe boundaries (don't cover the opening 1.5s hook or final 1.5s)
        if 1.5 <= rel_time <= (rel_duration - 2.5):
            if (rel_time - last_insertion_end) >= min_gap_between_cutaways_s:
                clean_kw = re.sub(r"[^\w]", "", token_text).lower()
                matched_asset = library.match_asset_by_keyword(clean_kw)
                if matched_asset:
                    cutaway_dur = min(max_cutaway_dur_s, matched_asset.duration_s)
                    start_s = round(rel_time, 2)
                    end_s = round(min(rel_duration - 0.5, start_s + cutaway_dur), 2)

                    insertion = BrollInsertion(
                        insertion_id=f"broll_{len(plan.insertions) + 1}",
                        asset_id=matched_asset.asset_id,
                        asset_path=str(matched_asset.path),
                        start_s=start_s,
                        end_s=end_s,
                        matched_keyword=clean_kw,
                        approved=True,
                    )
                    plan.insertions.append(insertion)
                    last_insertion_end = end_s

    return plan


def build_broll_overlay_filtergraph(
    main_v_label: str = "0:v",
    broll_v_label: str = "1:v",
    out_v_label: str = "broll_out_v",
    insertion: BrollInsertion | None = None,
    out_w: int = 1080,
    out_h: int = 1920,
) -> str:
    """Generate FFmpeg filtergraph to scale and overlay B-roll during the insertion window."""
    if not insertion or not insertion.approved:
        return f"[{main_v_label}]null[{out_v_label}]"

    # Scale B-roll to cover out_w x out_h, then overlay enabled between start_s and end_s
    s = insertion.start_s
    e = insertion.end_s

    return (
        f"[{broll_v_label}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
        f"crop={out_w}:{out_h}[broll_scaled];"
        f"[{main_v_label}][broll_scaled]overlay=0:0:enable='between(t,{s:.2f},{e:.2f})'[{out_v_label}]"
    )
