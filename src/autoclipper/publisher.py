"""Multi-Platform Publishing Engine and Safe-Zone Validator for AutoClipper.

Governed by PLAN.md v3 Phase 10 (Task 10.1).
Supports YouTube Shorts, TikTok, Instagram Reels, and X (Twitter):
- Platform-tailored metadata (character counts, hashtag formatting, web intents).
- Visual safe-zone validation preventing captions and hooks from colliding with platform UI chrome.
- Zero-cost Quick Post Packs enabling instant 1-click manual publishing without paid APIs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import json
import logging
from pathlib import Path
from typing import Any
import urllib.parse

from autoclipper.models import Meta

logger = logging.getLogger(__name__)


class Platform(str, Enum):
    YOUTUBE_SHORTS = "youtube_shorts"
    TIKTOK = "tiktok"
    INSTAGRAM_REELS = "instagram_reels"
    X = "x"


# Safe-zone bounds for 1080x1920 canvas: (x, y, w, h) of safe central area
SAFE_ZONES: dict[Platform, tuple[int, int, int, int]] = {
    # YouTube Shorts: Reserve right rail (x > 920, y 800-1600) and bottom bar (y > 1560)
    Platform.YOUTUBE_SHORTS: (80, 160, 840, 1380),
    # TikTok: Reserve right rail (x > 880, y 700-1650) and bottom caption/sound (y > 1520)
    Platform.TIKTOK: (60, 180, 800, 1320),
    # Instagram Reels: Reserve right rail (x > 940, y 900-1680) and bottom audio pill (y > 1540)
    Platform.INSTAGRAM_REELS: (60, 160, 840, 1360),
    # X: Cleanest player, only minor top chrome (y < 120) and bottom timeline bar (y > 1650)
    Platform.X: (60, 120, 960, 1500),
}

# Character constraints per platform
CHAR_LIMITS: dict[Platform, int] = {
    Platform.YOUTUBE_SHORTS: 100,  # Title limit for Shorts
    Platform.TIKTOK: 2200,         # Description limit
    Platform.INSTAGRAM_REELS: 2200, # Caption limit
    Platform.X: 280,               # Standard tweet character limit
}

WEB_INTENTS: dict[Platform, str] = {
    Platform.YOUTUBE_SHORTS: "https://studio.youtube.com",
    Platform.TIKTOK: "https://www.tiktok.com/upload",
    Platform.INSTAGRAM_REELS: "https://www.instagram.com/",
    Platform.X: "https://x.com/compose/post",
}


@dataclass
class PlatformPostMetadata:
    platform: Platform
    title: str
    caption: str
    hashtags: list[str]
    formatted_text: str
    web_intent_url: str
    char_count: int
    char_limit: int
    is_char_valid: bool
    safe_zone: tuple[int, int, int, int]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform.value,
            "title": self.title,
            "caption": self.caption,
            "hashtags": self.hashtags,
            "formatted_text": self.formatted_text,
            "web_intent_url": self.web_intent_url,
            "char_count": self.char_count,
            "char_limit": self.char_limit,
            "is_char_valid": self.is_char_valid,
            "safe_zone": list(self.safe_zone),
            "warnings": self.warnings,
        }


def get_platform_enum(platform: Platform | str) -> Platform:
    """Normalize string or enum into Platform enum."""
    if isinstance(platform, Platform):
        return platform
    raw = platform.lower().strip().replace("-", "_").replace(" ", "_")
    if raw in ("youtube", "shorts", "yt", "youtube_shorts"):
        return Platform.YOUTUBE_SHORTS
    elif raw in ("tiktok", "tt"):
        return Platform.TIKTOK
    elif raw in ("instagram", "insta", "reels", "ig", "instagram_reels"):
        return Platform.INSTAGRAM_REELS
    elif raw in ("x", "twitter"):
        return Platform.X
    else:
        raise ValueError(f"Unsupported platform: {platform}")


def format_platform_metadata(
    meta: Meta | dict[str, Any],
    platform: Platform | str,
) -> PlatformPostMetadata:
    """Format and validate title, caption, hashtags, and web intent for a specific platform."""
    plat = get_platform_enum(platform)
    limit = CHAR_LIMITS[plat]
    warnings: list[str] = []

    # Extract raw fields
    if isinstance(meta, Meta):
        title = meta.title or ""
        hook = meta.hook or ""
        caption = meta.caption or title
        raw_tags = meta.hashtags or []
    else:
        title = meta.get("title", "")
        hook = meta.get("hook", "")
        caption = meta.get("caption", title)
        raw_tags = meta.get("hashtags", [])

    # Clean hashtags
    clean_tags = []
    for t in raw_tags:
        t_str = t.strip()
        if not t_str.startswith("#"):
            t_str = f"#{t_str}"
        if t_str not in clean_tags:
            clean_tags.append(t_str)

    tag_str = " ".join(clean_tags)

    if plat == Platform.YOUTUBE_SHORTS:
        # Title must be <= 100 chars, ideally containing #Shorts
        if "#Shorts" not in tag_str and "#shorts" not in tag_str:
            clean_tags.insert(0, "#Shorts")
            tag_str = " ".join(clean_tags)

        # Truncate title cleanly if needed
        full_title = f"{title} {clean_tags[0]}".strip()
        if len(full_title) > limit:
            full_title = full_title[:limit - 3].rstrip() + "..."
            warnings.append(f"Title truncated to {limit} chars for YouTube Shorts")
        formatted = f"{full_title}\n\n{caption}\n\n{tag_str}".strip()
        web_intent = WEB_INTENTS[plat]

    elif plat == Platform.X:
        # X tweet limit is strictly 280 characters
        # Structure: Hook/Title + link placeholder or core summary + top 2-3 hashtags
        short_tags = " ".join(clean_tags[:3])
        full_x = f"{title}\n\n{short_tags}".strip()
        if len(full_x) > limit:
            allowed_title_len = limit - len(short_tags) - 5
            trimmed_title = title[:allowed_title_len].rstrip() + "..."
            full_x = f"{trimmed_title}\n\n{short_tags}".strip()
            warnings.append(f"Tweet text clamped to fit within X 280-character limit")

        formatted = full_x
        # X web intent with pre-filled text
        encoded_text = urllib.parse.quote(formatted)
        web_intent = f"https://x.com/compose/post?text={encoded_text}"

    elif plat == Platform.TIKTOK:
        # TikTok emphasizes hook in first 2 lines and viral hashtags
        formatted = f"{title}\n\n{hook}\n\n{tag_str}".strip()
        if len(formatted) > limit:
            formatted = formatted[:limit - 3].rstrip() + "..."
            warnings.append(f"Description clamped to fit TikTok {limit}-char limit")
        web_intent = WEB_INTENTS[plat]

    else:  # Instagram Reels
        # Instagram allows up to 2200 chars and up to 30 hashtags
        formatted = f"{title}\n.\n{caption}\n.\n{tag_str}".strip()
        if len(formatted) > limit:
            formatted = formatted[:limit - 3].rstrip() + "..."
            warnings.append(f"Caption clamped to fit Instagram {limit}-char limit")
        web_intent = WEB_INTENTS[plat]

    char_count = len(formatted if plat == Platform.X else title)
    is_char_valid = char_count <= limit

    return PlatformPostMetadata(
        platform=plat,
        title=title,
        caption=caption,
        hashtags=clean_tags,
        formatted_text=formatted,
        web_intent_url=web_intent,
        char_count=char_count,
        char_limit=limit,
        is_char_valid=is_char_valid,
        safe_zone=SAFE_ZONES[plat],
        warnings=warnings,
    )


def validate_platform_safe_zone(
    element_rect: tuple[int, int, int, int],
    platform: Platform | str,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> tuple[bool, list[str]]:
    """Verify that an overlay element (e.g. caption, hook banner) sits safely within platform bounds.

    Returns (is_safe, list_of_violations).
    """
    plat = get_platform_enum(platform)
    safe_x, safe_y, safe_w, safe_h = SAFE_ZONES[plat]
    safe_x2 = safe_x + safe_w
    safe_y2 = safe_y + safe_h

    el_x, el_y, el_w, el_h = element_rect
    el_x2 = el_x + el_w
    el_y2 = el_y + el_h

    violations = []

    if el_x < safe_x:
        violations.append(f"Element extends too far left (x={el_x} < safe_min={safe_x})")
    if el_x2 > safe_x2:
        violations.append(f"Element extends into right-side action rail (x2={el_x2} > safe_max={safe_x2})")
    if el_y < safe_y:
        violations.append(f"Element extends into top header chrome (y={el_y} < safe_min={safe_y})")
    if el_y2 > safe_y2:
        violations.append(f"Element extends into bottom UI chrome/audio pill (y2={el_y2} > safe_max={safe_y2})")

    return (len(violations) == 0, violations)


def create_quick_post_pack(
    clip_path: Path | str,
    meta: Meta | dict[str, Any],
    out_dir: Path | str,
) -> dict[str, Any]:
    """Generate a self-contained 1-click Quick Post Pack for all 4 platforms."""
    clip_p = Path(clip_path).resolve()
    out_p = Path(out_dir).resolve()
    out_p.mkdir(parents=True, exist_ok=True)

    pack_data: dict[str, Any] = {
        "clip_name": clip_p.name,
        "clip_path": str(clip_p),
        "platforms": {},
    }

    for plat in [Platform.YOUTUBE_SHORTS, Platform.TIKTOK, Platform.INSTAGRAM_REELS, Platform.X]:
        plat_meta = format_platform_metadata(meta, plat)
        pack_data["platforms"][plat.value] = plat_meta.to_dict()

        # Save copy-paste text file per platform
        txt_path = out_p / f"{clip_p.stem}_{plat.value}_caption.txt"
        txt_path.write_text(plat_meta.formatted_text, encoding="utf-8")

    # Save aggregated manifest
    manifest_p = out_p / f"{clip_p.stem}_quick_post_pack.json"
    manifest_p.write_text(json.dumps(pack_data, indent=2), encoding="utf-8")

    return pack_data
