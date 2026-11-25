"""Ingest module for AutoClipper.

Handles YouTube downloads via yt-dlp, local file ingestion,
rights allowlist enforcement against sources.yaml, and engagement heatmap extraction.
Governed by PLAN.md §6.3, MODULES.md §2.7, and FIX.md C7.
"""

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Tuple

import cv2
import yaml
from pydantic import BaseModel

from autoclipper.config import Config
from autoclipper.housekeeping import ensure_free
from autoclipper.platforms import (
    PlatformType,
    detect_platform,
    parse_platform_error,
)
from autoclipper.safety import (
    CircuitBreaker,
    TokenBucket,
    is_bot_block,
    local_video_id,
    validate_url,
    validate_video_id,
)
from autoclipper.security.paths import safe_join
from autoclipper.subtitles import fetch_subtitles_from_info

logger = logging.getLogger(__name__)

# Rate limiter: 1 request every 3 seconds (capacity 2)
_token_bucket = TokenBucket(rate_per_s=0.333, capacity=2)
# Circuit breaker: trips after 3 bot challenges, 30m cooldown
_circuit_breaker = CircuitBreaker(threshold=3, cooldown_s=1800.0)


def reset_rate_limiter() -> None:
    """Reset module-level rate limiter and circuit breaker state."""
    global _token_bucket, _circuit_breaker
    _token_bucket = TokenBucket(rate_per_s=0.333, capacity=2)
    _circuit_breaker = CircuitBreaker(threshold=3, cooldown_s=1800.0)


class Ingested(BaseModel):
    """Result of video ingestion."""

    video_id: str
    source_path: Path
    info: dict[str, Any]
    heatmap: list[dict[str, Any]] | None
    duration: float
    channel_id: str | None = None
    channel_title: str | None = None
    source_url: str | None = None
    is_remote: bool = False
    subtitles: list[Any] | None = None


def get_duration(video_path: Path | str) -> float:
    """Extract duration in seconds from video container."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return 0.0
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    cap.release()
    if fps > 0:
        return float(frames / fps)
    return 0.0


def load_sources_allowlist(sources_path: Path) -> Tuple[set[str], set[str]]:
    """Load allowed channel IDs and creator names from sources.yaml."""
    allowed_channels: set[str] = set()
    allowed_names: set[str] = set()

    if not sources_path.is_file():
        return allowed_channels, allowed_names

    try:
        with open(sources_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if isinstance(data, dict) and "sources" in data and isinstance(data["sources"], list):
            for entry in data["sources"]:
                if isinstance(entry, dict):
                    cid = entry.get("channel_id")
                    if cid:
                        allowed_channels.add(str(cid).strip())
                    name = entry.get("name")
                    if name:
                        allowed_names.add(str(name).strip())
    except Exception as exc:
        logger.warning("Error reading sources.yaml: %s", exc)

    return allowed_channels, allowed_names


def ingest(
    url_or_path: str,
    cfg: Config,
    source_name: str | None = None,
    unlisted_ok: bool = False,
    cookies_path: Path | None = None,
) -> Ingested:
    """Ingest a video source from a supported platform URL or a local file."""
    plat_info = detect_platform(url_or_path)

    is_url = url_or_path.startswith("http://") or url_or_path.startswith("https://") or url_or_path.startswith("youtu") or plat_info.platform not in (PlatformType.LOCAL_FILE, PlatformType.UNSUPPORTED)

    if is_url and plat_info.platform != PlatformType.LOCAL_FILE:
        if plat_info.platform in (PlatformType.TWITCH, PlatformType.KICK, PlatformType.RUMBLE, PlatformType.X_TWITTER):
            clean_url = plat_info.canonical_url
            video_id = plat_info.video_id
        else:
            clean_url = validate_url(url_or_path)
            # Extract 11-char ID from validated canonical URL
            extracted_id = clean_url.split("watch?v=")[-1]
            video_id = validate_video_id(extracted_id)

        work_dir = safe_join(cfg.resolved_work_dir, video_id)
        work_dir.mkdir(parents=True, exist_ok=True)
        info_file = safe_join(work_dir, "info.json")

        # Check existing cached download
        existing_sources = list(work_dir.glob("source.*"))
        valid_sources = [s for s in existing_sources if s.suffix in (".mp4", ".mkv", ".webm") and s.stat().st_size > 0]
        if valid_sources and info_file.is_file():
            try:
                with open(info_file, "r", encoding="utf-8") as f:
                    cached_info = json.load(f)
                return Ingested(
                    video_id=video_id,
                    source_path=valid_sources[0],
                    info=cached_info,
                    heatmap=cached_info.get("heatmap"),
                    duration=float(cached_info.get("duration") or get_duration(valid_sources[0])),
                    channel_id=cached_info.get("channel_id"),
                    channel_title=cached_info.get("uploader"),
                    source_url=clean_url,
                    is_remote=False,
                    subtitles=fetch_subtitles_from_info(cached_info),
                )
            except Exception:
                pass

        # X1 Rights Gate: fail closed before any network request if sources.yaml is missing/empty
        sources_path = cfg.app_home / "sources.yaml"
        allowed_channels, _ = load_sources_allowlist(sources_path)
        if not unlisted_ok and (not sources_path.is_file() or not allowed_channels):
            raise PermissionError(
                "sources.yaml is missing or has no approved channels. "
                "Secure creator permission and add to sources.yaml, or pass --unlisted-ok for local testing."
            )

        # Pre-download info extraction
        _circuit_breaker.check()
        _token_bucket.acquire(1)

        import sys
        from contextlib import nullcontext

        from autoclipper.security.proc import run as safe_run
        from autoclipper.security.secrets_store import ephemeral_cookies_file
        from autoclipper.security.url_validator import build_hardened_ytdlp_opts, validate_media_url

        validated_media = validate_media_url(clean_url)
        clean_url = validated_media.canonical_url

        cookies_ctx = (
            ephemeral_cookies_file(cookies_path.read_text(encoding="utf-8", errors="replace"))
            if cookies_path and cookies_path.is_file()
            else nullcontext(None)
        )

        try:
            with cookies_ctx as eph_cookies:
                _, ytdlp_argv = build_hardened_ytdlp_opts(
                    clean_url,
                    output_template=work_dir / "source.%(ext)s",
                    cookies_path=eph_cookies,
                )
                sep = ytdlp_argv.index("--")
                cmd = [
                    sys.executable,
                    "-m",
                    "yt_dlp",
                    *ytdlp_argv[1:sep],
                    "--dump-single-json",
                    "--skip-download",
                    *ytdlp_argv[sep:],
                ]
                proc = safe_run(cmd, timeout=120)
                if proc.returncode != 0:
                    raise RuntimeError(proc.stderr.strip() or f"yt-dlp exited with code {proc.returncode}")
                info = json.loads(proc.stdout)
            _circuit_breaker.record_success()
        except Exception as exc:
            msg = str(exc)
            if is_bot_block(msg):
                _circuit_breaker.record_failure()
            if plat_info.platform != PlatformType.YOUTUBE:
                friendly = parse_platform_error(exc, plat_info.platform)
                logger.error(friendly)
            raise

        channel_id = str(info.get("channel_id") or "")
        channel_title = str(info.get("uploader") or info.get("channel") or "")

        # X1 Rights Gate: enforce channel allowlist
        if channel_id not in allowed_channels:
            if not unlisted_ok:
                raise PermissionError(
                    f"Channel {channel_id} ({channel_title}) is not listed in sources.yaml. "
                    "Secure creator permission and add to sources.yaml, or pass --unlisted-ok for local testing."
                )
        duration = float(info.get("duration") or 0.0)
        logger.info("Proceeding with channel: %s (%s), duration: %.1fs", channel_id, channel_title, duration)

        # Check subtitles
        subs = fetch_subtitles_from_info(info)

        # Lightning Stream Mode: duration > 600s (10 minutes)
        if duration > 600.0:
            logger.info("Long stream detected (%.1fs). Using Lightning Stream Mode.", duration)
            if subs:
                placeholder_source = work_dir / "remote_source.placeholder"
                placeholder_source.write_text(clean_url, encoding="utf-8")
                with open(info_file, "w", encoding="utf-8") as f:
                    json.dump(info, f, indent=2, default=str)
                return Ingested(
                    video_id=video_id,
                    source_path=placeholder_source,
                    info=info,
                    heatmap=info.get("heatmap"),
                    duration=duration,
                    channel_id=channel_id,
                    channel_title=channel_title,
                    source_url=clean_url,
                    is_remote=True,
                    subtitles=subs,
                )
            else:
                logger.info("Subtitles unavailable. Downloading audio-only for Whisper.")
                ensure_free(work_dir, cfg.min_free_gb)
                with cookies_ctx as eph_cookies:
                    _, ytdlp_argv = build_hardened_ytdlp_opts(
                        clean_url,
                        output_template=work_dir / "source.%(ext)s",
                        cookies_path=eph_cookies,
                    )
                    sep = ytdlp_argv.index("--")
                    audio_cmd = [
                        sys.executable,
                        "-m",
                        "yt_dlp",
                        *ytdlp_argv[1:sep],
                        "-f",
                        "bestaudio[ext=m4a]/bestaudio/best",
                        *ytdlp_argv[sep:],
                    ]
                    proc = safe_run(audio_cmd, timeout=600)
                    if proc.returncode != 0:
                        raise RuntimeError(proc.stderr.strip() or f"yt-dlp audio download failed ({proc.returncode})")
                downloaded_sources = [s for s in work_dir.glob("source.*") if s.stat().st_size > 0]
                if not downloaded_sources:
                    raise FileNotFoundError(f"Failed to locate downloaded audio in {work_dir}")
                source_path = downloaded_sources[0]
                with open(info_file, "w", encoding="utf-8") as f:
                    json.dump(info, f, indent=2, default=str)
                return Ingested(
                    video_id=video_id,
                    source_path=source_path,
                    info=info,
                    heatmap=info.get("heatmap"),
                    duration=duration,
                    channel_id=channel_id,
                    channel_title=channel_title,
                    source_url=clean_url,
                    is_remote=True,
                    subtitles=None,
                )

        # Normal download up to 1440p for short clips
        filesize_approx = int(info.get("filesize_approx") or info.get("filesize") or (500 * 1024 * 1024))
        needed_gb = max(cfg.min_free_gb, (filesize_approx * 3) / (1024 ** 3))
        ensure_free(work_dir, needed_gb)

        with cookies_ctx as eph_cookies:
            _, ytdlp_argv = build_hardened_ytdlp_opts(
                clean_url,
                output_template=work_dir / "source.%(ext)s",
                cookies_path=eph_cookies,
            )
            sep = ytdlp_argv.index("--")
            dl_cmd = [
                sys.executable,
                "-m",
                "yt_dlp",
                *ytdlp_argv[1:sep],
                "-f",
                "bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1440]+bestaudio/best[height<=1440]/best",
                "--merge-output-format",
                "mp4",
                *ytdlp_argv[sep:],
            ]
            proc = safe_run(dl_cmd, timeout=1800)
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip() or f"yt-dlp download failed ({proc.returncode})")

        # Locate downloaded source
        downloaded_sources = [s for s in work_dir.glob("source.*") if s.suffix in (".mp4", ".mkv", ".webm") and s.stat().st_size > 0]
        if not downloaded_sources:
            raise FileNotFoundError(f"Failed to locate downloaded video in {work_dir}")
        source_path = downloaded_sources[0]

        # Save metadata info.json
        duration = float(info.get("duration") or get_duration(source_path))
        with open(info_file, "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2, default=str)

        return Ingested(
            video_id=video_id,
            source_path=source_path,
            info=info,
            heatmap=info.get("heatmap"),
            duration=duration,
            channel_id=channel_id,
            channel_title=channel_title,
            source_url=clean_url,
            is_remote=False,
            subtitles=subs,
        )

    else:
        # Local file path
        local_path = Path(url_or_path).resolve()
        if not local_path.is_file():
            raise FileNotFoundError(f"Local file does not exist: {local_path}")

        video_id = local_video_id(local_path)
        sources_path = cfg.app_home / "sources.yaml"
        _, allowed_names = load_sources_allowlist(sources_path)
        if not unlisted_ok:
            if not source_name:
                raise ValueError("Local file requires --source NAME matching an entry in sources.yaml, or --unlisted-ok")
            if source_name not in allowed_names:
                raise PermissionError(f"Source '{source_name}' is not cataloged in sources.yaml")

        work_dir = safe_join(cfg.resolved_work_dir, video_id)
        work_dir.mkdir(parents=True, exist_ok=True)
        dest_source = safe_join(work_dir, f"source{local_path.suffix}")

        if not dest_source.exists():
            try:
                os.link(local_path, dest_source)
            except (OSError, NotImplementedError):
                shutil.copy2(local_path, dest_source)

        duration = get_duration(dest_source)
        info = {
            "id": video_id,
            "title": local_path.stem,
            "duration": duration,
            "uploader": source_name or "Local File",
        }
        with open(work_dir / "info.json", "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2, default=str)

        return Ingested(
            video_id=video_id,
            source_path=dest_source,
            info=info,
            heatmap=None,
            duration=duration,
            channel_id=None,
            channel_title=source_name,
        )
