"""Multi-Platform Ingest Extension & Streamer Chat Analysis Engine.

Governed by V3_PLAN.md Phase 7, Task 7.2:
- Supports Twitch (VODs & Clips), Kick, Rumble, X (Twitter), and YouTube
- Platform-specific yt-dlp quirks, format rules, and clean error guidance
- Chat spike density heuristics to locate viral creator reactions
- Strict compliance: zero DRM circumvention
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

from autoclipper.config import Config


class PlatformType(str, Enum):
    """Supported content platforms."""

    YOUTUBE = "youtube"
    TWITCH = "twitch"
    KICK = "kick"
    RUMBLE = "rumble"
    X_TWITTER = "x_twitter"
    LOCAL_FILE = "local_file"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class PlatformInfo:
    """Detected metadata and routing for a target media source."""

    platform: PlatformType
    raw_input: str
    canonical_url: str
    video_id: str
    content_type: str  # 'vod', 'clip', 'video', 'local'
    requires_cookies: bool = False


VIRAL_CHAT_TOKENS = {
    "lul",
    "kekw",
    "omegalul",
    "pog",
    "poggers",
    "w",
    "l",
    "clip",
    "clip it",
    "clip that",
    "what",
    "omg",
    "yooo",
    "yoo",
    "no way",
    "lmao",
    "dead",
    "skull",
    "gg",
    "sheesh",
}


def detect_platform(target: str | Path) -> PlatformInfo:
    """Classify video source and extract canonical identifiers via validate_media_url (V1-V4)."""
    from autoclipper.security.url_validator import MediaURLValidationError, validate_media_url

    s = str(target).strip()

    # 1. Local file detection (guard against flag/URL tricks before stat)
    if not s.startswith("-") and "://" not in s and "\x00" not in s:
        try:
            p = Path(s)
            if p.exists() and p.is_file():
                clean_stem = re.sub(r"[^A-Za-z0-9_-]", "_", p.stem)[:32]
                file_hash = hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]
                safe_id = f"local_{clean_stem}_{file_hash}"
                return PlatformInfo(
                    platform=PlatformType.LOCAL_FILE,
                    raw_input=s,
                    canonical_url=str(p.resolve()),
                    video_id=safe_id,
                    content_type="local",
                )
        except OSError:
            pass

    # 2. Remote media URL validation through single canonical validator
    try:
        validated = validate_media_url(s)
        plat_enum = PlatformType(validated.platform)
        return PlatformInfo(
            platform=plat_enum,
            raw_input=s,
            canonical_url=validated.canonical_url,
            video_id=validated.video_id,
            content_type=validated.content_type,
        )
    except (MediaURLValidationError, ValueError):
        return PlatformInfo(
            platform=PlatformType.UNSUPPORTED,
            raw_input=s,
            canonical_url="",
            video_id="unsupported",
            content_type="unknown",
        )


def get_platform_ytdlp_opts(
    platform: PlatformType,
    cfg: Config | None = None,
    cookies_path: Path | None = None,
) -> dict[str, Any]:
    """Provide tailored yt-dlp configuration per platform."""
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }

    if cookies_path and Path(cookies_path).is_file():
        opts["cookiefile"] = str(cookies_path)

    if platform == PlatformType.TWITCH:
        # Prefer direct 1080p/720p HLS stream
        opts["format"] = "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
        opts["hls_prefer_native"] = True
    elif platform == PlatformType.KICK:
        opts["format"] = "best[ext=mp4]/bestvideo+bestaudio/best"
    elif platform == PlatformType.RUMBLE:
        opts["format"] = "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
    elif platform == PlatformType.X_TWITTER:
        opts["format"] = "best[ext=mp4]/best"
    elif platform == PlatformType.YOUTUBE:
        opts["format"] = "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"

    return opts


def parse_platform_error(exc: Exception | str, platform: PlatformType) -> str:
    """Translate raw platform exceptions into actionable creator guidance."""
    msg = str(exc).lower()

    if "subscriber" in msg or "sub-only" in msg or "subscribers only" in msg:
        return (
            f"Subscriber-Only Content: This {platform.value.capitalize()} VOD is restricted to channel subscribers. "
            "To process, configure a throwaway cookies.txt file containing an authorized session."
        )

    if "drm" in msg or "encrypted" in msg or "widevine" in msg:
        return (
            f"DRM Protected Stream: This media uses digital rights management encryption. "
            "AutoClipper operates strictly as an open editorial tool and does not circumvent access controls."
        )

    if "404" in msg or "not found" in msg or "deleted" in msg or "does not exist" in msg:
        return (
            f"Broadcast Unavailable: The requested {platform.value.capitalize()} video was deleted, "
            "expired, or made private by the broadcaster."
        )

    if "geo" in msg or "country" in msg or "not available in your" in msg:
        return (
            f"Geographic Restriction: This broadcast is geoblocked by the rights holder in your region."
        )

    return f"Platform Ingestion Error ({platform.value}): {str(exc)}"


def analyze_chat_spikes(
    chat_events: list[dict[str, Any]],
    window_s: float = 10.0,
    min_spike_velocity: float = 3.0,
) -> list[dict[str, Any]]:
    """Analyze chat timestamps and emote velocity to pinpoint viral streamer moments.

    Each event expects: {"time": float, "message": str}
    """
    if not chat_events:
        return []

    # Sort events by timestamp
    events = sorted(chat_events, key=lambda x: float(x.get("time", 0.0)))
    total_duration = max(float(e.get("time", 0.0)) for e in events)

    spikes: list[dict[str, Any]] = []
    t = 0.0

    while t < total_duration:
        t_end = t + window_s
        window_events = [
            e for e in events
            if t <= float(e.get("time", 0.0)) < t_end
        ]

        if len(window_events) >= min_spike_velocity:
            # Count viral tokens
            viral_hits = 0
            for e in window_events:
                words = set(re.findall(r"\b[A-Za-z0-9_-]+\b", str(e.get("message", "")).lower()))
                if words.intersection(VIRAL_CHAT_TOKENS):
                    viral_hits += 1

            # Virality score combining velocity and token density
            velocity = len(window_events) / window_s
            viral_ratio = viral_hits / len(window_events) if window_events else 0.0
            composite_score = min(1.0, min(1.0, velocity / 2.0) * 0.4 + viral_ratio * 0.6)

            if composite_score >= 0.4:
                spikes.append({
                    "start": round(t, 2),
                    "end": round(t_end, 2),
                    "message_count": len(window_events),
                    "viral_hits": viral_hits,
                    "score": round(composite_score, 3),
                })

        t += window_s / 2.0  # 50% overlap

    return spikes
