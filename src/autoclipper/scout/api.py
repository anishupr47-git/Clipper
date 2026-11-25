"""REST API router for Trend Scout velocity discovery and Twitch offset heatmaps.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from autoclipper.safety import TokenBucket as RateLimiter
from autoclipper.scout.allowlist import (
    generate_outreach_message,
    is_channel_allowed,
    load_allowlist,
    save_allowlist,
)
from autoclipper.scout.models import HeatmapPeak, TrendItem
from autoclipper.scout.ranker import (
    categorize_and_explain,
    filter_rising_streams,
    rank_trends,
    score_stream_velocity,
)
from autoclipper.scout.twitch import TwitchScout, compute_vod_offset_heatmap
from autoclipper.scout.youtube import YouTubeScout

logger = logging.getLogger(__name__)

scout_router = APIRouter(prefix="/api/scout", tags=["scout"])

_twitch_scout = TwitchScout()
_youtube_scout = YouTubeScout()


class ScoutRateLimiter:
    """Enforces rate limits strictly per x-session-token."""

    def __init__(self, rate_per_s: float = 5.0, capacity: int = 15) -> None:
        self.rate_per_s = rate_per_s
        self.capacity = capacity
        self._limiters: dict[str, RateLimiter] = {}
        self._lock = threading.Lock()

    def check(self, token: str) -> bool:
        t = token.strip() if token else "local_default_session"
        with self._lock:
            if t not in self._limiters:
                self._limiters[t] = RateLimiter(
                    rate_per_s=self.rate_per_s,
                    capacity=self.capacity,
                )
            return self._limiters[t].try_acquire()


scout_limiter = ScoutRateLimiter(rate_per_s=5.0, capacity=15)


def _check_rate_limit(x_session_token: Optional[str]) -> None:
    token = x_session_token or "anonymous_local"
    if not scout_limiter.check(token):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded for trend scout queries.",
        )


def _trend_to_dict(it: TrendItem) -> dict[str, Any]:
    return {
        "platform": it.platform,
        "channel_id": it.channel_id,
        "channel_name": it.channel_name,
        "stream_title": it.stream_title,
        "current_viewers": it.current_viewers,
        "historical_avg_viewers": it.historical_avg_viewers,
        "growth_ratio": round(it.growth_ratio, 2),
        "top_clip_url": it.top_clip_url,
        "vod_url": it.vod_url,
        "vod_id": it.vod_id,
        "is_allowlisted": it.is_allowlisted,
        "is_rising": it.is_rising,
        "ai_category": it.ai_category,
        "why_trending": it.why_trending,
        "clip_offsets_count": len(it.clip_offsets),
        "velocity_score": it.velocity_score,
    }


def _peak_to_dict(p: HeatmapPeak) -> dict[str, Any]:
    return {
        "center_s": p.center_s,
        "density": p.density,
        "suggested_start_s": p.suggested_start_s,
        "suggested_end_s": p.suggested_end_s,
        "duration_s": p.duration_s,
    }


class AllowlistActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["add", "remove"]
    channel: str


@scout_router.get("/trends")
async def get_trends(
    platform: str = Query("all", description="all|twitch|youtube"),
    tab: str = Query("top", description="top|rising"),
    limit: int = Query(20, ge=1, le=50),
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    """Retrieves ranked stream trends filtered by velocity acceleration and platform."""
    _check_rate_limit(x_session_token)
    allowlist = load_allowlist()
    items: list[TrendItem] = []

    # 1. Twitch Trends
    if platform in ("all", "twitch"):
        try:
            tw_streams = _twitch_scout.fetch_trending_streams(limit=limit)
            for s in tw_streams:
                u_name = s.get("user_name", "Unknown")
                c_viewers = int(s.get("viewer_count", 0))
                h_avg = int(s.get("historical_avg", max(1, c_viewers // 2)))
                growth = float(c_viewers) / max(1.0, float(h_avg))
                title = s.get("title", "")
                cat, reason = categorize_and_explain(title, s.get("game_name", ""))

                items.append(
                    TrendItem(
                        platform="twitch",
                        channel_id=s.get("user_id", ""),
                        channel_name=u_name,
                        stream_title=title,
                        current_viewers=c_viewers,
                        historical_avg_viewers=h_avg,
                        growth_ratio=round(growth, 2),
                        top_clip_url=s.get("top_clip_url"),
                        vod_url=None,
                        vod_id=s.get("vod_id"),
                        is_allowlisted=is_channel_allowed(u_name, allowlist),
                        ai_category=cat,
                        why_trending=reason,
                        clip_offsets=(),
                    )
                )
        except Exception as e:
            logger.error("Error fetching Twitch trends: %s", e)

    # 2. YouTube Trends
    if platform in ("all", "youtube"):
        try:
            yt_streams = _youtube_scout.fetch_trending_gaming(limit=limit)
            for s in yt_streams:
                snip = s.get("snippet", {})
                title = snip.get("title", "")
                chan_name = snip.get("channelTitle", "YouTube Creator")
                ls_details = s.get("liveStreamingDetails", {})
                c_viewers = int(ls_details.get("concurrentViewers") or s.get("statistics", {}).get("viewCount", 10000))
                h_avg = int(s.get("historical_avg", max(1, c_viewers // 2)))
                growth = float(c_viewers) / max(1.0, float(h_avg))
                cat, reason = categorize_and_explain(title, "Gaming")

                items.append(
                    TrendItem(
                        platform="youtube",
                        channel_id=snip.get("channelId", ""),
                        channel_name=chan_name,
                        stream_title=title,
                        current_viewers=c_viewers,
                        historical_avg_viewers=h_avg,
                        growth_ratio=round(growth, 2),
                        top_clip_url=None,
                        vod_url=f"https://www.youtube.com/watch?v={s.get('id', '')}",
                        vod_id=s.get("id"),
                        is_allowlisted=is_channel_allowed(chan_name, allowlist),
                        ai_category=cat,
                        why_trending=reason,
                        clip_offsets=(),
                    )
                )
        except Exception as e:
            logger.error("Error fetching YouTube trends: %s", e)

    # Sort or filter by tab
    if tab == "rising":
        ranked = filter_rising_streams(items)
    else:
        ranked = rank_trends(items)

    return {
        "ok": True,
        "tab": tab,
        "count": len(ranked[:limit]),
        "items": [_trend_to_dict(it) for it in ranked[:limit]],
    }


@scout_router.get("/heatmap")
async def get_vod_heatmap(
    broadcaster_id: str = Query(..., description="Broadcaster ID"),
    vod_id: Optional[str] = Query(None, description="VOD ID if available"),
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    """Generates Gaussian KDE engagement peaks from Twitch chat clip vod_offsets."""
    _check_rate_limit(x_session_token)
    clips = _twitch_scout.fetch_vod_clips(broadcaster_id=broadcaster_id, limit=50)
    offsets = _twitch_scout.extract_offsets_from_clips(clips)
    peaks = compute_vod_offset_heatmap(offsets, sigma_s=15.0, min_density=2.0)

    return {
        "ok": True,
        "broadcaster_id": broadcaster_id,
        "vod_id": vod_id,
        "clip_count": len(clips),
        "offsets_count": len(offsets),
        "peaks": [_peak_to_dict(p) for p in peaks],
    }


@scout_router.get("/allowlist")
async def get_allowlist_endpoint() -> dict[str, Any]:
    return {"ok": True, "channels": sorted(list(load_allowlist()))}


@scout_router.post("/allowlist")
async def update_allowlist_endpoint(
    req: AllowlistActionRequest,
    x_session_token: Optional[str] = Header(None),
) -> dict[str, Any]:
    _check_rate_limit(x_session_token)
    channels = load_allowlist()
    target = req.channel.strip().lower()

    if req.action == "add":
        channels.add(target)
    elif req.action == "remove" and target in channels:
        channels.remove(target)

    save_allowlist(channels)
    return {"ok": True, "channels": sorted(list(channels))}


@scout_router.get("/outreach_template")
async def get_outreach_template_endpoint(
    channel: str = Query(..., description="Streamer or channel name"),
    title: str = Query(..., description="Stream or clip title"),
) -> dict[str, Any]:
    msg = generate_outreach_message(channel, title)
    return {"ok": True, "channel": channel, "message": msg}
