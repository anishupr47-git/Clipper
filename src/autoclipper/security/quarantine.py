"""Media upload quarantine, disk floor, streaming byte cap, magic-byte check, and CDR transcode (F3, R4, R5)."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from autoclipper.security import proc
from autoclipper.security.paths import PathSecurityError, safe_join

logger = logging.getLogger(__name__)

_UPLOAD_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_ALLOWED_VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".m4v"})
_ALLOWED_CTA_VIDEO_EXTS = frozenset({".mp4", ".mov", ".webm", ".mkv"})
_ALLOWED_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_ALLOWED_VIDEO_CODECS = frozenset({"h264", "hevc", "vp9", "av1"})
_ALLOWED_AUDIO_CODECS = frozenset({"aac", "opus", "mp3"})
_MAX_VIDEO_WIDTH = 7680
_MAX_VIDEO_HEIGHT = 4320
_MAX_IMAGE_PIXELS = 40_000_000
_STREAM_CHUNK_BYTES = 1 << 20  # 1 MiB


def validate_upload_filename(
    filename: str,
    allowed_exts: frozenset[str] = _ALLOWED_VIDEO_EXTS,
) -> str:
    """Strip to basename and validate against strict allowlist and path-safety rules (F1/F2)."""
    raw = (filename or "").strip()
    if not raw or ".." in raw or "/" in raw or "\\" in raw:
        raise HTTPException(400, "Invalid upload filename")
    base = Path(raw).name
    if not _UPLOAD_FILENAME_RE.fullmatch(base):
        raise HTTPException(400, "Invalid upload filename")
    ext = Path(base).suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(415, "Unsupported Media Type")
    try:
        # Enforce Windows reserved names, ADS, and trailing dot/space checks
        safe_join(Path("."), base)
    except PathSecurityError:
        raise HTTPException(400, "Invalid upload filename")
    return base


def check_disk_floor(work_root: Path, min_free_gb: float, incoming_bytes: int = 0) -> None:
    """Reject with 507 Insufficient Storage if free space would fall below min_free_gb (R4)."""
    work_root.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(work_root)
    remaining_gb = (usage.free - max(0, incoming_bytes)) / (1024**3)
    if remaining_gb < min_free_gb:
        raise HTTPException(507, "Insufficient Storage")


async def stream_upload_to_quarantine(
    upload: UploadFile,
    quarantine_dir: Path,
    max_bytes: int,
    ext: str = ".mp4",
) -> Path:
    """Stream multipart upload in chunks with running byte counter; abort with 413 on overflow (R5)."""
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    raw_path = safe_join(quarantine_dir, f"raw_{uuid.uuid4().hex}{ext}")
    total = 0
    try:
        with open(raw_path, "wb") as f_out:
            while True:
                chunk = await upload.read(_STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(413, "Payload Too Large")
                f_out.write(chunk)
    except HTTPException:
        raw_path.unlink(missing_ok=True)
        raise
    except Exception:
        raw_path.unlink(missing_ok=True)
        raise
    return raw_path


def verify_magic_bytes(file_path: Path) -> None:
    """Verify first 12 bytes match MP4/MOV ('ftyp') or MKV/WebM EBML header before any subprocess (F3)."""
    with open(file_path, "rb") as f:
        head = f.read(12)

    is_mp4_mov = len(head) >= 8 and head[4:8] == b"ftyp"
    is_mkv_webm = len(head) >= 4 and head[0:4] == b"\x1a\x45\xdf\xa3"
    if not (is_mp4_mov or is_mkv_webm):
        file_path.unlink(missing_ok=True)
        logger.warning("quarantine_rejected: reason=bad_magic_bytes file=%s", file_path.name)
        raise HTTPException(415, "Unsupported Media Type")


def verify_image_magic_bytes(file_path: Path) -> str:
    """Verify magic bytes match PNG, JPEG, or WebP before decoding with Pillow (H2)."""
    with open(file_path, "rb") as f:
        head = f.read(12)

    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(head) >= 12 and head[0:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"

    file_path.unlink(missing_ok=True)
    logger.warning("quarantine_rejected: reason=bad_image_magic_bytes file=%s", file_path.name)
    raise HTTPException(415, "Unsupported Media Type")


def disarm_image_quarantine(raw_path: Path, dest_dir: Path) -> Path:
    """Verify image with Pillow, copy clean pixel buffer stripping EXIF/text chunks, and save to UUID PNG (H2)."""
    from PIL import Image

    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp_out = safe_join(dest_dir, f"tmp_{uuid.uuid4().hex}.png")
    final_dest = safe_join(dest_dir, f"{uuid.uuid4().hex}.png")
    prev_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = _MAX_IMAGE_PIXELS
    try:
        try:
            with Image.open(raw_path) as probe_img:
                probe_img.verify()
            with Image.open(raw_path) as img:
                rgba = img.convert("RGBA")
                clean = Image.frombytes("RGBA", rgba.size, rgba.tobytes())
                clean.save(tmp_out, format="PNG")
        except Exception as exc:
            logger.warning("quarantine_rejected: reason=image_disarm_failed err=%s", type(exc).__name__)
            raise HTTPException(422, "Image validation failed") from exc

        os.replace(tmp_out, final_dest)
        return final_dest
    except HTTPException:
        tmp_out.unlink(missing_ok=True)
        raise
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels
        raw_path.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)


def probe_and_cdr_quarantine(
    raw_path: Path,
    quarantine_dir: Path,
    job_dir: Path,
    max_duration_s: float,
) -> Path:
    """Validate media streams via ffprobe and disarm via FFmpeg CDR transcode (F3)."""
    ffprobe_bin = str(proc.resolve_binary("ffprobe") or "ffprobe")
    ffmpeg_bin = str(proc.resolve_binary("ffmpeg") or "ffmpeg")

    job_dir.mkdir(parents=True, exist_ok=True)
    cdr_tmp = safe_join(quarantine_dir, f"cdr_{uuid.uuid4().hex}.mp4")
    final_dest = safe_join(job_dir, f"{uuid.uuid4().hex}.mp4")

    try:
        # 1. ffprobe validation (SB1 sandboxed)
        try:
            probe_res = proc.launch_sandboxed(
                [
                    ffprobe_bin,
                    "-v", "error",
                    "-protocol_whitelist", "file",
                    "-print_format", "json",
                    "-show_streams",
                    "-show_format",
                    str(raw_path),
                ],
                quarantine_dir,
                timeout=60,
                read_paths=[raw_path.parent],
            )
        except Exception as exc:
            logger.warning("quarantine_rejected: reason=ffprobe_exec_error err=%s", type(exc).__name__)
            raise HTTPException(422, "Media validation failed") from exc

        if probe_res.returncode != 0:
            logger.warning("quarantine_rejected: reason=ffprobe_nonzero exit=%d", probe_res.returncode)
            raise HTTPException(422, "Media validation failed")

        try:
            meta = json.loads(probe_res.stdout or "{}")
            streams = meta.get("streams") or []
            fmt = meta.get("format") or {}
            duration = float(fmt.get("duration") or 0.0)
        except (ValueError, TypeError) as exc:
            logger.warning("quarantine_rejected: reason=ffprobe_bad_json")
            raise HTTPException(422, "Media validation failed") from exc

        video_streams = [s for s in streams if s.get("codec_type") == "video"]
        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
        other_streams = [s for s in streams if s.get("codec_type") not in ("video", "audio")]

        if len(video_streams) != 1 or len(audio_streams) > 2 or other_streams:
            logger.warning(
                "quarantine_rejected: reason=stream_caps v=%d a=%d other=%d",
                len(video_streams),
                len(audio_streams),
                len(other_streams),
            )
            raise HTTPException(422, "Media validation failed")

        v0 = video_streams[0]
        v_codec = str(v0.get("codec_name") or "").lower()
        width = int(v0.get("width") or 0)
        height = int(v0.get("height") or 0)
        if (
            v_codec not in _ALLOWED_VIDEO_CODECS
            or width <= 0
            or height <= 0
            or width > _MAX_VIDEO_WIDTH
            or height > _MAX_VIDEO_HEIGHT
        ):
            logger.warning("quarantine_rejected: reason=video_stream_policy codec=%s w=%d h=%d", v_codec, width, height)
            raise HTTPException(422, "Media validation failed")

        for a_s in audio_streams:
            a_codec = str(a_s.get("codec_name") or "").lower()
            if a_codec not in _ALLOWED_AUDIO_CODECS:
                logger.warning("quarantine_rejected: reason=audio_codec_policy codec=%s", a_codec)
                raise HTTPException(422, "Media validation failed")

        if duration <= 0.0 or duration > max_duration_s:
            logger.warning("quarantine_rejected: reason=duration_policy duration=%.2f max=%.2f", duration, max_duration_s)
            raise HTTPException(422, "Media validation failed")

        # 2. CDR transcode into fresh UUID-named file (SB1 sandboxed)
        try:
            cdr_res = proc.launch_sandboxed(
                [
                    ffmpeg_bin,
                    "-nostdin",
                    "-y",
                    "-v", "error",
                    "-protocol_whitelist", "file",
                    "-i", str(raw_path),
                    "-map", "0:v:0",
                    "-map", "0:a:0?",
                    "-map_metadata", "-1",
                    "-map_chapters", "-1",
                    "-sn",
                    "-dn",
                    "-c:v", "libx264",
                    "-preset", "fast",
                    "-c:a", "aac",
                    str(cdr_tmp),
                ],
                quarantine_dir,
                timeout=300,
                read_paths=[raw_path.parent],
            )
        except Exception as exc:
            logger.warning("quarantine_rejected: reason=cdr_exec_error err=%s", type(exc).__name__)
            raise HTTPException(422, "Media sanitization failed") from exc

        if cdr_res.returncode != 0 or not cdr_tmp.is_file():
            logger.warning("quarantine_rejected: reason=cdr_nonzero exit=%d", cdr_res.returncode)
            raise HTTPException(422, "Media sanitization failed")

        os.replace(cdr_tmp, final_dest)
        return final_dest
    except HTTPException:
        cdr_tmp.unlink(missing_ok=True)
        raise
    finally:
        raw_path.unlink(missing_ok=True)
        cdr_tmp.unlink(missing_ok=True)
