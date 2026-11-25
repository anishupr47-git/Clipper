from pathlib import Path

import pytest

from autoclipper.models import Meta
from autoclipper.publisher import (
    Platform,
    create_quick_post_pack,
    format_platform_metadata,
    get_platform_enum,
    validate_platform_safe_zone,
)


def test_platform_normalization():
    assert get_platform_enum("youtube") == Platform.YOUTUBE_SHORTS
    assert get_platform_enum("shorts") == Platform.YOUTUBE_SHORTS
    assert get_platform_enum("tiktok") == Platform.TIKTOK
    assert get_platform_enum("reels") == Platform.INSTAGRAM_REELS
    assert get_platform_enum("instagram") == Platform.INSTAGRAM_REELS
    assert get_platform_enum("x") == Platform.X
    assert get_platform_enum("twitter") == Platform.X

    with pytest.raises(ValueError):
        get_platform_enum("unknown_platform")


def test_youtube_shorts_metadata_formatting():
    meta = Meta(
        title="Epic GTA 6 Real Life Car Chase",
        hook="He really tried to escape!",
        pinned_comment="Drop a follow for part 2!",
        caption="Full stream moment",
        hashtags=["#gaming", "#viral"],
    )
    res = format_platform_metadata(meta, Platform.YOUTUBE_SHORTS)
    assert res.platform == Platform.YOUTUBE_SHORTS
    assert "#Shorts" in res.hashtags
    assert "#Shorts" in res.formatted_text
    assert res.is_char_valid is True
    assert "studio.youtube.com" in res.web_intent_url


def test_x_metadata_formatting_280_limit():
    long_title = "A" * 350
    meta = Meta(
        title=long_title,
        hook="Wait for it",
        pinned_comment="Check this out",
        hashtags=["#news", "#trending"],
    )
    res = format_platform_metadata(meta, Platform.X)

    assert res.platform == Platform.X
    assert len(res.formatted_text) <= 280
    assert res.char_count <= 280
    assert "https://x.com/compose/post?text=" in res.web_intent_url
    assert len(res.warnings) > 0


def test_safe_zone_validation():
    # 1. Perfectly safe central element on YouTube Shorts (1080x1920)
    safe_rect = (100, 600, 800, 200)
    is_safe, violations = validate_platform_safe_zone(safe_rect, Platform.YOUTUBE_SHORTS)
    assert is_safe is True
    assert len(violations) == 0

    # 2. Element extending into right-side TikTok action buttons (x + w > 860)
    bad_right_rect = (500, 800, 450, 100)  # x2 = 950 > 860
    is_safe_tt, violations_tt = validate_platform_safe_zone(bad_right_rect, Platform.TIKTOK)
    assert is_safe_tt is False
    assert any("right-side action rail" in v for v in violations_tt)

    # 3. Element extending into bottom Instagram Reels description (y + h > 1520)
    bad_bot_rect = (200, 1500, 600, 150)  # y2 = 1650 > 1520
    is_safe_ig, violations_ig = validate_platform_safe_zone(bad_bot_rect, Platform.INSTAGRAM_REELS)
    assert is_safe_ig is False
    assert any("bottom UI chrome" in v for v in violations_ig)


def test_quick_post_pack_generation(tmp_path: Path):
    dummy_clip = tmp_path / "clip_0.mp4"
    dummy_clip.write_bytes(b"dummy video data")

    meta = Meta(
        title="High Energy Streamer Moment",
        hook="Wait for the ending!",
        pinned_comment="What would you do?",
        hashtags=["#gaming", "#fun"],
    )

    pack = create_quick_post_pack(dummy_clip, meta, tmp_path / "post_pack")

    assert "platforms" in pack
    assert "youtube_shorts" in pack["platforms"]
    assert "tiktok" in pack["platforms"]
    assert "instagram_reels" in pack["platforms"]
    assert "x" in pack["platforms"]

    # Verify text files were created
    assert (tmp_path / "post_pack" / "clip_0_youtube_shorts_caption.txt").is_file()
    assert (tmp_path / "post_pack" / "clip_0_tiktok_caption.txt").is_file()
    assert (tmp_path / "post_pack" / "clip_0_instagram_reels_caption.txt").is_file()
    assert (tmp_path / "post_pack" / "clip_0_x_caption.txt").is_file()
    assert (tmp_path / "post_pack" / "clip_0_quick_post_pack.json").is_file()
