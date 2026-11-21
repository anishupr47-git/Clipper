"""Unit tests for platform-specific metadata variants in upload_metadata.json.

Governed by PLAN.md §7 Task 4.4:
Platform-specific metadata variants (Shorts/TikTok/Reels: length, hashtag count, caption style).
AC: variants in upload_metadata.json; existing keys unchanged.
"""

import json
from pathlib import Path

from autoclipper.config import Config
from autoclipper.models import Clip, Meta
from autoclipper.package import (
    generate_platform_metadata_variants,
    package_clips,
)


def test_generate_platform_metadata_variants_structure():
    title = "The Mindblowing Secret of Artificial Intelligence"
    hook = "NOBODY REALIZES THIS YET"
    caption = "Here is what happens when machine learning models scale to trillions of parameters."
    hashtags = ["#ai", "#technology", "#future"]
    credit_line = "Source: TechPod Episode 42"

    variants = generate_platform_metadata_variants(
        title=title,
        hook=hook,
        caption=caption,
        hashtags=hashtags,
        credit_line=credit_line,
    )

    assert "shorts" in variants
    assert "tiktok" in variants
    assert "reels" in variants

    # YouTube Shorts variant assertions
    shorts = variants["shorts"]
    assert len(shorts["title"]) <= 100
    assert "#shorts" in shorts["hashtags"]
    assert "#viral" in shorts["hashtags"]
    assert credit_line in shorts["description"]

    # TikTok variant assertions
    tiktok = variants["tiktok"]
    assert len(tiktok["caption"]) <= 2200
    assert "#fyp" in tiktok["hashtags"]
    assert hook in tiktok["caption"]

    # Instagram Reels variant assertions
    reels = variants["reels"]
    assert len(reels["title"]) <= 75
    assert len(reels["caption"]) <= 2200
    assert "#reels" in reels["hashtags"]
    assert "#explore" in reels["hashtags"]


def test_package_clips_preserves_existing_keys_and_includes_platforms(tmp_path: Path):
    cfg = Config(output_dir=tmp_path / "output", work_dir=tmp_path / "work")

    clip = Clip(
        id="clip_0",
        source_id="test_video_123",
        start=15.0,
        end=45.0,
        framing="TRACK",
        score=0.92,
        reason="High energy debate moment",
        meta=Meta(
            title="Crazy Physics Discovery",
            hook="YOU WONT BELIEVE THIS",
            caption="Scientists just proved this hypothesis right.",
            pinned_comment="What do you think of this theory?",
            hashtags=["#physics", "#science", "#quantum"],
        ),
    )

    # Fake rendered mp4
    clip_file = tmp_path / "work" / "clip_0.mp4"
    clip_file.parent.mkdir(parents=True, exist_ok=True)
    clip_file.write_bytes(b"dummy mp4 data")

    out_dir = package_clips("test_video_123", [clip], [clip_file], cfg, credit_line="Credit: ScienceDaily")
    meta_path = out_dir / "upload_metadata.json"
    assert meta_path.is_file()

    with open(meta_path, "r", encoding="utf-8") as f:
        meta_list = json.load(f)

    assert len(meta_list) == 1
    item = meta_list[0]

    # Verify all original keys are preserved unchanged
    expected_original_keys = {
        "clip_id",
        "title",
        "caption",
        "description",
        "hook",
        "pinned_comment",
        "hashtags",
        "start",
        "end",
        "framing",
        "score",
        "reason",
    }
    for k in expected_original_keys:
        assert k in item, f"Missing original key {k}"

    assert item["title"] == "Crazy Physics Discovery"
    assert item["score"] == 0.92
    assert item["reason"] == "High energy debate moment"

    # Verify platforms key exists and has required platforms
    assert "platforms" in item
    platforms = item["platforms"]
    assert "shorts" in platforms
    assert "tiktok" in platforms
    assert "reels" in platforms
    assert platforms["shorts"]["title"].endswith("#shorts")


def test_extreme_long_title_truncation_for_shorts():
    long_title = "A" * 150
    variants = generate_platform_metadata_variants(
        title=long_title,
        hook="HOOK",
        caption="Caption",
        hashtags=["#test"],
    )
    shorts = variants["shorts"]
    assert len(shorts["title"]) <= 100
    assert "..." in shorts["title"]
