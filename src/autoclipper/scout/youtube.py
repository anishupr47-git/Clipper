"""YouTube Data API v3 client with strict quota budgeting and 30-minute caching.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)


class YouTubeScout:
    """YouTube Data API v3 client enforcing strict quota budgets (<= 4 calls/hour)."""

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("YOUTUBE_API_KEY", "")
        self.max_calls_per_hour = 4
        self._call_timestamps: list[float] = []
        self._cache_data: list[dict[str, Any]] = []
        self._cache_expiry: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _can_call_api(self) -> bool:
        now = time.time()
        # Evict timestamps older than 3600 seconds
        self._call_timestamps = [t for t in self._call_timestamps if now - t < 3600.0]
        return len(self._call_timestamps) < self.max_calls_per_hour

    def fetch_trending_gaming(self, region_code: str = "US", limit: int = 15) -> list[dict[str, Any]]:
        """Pulls YouTube trending gaming livestreams and videos with strict quota enforcement."""
        now = time.time()
        # Serve from 30-minute cache if fresh
        if self._cache_data and now < self._cache_expiry:
            logger.info("Serving YouTube trends from 30-minute in-memory cache.")
            return self._cache_data

        if not self.is_configured():
            logger.info("YouTube API key not configured; generating synthetic sovereign stream roster.")
            mock_data = self._mock_youtube_streams()
            self._cache_data = mock_data
            self._cache_expiry = now + 1800.0
            return mock_data

        if not self._can_call_api():
            logger.warning("YouTube hourly quota budget (4 calls/hour) reached; returning cached trends.")
            if self._cache_data:
                return self._cache_data
            return self._mock_youtube_streams()

        import json

        # Cost: 1 quota unit (videos.list with chart=mostPopular and videoCategoryId=20)
        url = (
            f"https://www.googleapis.com/youtube/v3/videos"
            f"?part=snippet,liveStreamingDetails,statistics"
            f"&chart=mostPopular"
            f"&videoCategoryId=20"
            f"&regionCode={region_code}"
            f"&maxResults={min(50, limit)}"
            f"&key={self.api_key}"
        )

        try:
            from autoclipper.security.http_client import http_client

            status, _, body = http_client.request("GET", url, timeout_s=10.0, max_redirects=0)
            if status >= 400:
                raise RuntimeError(f"YouTube Data API returned HTTP {status}")
            data = json.loads(body.decode("utf-8"))
            self._call_timestamps.append(now)
            items = data.get("items", [])
            self._cache_data = items
            self._cache_expiry = now + 1800.0
            return items
        except Exception as e:
            logger.error("YouTube Data API call failed: %s; using sovereign fallback", e)
            return self._mock_youtube_streams()

    def _mock_youtube_streams(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "yt_live_1",
                "snippet": {
                    "channelId": "UC_yt_101",
                    "channelTitle": "Ludwig",
                    "title": "I spent 50 hours trapped in a simulation",
                    "categoryId": "20",
                },
                "statistics": {
                    "viewCount": "485000",
                },
                "liveStreamingDetails": {
                    "concurrentViewers": "34000",
                },
                "historical_avg": 25000,
            },
            {
                "id": "yt_live_2",
                "snippet": {
                    "channelId": "UC_yt_102",
                    "channelTitle": "MoistCr1TiKaL",
                    "title": "The Biggest Internet Drama Just Got Worse",
                    "categoryId": "20",
                },
                "statistics": {
                    "viewCount": "920000",
                },
                "liveStreamingDetails": {
                    "concurrentViewers": "22000",
                },
                "historical_avg": 20000,
            },
            {
                "id": "yt_live_3",
                "snippet": {
                    "channelId": "UC_yt_103",
                    "channelTitle": "PixelQuest",
                    "title": "INDIE GAME SURPRISE HIT NO DEATH RUN",
                    "categoryId": "20",
                },
                "statistics": {
                    "viewCount": "12500",
                },
                "liveStreamingDetails": {
                    "concurrentViewers": "1150",
                },
                "historical_avg": 250,
            },
        ]
