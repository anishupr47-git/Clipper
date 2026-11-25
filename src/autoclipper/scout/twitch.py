"""Twitch Helix API integration and vod_offset Gaussian KDE heatmap generator.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Sequence

import numpy as np

from autoclipper.scout.models import HeatmapPeak

logger = logging.getLogger(__name__)


def compute_vod_offset_heatmap(
    clip_offsets: Sequence[int | float],
    sigma_s: float = 15.0,
    min_density: float = 2.0,
    window_radius_s: float = 15.0,
) -> list[HeatmapPeak]:
    """Generates an engagement heatmap over Twitch clip vod_offset timestamps using Gaussian KDE.

    Identifies high-density clusters where viewers independently created clips, corresponding
    to viral gameplay moments, shout highlights, or comedic fails.

    Args:
        clip_offsets: Sequence of seconds from VOD start where clips occurred.
        sigma_s: Gaussian kernel bandwidth in seconds (default: 15s).
        min_density: Minimum peak height to qualify as a highlight (default: 2.0).
        window_radius_s: Padding around peak center for candidate window (default: 15s -> 30s total).

    Returns:
        List of HeatmapPeak instances sorted descending by peak density.
    """
    if not clip_offsets or len(clip_offsets) < 2:
        return []

    offsets = np.asarray(clip_offsets, dtype=np.float32)
    min_t = max(0.0, float(np.min(offsets)) - sigma_s)
    max_t = float(np.max(offsets)) + sigma_s

    # Evaluate at 2-second resolution
    step_s = 2.0
    grid = np.arange(min_t, max_t + step_s, step_s, dtype=np.float32)
    if len(grid) < 3:
        return []

    # Vectorized Gaussian KDE: (N_grid, N_offsets)
    # diff = grid[:, None] - offsets[None, :]
    two_sigma_sq = 2.0 * (sigma_s ** 2)
    diffs = grid[:, np.newaxis] - offsets[np.newaxis, :]
    densities = np.sum(np.exp(-(diffs ** 2) / two_sigma_sq), axis=1)

    peaks: list[HeatmapPeak] = []
    # Find local maxima strictly above neighbors
    for i in range(1, len(grid) - 1):
        d_val = float(densities[i])
        if d_val >= min_density and d_val > densities[i - 1] and d_val >= densities[i + 1]:
            center_t = round(float(grid[i]), 1)
            suggested_start = max(0.0, round(center_t - window_radius_s, 1))
            suggested_end = round(center_t + window_radius_s, 1)

            peaks.append(
                HeatmapPeak(
                    center_s=center_t,
                    density=round(d_val, 2),
                    suggested_start_s=suggested_start,
                    suggested_end_s=suggested_end,
                )
            )

    # Sort descending by density
    peaks.sort(key=lambda p: p.density, reverse=True)
    return peaks


class TwitchScout:
    """Official Twitch Helix API client for trend discovery and VOD clip offsets."""

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        bearer_token: str | None = None,
    ) -> None:
        self.client_id = client_id or os.environ.get("TWITCH_CLIENT_ID", "")
        self.client_secret = client_secret or os.environ.get("TWITCH_CLIENT_SECRET", "")
        self.bearer_token = bearer_token or os.environ.get("TWITCH_BEARER_TOKEN", "")

    def is_configured(self) -> bool:
        return bool(self.bearer_token or (self.client_id and self.client_secret))

    def fetch_trending_streams(
        self,
        game_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Pulls top streams from Helix API, falling back to sovereign mock data if unconfigured."""
        if not self.is_configured():
            logger.info("Twitch credentials not configured; generating synthetic sovereign stream roster.")
            return self._mock_streams()

        import json

        from autoclipper.security.http_client import http_client

        url = f"https://api.twitch.tv/helix/streams?first={min(100, limit)}"
        if game_id:
            url += f"&game_id={game_id}"

        headers = {
            "Client-ID": self.client_id,
            "Authorization": f"Bearer {self.bearer_token}",
        }
        status, _, body = http_client.request("GET", url, headers=headers, timeout_s=10.0, max_redirects=0)
        if status >= 400:
            raise RuntimeError(f"Twitch API returned HTTP {status}")
        data = json.loads(body.decode("utf-8"))
        return data.get("data", [])

    def fetch_vod_clips(
        self,
        broadcaster_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Pulls recent clips for a broadcaster to extract vod_offset distribution."""
        if not self.is_configured():
            return self._mock_clips(broadcaster_id)

        import json

        from autoclipper.security.http_client import http_client

        url = f"https://api.twitch.tv/helix/clips?broadcaster_id={broadcaster_id}&first={min(100, limit)}"
        headers = {
            "Client-ID": self.client_id,
            "Authorization": f"Bearer {self.bearer_token}",
        }
        status, _, body = http_client.request("GET", url, headers=headers, timeout_s=10.0, max_redirects=0)
        if status >= 400:
            raise RuntimeError(f"Twitch API returned HTTP {status}")
        data = json.loads(body.decode("utf-8"))
        return data.get("data", [])

    def extract_offsets_from_clips(self, clips: Sequence[dict[str, Any]]) -> tuple[int, ...]:
        """Extracts valid vod_offset integers from clip metadata."""
        offsets: list[int] = []
        for c in clips:
            off = c.get("vod_offset")
            if off is not None and isinstance(off, (int, float)):
                offsets.append(int(off))
        return tuple(sorted(offsets))

    def _mock_streams(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "twitch_live_1",
                "user_id": "twitch_101",
                "user_name": "Shroud",
                "game_name": "VALORANT",
                "title": "RADIANT RANKED DUO - INSANE ACES",
                "viewer_count": 18500,
                "historical_avg": 12000,
                "top_clip_url": "https://clips.twitch.tv/shroud_ace",
                "vod_id": "v123456",
            },
            {
                "id": "twitch_live_2",
                "user_id": "twitch_102",
                "user_name": "Kyedae",
                "game_name": "VALORANT",
                "title": "chill ranked games with chat",
                "viewer_count": 8900,
                "historical_avg": 7500,
                "top_clip_url": "https://clips.twitch.tv/kyedae_clutch",
                "vod_id": "v123457",
            },
            {
                "id": "twitch_live_3",
                "user_id": "twitch_103",
                "user_name": "SpeedyRunner",
                "game_name": "Elden Ring",
                "title": "WORLD RECORD ATTEMPT NO HIT RUN",
                "viewer_count": 1450,
                "historical_avg": 280,
                "top_clip_url": "https://clips.twitch.tv/speedy_boss_down",
                "vod_id": "v123458",
            },
        ]

    def _mock_clips(self, broadcaster_id: str) -> list[dict[str, Any]]:
        # Dense clusters planted at t=120s (6 clips) and t=480s (8 clips)
        offsets = [118, 120, 121, 122, 125, 127, 475, 478, 480, 481, 482, 483, 485, 489, 900]
        return [{"id": f"clip_{i}", "vod_offset": off, "title": f"Highlight {i}"} for i, off in enumerate(offsets)]
