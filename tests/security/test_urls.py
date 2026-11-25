"""Negative & invariant tests for URL validation, short-link resolution, and yt-dlp lockdown (V1-V9, P4)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from autoclipper.platforms import PlatformType, detect_platform
from autoclipper.security.url_validator import (
    MediaURLValidationError,
    build_hardened_ytdlp_opts,
    resolve_short_link,
    validate_media_url,
)

BAD_URLS_FILE = Path(__file__).parent / "data" / "bad_urls.txt"


def _load_bad_urls() -> list[str]:
    lines: list[str] = []
    for raw in BAD_URLS_FILE.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if s and not s.startswith("#"):
            lines.append(s)
    return lines


@pytest.mark.parametrize("bad_url", _load_bad_urls())
def test_bad_urls_corpus_rejected(bad_url: str):
    """V9: Every malicious link in bad_urls.txt must be rejected."""
    with pytest.raises((ValueError, MediaURLValidationError)):
        validate_media_url(bad_url)

    plat = detect_platform(bad_url)
    assert plat.platform == PlatformType.UNSUPPORTED


def test_oversized_url_and_newline_rejected():
    """V1: Reject URLs exceeding 2048 chars or containing newlines/tabs."""
    long_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&pad=" + ("a" * 2048)
    with pytest.raises(MediaURLValidationError):
        validate_media_url(long_url)

    with pytest.raises(MediaURLValidationError):
        validate_media_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ\n--exec calc")


def test_canonical_url_rebuilt_and_tracking_stripped():
    """V4 & V8: Tracking params dropped and raw user input never reused downstream."""
    raw = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=tracking123&list=PLevil&utm_source=x&t=42s"
    res = validate_media_url(raw)
    assert res.canonical_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert res.video_id == "dQw4w9WgXcQ"
    assert "si=" not in res.canonical_url
    assert "list=" not in res.canonical_url

    tw = validate_media_url("https://www.twitch.tv/videos/214589123?t=01h02m03s&utm_campaign=spam")
    assert tw.canonical_url == "https://www.twitch.tv/videos/214589123"
    assert tw.video_id == "twitch_214589123"


def test_short_link_redirect_chain_security():
    """V5: Short links re-check V1/V2 per hop, cap at 3 hops, reject unknown shorteners."""
    with pytest.raises(MediaURLValidationError):
        resolve_short_link("https://tinyurl.com/evil123")

    # Redirect loop or >3 hops fails closed
    with patch("autoclipper.security.url_validator._head_redirect_location") as mock_head:
        mock_head.return_value = "https://bit.ly/hop2"
        with pytest.raises(MediaURLValidationError, match="hop"):
            resolve_short_link("https://bit.ly/hop1", max_hops=3)

    # Redirect targeting internal IP / disallowed host fails closed on hop re-check
    with patch("autoclipper.security.url_validator._head_redirect_location") as mock_head:
        mock_head.return_value = "https://127.0.0.1/watch?v=dQw4w9WgXcQ"
        with pytest.raises(MediaURLValidationError):
            resolve_short_link("https://bit.ly/ssrf")

    # Valid redirect to YouTube passes and canonicalizes
    with patch("autoclipper.security.url_validator._head_redirect_location") as mock_head:
        mock_head.side_effect = ["https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=track", None]
        res = resolve_short_link("https://bit.ly/validclip")
        assert res.canonical_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_ytdlp_hardened_options_and_cli_flags():
    """V6 & P4: yt-dlp locks down config, plugins, playlists, extractors, and downloaders."""
    opts, argv = build_hardened_ytdlp_opts("https://www.youtube.com/watch?v=dQw4w9WgXcQ", output_template="/tmp/out.mp4")
    assert opts["ignoreconfig"] is True
    assert opts["noplaylist"] is True
    assert opts["restrictfilenames"] is True
    assert "--ignore-config" in argv
    assert "--no-playlist" in argv
    assert "--restrict-filenames" in argv
    assert "--no-exec" in argv
    assert "--no-plugin-dirs" in argv
    assert "--downloader" in argv
    assert "dash,m3u8:native" in argv
    # Generic extractor explicitly excluded
    idx = argv.index("--use-extractors")
    assert "-generic" in argv[idx + 1]
    # Canonical URL separated by --
    assert argv[-2] == "--"
    assert argv[-1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
