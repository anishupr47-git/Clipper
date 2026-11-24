"""Unit tests for YouTube Data API v3 quota budgeting and 30-minute cache.
"""
from unittest.mock import patch

from autoclipper.scout.youtube import YouTubeScout


def test_youtube_scout_unconfigured_fallback():
    scout = YouTubeScout(api_key="")
    assert not scout.is_configured()

    streams = scout.fetch_trending_gaming()
    assert len(streams) >= 3
    assert any("Ludwig" in s["snippet"]["channelTitle"] for s in streams)


def test_youtube_scout_30min_cache():
    scout = YouTubeScout(api_key="")
    # First call primes cache
    res1 = scout.fetch_trending_gaming()
    # Modify cache internal to verify second call serves cached copy
    scout._cache_data[0]["snippet"]["title"] = "CACHED_STREAM_TITLE"

    res2 = scout.fetch_trending_gaming()
    assert res2[0]["snippet"]["title"] == "CACHED_STREAM_TITLE"


def test_youtube_scout_quota_enforcement():
    scout = YouTubeScout(api_key="mock_key")
    assert scout.is_configured()
    scout.max_calls_per_hour = 2

    # Simulate 2 calls within the current hour
    scout._call_timestamps = [1000.0, 1050.0]
    with patch("time.time", return_value=1100.0):
        # Already reached max calls
        assert not scout._can_call_api()
        # Should gracefully return cached or mock fallback rather than raising
        streams = scout.fetch_trending_gaming()
        assert len(streams) >= 3
