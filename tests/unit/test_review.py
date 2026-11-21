"""Unit tests for autoclipper.review module.

Governed by PLAN.md §6.15, EXECUTION.md Phase 3, and GROWTH_LOOP.md.
"""

from pathlib import Path
import json
from unittest.mock import patch, MagicMock
import pytest

from autoclipper.config import load_config
from autoclipper.review import (
    load_clip_metadata,
    save_clip_metadata,
    build_review_blocks,
)


def test_load_and_save_clip_metadata(tmp_path: Path):
    """Verify loading and updating clip metadata packages."""
    out_dir = tmp_path / "dQw4w9WgXcQ"
    out_dir.mkdir(parents=True, exist_ok=True)

    meta_file = out_dir / "upload_metadata.json"
    initial_data = [
        {
            "id": "clip_0",
            "source_id": "dQw4w9WgXcQ",
            "start": 10.0,
            "end": 40.0,
            "framing": "TRACK",
            "meta": {
                "hook": "INITIAL HOOK",
                "title": "Initial Title",
                "pinned_comment": "Comment?",
                "hashtags": ["#shorts"],
            },
        }
    ]
    meta_file.write_text(json.dumps(initial_data), encoding="utf-8")

    # 1. Load
    loaded = load_clip_metadata(out_dir)
    assert len(loaded) == 1
    assert loaded[0]["meta"]["hook"] == "INITIAL HOOK"

    # 2. Update and save
    loaded[0]["meta"]["hook"] = "REVISED HOOK"
    loaded[0]["meta"]["title"] = "Updated Title"
    save_clip_metadata(out_dir, loaded)

    reloaded = load_clip_metadata(out_dir)
    assert reloaded[0]["meta"]["hook"] == "REVISED HOOK"
    assert reloaded[0]["meta"]["title"] == "Updated Title"


def test_load_and_save_flat_clip_metadata(tmp_path: Path):
    """Verify loading flat metadata package produced by package.py."""
    out_dir = tmp_path / "dQw4w9WgXcQ_flat"
    out_dir.mkdir(parents=True, exist_ok=True)

    meta_file = out_dir / "upload_metadata.json"
    flat_data = [
        {
            "clip_id": "clip_0",
            "title": "Flat Title",
            "caption": "Flat Caption",
            "hook": "FLAT HOOK",
            "pinned_comment": "Flat Comment",
            "hashtags": ["#flat", "#test"],
        }
    ]
    meta_file.write_text(json.dumps(flat_data), encoding="utf-8")

    loaded = load_clip_metadata(out_dir)
    assert len(loaded) == 1
    assert loaded[0]["hook"] == "FLAT HOOK"
    assert loaded[0]["clip_id"] == "clip_0"

    from autoclipper.review import launch_review_ui
    from autoclipper.config import Config
    # Verify launch_review_ui renders console table without error
    launch_review_ui("dQw4w9WgXcQ_flat", Config(output_dir=str(tmp_path)))


def test_build_review_blocks_without_gradio(tmp_path: Path):
    """Verify clean handling when Gradio is imported or mocked."""
    out_dir = tmp_path / "dQw4w9WgXcQ"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_file = out_dir / "upload_metadata.json"
    meta_file.write_text("[]", encoding="utf-8")

    cfg = load_config()

    with patch.dict("sys.modules", {"gradio": None}):
        app = build_review_blocks("dQw4w9WgXcQ", out_dir, cfg)
        # Should return None or fallback representation when gradio missing
        assert app is None or hasattr(app, "launch")
