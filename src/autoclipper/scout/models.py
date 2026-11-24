"""Data models for Trend Scout velocity discovery and Twitch heatmap analysis.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class HeatmapPeak:
    """A high-density chat-clipping peak identified via Gaussian KDE over vod_offsets."""
    center_s: float
    density: float
    suggested_start_s: float
    suggested_end_s: float

    @property
    def duration_s(self) -> float:
        return max(0.0, self.suggested_end_s - self.suggested_start_s)


@dataclass(frozen=True)
class TrendItem:
    """A trending livestream candidate scored by viewership acceleration and clip frequency."""
    platform: Literal["twitch", "youtube"]
    channel_id: str
    channel_name: str
    stream_title: str
    current_viewers: int
    historical_avg_viewers: int
    growth_ratio: float                                  # current / max(1, avg)
    top_clip_url: str | None
    vod_url: str | None
    vod_id: str | None
    is_allowlisted: bool
    ai_category: str
    why_trending: str
    clip_offsets: tuple[int, ...] = ()                  # vod_offset seconds for heatmap
    velocity_score: float = 0.0

    @property
    def is_rising(self) -> bool:
        """Surfaces sudden viral spikes in small-to-mid streamers (100 to 2000 viewers, >=2.0x growth)."""
        return 100 <= self.current_viewers <= 2000 and self.growth_ratio >= 2.0
