"""autoclipper.scout - Official API velocity discovery engine for Twitch and YouTube.
"""
from autoclipper.scout.models import HeatmapPeak, TrendItem
from autoclipper.scout.allowlist import generate_outreach_message, is_channel_allowed, load_allowlist, save_allowlist
from autoclipper.scout.ranker import filter_rising_streams, rank_trends, score_stream_velocity
from autoclipper.scout.twitch import TwitchScout, compute_vod_offset_heatmap
from autoclipper.scout.youtube import YouTubeScout

__all__ = [
    "TrendItem",
    "HeatmapPeak",
    "compute_vod_offset_heatmap",
    "score_stream_velocity",
    "rank_trends",
    "filter_rising_streams",
    "is_channel_allowed",
    "load_allowlist",
    "save_allowlist",
    "generate_outreach_message",
    "TwitchScout",
    "YouTubeScout",
]
