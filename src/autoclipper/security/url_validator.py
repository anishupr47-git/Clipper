"""Strict media URL validator, redirect resolver, and yt-dlp option lock (SECURITY.md V1-V9, P4)."""
from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel, ConfigDict

from autoclipper.security.http_client import ALLOWED_SHORTENERS, http_client


class MediaURLValidationError(ValueError):
    """Raised when a URL fails scheme, host, IP, homograph, or ID extraction rules."""


class ValidatedMediaURL(BaseModel):
    """Canonical validated media target passed downstream instead of user input (V4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    platform: str
    video_id: str
    canonical_url: str
    content_type: str
    host: str


# Threat V2: Strict dot-boundary allowlist; no substring matching.
_ALLOWED_PLATFORM_DOMAINS: dict[str, str] = {
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "twitch.tv": "twitch",
    "kick.com": "kick",
    "rumble.com": "rumble",
    "x.com": "x_twitter",
    "twitter.com": "x_twitter",
}

_MAX_URL_LENGTH = 2048
_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_DECIMAL_IP_RE = re.compile(r"^\d+$")
_HEX_IP_RE = re.compile(r"^0x[0-9a-f]+$", re.IGNORECASE)
_OCTAL_IP_RE = re.compile(r"^(?:0[0-7]+)(?:\.0?[0-7]+){0,3}$")


def _match_domain(host: str, allowlist: dict[str, str]) -> str | None:
    for domain, platform in allowlist.items():
        if host == domain or host.endswith("." + domain):
            return platform
    return None


def _reject_disallowed_host(host: str) -> None:
    """Reject empty hosts, IP literals (decimal/hex/octal/IPv6), local domains, and IDN/homographs (V3)."""
    if not host:
        raise MediaURLValidationError("Missing hostname in URL")

    if not host.isascii():
        raise MediaURLValidationError(f"Non-ASCII / homograph hostname disallowed: {host!r}")

    if "xn--" in host.split(".") or any(lbl.startswith("xn--") for lbl in host.split(".")):
        raise MediaURLValidationError(f"Punycode/IDN hostname disallowed: {host!r}")

    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal"):
        raise MediaURLValidationError(f"Local/internal hostname disallowed: {host!r}")

    stripped_v6 = host.strip("[]")
    try:
        ipaddress.ip_address(stripped_v6)
        raise MediaURLValidationError(f"IP literal disallowed in URL: {host!r}")
    except ValueError:
        pass

    if _DECIMAL_IP_RE.fullmatch(host) or _HEX_IP_RE.fullmatch(host) or _OCTAL_IP_RE.fullmatch(host):
        raise MediaURLValidationError(f"Encoded IP literal disallowed in URL: {host!r}")


def validate_media_url(url: str) -> ValidatedMediaURL:
    """Validate and canonicalize an untrusted media URL (SECURITY.md V1-V4, V8).

    The raw input string is discarded; only the rebuilt canonical URL is returned.
    """
    if not isinstance(url, str):
        raise MediaURLValidationError("URL must be a string")

    if not url or len(url) > _MAX_URL_LENGTH:
        raise MediaURLValidationError(f"URL length must be 1..{_MAX_URL_LENGTH} characters")

    # Threat V1/P4: Reject control characters, newlines, tabs, spaces, and null bytes.
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in url) or "%00" in url.lower():
        raise MediaURLValidationError("Control characters, whitespace, or null bytes disallowed in URL")

    if url.startswith("-"):
        raise MediaURLValidationError("Option-like string disallowed")

    parsed = urlparse(url)

    # Threat V1: HTTPS only, port 443 only, no userinfo.
    if parsed.scheme.lower() != "https":
        raise MediaURLValidationError(f"Only https:// URLs are allowed (got {parsed.scheme!r})")

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise MediaURLValidationError("Userinfo (@) disallowed in URL")

    if "#" in parsed.netloc:
        raise MediaURLValidationError("Fragment smuggling disallowed in netloc")

    if parsed.port not in (None, 443):
        raise MediaURLValidationError(f"Only port 443 is allowed (got {parsed.port})")

    host = (parsed.hostname or "").lower()
    _reject_disallowed_host(host)

    platform = _match_domain(host, _ALLOWED_PLATFORM_DOMAINS)
    if platform is None:
        raise MediaURLValidationError(f"Hostname {host!r} is not on the media allowlist")

    path = parsed.path or ""

    if platform == "youtube":
        vid: str | None = None
        if host == "youtu.be":
            seg = path.strip("/").split("/")[0]
            if seg:
                vid = seg
        elif path == "/watch":
            qs = parse_qs(parsed.query)
            vals = qs.get("v")
            if vals:
                vid = vals[0]
        elif path.startswith("/shorts/") or path.startswith("/live/") or path.startswith("/embed/"):
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2:
                vid = parts[1]

        if not vid or not _YT_ID_RE.fullmatch(vid):
            raise MediaURLValidationError("Could not extract valid 11-character YouTube video ID")

        ctype = "clip" if path.startswith("/shorts/") else "vod"
        return ValidatedMediaURL(
            platform="youtube",
            video_id=vid,
            canonical_url=f"https://www.youtube.com/watch?v={vid}",
            content_type=ctype,
            host=host,
        )

    if platform == "twitch":
        clip_m = re.fullmatch(r"/(?:[^/]+/clip/)?([A-Za-z0-9_-]{3,80})", path)
        if host == "clips.twitch.tv" and clip_m:
            cid = clip_m.group(1)
            return ValidatedMediaURL(
                platform="twitch",
                video_id=f"twitch_clip_{cid}",
                canonical_url=f"https://clips.twitch.tv/{cid}",
                content_type="clip",
                host=host,
            )
        clip_path_m = re.fullmatch(r"/[A-Za-z0-9_]+/clip/([A-Za-z0-9_-]{3,80})", path)
        if clip_path_m:
            cid = clip_path_m.group(1)
            return ValidatedMediaURL(
                platform="twitch",
                video_id=f"twitch_clip_{cid}",
                canonical_url=f"https://clips.twitch.tv/{cid}",
                content_type="clip",
                host=host,
            )
        vod_m = re.fullmatch(r"/videos/(\d{5,20})", path)
        if vod_m:
            vid = vod_m.group(1)
            return ValidatedMediaURL(
                platform="twitch",
                video_id=f"twitch_{vid}",
                canonical_url=f"https://www.twitch.tv/videos/{vid}",
                content_type="vod",
                host=host,
            )
        raise MediaURLValidationError("Could not extract valid Twitch VOD or Clip ID")

    if platform == "kick":
        kick_m = re.fullmatch(r"/(?:[^/]+/)?(?:video|videos|clips)/([a-fA-F0-9-]{8,64})", path)
        if kick_m:
            kid = kick_m.group(1)
            clean_kid = re.sub(r"[^a-fA-F0-9-]", "", kid)[:12]
            return ValidatedMediaURL(
                platform="kick",
                video_id=f"kick_{clean_kid}",
                canonical_url=f"https://kick.com/video/{kid}",
                content_type="vod",
                host=host,
            )
        raise MediaURLValidationError("Could not extract valid Kick video ID")

    if platform == "rumble":
        rumble_m = re.fullmatch(r"/(v[a-zA-Z0-9]{4,16})(?:-[a-zA-Z0-9_-]+)?\.html", path)
        if rumble_m:
            rid = rumble_m.group(1)
            return ValidatedMediaURL(
                platform="rumble",
                video_id=f"rumble_{rid[:16]}",
                canonical_url=f"https://rumble.com/{rid}.html",
                content_type="video",
                host=host,
            )
        raise MediaURLValidationError("Could not extract valid Rumble video ID")

    if platform == "x_twitter":
        x_m = re.fullmatch(r"/(?:[^/]+/)?status/(\d{5,25})", path)
        if x_m:
            xid = x_m.group(1)
            return ValidatedMediaURL(
                platform="x_twitter",
                video_id=f"x_{xid}",
                canonical_url=f"https://x.com/i/status/{xid}",
                content_type="video",
                host=host,
            )
        raise MediaURLValidationError("Could not extract valid X/Twitter status ID")

    raise MediaURLValidationError(f"Unsupported platform {platform}")


def _head_redirect_location(url: str) -> str | None:
    """Issue a single non-redirecting HEAD request via http_client and return Location if 3xx."""
    status, headers, _ = http_client.request(
        "HEAD",
        url,
        max_bytes=64 * 1024,
        max_redirects=0,
        extra_allowed_hosts=ALLOWED_SHORTENERS,
    )
    if 300 <= status < 400:
        for k, v in headers.items():
            if k.lower() == "location":
                return v
    return None


def resolve_short_link(
    url: str,
    *,
    max_hops: int = 3,
    head_fn: Callable[[str], str | None] | None = None,
) -> ValidatedMediaURL:
    """Resolve an allowlisted short link with per-hop V1/V2 validation and hop cap <= 3 (V5)."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or parsed.port not in (None, 443) or parsed.username or parsed.password:
        raise MediaURLValidationError("Short link failed V1 scheme/port/userinfo check")
    _reject_disallowed_host(host)
    if not any(host == d or host.endswith("." + d) for d in ALLOWED_SHORTENERS):
        raise MediaURLValidationError(f"Shortener host {host!r} is not allowlisted")

    probe = head_fn or _head_redirect_location
    current = url
    for _ in range(max_hops):
        loc = probe(current)
        if not loc:
            break
        # Validate every intermediate redirect location before following
        loc_parsed = urlparse(loc)
        loc_host = (loc_parsed.hostname or "").lower()
        if loc_parsed.scheme.lower() != "https" or loc_parsed.port not in (None, 443) or "@" in loc_parsed.netloc:
            raise MediaURLValidationError(f"Redirect target failed V1 check: {loc!r}")
        _reject_disallowed_host(loc_host)
        if any(loc_host == d or loc_host.endswith("." + d) for d in ALLOWED_SHORTENERS):
            current = loc
            continue
        return validate_media_url(loc)
    else:
        raise MediaURLValidationError(f"Short link exceeded maximum redirect hops ({max_hops})")

    return validate_media_url(current)


def build_hardened_ytdlp_opts(
    canonical_url: str,
    *,
    output_template: str | Path,
    cookies_path: Path | None = None,
    allowed_extractors: str = "youtube,twitch,kick,rumble,twitter,-generic",
) -> tuple[dict[str, Any], list[str]]:
    """Construct locked-down yt-dlp library options and CLI argv (SECURITY.md V6, P4).

    Verified flags against `yt-dlp --help`:
    `--ignore-config`, `--no-playlist`, `--restrict-filenames`,
    `--downloader dash,m3u8:native`, `--no-exec`, `--no-plugin-dirs`,
    `--use-extractors ...,-generic`.
    """
    validated = validate_media_url(canonical_url)

    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "ignoreconfig": True,
        "noplaylist": True,
        "restrictfilenames": True,
        "outtmpl": str(output_template),
        "external_downloader": {"dash": "native", "m3u8": "native"},
        "allowed_extractors": [x.strip() for x in allowed_extractors.split(",") if x.strip()],
    }
    if cookies_path is not None:
        opts["cookiefile"] = str(cookies_path)

    argv: list[str] = [
        "yt-dlp",
        "--ignore-config",
        "--no-playlist",
        "--restrict-filenames",
        "--no-exec",
        "--no-plugin-dirs",
        "--downloader",
        "dash,m3u8:native",
        "--use-extractors",
        allowed_extractors,
        "-o",
        str(output_template),
    ]
    if cookies_path is not None:
        argv.extend(["--cookies", str(cookies_path)])
    argv.extend(["--", validated.canonical_url])

    return opts, argv
