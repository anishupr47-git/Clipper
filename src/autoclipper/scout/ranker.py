"""Stream velocity ranking, growth calculation, and Rising category filters.
"""
from __future__ import annotations

import math
from typing import Sequence

from autoclipper.scout.models import TrendItem


def score_stream_velocity(
    current_viewers: int,
    historical_avg_viewers: int,
    clip_count: int = 0,
) -> float:
    """Calculates stream velocity based on viewership acceleration and clip frequency.
    
    Formula prioritizes rapid sudden growth over raw static audience size:
        Score = 0.5 * min(10.0, growth) + 0.3 * min(5.0, clip_count / 5.0) + 0.2 * log10(max(10, viewers))
    """
    growth = float(current_viewers) / max(1.0, float(historical_avg_viewers))
    growth_term = 0.5 * min(10.0, growth)
    clip_term = 0.3 * min(5.0, float(clip_count) / 5.0)
    size_term = 0.2 * math.log10(max(10.0, float(current_viewers)))

    return round(growth_term + clip_term + size_term, 2)


def rank_trends(items: Sequence[TrendItem]) -> list[TrendItem]:
    """Sorts TrendItem candidates descending by velocity score."""
    scored: list[TrendItem] = []
    for it in items:
        score = score_stream_velocity(
            current_viewers=it.current_viewers,
            historical_avg_viewers=it.historical_avg_viewers,
            clip_count=len(it.clip_offsets),
        )
        scored_item = TrendItem(
            platform=it.platform,
            channel_id=it.channel_id,
            channel_name=it.channel_name,
            stream_title=it.stream_title,
            current_viewers=it.current_viewers,
            historical_avg_viewers=it.historical_avg_viewers,
            growth_ratio=it.growth_ratio,
            top_clip_url=it.top_clip_url,
            vod_url=it.vod_url,
            vod_id=it.vod_id,
            is_allowlisted=it.is_allowlisted,
            ai_category=it.ai_category,
            why_trending=it.why_trending,
            clip_offsets=it.clip_offsets,
            velocity_score=score,
        )
        scored.append(scored_item)

    scored.sort(key=lambda x: x.velocity_score, reverse=True)
    return scored


def filter_rising_streams(items: Sequence[TrendItem]) -> list[TrendItem]:
    """Filters candidate streams for the dedicated 'Rising' tab (100 to 2000 viewers, >= 2.0x growth)."""
    return [it for it in rank_trends(items) if it.is_rising]


def categorize_and_explain(title: str, game_name: str = "") -> tuple[str, str]:
    """Rule-based heuristic classifier for content category and viral summary."""
    clean_title = title.lower()
    clean_game = game_name.lower()

    if any(k in clean_title for k in ("wr", "record", "no hit", "speedrun", "pb")):
        return "Speedrunning", "Chasing world record or high-stakes challenge completion."
    if any(k in clean_title for k in ("ranked", "ace", "clutch", "radiant", "predator", "duo")):
        return "Competitive Gaming", "High-tier competitive ranked gameplay with clutch highlights."
    if any(k in clean_title for k in ("drama", "react", "exposed", "truth", "arrested")):
        return "Drama / React", "Breaking live commentary on trending community events."
    if any(k in clean_title for k in ("irl", "tokyo", "travel", "cooking", "subathon")):
        return "IRL / Lifestyle", "High-engagement real life stream or marathon event."
    if "elden ring" in clean_game or "valorant" in clean_game or "gta" in clean_game:
        return "Gaming", f"Peak live broadcast in {game_name or 'top category'}."

    return "General Stream", "Elevated chat engagement and rapid viewership spike."
