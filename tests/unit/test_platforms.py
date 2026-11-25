"""Unit tests for the multi-platform ingestion engine, platform quirks, and chat spike detection.

Governed by V3_PLAN.md Phase 7, Task 7.2.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

from autoclipper.config import Config
from autoclipper.ingest import ingest
from autoclipper.platforms import (
    PlatformType,
    analyze_chat_spikes,
    detect_platform,
    get_platform_ytdlp_opts,
    parse_platform_error,
)


def test_detect_platform_types(tmp_path: Path):
    """Verify platform detection across YouTube, Twitch, Kick, Rumble, X, and local files."""
    # 1. YouTube
    yt_info = detect_platform("https://www.youtube.com/watch?v=rtZ1B4LiRG4")
    assert yt_info.platform == PlatformType.YOUTUBE
    assert yt_info.video_id == "rtZ1B4LiRG4"

    # 2. Twitch VOD
    twitch_vod = detect_platform("https://www.twitch.tv/videos/214589123")
    assert twitch_vod.platform == PlatformType.TWITCH
    assert twitch_vod.content_type == "vod"
    assert twitch_vod.video_id == "twitch_214589123"

    # 3. Twitch Clip
    twitch_clip = detect_platform("https://clips.twitch.tv/CautiousBraveOtter")
    assert twitch_clip.platform == PlatformType.TWITCH
    assert twitch_clip.content_type == "clip"
    assert twitch_clip.video_id == "twitch_clip_CautiousBraveOtter"

    # 4. Kick VOD
    kick_info = detect_platform("https://kick.com/video/550e8400-e29b-41d4-a716-446655440000")
    assert kick_info.platform == PlatformType.KICK
    assert kick_info.content_type == "vod"
    assert kick_info.video_id.startswith("kick_550e8400")

    # 5. Rumble
    rumble_info = detect_platform("https://rumble.com/v4abc12-exciting-gameplay-moment.html")
    assert rumble_info.platform == PlatformType.RUMBLE
    assert "4abc12" in rumble_info.video_id

    # 6. X (Twitter)
    x_info = detect_platform("https://x.com/Streamer/status/1850123456789012345")
    assert x_info.platform == PlatformType.X_TWITTER
    assert x_info.video_id == "x_1850123456789012345"

    # 7. Local file
    local_file = tmp_path / "stream_recording.mp4"
    local_file.write_bytes(b"dummy")
    local_info = detect_platform(local_file)
    assert local_info.platform == PlatformType.LOCAL_FILE
    assert "stream_recording" in local_info.video_id

    # 8. Unsupported URL
    unsupported = detect_platform("https://example.com/unsupported_video.html")
    assert unsupported.platform == PlatformType.UNSUPPORTED


def test_platform_ytdlp_opts():
    """Verify platform-specific yt-dlp format and options."""
    twitch_opts = get_platform_ytdlp_opts(PlatformType.TWITCH)
    assert twitch_opts["hls_prefer_native"] is True
    assert "bestvideo[height<=1080]" in twitch_opts["format"]

    kick_opts = get_platform_ytdlp_opts(PlatformType.KICK)
    assert "ext=mp4" in kick_opts["format"]

    x_opts = get_platform_ytdlp_opts(PlatformType.X_TWITTER)
    assert "ext=mp4" in x_opts["format"]


def test_parse_platform_error():
    """Verify friendly error translation for common platform exceptions."""
    sub_err = parse_platform_error("HTTP Error 403: This video is only available to subscribers", PlatformType.TWITCH)
    assert "Subscriber-Only Content" in sub_err
    assert "cookies.txt" in sub_err

    drm_err = parse_platform_error("ERROR: Stream uses Widevine DRM encryption", PlatformType.YOUTUBE)
    assert "DRM Protected Stream" in drm_err
    assert "does not circumvent" in drm_err

    del_err = parse_platform_error("ERROR: Broadcast 404 Not Found - Video does not exist", PlatformType.KICK)
    assert "Broadcast Unavailable" in del_err


def test_analyze_chat_spikes():
    """Verify chat spike detection identifies high-velocity viral reaction clusters."""
    chat_events = [
        # Normal chat
        {"time": 1.0, "message": "hello streamer"},
        {"time": 3.0, "message": "what game is this?"},
        # Spike cluster around t=15.0 - t=20.0 with viral tokens
        {"time": 15.2, "message": "LUL LUL LUL"},
        {"time": 15.8, "message": "NO WAY THAT HAPPENED KEKW"},
        {"time": 16.4, "message": "CLIP IT CLIP IT"},
        {"time": 17.1, "message": "OMEGALUL"},
        {"time": 17.9, "message": "W PLAY W PLAY"},
        {"time": 18.5, "message": "bro is actually dead skull"},
        {"time": 19.2, "message": "SHEESH WHAT A CLUTCH"},
        # Back to normal
        {"time": 35.0, "message": "gg next game"},
    ]

    spikes = analyze_chat_spikes(chat_events, window_s=10.0, min_spike_velocity=3.0)
    assert len(spikes) >= 1

    top_spike = spikes[0]
    assert 10.0 <= top_spike["start"] <= 16.0
    assert top_spike["viral_hits"] >= 5
    assert top_spike["score"] >= 0.5


@patch("autoclipper.ingest._circuit_breaker.check")
@patch("autoclipper.ingest._token_bucket.acquire")
def test_ingest_twitch_vod_mocked(mock_bucket, mock_cb, tmp_path: Path):
    """Verify ingest routes Twitch VODs through platform handler into Ingested model."""
    import json

    mock_info = {
        "id": "214589123",
        "title": "Grand Finals Stream Clutch",
        "duration": 180.0,
        "channel_id": "shroud",
        "uploader": "Shroud",
        "heatmap": None,
    }
    (tmp_path / "sources.yaml").write_text(
        "sources:\n  - channel_id: shroud\n    name: Shroud\n",
        encoding="utf-8",
    )

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work")

    # Pre-populate dummy source file in work dir so download step is bypassed
    twitch_work = cfg.work_dir / "twitch_214589123"
    twitch_work.mkdir(parents=True, exist_ok=True)
    dummy_source = twitch_work / "source.mp4"
    dummy_source.write_bytes(b"dummy_twitch_data")

    mock_proc = MagicMock(returncode=0, stdout=json.dumps(mock_info), stderr="")
    with patch("autoclipper.security.proc.run", return_value=mock_proc), \
         patch("autoclipper.ingest.ensure_free"):
        ingested = ingest("https://www.twitch.tv/videos/214589123", cfg=cfg)

    assert ingested.video_id == "twitch_214589123"
    assert ingested.channel_title == "Shroud"
    assert ingested.duration == 180.0
    assert ingested.source_path.exists()
