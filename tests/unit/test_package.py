"""Unit tests for autoclipper.package module."""

import csv
import json
from pathlib import Path
from unittest.mock import patch
import pytest

from autoclipper.config import Config
from autoclipper.models import Clip, Meta
from autoclipper.package import (
    package_clips,
    generate_contact_sheet,
    update_posts_csv,
    generate_report_markdown,
)


def _make_dummy_clip(idx: int, video_id: str = "test_vid") -> tuple[Clip, Path]:
    meta = Meta(
        hook="Insane moment",
        title=f"Viral Clip {idx}",
        pinned_comment="Thoughts?",
        hashtags=["#shorts", "#viral"],
    )
    clip = Clip(
        id=f"clip_{idx}",
        source_id=video_id,
        start=10.0,
        end=35.0,
        meta=meta,
        framing="TRACK",
    )
    return clip


def test_update_posts_csv(tmp_path: Path):
    csv_path = tmp_path / "posts.csv"
    clips = [_make_dummy_clip(0)[0], _make_dummy_clip(1)[0]]
    update_posts_csv(csv_path, "vid123", clips)

    assert csv_path.is_file()
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = list(csv.reader(f))

    # Header + 2 data rows
    assert len(reader) == 3
    assert reader[0][0] == "video_id"
    assert reader[0][1] == "clip_id"
    assert reader[1][0] == "vid123"
    assert reader[1][1] == "clip_0"
    assert reader[2][1] == "clip_1"


def test_generate_report_markdown():
    clips = [_make_dummy_clip(0)[0]]
    md = generate_report_markdown("vid123", clips, credit_line="Source: Creator")
    assert "# AutoClipper Production Report" in md
    assert "vid123" in md
    assert "Viral Clip 0" in md
    assert "Source: Creator" in md


def test_package_clips_full(tmp_path: Path):
    cfg = Config(app_home=tmp_path, output_dir=tmp_path / "output")
    video_id = "abc123vid"
    clip0 = _make_dummy_clip(0, video_id)[0]

    # Create dummy rendered mp4
    rendered_file = tmp_path / "clip_0.mp4"
    rendered_file.write_bytes(b"dummy mp4 data")

    with patch("autoclipper.package.generate_contact_sheet"):
        out_dir = package_clips(
            video_id=video_id,
            clips=[clip0],
            rendered_paths=[rendered_file],
            cfg=cfg,
            credit_line="Source: Creator A",
        )

        assert out_dir == tmp_path / "output" / video_id
        assert (out_dir / "clip_0.mp4").is_file()
        assert (out_dir / "upload_metadata.json").is_file()
        assert (out_dir / "report.md").is_file()

        # Check metadata json content
        meta_json = json.loads((out_dir / "upload_metadata.json").read_text(encoding="utf-8"))
        assert len(meta_json) == 1
        assert meta_json[0]["title"] == "Viral Clip 0"
        assert "Source: Creator A" in meta_json[0]["description"]
