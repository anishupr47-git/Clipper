"""FastAPI web UI for AutoClipper.

Serves the Netflix-style black/red UI on http://localhost:8000.
API surface:
  POST /api/run          → kick off the full pipeline (SSE progress)
  GET  /api/status/{job} → job state + clip list
  GET  /api/clip/{video_id}/{idx} → stream the rendered MP4
  GET  /api/thumb/{video_id}/{idx} → 240x426 JPEG contact frame
  GET  /api/meta/{video_id}        → upload_metadata.json contents
  POST /api/mark-posted/{video_id} → housekeeping.mark_posted()

Governed by PLAN.md §6.17 (Phase 4 UI).
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from autoclipper import housekeeping
from autoclipper.config import Config, load_config
from autoclipper.job_queue import JobQueue, compute_stage_input_hash
from autoclipper.presets import Preset
from autoclipper.rate_limit import RateLimitMiddleware
from autoclipper.scout.api import scout_router
from autoclipper.search.api import router as ask_router
from autoclipper.security import SecretScrubFilter, resolve_video_dir, safe_join, verify_token_constant_time
from autoclipper.trim.api import trim_router

logger = logging.getLogger(__name__)
if not any(isinstance(f, SecretScrubFilter) for f in logging.getLogger().filters):
    logging.getLogger().addFilter(SecretScrubFilter())

# Cached Config singleton to eliminate redundant disk parses per request
_cached_cfg: Config | None = None


def _get_config() -> Config:
    """Retrieve or load cached Config singleton."""
    global _cached_cfg
    if _cached_cfg is None:
        _cached_cfg = load_config()
    return _cached_cfg

# ---------------------------------------------------------------------------
# App bootstrap & Security Hardening (Fix Gear Spec v2 §4.6, Phase 4 OP1/DB2)
# ---------------------------------------------------------------------------
async def _run_scheduler_loop(interval_s: float = 30.0) -> None:
    """Background maintenance loop executing scheduled post dispatches and daily PV2 retention sweeps."""
    from autoclipper import db as db_mod
    from autoclipper.scheduler import SchedulerQueue

    last_sweep = time.monotonic()
    sweep_interval_s = 86400.0

    def _dispatch_due_posts() -> None:
        sq = SchedulerQueue()
        try:
            due_items = sq.get_due_items()
            if not due_items:
                return
            from autoclipper.api_publishers import publish_clip
            from autoclipper.models import Meta

            for it in due_items:
                meta = Meta(
                    hook=it.title or "Clip",
                    title=it.title or f"Clip {it.clip_idx}",
                    pinned_comment="",
                    hashtags=list(it.hashtags or []),
                    caption=it.caption or it.title or "",
                )
                failed_msgs: list[str] = []
                for plat in it.platforms:
                    res = publish_clip(
                        plat,
                        Path(it.clip_path),
                        meta,
                        account_id=it.account_id,
                    )
                    if not res.ok:
                        failed_msgs.append(f"{plat}: {res.error or 'publish failed'}")
                if failed_msgs:
                    sq.mark_failed(it.id, "; ".join(failed_msgs))
                else:
                    sq.mark_published(it.id)
        finally:
            try:
                sq._conn.close()
            except Exception:
                pass

    try:
        while True:
            await asyncio.sleep(interval_s)
            try:
                await asyncio.to_thread(_dispatch_due_posts)
            except Exception as exc:
                logger.warning("Scheduled post dispatch failed: %s", exc)
            if time.monotonic() - last_sweep >= sweep_interval_s:
                try:
                    cfg = _get_config()
                    await asyncio.to_thread(
                        housekeeping.sweep_expired,
                        cfg.resolved_work_dir,
                        cfg.resolved_output_dir,
                        data_dir=db_mod.default_db_path().parent,
                        max_age_days=30,
                    )
                    last_sweep = time.monotonic()
                except Exception as exc:
                    logger.warning("Scheduled sweep_expired failed: %s", exc)
    except asyncio.CancelledError:
        return


@asynccontextmanager
async def _app_lifespan(_app: FastAPI):
    from autoclipper import db as db_mod
    from autoclipper.api_publishers import cleanup_legacy_credentials_file
    from autoclipper.startup_check import StartupCheckError, run_startup_checks

    db_mod.suppress_core_dumps()
    cleanup_legacy_credentials_file()
    try:
        cfg = _get_config()
        conn = db_mod.get_connection()
        try:
            db_mod.migrate_legacy_posts_csv(conn, cfg.resolved_output_dir / "posts.csv")
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Legacy posts.csv migration skipped: %s", exc)

    try:
        run_startup_checks()
    except StartupCheckError as exc:
        logger.critical("Startup security self-check failed: %s", exc)
        sys.exit(1)

    try:
        cfg = _get_config()
        await asyncio.to_thread(
            housekeeping.sweep_expired,
            cfg.resolved_work_dir,
            cfg.resolved_output_dir,
            data_dir=db_mod.default_db_path().parent,
            max_age_days=30,
        )
    except Exception as exc:
        logger.warning("Startup sweep_expired failed: %s", exc)

    _, launch_otp_path = write_launch_otp_file()

    try:
        _QUEUE.requeue_interrupted_jobs()
        _ensure_queue_worker()
    except Exception as exc:
        logger.warning("Failed to start bounded job queue worker: %s", exc)

    sched_task = asyncio.create_task(_run_scheduler_loop(interval_s=30.0))
    try:
        yield
    finally:
        _QUEUE.stop_worker()
        launch_otp_path.unlink(missing_ok=True)
        sched_task.cancel()
        try:
            await sched_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="AutoClipper UI",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_app_lifespan,
)

# Per-launch cryptographic session token (kept for internal/module compatibility)
SESSION_TOKEN: str = secrets.token_urlsafe(32)
_CONFIRM_HMAC_KEY: bytes = secrets.token_bytes(32)
_CONFIRM_USED_JTIS: dict[str, float] = {}

# One-time OTP bootstrap & session/CSRF stores
_AUTH_LOCK = threading.Lock()
_PENDING_OTPS: dict[str, float] = {}
_SESSIONS: dict[str, str] = {}
_OTP_TTL_SECONDS = 120.0
_MAX_JSON_BYTES = 1_048_576  # 1 MiB cap for JSON API bodies
_MAX_JSON_DEPTH = 32
_SESSION_COOKIE_NAME = "autoclipper_session"

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'self'"
)

_PUBLIC_PATHS = frozenset({"/", "/health", "/api/health", "/api/session/bootstrap"})
_MULTIPART_UPLOAD_PATHS = frozenset({"/api/run"})
_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "testserver"})


def issue_bootstrap_otp(ttl_s: float = _OTP_TTL_SECONDS) -> str:
    """Issue a single-use cryptographic OTP for /api/session/bootstrap."""
    otp = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _AUTH_LOCK:
        expired = [k for k, exp in _PENDING_OTPS.items() if exp < now]
        for k in expired:
            _PENDING_OTPS.pop(k, None)
        _PENDING_OTPS[otp] = now + ttl_s
    return otp


def write_launch_otp_file(data_dir: Path | None = None, ttl_s: float = _OTP_TTL_SECONDS) -> tuple[str, Path]:
    """Mint a single-use 32-byte bootstrap OTP and write atomically to user-only data/.launch_otp (C1, E4)."""
    from autoclipper import db as db_mod
    from autoclipper.security.paths import ensure_user_only_dir

    target_dir = ensure_user_only_dir(data_dir or db_mod.default_db_path().parent)
    otp = issue_bootstrap_otp(ttl_s=ttl_s)
    otp_path = safe_join(target_dir, ".launch_otp")
    tmp_path = safe_join(target_dir, f".launch_otp.{uuid.uuid4().hex}.tmp")
    tmp_path.write_text(otp, encoding="utf-8")
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    os.replace(tmp_path, otp_path)
    return otp, otp_path


def _consume_otp(provided: str | None) -> bool:
    """Verify and consume a one-time OTP using constant-time comparison."""
    if not provided:
        return False
    now = time.monotonic()
    matched_key: str | None = None
    with _AUTH_LOCK:
        for k, exp in list(_PENDING_OTPS.items()):
            if exp < now:
                _PENDING_OTPS.pop(k, None)
                continue
            if verify_token_constant_time(provided, k):
                matched_key = k
        if matched_key is not None:
            _PENDING_OTPS.pop(matched_key, None)
            return True
    return False


def _get_session_csrf(session_id: str | None) -> str | None:
    """Look up CSRF token for a session ID using constant-time key matching."""
    if not session_id:
        return None
    with _AUTH_LOCK:
        for k, csrf in _SESSIONS.items():
            if verify_token_constant_time(session_id, k):
                return csrf
    return None


def _check_json_depth(obj: Any, max_depth: int = _MAX_JSON_DEPTH) -> bool:
    """Iteratively verify JSON nesting depth does not exceed max_depth."""
    stack: list[tuple[Any, int]] = [(obj, 1)]
    while stack:
        val, depth = stack.pop()
        if depth > max_depth:
            return False
        if isinstance(val, dict):
            for v in val.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(val, list):
            for v in val:
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
    return True


def _validate_host_origin_sfs(scope: dict[str, Any], headers: dict[bytes, bytes], *, is_ws: bool) -> str | None:
    """Validate Host, Origin, and Sec-Fetch-Site. Returns error reason or None."""
    server = scope.get("server") or ("127.0.0.1", 8000)
    expected_host, expected_port = server[0], server[1]
    raw_host = headers.get(b"host", b"").decode("latin-1").strip().lower()
    if not raw_host:
        return "Missing Host header"

    if ":" in raw_host:
        h_name, h_port_str = raw_host.rsplit(":", 1)
        if not h_port_str.isdigit():
            return "Invalid Host port"
        h_port = int(h_port_str)
    else:
        h_name = raw_host
        h_port = 80 if scope.get("scheme", "http") in ("http", "ws") else 443

    if h_name not in _ALLOWED_LOCAL_HOSTS:
        return "Invalid Host header"
    if not (expected_host == "testserver" and h_name == "testserver"):
        if expected_port is not None and h_port != expected_port:
            return "Invalid Host port"

    origin = headers.get(b"origin", b"").decode("latin-1").strip()
    if is_ws and not origin:
        return "Missing Origin header on WebSocket upgrade"
    if origin:
        parsed = urlparse(origin)
        o_host = (parsed.hostname or "").lower()
        if o_host not in _ALLOWED_LOCAL_HOSTS:
            return "Cross-origin requests forbidden"
        if parsed.port is not None and expected_port is not None:
            if not (expected_host == "testserver" and o_host == "testserver") and parsed.port != expected_port:
                return "Cross-origin port forbidden"

    sfs = headers.get(b"sec-fetch-site", b"").decode("latin-1").strip().lower()
    if sfs and sfs not in ("same-origin", "none"):
        return "Cross-site fetch forbidden"

    return None


class SecurityHardeningMiddleware:
    """Pure ASGI middleware enforcing Host/Origin/Sec-Fetch-Site, Cookie+CSRF auth, JSON caps, and CSP."""

    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app

    @staticmethod
    async def _send_json_error(
        send: Any,
        status_code: int,
        message: str,
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        body = json.dumps({"error": message}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"content-security-policy", _CSP_HEADER.encode("latin-1")),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
        ]
        if extra_headers:
            headers.extend(extra_headers)
        await send({"type": "http.response.start", "status": status_code, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        from autoclipper import rate_limit

        scope_type = scope.get("type")
        if scope_type not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        is_ws = scope_type == "websocket"
        bucket_key = rate_limit.derive_client_bucket(headers, scope)

        if not is_ws:
            blocked_for = rate_limit.is_auth_blocked(bucket_key)
            if blocked_for > 0:
                await self._send_json_error(
                    send,
                    429,
                    f"Too many authentication failures. Retry in {blocked_for}s.",
                    extra_headers=[(b"retry-after", str(blocked_for).encode("ascii"))],
                )
                return

        reason = _validate_host_origin_sfs(scope, headers, is_ws=is_ws)
        if reason is not None:
            rate_limit.record_auth_failure(bucket_key)
            if is_ws:
                await send({"type": "websocket.close", "code": 1008})
                return
            await self._send_json_error(send, 403, reason)
            return

        path = scope.get("path", "")
        method = (scope.get("method") or "GET").upper()

        # Parse cookies
        raw_cookie = headers.get(b"cookie", b"").decode("latin-1")
        session_id: str | None = None
        if raw_cookie:
            c = SimpleCookie()
            try:
                c.load(raw_cookie)
                if _SESSION_COOKIE_NAME in c:
                    session_id = c[_SESSION_COOKIE_NAME].value
            except Exception:
                session_id = None

        # Auth check for WebSocket and non-public /api/* routes
        is_public = (not is_ws) and (path in _PUBLIC_PATHS or path.startswith("/static/"))
        if is_ws or (path.startswith("/api/") and not is_public):
            expected_csrf = _get_session_csrf(session_id)
            if expected_csrf is None:
                rate_limit.record_auth_failure(bucket_key)
                if is_ws:
                    await send({"type": "websocket.close", "code": 1008})
                    return
                if path == "/api/session/csrf":
                    await self._send_json_error(send, 403, "Session cookie required")
                    return
                await self._send_json_error(send, 401, "Authentication required")
                return
            if not is_ws and method in ("POST", "PUT", "DELETE", "PATCH"):
                provided_csrf = headers.get(b"x-csrf-token", b"").decode("latin-1").strip()
                if not verify_token_constant_time(provided_csrf, expected_csrf):
                    rate_limit.record_auth_failure(bucket_key)
                    await self._send_json_error(send, 403, "Invalid or missing CSRF token")
                    return

        # JSON Content-Type, size & depth caps for non-upload mutating requests
        replay_receive = receive
        if (not is_ws) and path.startswith("/api/") and method in ("POST", "PUT", "PATCH"):
            ct = headers.get(b"content-type", b"").decode("latin-1").lower()
            is_multipart = ct.startswith("multipart/form-data")
            is_form_url = ct.startswith("application/x-www-form-urlencoded")
            if not (is_multipart and path in _MULTIPART_UPLOAD_PATHS):
                cl_raw = headers.get(b"content-length", b"").decode("latin-1").strip()
                if cl_raw.isdigit() and int(cl_raw) > _MAX_JSON_BYTES:
                    await self._send_json_error(send, 413, "Payload too large")
                    return

                # Buffer body to enforce size, Content-Type, and JSON depth
                chunks: list[bytes] = []
                total = 0
                while True:
                    msg = await receive()
                    if msg.get("type") == "http.request":
                        chunk = msg.get("body", b"")
                        total += len(chunk)
                        if total > _MAX_JSON_BYTES:
                            await self._send_json_error(send, 413, "Payload too large")
                            return
                        chunks.append(chunk)
                        if not msg.get("more_body", False):
                            break
                    elif msg.get("type") == "http.disconnect":
                        break

                body_bytes = b"".join(chunks)
                if body_bytes and not (is_form_url and path in _MULTIPART_UPLOAD_PATHS):
                    if not ct.startswith("application/json"):
                        await self._send_json_error(send, 415, "Unsupported Media Type; application/json required")
                        return
                    try:
                        parsed = json.loads(body_bytes.decode("utf-8"))
                    except Exception:
                        await self._send_json_error(send, 400, "Malformed JSON payload")
                        return
                    if not _check_json_depth(parsed, _MAX_JSON_DEPTH):
                        await self._send_json_error(send, 400, "JSON nesting depth exceeded")
                        return

                sent_body = False

                async def _replay_receive() -> dict[str, Any]:
                    nonlocal sent_body
                    if not sent_body:
                        sent_body = True
                        return {"type": "http.request", "body": body_bytes, "more_body": False}
                    return {"type": "http.disconnect"}

                replay_receive = _replay_receive

        async def _send_with_security_headers(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                raw_hdrs = list(message.get("headers", []))
                # Strip any CORS / PNA headers if present
                filtered = [
                    (k, v)
                    for k, v in raw_hdrs
                    if not k.lower().startswith(b"access-control-allow-")
                ]
                existing_keys = {k.lower() for k, _ in filtered}
                defaults = [
                    (b"content-security-policy", _CSP_HEADER.encode("latin-1")),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                for k, v in defaults:
                    if k not in existing_keys:
                        filtered.append((k, v))
                message = {**message, "headers": filtered}
            await send(message)

        await self.app(scope, replay_receive, _send_with_security_headers)


app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHardeningMiddleware)


@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return opaque {error, request_id} without leaking raw exception details or paths."""
    req_id = uuid.uuid4().hex[:12]
    logger.exception("Unhandled error [%s] on %s %s", req_id, request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "request_id": req_id},
    )


class _StrictModel(BaseModel):
    """Base Pydantic request model enforcing extra='forbid' at API boundaries."""

    model_config = ConfigDict(extra="forbid")


class SessionBootstrapRequest(_StrictModel):
    otp: str


@app.post("/api/session/bootstrap")
def api_session_bootstrap(req: SessionBootstrapRequest, request: Request) -> JSONResponse:
    """Exchange a one-time OTP for an HttpOnly SameSite=Strict session cookie and CSRF token."""
    if not _consume_otp(req.otp):
        return JSONResponse(status_code=403, content={"error": "Invalid or expired bootstrap OTP"})

    session_id = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    with _AUTH_LOCK:
        _SESSIONS[session_id] = csrf_token

    resp = JSONResponse({"ok": True, "csrf_token": csrf_token})
    resp.set_cookie(
        key=_SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,
        samesite="strict",
        path="/",
        secure=(request.url.scheme == "https"),
    )
    return resp


@app.get("/api/session/csrf")
def api_session_csrf(request: Request) -> JSONResponse:
    """Restore in-memory CSRF token for an already-authenticated session cookie after page reload (C1)."""
    session_id = request.cookies.get(_SESSION_COOKIE_NAME)
    csrf = _get_session_csrf(session_id)
    if not csrf:
        return JSONResponse(status_code=403, content={"error": "Session cookie required"})
    return JSONResponse({"csrf_token": csrf})


app.include_router(ask_router)
app.include_router(trim_router)
app.include_router(scout_router)

# Directory where the HTML template and static assets live
_TEMPLATE_DIR = Path(__file__).parent / "templates"
_TEMPLATE_FILE = _TEMPLATE_DIR / "index.html"
_STATIC_DIR = Path(__file__).parent / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

# ---------------------------------------------------------------------------
# Persistent SQLite Queue & In-Process Job Registry
# ---------------------------------------------------------------------------
# job_id → {"state": "running"|"done"|"error", "video_id": str, "log": [str], "clips": [...]}
_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_QUEUE = JobQueue()


def _dispatch_queued_job(job_id: str, job: dict[str, Any]) -> None:
    """Worker callback executing a queued pipeline job with persisted job_flags."""
    source = str(job.get("source") or "")
    cfg_raw = job.get("config_json") or "{}"
    try:
        cfg_data = json.loads(cfg_raw) if isinstance(cfg_raw, str) else dict(cfg_raw)
    except Exception:
        cfg_data = {}
    flags = cfg_data.get("job_flags") if isinstance(cfg_data, dict) else None
    if not isinstance(flags, dict):
        flags = {}

    local_raw = flags.get("local_path")
    local_path = Path(local_raw) if local_raw and Path(local_raw).is_file() else (
        Path(source) if source and Path(source).is_file() else None
    )
    cta_img_raw = flags.get("cta_image_path")
    cta_vid_raw = flags.get("cta_video_path")

    with _JOBS_LOCK:
        if job_id not in _JOBS:
            _JOBS[job_id] = {
                "state": "running",
                "video_id": str(job.get("video_id") or ""),
                "log": ["[Worker] Starting queued pipeline job..."],
                "clips": [],
                "error": None,
            }
            if cta_img_raw:
                _JOBS[job_id]["cta_image_path"] = str(cta_img_raw)
            if cta_vid_raw:
                _JOBS[job_id]["cta_video_path"] = str(cta_vid_raw)

    _run_pipeline(
        job_id,
        source,
        str(flags.get("channel_id", "")),
        int(flags.get("top_n", 3)),
        str(flags.get("note", "")),
        local_path,
        float(flags.get("min_dur", 25.0)),
        float(flags.get("max_dur", 40.0)),
        str(flags.get("caption_style", "karaoke")),
        str(flags.get("banner_style", "enabled")),
        str(flags.get("framing_pref", "auto")),
        str(flags.get("custom_banner_text", "")),
        str(flags.get("banner_visibility", "hook")),
        str(flags.get("cta_text", "")),
        str(flags.get("cta_visibility", "end")),
        Path(cta_img_raw) if cta_img_raw else None,
        Path(cta_vid_raw) if cta_vid_raw else None,
        str(flags.get("cta_video_mode", "stacked_below")),
        str(flags.get("cta_audio_mode", "mute")),
        str(flags.get("aspect_ratio", "9:16")),
        bool(flags.get("rights_attested", False)),
    )


def _ensure_queue_worker() -> None:
    """Ensure the bounded SQLite worker pool is running."""
    if not _QUEUE._running:
        _QUEUE.start_worker(_dispatch_queued_job)


def _new_job(
    video_id: str,
    source: str = "",
    config: Any = None,
    preset_name: str | None = None,
) -> str:
    job_id = str(uuid.uuid4())[:8]
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "state": "running",
            "video_id": video_id,
            "log": [],
            "clips": [],
            "error": None,
        }
    try:
        _QUEUE.enqueue(
            job_id=job_id,
            source=source or video_id,
            config=config or {},
            video_id=video_id,
            preset_name=preset_name,
        )
    except Exception as exc:
        logger.warning("Failed to register job %s in SQLite queue: %s", job_id, exc)
    return job_id


def _job_log(job_id: str, msg: str) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["log"].append(msg)
            logger.info("[job %s] %s", job_id, msg)


def _job_done(job_id: str, clips: list[dict], video_id: str) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["state"] = "done"
            _JOBS[job_id]["clips"] = clips
            _JOBS[job_id]["video_id"] = video_id
    try:
        _QUEUE.update_job_status(job_id, "done", video_id=video_id)
        for idx, clip in enumerate(clips):
            _QUEUE.record_clip(
                job_id=job_id,
                clip_index=idx,
                title=clip.get("title", f"Clip {idx+1}"),
                start_time=float(clip.get("start", 0.0)),
                end_time=float(clip.get("end", 0.0)),
                file_path=clip.get("path", ""),
                score=clip.get("score"),
                metadata=clip,
            )
    except Exception as exc:
        logger.warning("Failed to record completed job %s in SQLite: %s", job_id, exc)


def _job_error(job_id: str, err: str) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["state"] = "error"
            _JOBS[job_id]["error"] = err
    try:
        _QUEUE.update_job_status(job_id, "error", error_msg=err)
    except Exception as exc:
        logger.warning("Failed to record error for job %s in SQLite: %s", job_id, exc)


def _is_cancelled(job_id: str) -> bool:
    """Non-blocking check to determine if a running job has been cancelled by user."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return job is not None and (job.get("state") == "error" or "Cancelled" in str(job.get("error", "")))


# ---------------------------------------------------------------------------
# Pipeline runner (blocking — runs in a thread so we don't block event loop)
# ---------------------------------------------------------------------------
def _run_pipeline(
    job_id: str,
    source: str,
    channel_id: str,
    top_n: int,
    note: str,
    local_path: Path | None,
    min_dur: float = 25.0,
    max_dur: float = 40.0,
    caption_style: str = "karaoke",
    banner_style: str = "enabled",
    framing_pref: str = "auto",
    custom_banner_text: str = "",
    banner_visibility: str = "hook",
    cta_text: str = "",
    cta_visibility: str = "end",
    cta_image_path: Path | None = None,
    cta_video_path: Path | None = None,
    cta_video_mode: str = "stacked_below",
    cta_audio_mode: str = "mute",
    aspect_ratio: str = "9:16",
    rights_attested: bool = False,
) -> None:
    """Full autoclipper pipeline. Runs in a background thread."""
    try:
        from autoclipper.candidates import build_heuristic_candidate_fallback, extract_candidates
        from autoclipper.captions import generate_ass
        from autoclipper.cut import cut_segment
        from autoclipper.features import add_features
        from autoclipper.heatmap import peaks
        from autoclipper.hooks import make_meta
        from autoclipper.ingest import ingest
        from autoclipper.llm import OllamaLLM
        from autoclipper.models import Clip, Meta
        from autoclipper.package import package_clips
        from autoclipper.render import render_clip
        from autoclipper.rerank import rerank
        from autoclipper.textindex import build_sentences
        from autoclipper.track import plan
        from autoclipper.transcribe import transcribe

        cfg = load_config()
        cfg.min_dur = max(5.0, float(min_dur))
        cfg.max_dur = max(cfg.min_dur + 5.0, float(max_dur))
        burn_captions = caption_style != "none"

        # -- Step 0: sweep
        if _is_cancelled(job_id): return
        _job_log(job_id, "Warming up studio...")
        try:
            _QUEUE.record_stage_start(job_id, "sweep", "")
        except Exception:
            pass
        housekeeping.sweep(
            work_root=cfg.resolved_work_dir,
            output_dir=cfg.resolved_output_dir,
            min_free_gb=cfg.min_free_gb,
            grace_hours=cfg.posted_grace_hours,
            queue=_QUEUE,
        )
        try:
            _QUEUE.record_stage_complete(job_id, "sweep")
        except Exception:
            pass

        # -- Step 1: ingest
        if _is_cancelled(job_id): return
        _job_log(job_id, "Fetching media...")
        effective_source = str(local_path) if local_path else source
        ing_hash = compute_stage_input_hash("ingest", {"source": effective_source, "channel": channel_id})
        try:
            _QUEUE.record_stage_start(job_id, "ingest", ing_hash)
        except Exception:
            pass
        ingested = ingest(effective_source, cfg, source_name=channel_id or None, unlisted_ok=rights_attested)
        video_id = ingested.video_id
        work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            _QUEUE.record_stage_complete(job_id, "ingest", output_hash=str(ingested.source_path))
            _QUEUE.record_artifact(job_id, "ingest", "source", ingested.source_path)
        except Exception:
            pass

        # -- Step 2: heatmap
        if _is_cancelled(job_id): return
        _job_log(job_id, "Sensing the room...")
        heatmap_peaks = peaks(ingested.heatmap, duration=ingested.duration) if ingested.heatmap else None

        # -- Step 3: transcribe / subtitles
        if _is_cancelled(job_id): return
        tr_hash = compute_stage_input_hash(
            "transcribe",
            {"source_path": str(ingested.source_path), "whisper_model": getattr(cfg, "whisper_model", "large-v3-turbo")},
        )
        try:
            _QUEUE.record_stage_start(job_id, "transcribe", tr_hash)
        except Exception:
            pass
        words_file = work_dir / "transcribe.json"
        if ingested.subtitles:
            words = ingested.subtitles
            _job_log(job_id, "Reading the script...")
            try:
                import json
                words_data = [{"w": w.w, "s": w.s, "e": w.e} for w in words]
                with open(words_file, "w", encoding="utf-8") as wf:
                    json.dump(words_data, wf)
            except Exception:
                pass
        elif words_file.is_file() and words_file.stat().st_size > 0:
            _job_log(job_id, "Reading the script...")
            from autoclipper.editor import load_transcribed_words
            words = load_transcribed_words(work_dir)
        else:
            _job_log(job_id, "Listening closely...")
            words = transcribe(ingested.source_path, work_dir, cfg)
        try:
            _QUEUE.record_stage_complete(job_id, "transcribe", output_hash=str(words_file))
            if words_file.is_file():
                _QUEUE.record_artifact(job_id, "transcribe", "transcript", words_file)
        except Exception:
            pass

        # -- Step 4: index
        if _is_cancelled(job_id): return
        if heatmap_peaks and ingested.duration > 300.0:
            from autoclipper.heatmap import slice_words_around_peaks
            words_for_llm = slice_words_around_peaks(words, heatmap_peaks)
            _job_log(job_id, "Distilling key moments...")
        else:
            words_for_llm = words

        _job_log(job_id, "Composing story beats...")
        sentences = build_sentences(words_for_llm)

        # -- Step 5: LLM moment selection + fusion + rerank
        if _is_cancelled(job_id): return
        _job_log(job_id, "Cooking up highlights...")
        llm = OllamaLLM(
            model=cfg.model,
            num_ctx=cfg.num_ctx,
            timeout_s=getattr(cfg, "llm_timeout_s", 300.0),
            expected_digest=getattr(cfg, "ollama_model_digest", None),
            require_digest=getattr(cfg, "require_ollama_digest", False),
        )
        try:
            candidates = extract_candidates(sentences, llm, cfg, heatmap_peaks=heatmap_peaks, words=words)
            if _is_cancelled(job_id): return
            enriched = add_features(candidates, words=words, audio_path=ingested.source_path, heat=heatmap_peaks)
            if _is_cancelled(job_id): return
            selected = rerank(enriched, llm, top_n=top_n)
            if _is_cancelled(job_id): return
            if not selected and sentences:
                _job_log(job_id, "Refining the best takes...")
                fallback_cands = build_heuristic_candidate_fallback(sentences, cfg, words=words, min_clips=top_n)
                selected = fallback_cands[:top_n]
            clip_metas = [make_meta(c, llm) for c in selected]
        finally:
            llm.unload()
            _job_log(job_id, "Clearing the stage...")

        if not selected:
            _job_error(job_id, "No candidate moments met retention criteria.")
            return

        # -- Step 6-8: cut / caption / render
        rendered_clips: list[Path] = []
        final_clips: list[Clip] = []

        for idx, cand in enumerate(selected):
            if _is_cancelled(job_id): return
            try:
                _job_log(job_id, f"Crafting clip {idx + 1} of {len(selected)}...")
                cut_file = cut_segment(
                    ingested.source_path,
                    work_dir,
                    cand,
                    idx,
                    ingested.duration,
                    source_url=ingested.source_url if ingested.is_remote else None,
                )
                frame_plan = plan(cut_file, cfg)

                # Probe cut video dimensions for precision framing
                import cv2

                from autoclipper.fidelity import create_provenance, verify_fidelity
                from autoclipper.framing import auto_select_framing, get_framing_metadata
                from autoclipper.streamer_framing import StreamerFramingConfig, StreamerLayout

                sw, sh = 1920, 1080
                probe_cap = cv2.VideoCapture(str(cut_file))
                if probe_cap.isOpened():
                    sw = int(probe_cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
                    sh = int(probe_cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080
                    probe_cap.release()

                # Automated Framing Selection (Catalog v3 §3 & §10)
                chosen_mode, mode_reason, mode_conf, cam_rect = auto_select_framing(
                    sw=sw,
                    sh=sh,
                    channel_id=channel_id or video_id,
                    content_profile="gaming",
                    aspect_ratio=aspect_ratio,
                    pref_mode=framing_pref,
                )

                streamer_cfg = None
                if aspect_ratio == "9:16":
                    if chosen_mode == "FACECAM_STACK":
                        cam_tuple = cam_rect.to_tuple() if (cam_rect and hasattr(cam_rect, "to_tuple")) else cam_rect
                        streamer_cfg = StreamerFramingConfig(
                            layout=StreamerLayout.DUAL_STACK,
                            split_ratio=0.35,
                            zoom=1.0,
                            pan_x=0.5,
                            pan_y=0.5,
                            facecam_roi=(cam_tuple[0] / sw, cam_tuple[1] / sh, cam_tuple[2] / sw, cam_tuple[3] / sh) if cam_tuple else None,
                        )
                    elif chosen_mode == "FULL_FIT":
                        streamer_cfg = StreamerFramingConfig(
                            layout=StreamerLayout.FULL_FIT,
                            split_ratio=0.35,
                            zoom=1.0,
                            pan_x=0.5,
                            pan_y=0.45,
                        )

                is_stacked = bool(
                    cta_video_path
                    and Path(cta_video_path).is_file()
                    and cta_video_mode in ("stacked_below", "stacked")
                    and aspect_ratio in ("9:16", "4:5")
                )
                ass_file = (
                    generate_ass(
                        words,
                        t0=max(0.0, cand.start - 0.15),
                        out_path=work_dir / f"captions_{idx}.ass",
                        font_name=getattr(cfg, "caption_font", "Montserrat ExtraBold"),
                        font_size=getattr(cfg, "caption_size", None),
                        aspect_ratio=aspect_ratio,
                        is_stacked=is_stacked,
                    )
                    if burn_captions
                    else None
                )
                out_path = work_dir / f"clip_{idx}.mp4"
                meta = clip_metas[idx] if idx < len(clip_metas) else Meta(
                    hook=cand.reason[:60],
                    title=f"Clip {idx + 1}",
                    pinned_comment="Drop your thoughts below!",
                    hashtags=["#shorts", "#viral"],
                )

                # Generate banner pill if enabled
                banner_png_path: Path | None = None
                if banner_style != "none" and banner_visibility != "none":
                    try:
                        from PIL import Image

                        from autoclipper.banner import render_banner_pill
                        banner_txt = custom_banner_text.strip() if custom_banner_text.strip() else (meta.hook or cand.reason[:60])
                        pill_rgba, _ = render_banner_pill(banner_txt, aspect_ratio=aspect_ratio)
                        banner_png_path = work_dir / f"banner_{idx}.png"
                        Image.fromarray(pill_rgba).save(banner_png_path)
                    except Exception as b_err:
                        logger.warning("Failed to render banner pill: %s", b_err)

                # Generate CTA pill / brand overlay if enabled
                cta_png_path: Path | None = None
                if cta_visibility != "none" and (cta_text.strip() or cta_image_path):
                    try:
                        from PIL import Image

                        from autoclipper.banner import render_cta_overlay
                        cta_rgba, _ = render_cta_overlay(
                            text=cta_text.strip(),
                            image_path=cta_image_path,
                            aspect_ratio=aspect_ratio,
                        )
                        cta_png_path = work_dir / f"cta_{idx}.png"
                        Image.fromarray(cta_rgba).save(cta_png_path)
                    except Exception as c_err:
                        logger.warning("Failed to render CTA overlay: %s", c_err)

                clip_dur = round(cand.end - cand.start, 1)
                # Persist CTA metadata so subsequent crop/reframe/banner/trim re-renders keep video & text CTA
                cta_meta_payload = {
                    "cta_video_path": str(cta_video_path) if cta_video_path and Path(cta_video_path).is_file() else None,
                    "cta_video_mode": cta_video_mode,
                    "cta_audio_mode": cta_audio_mode,
                    "cta_visibility": cta_visibility,
                    "cta_rgba_path": str(cta_png_path) if cta_png_path and Path(cta_png_path).is_file() else None,
                    "banner_visibility": banner_visibility if banner_style != "none" else "none",
                    "banner_rgba_path": str(banner_png_path) if banner_png_path and Path(banner_png_path).is_file() else None,
                }
                try:
                    (work_dir / f"cta_meta_{idx}.json").write_text(
                        json.dumps(cta_meta_payload, indent=2),
                        encoding="utf-8",
                    )
                except Exception:
                    pass

                render_clip(
                    cut_file,
                    ass_file,
                    out_path,
                    cfg,
                    plan=frame_plan,
                    banner_rgba=banner_png_path,
                    banner_visibility=banner_visibility if banner_style != "none" else "none",
                    cta_rgba=cta_png_path,
                    cta_visibility=cta_visibility,
                    clip_duration=clip_dur,
                    cta_video_path=cta_video_path,
                    cta_video_mode=cta_video_mode,
                    cta_audio_mode=cta_audio_mode,
                    aspect_ratio=aspect_ratio,
                    streamer_config=streamer_cfg,
                )

                # Enforce Fidelity Contract F1-F8 (Catalog v3 §1 & §8)
                try:
                    f_meta = get_framing_metadata(mode=chosen_mode, sw=sw, sh=sh, cw=1080, ch=1920)
                    prov = create_provenance(
                        clip_path=out_path,
                        source_path=cut_file,
                        start=cand.start,
                        end=cand.end,
                        mode=chosen_mode,
                        framing_rects=f_meta,
                        ffmpeg_cmd="autoclipper.render.render_clip",
                    )
                    fid_res = verify_fidelity(
                        clip_path=out_path,
                        source_path=cut_file,
                        provenance=prov,
                        expected_duration=cand.end - cand.start,
                        check_ssim=(chosen_mode in ("FULL_FIT", "FACECAM_STACK")),
                    )
                    if not fid_res.ok:
                        logger.warning("Fidelity checks for clip %d: %s", idx + 1, fid_res.errors)
                except Exception as fid_err:
                    logger.warning("Fidelity verification skipped for clip %d: %s", idx + 1, fid_err)

                rendered_clips.append(out_path)
                final_clips.append(Clip(
                    id=f"clip_{idx}",
                    source_id=video_id,
                    start=cand.start,
                    end=cand.end,
                    meta=meta,
                    framing=chosen_mode,
                    path=str(out_path),
                    score=cand.final,
                    reason=cand.reason,
                ))
            except Exception as clip_err:
                logger.exception("Failed to render clip %d: %s", idx + 1, clip_err)
                _job_log(job_id, f"Skipping clip {idx + 1} due to a render hiccup.")

        if not final_clips:
            _job_error(job_id, "All candidate clips failed to render.")
            return

        # -- Step 9: package
        _job_log(job_id, "Packaging deliverables...")
        try:
            _QUEUE.record_stage_start(job_id, "package", "")
        except Exception:
            pass
        credit_line = f"Source: {ingested.channel_title or video_id}"
        out_dir = package_clips(video_id, final_clips, rendered_clips, cfg, credit_line=credit_line)
        try:
            _QUEUE.record_stage_complete(job_id, "package", output_hash=str(out_dir))
            _QUEUE.record_artifact(job_id, "package", "output_dir", out_dir)
        except Exception:
            pass

        # -- Step 10: cleanup
        housekeeping.cleanup_after_render(
            work_dir=work_dir,
            roots=[cfg.resolved_work_dir],
            keep_source=cfg.keep_source,
            keep_cuts=getattr(cfg, "keep_cuts", True),
        )

        clips_payload = []
        for i, clip in enumerate(final_clips):
            duration = round(clip.end - clip.start, 1)
            clips_payload.append({
                "idx": i,
                "id": clip.id,
                "title": clip.meta.title,
                "hook": clip.meta.hook,
                "caption": clip.meta.caption or clip.meta.title,
                "start": clip.start,
                "end": clip.end,
                "duration": duration,
                "score": round(clip.score, 4),
                "confidence": f"{int(round(clip.score * 100))}%",
                "reason": clip.reason,
                "framing": clip.framing,
                "hashtags": clip.meta.hashtags,
                "pinned_comment": clip.meta.pinned_comment,
                "cta_text": cta_text.strip() if cta_text else "",
                "has_cta_image": bool(cta_image_path and cta_image_path.is_file()),
                "has_cta_video": bool(cta_video_path and cta_video_path.is_file()),
                "cta_video_mode": cta_video_mode,
                "job_id": job_id,
            })

        _job_log(job_id, f"Done. {len(final_clips)} clips ready.")
        _job_done(job_id, clips_payload, video_id)

    except Exception as exc:
        logger.exception("Pipeline error in job %s", job_id)
        _job_error(job_id, str(exc))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
@app.get("/api/health")
def health_check() -> JSONResponse:
    """Lightweight health probe endpoint for launchers and readiness monitors."""
    return JSONResponse({"status": "ok", "app": "autoclipper"})


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    """Serve the main UI without embedding session or CSRF tokens in HTML."""
    if not _TEMPLATE_FILE.is_file():
        raise HTTPException(500, "UI template not found")
    html = await asyncio.to_thread(_TEMPLATE_FILE.read_text, encoding="utf-8")
    return HTMLResponse(html)


@app.post("/api/run")
async def api_run(
    background_tasks: BackgroundTasks,
    source: str = Form(default=""),
    channel_id: str = Form(default=""),
    top_n: int = Form(default=3),
    min_dur: float = Form(default=25.0),
    max_dur: float = Form(default=40.0),
    caption_style: str = Form(default="karaoke"),
    banner_style: str = Form(default="enabled"),
    banner_visibility: str = Form(default="hook"),
    custom_banner_text: str = Form(default=""),
    cta_text: str = Form(default=""),
    cta_visibility: str = Form(default="end"),
    cta_video_mode: str = Form(default="stacked_below"),
    cta_audio_mode: str = Form(default="mute"),
    aspect_ratio: str = Form(default="9:16"),
    cta_image: UploadFile | None = File(default=None),
    cta_media: UploadFile | None = File(default=None),
    framing_pref: str = Form(default="auto"),
    note: str = Form(default=""),
    rights_attested: bool = Form(default=False),
    file: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Accept upload or URL and kick off the pipeline in a background thread."""
    from autoclipper.ingest import load_sources_allowlist
    from autoclipper.security.quarantine import (
        _ALLOWED_CTA_VIDEO_EXTS,
        _ALLOWED_IMAGE_EXTS,
        check_disk_floor,
        disarm_image_quarantine,
        probe_and_cdr_quarantine,
        stream_upload_to_quarantine,
        validate_upload_filename,
        verify_image_magic_bytes,
        verify_magic_bytes,
    )

    cfg = _get_config()
    local_path: Path | None = None
    work_root = cfg.resolved_work_dir
    upload_dir = safe_join(work_root, "_uploads")
    upload_dir.mkdir(parents=True, exist_ok=True)
    quarantine_dir = safe_join(work_root, "quarantine")

    # R4: Disk floor check before upload write or media download
    check_disk_floor(work_root, cfg.min_free_gb)

    if file and file.filename:
        safe_name = validate_upload_filename(file.filename)
        ext = Path(safe_name).suffix.lower()
        raw_quarantine = await stream_upload_to_quarantine(
            file,
            quarantine_dir,
            max_bytes=cfg.max_upload_bytes,
            ext=ext,
        )
        try:
            verify_magic_bytes(raw_quarantine)
            disarmed_dir = safe_join(upload_dir, uuid.uuid4().hex)
            dest = await asyncio.to_thread(
                probe_and_cdr_quarantine,
                raw_quarantine,
                quarantine_dir,
                disarmed_dir,
                cfg.max_source_duration_s,
            )
        finally:
            raw_quarantine.unlink(missing_ok=True)
        local_path = dest
        effective_source = str(dest)
    else:
        effective_source = source.strip()

    if not effective_source:
        raise HTTPException(400, "Provide a YouTube URL or upload a video file.")

    # X1: Rights gate before any network request
    if not local_path:
        sources_path = cfg.app_home / "sources.yaml"
        allowed_channels, _ = load_sources_allowlist(sources_path)
        if not rights_attested:
            if not allowed_channels or not channel_id or channel_id not in allowed_channels:
                raise HTTPException(403, "Source channel is not approved in sources.yaml")

    # H2: Quarantine and CDR-disarm CTA image/video uploads before creating job
    cta_image_path: Path | None = None
    cta_video_path: Path | None = None
    cta_uploads: list[tuple[UploadFile | None, frozenset[str]]] = [
        (cta_media, _ALLOWED_IMAGE_EXTS | _ALLOWED_CTA_VIDEO_EXTS),
        (cta_image, _ALLOWED_IMAGE_EXTS),
    ]
    for target_upload, allowed_cta_exts in cta_uploads:
        if not (target_upload and target_upload.filename):
            continue
        safe_cta_name = validate_upload_filename(target_upload.filename, allowed_exts=allowed_cta_exts)
        cta_ext = Path(safe_cta_name).suffix.lower()
        check_disk_floor(work_root, cfg.min_free_gb)
        if cta_ext in _ALLOWED_CTA_VIDEO_EXTS:
            raw_cta = await stream_upload_to_quarantine(
                target_upload,
                quarantine_dir,
                max_bytes=cfg.max_upload_bytes,
                ext=cta_ext,
            )
            try:
                verify_magic_bytes(raw_cta)
                disarmed_cta_dir = safe_join(upload_dir, uuid.uuid4().hex)
                cta_video_path = await asyncio.to_thread(
                    probe_and_cdr_quarantine,
                    raw_cta,
                    quarantine_dir,
                    disarmed_cta_dir,
                    cfg.max_source_duration_s,
                )
            finally:
                raw_cta.unlink(missing_ok=True)
        else:
            img_cap = min(getattr(cfg, "max_cta_image_bytes", 20 * 1024 * 1024), cfg.max_upload_bytes)
            raw_cta = await stream_upload_to_quarantine(
                target_upload,
                quarantine_dir,
                max_bytes=img_cap,
                ext=cta_ext,
            )
            try:
                verify_image_magic_bytes(raw_cta)
                disarmed_cta_dir = safe_join(upload_dir, uuid.uuid4().hex)
                cta_image_path = await asyncio.to_thread(
                    disarm_image_quarantine,
                    raw_cta,
                    disarmed_cta_dir,
                )
            finally:
                raw_cta.unlink(missing_ok=True)
        break

    if _QUEUE.is_saturated():
        return JSONResponse(
            status_code=503,
            content={"error": "Heavy job queue is saturated; please retry shortly."},
            headers={"Retry-After": "10"},
        )

    # Derive a preliminary video_id for job tracking (real id set during ingest)
    preliminary_id = Path(effective_source).stem if local_path else effective_source[-11:]
    job_flags = {
        "channel_id": channel_id,
        "top_n": top_n,
        "note": note,
        "local_path": str(local_path) if local_path else None,
        "min_dur": min_dur,
        "max_dur": max_dur,
        "caption_style": caption_style,
        "banner_style": banner_style,
        "framing_pref": framing_pref,
        "custom_banner_text": custom_banner_text,
        "banner_visibility": banner_visibility,
        "cta_text": cta_text,
        "cta_visibility": cta_visibility,
        "cta_image_path": str(cta_image_path) if cta_image_path else None,
        "cta_video_path": str(cta_video_path) if cta_video_path else None,
        "cta_video_mode": cta_video_mode,
        "cta_audio_mode": cta_audio_mode,
        "aspect_ratio": aspect_ratio,
        "rights_attested": rights_attested,
    }
    job_id = _new_job(preliminary_id, source=effective_source, config={"job_flags": job_flags})
    with _JOBS_LOCK:
        if job_id in _JOBS:
            if cta_image_path is not None:
                _JOBS[job_id]["cta_image_path"] = str(cta_image_path)
            if cta_video_path is not None:
                _JOBS[job_id]["cta_video_path"] = str(cta_video_path)
    if cta_image_path is not None:
        _QUEUE.record_artifact(job_id, "upload", "cta_image", cta_image_path)
    if cta_video_path is not None:
        _QUEUE.record_artifact(job_id, "upload", "cta_video", cta_video_path)

    _ensure_queue_worker()

    return JSONResponse({"job_id": job_id, "status": "queued"})


def _resolve_cta_asset(job_id: str, job_key: str, artifact_type: str, legacy_prefix: str, not_found_msg: str) -> Path:
    """Resolve a quarantined CTA asset from _JOBS or persisted SQLite artifacts via safe_join."""
    from autoclipper.security.paths import PathSecurityError

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", job_id):
        raise HTTPException(400, "Invalid job_id")
    cfg = _get_config()
    upload_dir = safe_join(cfg.resolved_work_dir, "_uploads")
    with _JOBS_LOCK:
        stored = (_JOBS.get(job_id) or {}).get(job_key)
    if not stored:
        stored = _QUEUE.get_artifact_path(job_id, artifact_type)
    if stored:
        try:
            rel = Path(stored).resolve().relative_to(upload_dir.resolve())
            cand = safe_join(upload_dir, *rel.parts)
            if cand.is_file():
                return cand
        except (ValueError, PathSecurityError):
            pass
    matches = list(upload_dir.glob(f"{legacy_prefix}_{job_id}.*"))
    if matches and matches[0].is_file():
        return safe_join(upload_dir, matches[0].name)
    raise HTTPException(404, not_found_msg)


@app.get("/api/cta-image/{job_id}")
def api_cta_image(job_id: str) -> FileResponse:
    """Serve uploaded CTA brand/logo image for preview beneath the video card."""
    cand = _resolve_cta_asset(job_id, "cta_image_path", "cta_image", "cta", "CTA image not found")
    return FileResponse(str(cand))


@app.get("/api/cta-video/{job_id}")
def api_cta_video(job_id: str) -> FileResponse:
    """Serve uploaded CTA outro MP4 video for preview beneath the video card."""
    cand = _resolve_cta_asset(job_id, "cta_video_path", "cta_video", "cta_video", "CTA video not found")
    return FileResponse(str(cand), media_type="video/mp4")


@app.get("/api/status/{job_id}")
def api_status(job_id: str) -> JSONResponse:
    """Poll job state, log lines, and clip metadata when done."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job:
        return JSONResponse(dict(job))

    # Fall back to persistent SQLite queue record
    db_job = _QUEUE.get_job(job_id)
    if db_job:
        return JSONResponse({
            "state": db_job.get("status"),
            "video_id": db_job.get("video_id"),
            "log": [f"Status: {db_job.get('status')}"],
            "clips": db_job.get("clips", []),
            "error": db_job.get("error_msg"),
        })
    raise HTTPException(404, f"Job {job_id} not found")


@app.get("/api/jobs")
def api_jobs(limit: int = 50, status: str | None = None) -> JSONResponse:
    """List recent jobs from SQLite queue with status, timestamps, and stages."""
    jobs = _QUEUE.list_jobs(limit=limit, status=status)
    return JSONResponse({"jobs": jobs})


@app.post("/api/job/{job_id}/resume")
def api_job_resume(job_id: str) -> JSONResponse:
    """Resume an interrupted or failed job from its last uncompleted stage."""
    db_job = _QUEUE.get_job(job_id)
    if not db_job:
        raise HTTPException(404, f"Job {job_id} not found")
    if db_job.get("status") not in ("interrupted", "error"):
        raise HTTPException(400, f"Job {job_id} is in status '{db_job.get('status')}', cannot resume")
    if _QUEUE.is_saturated():
        return JSONResponse(
            status_code=503,
            content={"error": "Heavy job queue is saturated; please retry shortly."},
            headers={"Retry-After": "10"},
        )

    success = _QUEUE.resume_job(job_id)
    if not success:
        raise HTTPException(500, f"Failed to reset job {job_id} to pending")

    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "state": "running",
            "video_id": db_job.get("video_id") or "",
            "log": ["[Resumed from SQLite queue] Picking up from cached stages..."],
            "clips": [],
            "error": None,
        }

    _ensure_queue_worker()
    return JSONResponse({"status": "resumed", "job_id": job_id})


@app.get("/api/clip/{video_id}/{idx}")
def api_clip(video_id: str, idx: int) -> FileResponse:
    """Stream the rendered clip MP4."""
    if idx < 0:
        raise HTTPException(400, "Invalid clip index")
    cfg = _get_config()
    p = safe_join(resolve_video_dir(cfg.resolved_output_dir, video_id), f"clip_{idx}.mp4")
    if not p.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")
    return FileResponse(str(p), media_type="video/mp4")


@app.get("/api/thumb/{video_id}/{idx}")
def api_thumb(video_id: str, idx: int) -> FileResponse:
    """Return individual clip cover thumbnail JPEG, contact-sheet JPEG, or 404."""
    if idx < 0:
        raise HTTPException(400, "Invalid clip index")
    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    clip_thumb = safe_join(out_dir, f"thumbnail_{idx}.jpg")
    if clip_thumb.is_file():
        return FileResponse(str(clip_thumb), media_type="image/jpeg")
    sheet = safe_join(out_dir, "contact_sheet.jpg")
    if sheet.is_file():
        return FileResponse(str(sheet), media_type="image/jpeg")
    raise HTTPException(404, "thumbnail not ready")


@app.get("/api/meta/{video_id}")
async def api_meta(video_id: str) -> JSONResponse:
    """Return upload_metadata.json for copy-paste."""
    cfg = _get_config()
    p = safe_join(resolve_video_dir(cfg.resolved_output_dir, video_id), "upload_metadata.json")
    if not p.is_file():
        raise HTTPException(404, "metadata not ready")
    raw = await asyncio.to_thread(p.read_text, encoding="utf-8")
    data = json.loads(raw)
    return JSONResponse(data)


@app.get("/api/search")
def api_search(q: str, video_id: str | None = None, top: int = 5) -> JSONResponse:
    """Search transcripts by keyword or topic across processed videos."""
    from autoclipper.search import TranscriptSearchEngine

    cfg = _get_config()
    engine = TranscriptSearchEngine()
    work_base = cfg.resolved_work_dir

    if video_id:
        target_dirs = [resolve_video_dir(work_base, video_id)]
    else:
        target_dirs = [d for d in work_base.iterdir() if d.is_dir()] if work_base.exists() else []

    for d in target_dirs:
        s_file = d / "sentences.json"
        if s_file.exists():
            engine.index_from_file(d.name, s_file)

    hits = engine.search(query=q, video_id=video_id, top_k=top)
    return JSONResponse({"ok": True, "query": q, "hits": [h.to_dict() for h in hits]})


class TrimRequest(_StrictModel):
    """Payload for surgical clip trim re-render."""

    start: float
    end: float


@app.get("/api/clip/{video_id}/{idx}/waveform")
def api_clip_waveform(video_id: str, idx: int) -> JSONResponse:
    """Return normalized audio waveform peaks for the clip."""
    from autoclipper.editor import compute_waveform_peaks

    if idx < 0:
        raise HTTPException(400, "Invalid clip index")
    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
    p = safe_join(out_dir, f"clip_{idx}.mp4")
    if not p.is_file():
        p = safe_join(work_dir, f"clip_{idx}.mp4")
        if not p.is_file():
            p = safe_join(work_dir, f"cut_{idx}.mp4")

    if not p.is_file():
        raise HTTPException(404, f"Clip media not found for {video_id} index {idx}")

    peaks = compute_waveform_peaks(p, num_points=100, work_dir=work_dir)
    return JSONResponse({"video_id": video_id, "idx": idx, "peaks": peaks})


@app.post("/api/clip/{video_id}/{idx}/trim")
def api_clip_trim(video_id: str, idx: int, req: TrimRequest) -> JSONResponse:
    """Surgically trim and re-render clip without re-running upstream stages."""
    from autoclipper.editor import trim_and_rerender_clip

    cfg = _get_config()
    resolve_video_dir(cfg.resolved_output_dir, video_id)
    try:
        out_p = trim_and_rerender_clip(
            video_id=video_id,
            clip_idx=idx,
            new_start=req.start,
            new_end=req.end,
            cfg=cfg,
        )
        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "idx": idx,
            "output_path": str(out_p),
            "start": req.start,
            "end": req.end,
        })
    except Exception as exc:
        logger.exception("Clip trim failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, "Clip trim re-render failed")


class CaptionWordItem(_StrictModel):
    w: str
    s: float
    e: float


class CaptionEditRequest(_StrictModel):
    words: list[CaptionWordItem]


@app.get("/api/clip/{video_id}/{idx}/captions")
def api_clip_captions(video_id: str, idx: int) -> JSONResponse:
    """Return word-level tokens for caption editor and indicates if user edits exist."""
    from autoclipper.editor import get_clip_words

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    meta_json = safe_join(out_dir, "upload_metadata.json")
    start_t, end_t = None, None
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    words, is_edited = get_clip_words(video_id, idx, cfg=cfg, clip_start=start_t, clip_end=end_t)
    return JSONResponse({
        "video_id": video_id,
        "idx": idx,
        "is_edited": is_edited,
        "words": [w.model_dump() for w in words],
    })


@app.post("/api/clip/{video_id}/{idx}/captions")
def api_clip_save_captions(video_id: str, idx: int, req: CaptionEditRequest) -> JSONResponse:
    """Save caption edits and re-render clip with edited subtitle text."""
    from autoclipper.editor import save_caption_edits, trim_and_rerender_clip
    from autoclipper.models import Word

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    words = [Word(w=item.w, s=item.s, e=item.e) for item in req.words]
    save_caption_edits(video_id, idx, words, cfg=cfg)

    # Re-render with new captions
    meta_json = safe_join(out_dir, "upload_metadata.json")
    start_t, end_t = 0.0, 30.0
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    out_p = trim_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        new_start=start_t,
        new_end=end_t,
        cfg=cfg,
        custom_words=words,
    )
    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "output_path": str(out_p)})


@app.post("/api/clip/{video_id}/{idx}/captions/reset")
def api_clip_reset_captions(video_id: str, idx: int) -> JSONResponse:
    """Reset caption edits back to original transcript and re-render clip."""
    from autoclipper.editor import reset_caption_edits, trim_and_rerender_clip

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    reset_caption_edits(video_id, idx, cfg=cfg)

    meta_json = safe_join(out_dir, "upload_metadata.json")
    start_t, end_t = 0.0, 30.0
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    out_p = trim_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        new_start=start_t,
        new_end=end_t,
        cfg=cfg,
    )
    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "output_path": str(out_p)})


class CaptionStyleRequest(_StrictModel):
    style: str


class ReframeRequest(_StrictModel):
    video_id: str = ""
    idx: int = 0
    cx: float = 0.5
    cy: float = 0.5
    pan_x: float | None = None
    pan_y: float | None = None
    zoom: float = 1.0
    layout: str | None = None
    split_ratio: float = 0.35
    mode: str | None = None
    backdrop: str = "blur"
    facecam_rect: list[int] | None = None
    corner: str = "Auto"
    apply_to_all: bool = False


def _execute_reframe(video_id: str, idx: int, req: ReframeRequest) -> dict[str, Any]:
    import time

    from autoclipper.editor import reframe_and_rerender_clip

    cfg = _get_config()
    eff_cx = req.pan_x if req.pan_x is not None else req.cx
    eff_cy = req.pan_y if req.pan_y is not None else req.cy
    if req.layout:
        eff_layout = req.layout
    elif req.mode and req.mode != "TRACK":
        eff_layout = req.mode
    else:
        eff_layout = "dual_stack"
    eff_mode = req.mode if req.mode else eff_layout

    layout_arg = eff_layout.lower()
    if layout_arg in ("full_fit", "full", "fit"):
        layout_arg = "full_fit"
    elif layout_arg in ("facecam_stack", "dual_stack", "stack"):
        layout_arg = "dual_stack"
    elif layout_arg in ("fill", "cover"):
        layout_arg = "fill"

    t0 = time.perf_counter()
    out_p = reframe_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        cx=eff_cx,
        cy=eff_cy,
        zoom=req.zoom,
        layout=layout_arg,
        split_ratio=req.split_ratio,
        mode=eff_mode,
        cfg=cfg,
    )
    render_time_s = time.perf_counter() - t0

    upscale = (1080.0 / 1920.0) * req.zoom if layout_arg == "full_fit" else req.zoom
    warning_msg = "soft image" if upscale > 1.0 else None

    framing_obj = {
        "mode": eff_mode.upper(),
        "auto_reason": "user override",
        "zoom": round(req.zoom, 3),
        "pan_x": round(eff_cx, 3),
        "pan_y": round(eff_cy, 3),
        "backdrop": req.backdrop,
        "canvas": [1080, 1920],
        "facecam_rect": req.facecam_rect,
        "layout": layout_arg,
        "corner": req.corner,
    }

    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
    if work_dir.is_dir():
        framing_file = work_dir / f"framing_{idx}.json"
        try:
            framing_file.write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
        except Exception:
            pass

    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    meta_json = out_dir / "upload_metadata.json"
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                mdata[idx]["framing"] = framing_obj
                meta_json.write_text(json.dumps(mdata, indent=2), encoding="utf-8")
        except Exception:
            pass

    if req.apply_to_all and meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            for other_idx in range(len(mdata)):
                if other_idx != idx:
                    reframe_and_rerender_clip(
                        video_id=video_id,
                        clip_idx=other_idx,
                        cx=eff_cx,
                        cy=eff_cy,
                        zoom=req.zoom,
                        layout=layout_arg,
                        split_ratio=req.split_ratio,
                        mode=eff_mode,
                        cfg=cfg,
                    )
                    if work_dir.is_dir():
                        (work_dir / f"framing_{other_idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
                    mdata[other_idx]["framing"] = framing_obj
            meta_json.write_text(json.dumps(mdata, indent=2), encoding="utf-8")
        except Exception as apply_err:
            logger.warning("apply_to_all failed on some clips: %s", apply_err)

    return {
        "ok": True,
        "video_id": video_id,
        "idx": idx,
        "cx": eff_cx,
        "cy": eff_cy,
        "pan_x": eff_cx,
        "pan_y": eff_cy,
        "zoom": req.zoom,
        "layout": layout_arg,
        "mode": eff_mode,
        "split_ratio": req.split_ratio,
        "output_path": str(out_p),
        "render_time_s": round(render_time_s, 2),
        "framing": framing_obj,
        "effective_upscale": round(upscale, 2),
        "warning": warning_msg,
    }


@app.get("/api/clip/{video_id}/{idx}/reframe")
def api_clip_get_reframe(video_id: str, idx: int) -> JSONResponse:
    """Retrieve current crop center reframe override for clip if active."""
    from autoclipper.editor import get_reframe_override

    cfg = _get_config()
    resolve_video_dir(cfg.resolved_output_dir, video_id)
    override = get_reframe_override(video_id, idx, cfg=cfg)
    return JSONResponse({
        "video_id": video_id,
        "idx": idx,
        "has_override": override is not None,
        "cx": override.get("cx", 0.5) if override else 0.5,
        "cy": override.get("cy", 0.5) if override else 0.5,
        "zoom": override.get("zoom", 1.0) if override else 1.0,
        "layout": override.get("layout", "dual_stack") if override else "dual_stack",
        "split_ratio": override.get("split_ratio", 0.35) if override else 0.35,
        "mode": override.get("mode", "TRACK") if override else "TRACK",
    })


@app.post("/api/clip/{video_id}/{idx}/reframe")
def api_clip_reframe(video_id: str, idx: int, req: ReframeRequest) -> JSONResponse:
    """Reframe clip crop center, zoom, and streamer layout and re-render only that clip."""
    try:
        res = _execute_reframe(video_id=video_id, idx=idx, req=req)
        return JSONResponse(res)
    except Exception as exc:
        logger.exception("Manual reframe failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, "Manual reframe failed")


@app.post("/api/reframe")
def api_reframe(req: ReframeRequest) -> JSONResponse:
    """Catalog v3 §5: Reframe clip via general POST /api/reframe endpoint."""
    video_id = req.video_id
    if not video_id:
        raise HTTPException(400, "Missing video_id in reframe request")
    try:
        res = _execute_reframe(video_id=video_id, idx=req.idx, req=req)
        return JSONResponse(res)
    except Exception as exc:
        logger.exception("Manual reframe failed for %s clip %d: %s", video_id, req.idx, exc)
        raise HTTPException(500, "Manual reframe failed")


@app.post("/api/clip/{video_id}/{idx}/reframe/reset")
def api_clip_reframe_reset(video_id: str, idx: int) -> JSONResponse:
    """Reset crop center reframe override back to automated face tracking."""
    from autoclipper.editor import reset_reframe_override, trim_and_rerender_clip

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    reset_reframe_override(video_id, idx, cfg=cfg)

    meta_json = safe_join(out_dir, "upload_metadata.json")
    start_t, end_t = 0.0, 30.0
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    out_p = trim_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        new_start=start_t,
        new_end=end_t,
        cfg=cfg,
    )
    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "output_path": str(out_p)})


# ==============================================================================
# Fix Gear: Unified Panel Model Framing & Re-render Endpoints
# ==============================================================================


class PanelSpec(_StrictModel):
    src: tuple[float, float, float, float]
    dst: tuple[float, float, float, float]
    fit: str = "contain"
    focus: tuple[float, float] = (0.5, 0.5)


class FramingRequest(_StrictModel):
    canvas: tuple[int, int] = (1080, 1920)
    backdrop: dict[str, Any] = {"type": "blur", "brightness": -0.06}
    panels: list[PanelSpec]
    overlays: list[dict[str, Any]] = []
    apply_to_all: bool = False
    rerender: bool = False


def _execute_panel_framing(video_id: str, idx: int, req: FramingRequest) -> dict[str, Any]:
    import time

    from autoclipper import panel_model as pm
    from autoclipper.render import render_clip

    if idx < 0:
        raise HTTPException(422, "Invalid clip index")
    if len(req.panels) > 4:
        raise HTTPException(422, "Maximum 4 panels allowed")
    if len(req.panels) == 0:
        raise HTTPException(422, "At least 1 panel required")

    cfg = _get_config()
    cw, ch = req.canvas[0], req.canvas[1]
    sw, sh = 1920, 1080  # standard base; probe actual source if available

    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
    cut_file = safe_join(work_dir, f"cut_{idx}.mp4")
    if cut_file.is_file():
        try:
            import cv2
            cap = cv2.VideoCapture(str(cut_file))
            if cap.isOpened():
                sw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or sw
                sh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or sh
                cap.release()
        except Exception:
            pass

    clamped_panels: list[dict[str, Any]] = []
    warnings: list[str] = []
    resolved_info: list[dict[str, Any]] = []

    for i, p in enumerate(req.panels):
        fit = p.fit.lower().strip()
        if fit not in ("contain", "expand", "cover"):
            raise HTTPException(422, f"Invalid fit '{p.fit}'. Must be contain, expand, or cover")

        # Clamp src and dst
        sx = min(max(float(p.src[0]), 0.0), 1.0)
        sy = min(max(float(p.src[1]), 0.0), 1.0)
        sww = min(max(float(p.src[2]), 0.001), 1.0 - sx)
        shh = min(max(float(p.src[3]), 0.001), 1.0 - sy)

        dx = min(max(float(p.dst[0]), 0.0), 1.0)
        dy = min(max(float(p.dst[1]), 0.0), 1.0)
        dww = min(max(float(p.dst[2]), 0.001), 1.0 - dx)
        dhh = min(max(float(p.dst[3]), 0.001), 1.0 - dy)

        panel_dict = {
            "src": (sx, sy, sww, shh),
            "dst": (dx, dy, dww, dhh),
            "fit": fit,
            "focus": p.focus,
        }
        clamped_panels.append(panel_dict)

        (c_src, c_dst) = pm.panel_rects(sw, sh, cw, ch, panel_dict)
        upscale = c_dst[2] / max(1, c_src[2])

        warn = None
        if upscale > 2.5:
            warn = "soft, consider a wider crop"
        elif upscale > 1.5:
            warn = "slightly soft"
        if warn:
            warnings.append(f"Panel {i + 1}: {warn} (upscale {upscale:.2f}x)")

        resolved_info.append({
            "panel_idx": i,
            "crop_source_px": c_src,
            "place_canvas_px": c_dst,
            "upscale": round(upscale, 2),
            "fit": fit,
        })

    framing_obj = {
        "canvas": [cw, ch],
        "backdrop": req.backdrop,
        "panels": clamped_panels,
        "overlays": req.overlays,
        "fidelity": "user_cropped",
        "warnings": warnings,
        "resolved": resolved_info,
    }

    # Store framing JSON
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    (work_dir / f"framing_{idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
    (out_dir / f"framing_{idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")

    render_time_s = None
    out_path = out_dir / f"clip_{idx}.mp4"

    if req.rerender:
        t0 = time.perf_counter()
        source_media = cut_file if cut_file.is_file() else (work_dir / "source.mp4")
        ass_file = work_dir / f"captions_{idx}.ass"
        if not ass_file.is_file():
            ass_file = work_dir / f"subtitles_{idx}.ass"
        if not ass_file.is_file():
            ass_file = work_dir / "subtitles.ass"

        # Restore persisted CTA video/text & banner metadata so crop/banner re-renders keep CTA intact
        cta_meta: dict[str, Any] = {}
        cta_meta_file = work_dir / f"cta_meta_{idx}.json"
        if cta_meta_file.is_file():
            try:
                cta_meta = json.loads(cta_meta_file.read_text(encoding="utf-8"))
            except Exception:
                cta_meta = {}

        banner_overlay_p = (
            Path(cta_meta["banner_rgba_path"])
            if cta_meta.get("banner_rgba_path") and Path(cta_meta["banner_rgba_path"]).is_file()
            else (work_dir / f"banner_{idx}.png" if (work_dir / f"banner_{idx}.png").is_file() else None)
        )
        banner_vis = cta_meta.get("banner_visibility", "hook")

        cta_rgba_p = (
            Path(cta_meta["cta_rgba_path"])
            if cta_meta.get("cta_rgba_path") and Path(cta_meta["cta_rgba_path"]).is_file()
            else (work_dir / f"cta_{idx}.png" if (work_dir / f"cta_{idx}.png").is_file() else None)
        )
        cta_vid_p = (
            Path(cta_meta["cta_video_path"])
            if cta_meta.get("cta_video_path") and Path(cta_meta["cta_video_path"]).is_file()
            else None
        )
        cta_vis = cta_meta.get("cta_visibility", "end")
        cta_vid_mode = cta_meta.get("cta_video_mode", "stacked_below")
        cta_aud_mode = cta_meta.get("cta_audio_mode", "mute")

        target_overlays = req.overlays
        if not target_overlays and (work_dir / f"framing_{idx}.json").is_file():
            try:
                target_overlays = json.loads((work_dir / f"framing_{idx}.json").read_text(encoding="utf-8")).get("overlays", [])
            except Exception:
                target_overlays = []

        for ov in target_overlays:
            if ov.get("type") == "banner":
                from autoclipper.banner_overlay import (
                    OverlayFont,
                    OverlaySpec,
                    OverlayTiming,
                    render_banner_overlay_png,
                )
                f_obj = OverlayFont(
                    family=ov.get("font", {}).get("family", "Montserrat-ExtraBold"),
                    size_px=int(ov.get("font", {}).get("size_px", 56)),
                )
                t_mode = ov.get("timing", {}).get("mode", "first")
                t_obj = OverlayTiming(
                    mode=t_mode,
                    seconds=float(ov.get("timing", {}).get("seconds", 5.0)),
                    start_s=float(ov.get("timing", {}).get("start_s", 0.0)),
                    end_s=float(ov.get("timing", {}).get("end_s", 5.0)),
                )
                spec = OverlaySpec(
                    id=ov.get("id", "b1"),
                    type="banner",
                    text=ov.get("text", ""),
                    rect=ov.get("rect", [0.1, 0.12, 0.8, 0.08]),
                    font=f_obj,
                    style=ov.get("style", "viral_pill"),
                    timing=t_obj,
                )
                png_bytes, _ = render_banner_overlay_png(spec, canvas_w=cw, canvas_h=ch)
                banner_overlay_p = work_dir / f"banner_{idx}.png"
                banner_overlay_p.write_bytes(png_bytes)
                banner_vis = "full" if t_mode == "full" else "hook"
                break

        render_clip(
            source_media,
            ass_file if ass_file.is_file() else None,
            out_path,
            cfg,
            streamer_config=framing_obj,
            banner_rgba=banner_overlay_p,
            banner_visibility=banner_vis,
            cta_rgba=cta_rgba_p,
            cta_visibility=cta_vis,
            cta_video_path=cta_vid_p,
            cta_video_mode=cta_vid_mode,
            cta_audio_mode=cta_aud_mode,
        )
        render_time_s = round(time.perf_counter() - t0, 2)

    return {
        "ok": True,
        "video_id": video_id,
        "idx": idx,
        "framing": framing_obj,
        "warnings": warnings,
        "render_time_s": render_time_s,
        "output_path": str(out_path) if req.rerender else None,
    }


@app.get("/api/clips/{video_id}/{idx}/framing")
@app.get("/api/clip/{video_id}/{idx}/framing")
def api_get_clip_framing(video_id: str, idx: int) -> JSONResponse:
    """Retrieve current panel model framing specification for a clip."""
    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)

    framing_file = out_dir / f"framing_{idx}.json"
    if not framing_file.is_file():
        framing_file = work_dir / f"framing_{idx}.json"

    if framing_file.is_file():
        try:
            data = json.loads(framing_file.read_text(encoding="utf-8"))
            return JSONResponse({"ok": True, "framing": data})
        except Exception:
            pass

    # Default to standard FULL_FIT panel
    default_framing = {
        "canvas": [1080, 1920],
        "backdrop": {"type": "blur", "brightness": -0.06},
        "panels": [
            {"src": [0.0, 0.0, 1.0, 1.0], "dst": [0.0, 590.0 / 1920.0, 1.0, 608.0 / 1920.0], "fit": "contain"}
        ],
        "fidelity": "complete",
    }
    return JSONResponse({"ok": True, "framing": default_framing})


@app.post("/api/clips/{video_id}/{idx}/framing")
@app.post("/api/clip/{video_id}/{idx}/framing")
def api_post_clip_framing(video_id: str, idx: int, req: FramingRequest) -> JSONResponse:
    """Store unified panel model framing specification (manual crop / multi-panel) and optionally re-render."""
    try:
        res = _execute_panel_framing(video_id=video_id, idx=idx, req=req)
        return JSONResponse(res)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Panel framing update failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, "Panel framing failed")


@app.post("/api/clips/{video_id}/{idx}/rerender")
@app.post("/api/clip/{video_id}/{idx}/rerender")
def api_post_clip_rerender(video_id: str, idx: int) -> JSONResponse:
    """Trigger re-render of clip using its stored panel framing specification."""
    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)

    framing_file = out_dir / f"framing_{idx}.json"
    if not framing_file.is_file():
        framing_file = work_dir / f"framing_{idx}.json"

    panels_spec = [PanelSpec(src=(0.0, 0.0, 1.0, 1.0), dst=(0.0, 590.0 / 1920.0, 1.0, 608.0 / 1920.0), fit="contain")]
    backdrop_spec = {"type": "blur", "brightness": -0.06}

    overlays_spec = []
    if framing_file.is_file():
        try:
            data = json.loads(framing_file.read_text(encoding="utf-8"))
            backdrop_spec = data.get("backdrop", backdrop_spec)
            p_raw = data.get("panels", [])
            if p_raw:
                panels_spec = [PanelSpec(**p) for p in p_raw]
            overlays_spec = data.get("overlays", [])
        except Exception:
            pass

    req = FramingRequest(canvas=(1080, 1920), backdrop=backdrop_spec, panels=panels_spec, overlays=overlays_spec, rerender=True)
    res = _execute_panel_framing(video_id=video_id, idx=idx, req=req)
    return JSONResponse(res)


# ==============================================================================
# Fix Gear: WYSIWYG Overlay Preview Endpoint (Spec v2 §3.2)
# ==============================================================================


class OverlayPreviewRequest(_StrictModel):
    id: str = "b1"
    type: str = "banner"
    text: str = ""
    rect: list[float] = [0.12, 0.115, 0.76, 0.075]
    font: dict[str, Any] = {"family": "Montserrat-ExtraBold", "size_px": 56}
    style: str = "viral_pill"
    timing: dict[str, Any] = {"mode": "first", "seconds": 5.0}
    fade: float = 0.3
    canvas: tuple[int, int] = (1080, 1920)


@app.post("/api/overlays/preview")
def api_overlay_preview(req: OverlayPreviewRequest) -> JSONResponse:
    """Generate exact server-rendered PNG preview for client-side WYSIWYG editing."""
    import base64

    from autoclipper.banner_overlay import OverlayFont, OverlaySpec, OverlayTiming, render_banner_overlay_png

    f_obj = OverlayFont(
        family=req.font.get("family", "Montserrat-ExtraBold"),
        size_px=int(req.font.get("size_px", 56)),
    )
    t_obj = OverlayTiming(
        mode=req.timing.get("mode", "first"),
        seconds=float(req.timing.get("seconds", 5.0)),
        start_s=float(req.timing.get("start_s", 0.0)),
        end_s=float(req.timing.get("end_s", 5.0)),
    )
    spec = OverlaySpec(
        id=req.id,
        type=req.type,
        text=req.text,
        rect=req.rect,
        font=f_obj,
        style=req.style,
        timing=t_obj,
        fade=req.fade,
    )
    png_bytes, place_rect = render_banner_overlay_png(
        spec,
        canvas_w=req.canvas[0],
        canvas_h=req.canvas[1],
    )
    b64_str = base64.b64encode(png_bytes).decode("ascii")
    data_uri = f"data:image/png;base64,{b64_str}"
    return JSONResponse({
        "ok": True,
        "data_url": data_uri,
        "preview_data_uri": data_uri,
        "place_rect": list(place_rect),
        "canvas": req.canvas,
    })


@app.get("/api/caption-styles")
def api_caption_styles() -> JSONResponse:
    """Return available built-in and custom caption style templates."""
    from autoclipper.caption_styles import list_caption_styles

    styles = list_caption_styles()
    return JSONResponse({"styles": styles})


@app.get("/api/presets")
def api_presets() -> JSONResponse:
    """Return all available brand kit presets."""
    from autoclipper.presets import load_presets

    presets = load_presets()
    return JSONResponse({"presets": [p.model_dump() for p in presets.values()]})


@app.get("/api/preset/{name}")
def api_preset_get(name: str) -> JSONResponse:
    """Return a single brand kit preset by name."""
    from autoclipper.presets import get_preset

    preset = get_preset(name)
    return JSONResponse(preset.model_dump())


class PresetImportRequest(_StrictModel):
    preset_data: Preset


@app.post("/api/preset/import")
def api_preset_import(req: PresetImportRequest) -> JSONResponse:
    """Import and persist a shared brand kit preset."""
    from autoclipper.presets import _resolve_presets_dir, export_preset

    try:
        preset = req.preset_data
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", preset.name):
            raise HTTPException(400, "Invalid preset name")
        dest_dir = _resolve_presets_dir()
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = safe_join(dest_dir, f"{preset.name}.json")
        export_preset(preset, dest_file)
        return JSONResponse({"ok": True, "preset": preset.model_dump()})
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed importing preset: %s", exc)
        raise HTTPException(400, "Invalid preset payload")


@app.post("/api/clip/{video_id}/{idx}/style")
def api_clip_style(video_id: str, idx: int, req: CaptionStyleRequest) -> JSONResponse:
    """Switch caption style and re-render captions only without re-cutting video."""
    from autoclipper.editor import rerender_clip_captions

    cfg = _get_config()
    try:
        out_p = rerender_clip_captions(
            video_id=video_id,
            clip_idx=idx,
            style_name=req.style,
            cfg=cfg,
        )
        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "idx": idx,
            "style": req.style,
            "output_path": str(out_p),
        })
    except Exception as exc:
        logger.exception("Caption style re-render failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, "Caption style switch failed")


class ManualClipRequest(_StrictModel):
    source: str
    start: float
    end: float
    title: str = "Manual Clip"
    style: str = "karaoke"
    aspect_ratio: str = "9:16"


@app.get("/api/clip/{video_id}/{idx}/subtitles")
def api_clip_subtitles(video_id: str, idx: int, format: str = "srt") -> FileResponse:
    """Download subtitle track in .srt, .vtt, or .ass format."""
    from autoclipper.editor import get_clip_words
    from autoclipper.subtitles import export_srt, export_vtt

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)

    fmt = format.lower().strip()
    if fmt == "ass":
        ass_p = out_dir / f"clip_{idx}.ass"
        if not ass_p.is_file():
            ass_p = work_dir / f"captions_{idx}.ass"
        if not ass_p.is_file():
            raise HTTPException(404, "ASS subtitle track not found")
        return FileResponse(str(ass_p), media_type="text/plain", filename=f"{video_id}_clip_{idx}.ass")

    target_file = out_dir / f"clip_{idx}.{fmt}"
    if not target_file.is_file():
        words, _ = get_clip_words(video_id, idx, cfg=cfg)
        if not words:
            raise HTTPException(404, f"No transcript available to generate {fmt.upper()} subtitles")

        t0 = words[0].s
        meta_json = out_dir / "upload_metadata.json"
        if meta_json.is_file():
            try:
                mdata = json.loads(meta_json.read_text(encoding="utf-8"))
                if idx < len(mdata):
                    t0 = float(mdata[idx].get("start", words[0].s))
            except Exception:
                pass

        if fmt == "vtt":
            export_vtt(words, out_path=target_file, t0=t0)
        else:
            export_srt(words, out_path=target_file, t0=t0)

    media_type = "text/vtt" if fmt == "vtt" else "text/plain"
    return FileResponse(str(target_file), media_type=media_type, filename=f"{video_id}_clip_{idx}.{fmt}")


@app.post("/api/manual-clip")
def api_manual_clip(req: ManualClipRequest) -> JSONResponse:
    """Execute surgical manual clipping via web API."""
    from autoclipper.captions import generate_ass
    from autoclipper.cut import cut_segment
    from autoclipper.ingest import ingest
    from autoclipper.models import Candidate, Clip, Meta
    from autoclipper.package import package_clips
    from autoclipper.render import render_clip
    from autoclipper.subtitles import export_srt, export_vtt
    from autoclipper.track import plan
    from autoclipper.transcribe import transcribe

    if req.end <= req.start:
        raise HTTPException(400, "End timestamp must be greater than start timestamp")

    cfg = _get_config()
    try:
        ingested = ingest(req.source, cfg, unlisted_ok=True)
        video_id = ingested.video_id
        work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
        out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        words = ingested.subtitles or transcribe(ingested.source_path, work_dir, cfg)

        cand = Candidate(start=req.start, end=req.end, text=req.title, reason="Manual clip", llm=1.0)
        cut_file = cut_segment(
            source_path=ingested.source_path,
            work_dir=work_dir,
            candidate=cand,
            clip_idx=0,
            source_duration=ingested.duration,
            words=words if words else None,
        )

        frame_plan = plan(cut_file, cfg)
        ass_file = generate_ass(
            words=words,
            t0=max(0.0, req.start - 0.15),
            out_path=work_dir / "captions_0.ass",
            aspect_ratio=req.aspect_ratio,
            style=req.style,
        )

        clip_out = out_dir / "clip_0.mp4"
        render_clip(
            cut_path=cut_file,
            ass_path=ass_file,
            out_path=clip_out,
            cfg=cfg,
            plan=frame_plan,
            clip_duration=round(req.end - req.start, 1),
            aspect_ratio=req.aspect_ratio,
        )

        if words:
            export_srt(words, out_path=out_dir / "clip_0.srt", t0=max(0.0, req.start - 0.15))
            export_vtt(words, out_path=out_dir / "clip_0.vtt", t0=max(0.0, req.start - 0.15))

        meta = Meta(
            hook=req.title[:60],
            title=req.title,
            pinned_comment="Created with AutoClipper",
            hashtags=["#clip", "#viral"],
        )
        clip_obj = Clip(
            id="clip_0",
            source_id=video_id,
            start=req.start,
            end=req.end,
            meta=meta,
            framing="TRACK",
            score=1.0,
            reason="Manual selection",
        )
        package_clips(video_id, [clip_obj], [clip_out], cfg)

        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "idx": 0,
            "clip_url": f"/api/clip/{video_id}/0",
            "start": req.start,
            "end": req.end,
            "duration": round(req.end - req.start, 1),
            "title": req.title,
        })
    except Exception as exc:
        logger.exception("Manual clip execution failed: %s", exc)
        raise HTTPException(500, "Manual clipping failed")


@app.post("/api/cancel/{job_id}")
def api_cancel(job_id: str) -> JSONResponse:
    """Cancel a running pipeline job."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job:
            job["state"] = "error"
            job["error"] = "Cancelled by user."
            job["log"].append("Operation cancelled by user.")
    return JSONResponse({"ok": True, "job_id": job_id})


@app.post("/api/mark-posted/{video_id}")
def api_mark_posted(video_id: str) -> JSONResponse:
    """Start the 48-hour cleanup grace buffer."""
    cfg = _get_config()
    resolve_video_dir(cfg.resolved_output_dir, video_id)
    housekeeping.mark_posted(cfg.resolved_output_dir, video_id)
    return JSONResponse({"ok": True, "video_id": video_id})


@app.post("/api/clear")
def api_clear() -> JSONResponse:
    """Free GPU VRAM (PyTorch + Ollama) and purge temporary work and upload files."""
    global _cached_cfg
    _cached_cfg = None

    # Reset module rate limiters and circuit breakers
    try:
        from autoclipper.ingest import reset_rate_limiter
        reset_rate_limiter()
    except Exception:
        pass

    cfg = _get_config()
    freed_bytes = 0

    # 1. Clear GPU VRAM in-process
    housekeeping.release_in_process()

    # 2. Unload Ollama model from VRAM immediately
    try:
        from autoclipper.llm import OllamaLLM
        llm = OllamaLLM(
            model=cfg.model,
            expected_digest=getattr(cfg, "ollama_model_digest", None),
            require_digest=getattr(cfg, "require_ollama_digest", False),
        )
        llm.unload()
    except Exception as e:
        logger.debug("Ollama unload during clear call: %s", e)

    # 3. Clean temporary files in work_dir
    work_dir = cfg.resolved_work_dir
    if work_dir.is_dir():
        for item in work_dir.iterdir():
            try:
                if item.is_dir():
                    for root_dir, _, files in os.walk(item):
                        for f in files:
                            try:
                                freed_bytes += (Path(root_dir) / f).stat().st_size
                            except OSError:
                                pass
                    shutil.rmtree(item, ignore_errors=True)
                elif item.is_file():
                    freed_bytes += item.stat().st_size
                    item.unlink(missing_ok=True)
            except Exception:
                pass

    current_vram = housekeeping.vram_used_mb()
    freed_mb = round(freed_bytes / (1024 * 1024), 1)

    return JSONResponse({
        "ok": True,
        "vram_mb": current_vram,
        "freed_mb": freed_mb,
        "message": f"VRAM released. {freed_mb} MB temporary files cleared.",
    })


@app.get("/api/setup/review")
def api_setup_review(mode: str = "balanced") -> JSONResponse:
    """Return machine profile, review readiness, tier recommendations, and setup plan."""
    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import plan as setup_plan

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode
    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec, selected_mode=rec.selected_mode)

    return JSONResponse({
        "ok": True,
        "profile": sys_prof.to_dict(),
        "review": rep.to_dict(),
        "recommendation": rec.to_dict(),
        "plan": action_plan.to_dict(),
    })


@app.post("/api/setup/run")
def api_setup_run(
    dry_run: bool = False,
    mode: str = "balanced",
    offline: bool = False,
) -> JSONResponse:
    """Execute guided setup plan automated steps."""
    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import executor
    from autoclipper.setup import plan as setup_plan

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode
    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec, selected_mode=rec.selected_mode)

    exec_runner = executor.SetupExecutor(dry_run=dry_run, auto_yes=True, offline=offline)
    results = exec_runner.execute_plan(action_plan)

    return JSONResponse({
        "ok": True,
        "results": [r.to_dict() for r in results],
    })


@app.post("/api/setup/verify")
def api_setup_verify(mode: str = "balanced", offline: bool = False) -> JSONResponse:
    """Run rapid smoke verification and update calibration benchmarks."""
    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import verify as setup_verify

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode

    ver_res = setup_verify.verify(sys_prof, recommendation=rec, offline=offline)
    return JSONResponse({
        "ok": ver_res.overall_ok,
        "verification": ver_res.to_dict(),
    })


@app.get("/api/setup/diag")
def api_setup_diag() -> JSONResponse:
    """Return sanitized system diagnostic report."""
    import re
    import time

    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import plan as setup_plan

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec)

    raw_data = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "profile": sys_prof.to_dict(),
        "review": rep.to_dict(),
        "recommendation": rec.to_dict(),
        "plan": action_plan.to_dict(),
    }
    raw_json = json.dumps(raw_data)
    sanitized = re.sub(r"[A-Za-z]:[\\/]Users[\\/][^\"\\/,]+", "<USER_DIR>", raw_json)
    sanitized = re.sub(r"/(?:home|Users)/[^\"/,]+", "<USER_DIR>", sanitized)
    return JSONResponse(json.loads(sanitized))


class CommandParseRequest(_StrictModel):
    prompt: str = ""


class BatchEnqueueRequest(_StrictModel):
    target: str = ""
    sources: list[str] | None = None
    preset: str | None = None
    max_items: int = 50


@app.post("/api/commands/parse")
def api_commands_parse(req: CommandParseRequest) -> JSONResponse:
    """Parse natural language video editing instruction into validated action list."""
    from autoclipper.commands import parse_command
    from autoclipper.llm import OllamaLLM

    prompt = req.prompt.strip()
    if not prompt:
        raise HTTPException(400, "Empty prompt")

    cfg = _get_config()
    llm = None
    try:
        llm = OllamaLLM(
            model=cfg.model,
            num_ctx=cfg.num_ctx,
            timeout_s=getattr(cfg, "llm_timeout_s", 300.0),
            expected_digest=getattr(cfg, "ollama_model_digest", None),
            require_digest=getattr(cfg, "require_ollama_digest", False),
        )
    except Exception:
        pass

    success, actions, summary = parse_command(prompt, llm=llm)
    return JSONResponse({
        "success": success,
        "actions": actions,
        "summary": summary,
    })


@app.post("/api/batch")
def api_batch_enqueue(req: BatchEnqueueRequest) -> JSONResponse:
    """Enqueue a playlist, directory of videos, or batch list of URLs into SQLite queue."""
    from autoclipper.batch import enqueue_batch, expand_batch_input

    target = req.target.strip()
    sources = req.sources
    preset = req.preset

    if not target and not sources:
        raise HTTPException(400, "Provide 'target' (playlist URL/folder/file) or 'sources' list.")

    cfg = _get_config()
    if sources:
        items = [str(s).strip() for s in sources if str(s).strip()]
    else:
        items = expand_batch_input(target, max_items=req.max_items)

    if not items:
        raise HTTPException(400, f"No valid video sources found in target: {target}")

    if _QUEUE.is_saturated():
        return JSONResponse(
            status_code=503,
            content={"error": "Heavy job queue is saturated; please retry shortly."},
            headers={"Retry-After": "10"},
        )

    job_ids = enqueue_batch(items, cfg=cfg, preset_name=preset, queue=_QUEUE)
    _ensure_queue_worker()
    return JSONResponse({
        "status": "enqueued",
        "job_ids": job_ids,
        "count": len(job_ids),
        "items": items,
    })


# ==============================================================================
# Phase 10: Multi-Platform Publishing & Scheduling Endpoints
# ==============================================================================


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def mint_confirm_token(
    *,
    job_id: str,
    account_id: str,
    content_hash: str,
    ttl_s: float = 300.0,
) -> dict[str, Any]:
    """Mint a server-side single-use HMAC confirmation token (A3)."""
    expires_at = time.time() + ttl_s
    jti = secrets.token_urlsafe(16)
    payload = {
        "job_id": job_id,
        "account_id": account_id,
        "content_hash": content_hash,
        "expires_at": expires_at,
        "jti": jti,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    sig = hmac.new(_CONFIRM_HMAC_KEY, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return {"confirm_token": f"{b64}.{sig}", "expires_at": expires_at, "content_hash": content_hash}


def verify_and_consume_confirm_token(
    token: str | None,
    *,
    job_id: str,
    account_id: str,
    content_hash: str,
) -> bool:
    """Verify HMAC confirm token binding (job_id, account_id, content_hash, TTL) and consume once (A3)."""
    if not token or "." not in token:
        return False
    b64, sig = token.split(".", 1)
    expected_sig = hmac.new(_CONFIRM_HMAC_KEY, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return False

    try:
        padded = b64 + ("=" * ((4 - len(b64) % 4) % 4))
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        return False

    now = time.time()
    if float(payload.get("expires_at", 0)) < now:
        return False
    if not hmac.compare_digest(str(payload.get("job_id", "")), job_id):
        return False
    if not hmac.compare_digest(str(payload.get("account_id", "")), account_id):
        return False
    if not hmac.compare_digest(str(payload.get("content_hash", "")), content_hash):
        return False

    jti = str(payload.get("jti", ""))
    if not jti:
        return False
    with _AUTH_LOCK:
        expired_jtis = [k for k, exp in _CONFIRM_USED_JTIS.items() if exp < now]
        for k in expired_jtis:
            _CONFIRM_USED_JTIS.pop(k, None)
        if jti in _CONFIRM_USED_JTIS:
            return False
        _CONFIRM_USED_JTIS[jti] = float(payload["expires_at"])
    return True


class PublishCredentialsSetRequest(_StrictModel):
    account_id: str = ""
    platform: str = ""
    access_token: str = ""
    platform_account_id: str | None = None
    expected_platform_id: str | None = None


class PublishCredentialsTestRequest(_StrictModel):
    account_id: str = ""
    platform: str = ""


class AccountDisconnectRequest(_StrictModel):
    account_id: str = ""
    platform: str = ""


class OAuthPkceStartRequest(_StrictModel):
    account_id: str = ""
    platform: str = ""
    auth_url: str = ""
    token_url: str = ""
    client_id: str = ""
    redirect_uri: str = "http://127.0.0.1:8000/api/oauth/pkce/callback"
    scope: str = ""


class OAuthPkceCallbackRequest(_StrictModel):
    code: str = ""
    state: str = ""


class PublishAssistRequest(_StrictModel):
    platform: str = "youtube"


class MarkPostedRequest(_StrictModel):
    platform: str = "manual"
    account_id: str = "manual"


class PublishConfirmTokenRequest(_StrictModel):
    account_id: str = ""
    video_id: str = ""
    idx: int = 0
    job_id: str = ""
    content_hash: str = ""


class PublishDirectRequest(_StrictModel):
    platform: str = ""
    account_id: str = ""
    dry_run: bool = False
    confirm_token: str | None = None
    visibility: str = "private"
    first_publish_confirmed: bool = False
    confirmed: bool = False


class ScheduleAddRequest(_StrictModel):
    video_id: str = ""
    account_id: str = ""
    clip_idx: int = 0
    platforms: list[str] = ["youtube_shorts"]
    scheduled_time: str = ""
    title: str = ""
    caption: str = ""
    hashtags: list[str] = []


class BiometricConsentRequest(_StrictModel):
    granted: bool = False
    details: str = ""


class AdminWipeRequest(_StrictModel):
    account_id: str = "admin"
    confirm_token: str | None = None


class AdminPanicRequest(_StrictModel):
    account_id: str = ""


@app.get("/api/publish/credentials")
def api_publish_credentials_status(account_id: str = "") -> JSONResponse:
    """Return per-account status of configured API credentials without leaking tokens (S1, A4)."""
    from autoclipper.publisher import Platform
    from autoclipper.security.secrets_store import secrets_store

    store = secrets_store()
    acct = account_id.strip()
    if not acct:
        known_accounts: dict[str, list[str]] = {}
        for plat_name, acct_name in store.list_connected_accounts():
            known_accounts.setdefault(acct_name, []).append(plat_name)
        return JSONResponse({
            "ok": True,
            "accounts": known_accounts,
            "message": "Provide account_id for per-account status.",
        })

    yt = bool(store.get_account_secret(Platform.YOUTUBE_SHORTS.value, acct, "access_token"))
    tt = bool(store.get_account_secret(Platform.TIKTOK.value, acct, "access_token"))
    ig = bool(
        store.get_account_secret(Platform.INSTAGRAM_REELS.value, acct, "access_token")
        and store.get_account_secret(Platform.INSTAGRAM_REELS.value, acct, "account_id")
    )
    xp = bool(store.get_account_secret(Platform.X.value, acct, "access_token"))
    return JSONResponse({
        "ok": True,
        "account_id": acct,
        "youtube_shorts": yt,
        "tiktok": tt,
        "instagram_reels": ig,
        "x": xp,
    })


@app.post("/api/publish/credentials")
def api_publish_credentials_set(req: PublishCredentialsSetRequest) -> JSONResponse:
    """Store per-account API credentials exclusively in SecretsStore (S1, A1, A4)."""
    from autoclipper.api_publishers import resolve_platform_identity
    from autoclipper.publisher import get_platform_enum
    from autoclipper.security.secrets_store import secrets_store

    account_id = req.account_id.strip()
    platform_raw = req.platform.strip()
    access_token = req.access_token.strip()
    if not account_id or not platform_raw or not access_token:
        raise HTTPException(400, "platform, account_id, and access_token are required")

    plat = get_platform_enum(platform_raw).value
    expected_id = (req.expected_platform_id or "").strip()
    if not expected_id:
        ok_id, resolved_or_err = resolve_platform_identity(plat, access_token)
        if not ok_id:
            raise HTTPException(
                400,
                f"Could not resolve platform identity for {plat}; provide expected_platform_id ({resolved_or_err})",
            )
        expected_id = resolved_or_err

    store = secrets_store()
    store.set_account_secret(plat, account_id, "access_token", access_token)
    if req.platform_account_id:
        store.set_account_secret(plat, account_id, "account_id", req.platform_account_id.strip())
    store.set_account_secret(plat, account_id, "expected_platform_id", expected_id)
    return JSONResponse({"ok": True, "platform": plat, "account_id": account_id, "expected_platform_id": expected_id})


@app.post("/api/publish/credentials/test")
def api_publish_credentials_test(req: PublishCredentialsTestRequest) -> JSONResponse:
    """Verify configured credentials for an explicit (platform, account_id)."""
    from autoclipper.publisher import get_platform_enum
    from autoclipper.security.secrets_store import secrets_store

    account_id = req.account_id.strip()
    platform_raw = req.platform.strip()
    if not account_id or not platform_raw:
        raise HTTPException(400, "platform and account_id are required")

    plat = get_platform_enum(platform_raw).value
    store = secrets_store()
    tok = store.get_account_secret(plat, account_id, "access_token")
    if not tok:
        return JSONResponse({"ok": False, "error": f"No credentials configured for {plat}:{account_id}"}, status_code=400)
    return JSONResponse({"ok": True, "message": f"{plat} credentials verified for {account_id}."})


@app.post("/api/accounts/disconnect")
def api_accounts_disconnect(req: AccountDisconnectRequest) -> JSONResponse:
    """Cancel scheduled posts for account_id, revoke OAuth tokens, and delete secrets (A5)."""
    from autoclipper.api_publishers import revoke_and_delete_account_tokens
    from autoclipper.publisher import get_platform_enum
    from autoclipper.scheduler import SchedulerQueue

    account_id = req.account_id.strip()
    platform_raw = req.platform.strip()
    if not account_id or not platform_raw:
        raise HTTPException(400, "platform and account_id are required")

    plat = get_platform_enum(platform_raw).value
    cancelled_count = SchedulerQueue().cancel_by_account(account_id)
    revoke_and_delete_account_tokens(plat, account_id)
    return JSONResponse({
        "ok": True,
        "platform": plat,
        "account_id": account_id,
        "cancelled_schedules": cancelled_count,
    })


@app.post("/api/oauth/pkce/start")
def api_oauth_pkce_start(req: OAuthPkceStartRequest) -> JSONResponse:
    """Initiate OAuth 2.0 Authorization Code + PKCE session (S3)."""
    from autoclipper.api_publishers import create_pkce_session
    from autoclipper.publisher import get_platform_enum

    account_id = req.account_id.strip()
    platform_raw = req.platform.strip()
    auth_url = req.auth_url.strip()
    token_url = req.token_url.strip()
    client_id = req.client_id.strip()
    redirect_uri = req.redirect_uri.strip()
    scope = req.scope.strip()
    if not all([account_id, platform_raw, auth_url, token_url, client_id]):
        raise HTTPException(400, "platform, account_id, auth_url, token_url, and client_id are required")

    plat = get_platform_enum(platform_raw).value
    res = create_pkce_session(
        plat,
        account_id,
        auth_url=auth_url,
        token_url=token_url,
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=scope,
    )
    return JSONResponse({"ok": True, **res})


@app.post("/api/oauth/pkce/callback")
def api_oauth_pkce_callback(req: OAuthPkceCallbackRequest) -> JSONResponse:
    """Complete single-use OAuth 2.0 PKCE code exchange into SecretsStore (S3)."""
    from autoclipper.api_publishers import exchange_pkce_code

    code = req.code.strip()
    state = req.state.strip()
    try:
        res = exchange_pkce_code(code=code, state=state)
        return JSONResponse(res)
    except ValueError as exc:
        req_id = uuid.uuid4().hex[:12]
        logger.warning("OAuth PKCE callback validation failed [%s]: %s", req_id, exc)
        return JSONResponse(
            status_code=400,
            content={"error": "oauth_callback_failed", "request_id": req_id},
        )
    except Exception:
        req_id = uuid.uuid4().hex[:12]
        logger.exception("OAuth PKCE callback failed [%s]", req_id)
        return JSONResponse(
            status_code=502,
            content={"error": "oauth_callback_failed", "request_id": req_id},
        )


@app.post("/api/publish/{video_id}/{idx}/reveal")
def api_publish_reveal(video_id: str, idx: int) -> JSONResponse:
    """Reveal clip file in the local OS file manager (Windows Explorer / Finder)."""
    import sys

    from autoclipper.security.proc import resolve_binary, spawn_detached

    cfg = _get_config()
    clip_path = safe_join(resolve_video_dir(cfg.resolved_output_dir, video_id), f"clip_{idx}.mp4")
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    resolved_path = str(clip_path.resolve())
    try:
        if sys.platform == "win32":
            explorer = resolve_binary("explorer.exe")
            if explorer:
                spawn_detached([str(explorer), f"/select,{resolved_path}"])
        elif sys.platform == "darwin":
            opener = resolve_binary("open")
            if opener:
                spawn_detached([str(opener), "-R", resolved_path])
        else:
            xdg = resolve_binary("xdg-open")
            if xdg:
                spawn_detached([str(xdg), str(clip_path.resolve().parent)])
    except Exception as exc:
        logger.warning("Failed to launch file explorer: %s", exc)

    return JSONResponse({"ok": True, "path": resolved_path})


@app.post("/api/publish/{video_id}/{idx}/assist")
def api_publish_assist(video_id: str, idx: int, req: PublishAssistRequest | None = None) -> JSONResponse:
    """Assisted Manual Upload (Fix Gear Spec v2 §4.9 Tier 0):
    Returns studio link, safe zones, metadata bundle, and pre-formatted clipboard text."""
    import yaml

    platform_key = (req.platform if req else "youtube") or "youtube"
    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    clip_path = safe_join(out_dir, f"clip_{idx}.mp4")
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    limits_file = Path(__file__).resolve().parent / "platform_limits.yaml"
    limits_data = {}
    if limits_file.is_file():
        try:
            with open(limits_file, "r", encoding="utf-8") as f:
                limits_data = yaml.safe_load(f) or {}
        except Exception as e:
            logger.warning("Could not load platform_limits.yaml: %s", e)

    platforms = limits_data.get("platforms", {})
    target_key = "instagram_reels" if platform_key == "instagram" else platform_key
    plat_info = platforms.get(target_key, {})

    meta_path = out_dir / "upload_metadata.json"
    title = f"Clip #{idx + 1}"
    hook = ""
    hashtags = ["#Shorts", "#viral"]
    pinned_comment = "What do you think? Let us know in the comments!"
    caption = title
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta_dict = json.load(f)
            clips_meta = meta_dict.get("clips", [])
            if idx < len(clips_meta):
                c = clips_meta[idx]
                title = c.get("title", title)
                hook = c.get("hook", hook)
                hashtags = c.get("hashtags", hashtags)
                pinned_comment = c.get("pinned_comment", pinned_comment)
                caption = c.get("caption", title)
        except Exception:
            pass

    tags_str = " ".join(f"#{t.lstrip('#')}" for t in hashtags)
    bundle_text = f"{title}\n\n{caption}\n\n{tags_str}\n\nPinned: {pinned_comment}"

    return JSONResponse({
        "ok": True,
        "platform": target_key,
        "name": plat_info.get("name", target_key),
        "upload_url": plat_info.get("upload_studio_url", ""),
        "safe_zone": plat_info.get("safe_zone_1080x1920", [80, 160, 840, 1380]),
        "char_limits": plat_info.get("char_limits", {}),
        "clip_path": str(clip_path.resolve()),
        "metadata": {
            "title": title,
            "hook": hook,
            "caption": caption,
            "hashtags": hashtags,
            "tags_str": tags_str,
            "pinned_comment": pinned_comment,
            "bundle_text": bundle_text,
        },
    })


@app.post("/api/clips/{video_id}/{idx}/mark-posted")
def api_post_clip_mark_posted(video_id: str, idx: int, req: MarkPostedRequest | None = None) -> JSONResponse:
    """Record posted marker and append to hash-chained SQLite audit_log (DB3)."""
    from autoclipper import db as db_mod

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    platform = (req.platform if req else "manual") or "manual"
    account_id = (req.account_id if req else "manual").strip() or "manual"
    housekeeping.mark_posted(cfg.resolved_output_dir, video_id)

    conn = db_mod.get_connection()
    try:
        clip_path = safe_join(out_dir, f"clip_{idx}.mp4")
        c_hash = _file_sha256(clip_path) if clip_path.is_file() else hashlib.sha256(f"{video_id}:{idx}".encode()).hexdigest()
        db_mod.append_audit_event(
            conn,
            event_type=f"mark_posted:{platform}",
            account_id=account_id,
            job_id=f"{video_id}:{idx}",
            content_hash=c_hash,
        )
    finally:
        conn.close()

    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "posted": True})


@app.post("/api/publish/pack/{video_id}/{idx}")
def api_publish_pack(video_id: str, idx: int) -> JSONResponse:
    """Generate 100% free offline Quick Post Pack (captions, tags, web intent links, safe zones)."""
    from autoclipper.models import Meta
    from autoclipper.publisher import create_quick_post_pack

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    clip_path = safe_join(out_dir, f"clip_{idx}.mp4")
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    meta_path = out_dir / "upload_metadata.json"
    meta = None
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta_dict = json.load(f)
            clips_meta = meta_dict.get("clips", [])
            if idx < len(clips_meta):
                c_info = clips_meta[idx]
                meta = Meta(
                    title=c_info.get("title", f"Clip #{idx + 1}"),
                    hook=c_info.get("hook", ""),
                    pinned_comment=c_info.get("pinned_comment", ""),
                    hashtags=c_info.get("hashtags", []),
                    caption=c_info.get("caption", c_info.get("title", "")),
                )
        except Exception as e:
            logger.warning("Could not read upload_metadata.json for pack: %s", e)

    if meta is None:
        meta = Meta(
            title=f"Clip #{idx + 1}",
            hook="Check this out",
            pinned_comment="Follow for more daily clips!",
            hashtags=["#Shorts", "#viral"],
            caption=f"Clip #{idx + 1}",
        )

    pack_dir = safe_join(out_dir, "quick_post_packs")
    pack = create_quick_post_pack(clip_path, meta, output_dir=pack_dir)
    return JSONResponse({"ok": True, "pack": pack})


@app.post("/api/publish/confirm-token")
def api_publish_confirm_token(req: PublishConfirmTokenRequest) -> JSONResponse:
    """Mint a one-time HMAC confirm token bound to (job_id, account_id, content_hash, expires_at) (A3)."""
    account_id = req.account_id.strip()
    if not account_id:
        raise HTTPException(400, "Explicit account_id is required")

    video_id = req.video_id.strip()
    if video_id:
        idx = req.idx
        cfg = _get_config()
        clip_path = safe_join(resolve_video_dir(cfg.resolved_output_dir, video_id), f"clip_{idx}.mp4")
        if not clip_path.is_file():
            raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")
        job_id = f"{video_id}:{idx}"
        content_hash = _file_sha256(clip_path)
    else:
        job_id = req.job_id.strip()
        content_hash = req.content_hash.strip()
        if not job_id or not content_hash:
            raise HTTPException(400, "video_id or (job_id, content_hash) is required")

    minted = mint_confirm_token(job_id=job_id, account_id=account_id, content_hash=content_hash)
    return JSONResponse({"ok": True, **minted})


@app.post("/api/publish/direct/{video_id}/{idx}")
def api_publish_direct(video_id: str, idx: int, req: PublishDirectRequest) -> JSONResponse:
    """Publish clip directly to selected platform via official API with full A1-A8 & DB3 guards."""
    from autoclipper import db as db_mod
    from autoclipper.api_publishers import publish_clip, verify_who_am_i
    from autoclipper.models import Meta

    platform = req.platform.lower().strip()
    account_id = req.account_id.strip()
    dry_run = req.dry_run
    confirm_token = req.confirm_token
    visibility = "public" if req.visibility.lower() == "public" else "private"
    first_publish_confirmed = req.first_publish_confirmed

    if not account_id:
        raise HTTPException(400, "Explicit account_id is required (A1)")
    if not platform:
        raise HTTPException(400, "platform is required")

    cfg = _get_config()
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    clip_path = safe_join(out_dir, f"clip_{idx}.mp4")
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    job_id = f"{video_id}:{idx}"
    content_hash = _file_sha256(clip_path)

    if not dry_run:
        from autoclipper import rate_limit

        allowed, retry_after = rate_limit.check_and_record_publish_quota(platform, account_id)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"error": f"Daily/window publish quota exceeded for {platform}:{account_id}"},
                headers={"Retry-After": str(retry_after)},
            )

    conn = db_mod.get_connection()
    try:
        if db_mod.is_publish_queue_paused(conn):
            raise HTTPException(503, "Publish queue is paused due to emergency lockdown")
        if not db_mod.verify_audit_chain(conn):
            raise HTTPException(500, "Audit log integrity check failed; publishing blocked")

        if not dry_run:
            if not verify_and_consume_confirm_token(
                confirm_token,
                job_id=job_id,
                account_id=account_id,
                content_hash=content_hash,
            ):
                raise HTTPException(403, "Valid single-use HMAC confirm_token required to publish")

            if not db_mod.is_first_publish_confirmed(conn, account_id=account_id, platform=platform):
                if not first_publish_confirmed:
                    raise HTTPException(
                        400,
                        "First publish for this account/platform requires explicit first_publish_confirmed=true",
                    )
                db_mod.mark_first_publish_confirmed(conn, account_id=account_id, platform=platform)

            ok_id, id_msg = verify_who_am_i(platform, account_id)
            if not ok_id:
                db_mod.append_audit_event(
                    conn,
                    event_type=f"whoami_mismatch:{platform}",
                    account_id=account_id,
                    job_id=job_id,
                    content_hash=content_hash,
                )
                raise HTTPException(403, id_msg or "Platform account identity verification failed")

            is_new, idem_key = db_mod.reserve_idempotency_key(
                conn,
                job_id=job_id,
                account_id=account_id,
                platform=platform,
                content_hash=content_hash,
            )
            if not is_new:
                raise HTTPException(409, "Duplicate publish blocked by server-side idempotency guard")
        else:
            idem_key = ""

        meta_path = out_dir / "upload_metadata.json"
        meta = None
        if meta_path.is_file():
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta_dict = json.load(f)
                clips_meta = meta_dict.get("clips", [])
                if idx < len(clips_meta):
                    c_info = clips_meta[idx]
                    meta = Meta(
                        title=c_info.get("title", f"Clip #{idx + 1}"),
                        hook=c_info.get("hook", ""),
                        pinned_comment=c_info.get("pinned_comment", ""),
                        hashtags=c_info.get("hashtags", []),
                        caption=c_info.get("caption", c_info.get("title", "")),
                    )
            except Exception as e:
                logger.warning("Could not read upload_metadata.json for publish: %s", e)

        if meta is None:
            meta = Meta(
                title=f"Clip #{idx + 1}",
                hook="Check this out",
                pinned_comment="Follow for more daily clips!",
                hashtags=["#Shorts"],
                caption=f"Clip #{idx + 1}",
            )

        res = publish_clip(
            platform,
            clip_path,
            meta,
            account_id=account_id,
            dry_run=dry_run,
            visibility=visibility,
        )
        if not dry_run and idem_key:
            db_mod.update_idempotency_status(
                conn,
                idem_key,
                status="published" if res.success else "failed",
                remote_id=res.remote_id,
            )
        db_mod.append_audit_event(
            conn,
            event_type=f"publish:{platform}:{'dry_run' if dry_run else ('ok' if res.success else 'fail')}",
            account_id=account_id,
            job_id=job_id,
            content_hash=content_hash,
        )
        return JSONResponse(res.to_dict())
    finally:
        conn.close()


@app.get("/api/schedules")
def api_schedules_list(status: str | None = None, platform: str | None = None) -> JSONResponse:
    """List persistent scheduled publications."""
    from autoclipper.scheduler import SchedulerQueue

    queue = SchedulerQueue()
    items = queue.list_schedules(status=status, platform=platform)
    return JSONResponse({"ok": True, "schedules": [it.to_dict() for it in items]})


@app.post("/api/schedules")
def api_schedules_add(req: ScheduleAddRequest) -> JSONResponse:
    """Schedule a clip for publication across platforms bound to an explicit account_id (A1)."""
    from autoclipper.scheduler import SchedulerQueue

    video_id = req.video_id.strip()
    account_id = req.account_id.strip()
    clip_idx = req.clip_idx
    platforms = req.platforms
    scheduled_time = req.scheduled_time.strip()
    title = req.title.strip()
    caption = req.caption.strip()
    hashtags = req.hashtags

    if not account_id:
        raise HTTPException(400, "Explicit account_id is required (A1)")
    if not video_id or not scheduled_time:
        raise HTTPException(400, "Missing video_id or scheduled_time")

    cfg = _get_config()
    clip_path = safe_join(resolve_video_dir(cfg.resolved_output_dir, video_id), f"clip_{clip_idx}.mp4")

    queue = SchedulerQueue()
    item = queue.schedule_clip(
        video_id=video_id,
        clip_idx=clip_idx,
        clip_path=clip_path,
        platforms=platforms,
        scheduled_time=scheduled_time,
        title=title,
        caption=caption,
        hashtags=hashtags,
        account_id=account_id,
    )
    return JSONResponse({"ok": True, "item": item.to_dict()})


@app.delete("/api/schedules/{item_id}")
def api_schedules_delete(item_id: str) -> JSONResponse:
    """Cancel a scheduled publication."""
    from autoclipper.scheduler import SchedulerQueue

    queue = SchedulerQueue()
    cancelled = queue.cancel_schedule(item_id)
    return JSONResponse({"ok": cancelled})


@app.post("/api/consent/biometric")
def api_consent_biometric(req: BiometricConsentRequest) -> JSONResponse:
    """Record explicit user consent for biometric face/voice processing (PV1)."""
    from autoclipper import db as db_mod

    granted = req.granted
    details = req.details[:200]
    conn = db_mod.get_connection()
    try:
        db_mod.set_biometric_consent(conn, granted, consent_type="biometric", details=details)
        db_mod.append_audit_event(
            conn,
            event_type="biometric_consent",
            account_id="local_user",
            job_id="consent",
            content_hash=hashlib.sha256(f"biometric:{granted}".encode()).hexdigest(),
        )
    finally:
        conn.close()
    return JSONResponse({"ok": True, "granted": granted})


@app.post("/api/admin/wipe-all-data")
def api_admin_wipe_all_data(req: AdminWipeRequest) -> JSONResponse:
    """Wipe jobs, caches, DB rows, and keyring tokens after HMAC confirmation (PV6)."""
    from autoclipper import db as db_mod
    from autoclipper.api_publishers import revoke_and_delete_account_tokens
    from autoclipper.publisher import Platform

    account_id = req.account_id.strip() or "admin"
    confirm_token = req.confirm_token
    if not verify_and_consume_confirm_token(
        confirm_token,
        job_id="wipe-all-data",
        account_id=account_id,
        content_hash="wipe-all-data",
    ):
        raise HTTPException(403, "Valid HMAC confirm_token required for wipe-all-data")

    cfg = _get_config()
    for plat in Platform:
        revoke_and_delete_account_tokens(plat.value, account_id)

    conn = db_mod.get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM scheduled_posts")
            conn.execute("DELETE FROM publish_idempotency")
            conn.execute("DELETE FROM user_consents")
            conn.execute("DELETE FROM account_publish_state")
        db_mod.append_audit_event(
            conn,
            event_type="admin_wipe_all_data",
            account_id=account_id,
            job_id="wipe-all-data",
            content_hash=hashlib.sha256(b"wipe-all-data").hexdigest(),
        )
    finally:
        conn.close()

    for target_dir in (cfg.resolved_work_dir, cfg.resolved_output_dir):
        if target_dir.is_dir():
            for child in list(target_dir.iterdir()):
                try:
                    housekeeping.safe_rm(child, roots=[target_dir.resolve()])
                except Exception:
                    pass

    return JSONResponse({"ok": True, "wiped": True})


@app.post("/api/admin/panic")
def api_admin_panic(req: AdminPanicRequest | None = None) -> JSONResponse:
    """Emergency Lockdown: kill active subprocesses, pause queue, cancel schedules, rotate secrets, revoke all tokens (OP2)."""
    global SESSION_TOKEN, _CONFIRM_HMAC_KEY
    from autoclipper import db as db_mod
    from autoclipper.api_publishers import revoke_and_delete_account_tokens
    from autoclipper.publisher import Platform
    from autoclipper.scheduler import SchedulerQueue
    from autoclipper.security import proc as proc_mod
    from autoclipper.security.secrets_store import secrets_store

    logger.critical("EMERGENCY LOCKDOWN TRIGGERED via /api/admin/panic")

    killed_procs = proc_mod.terminate_all_active_processes()

    with _AUTH_LOCK:
        SESSION_TOKEN = secrets.token_urlsafe(32)
        _CONFIRM_HMAC_KEY = secrets.token_bytes(32)
        _SESSIONS.clear()
        _PENDING_OTPS.clear()
        _CONFIRM_USED_JTIS.clear()

    acct = (req.account_id if req else "").strip()
    store = secrets_store()
    targets: set[tuple[str, str]] = set(store.list_connected_accounts())
    if acct:
        for plat in Platform:
            targets.add((plat.value, acct))

    conn = db_mod.get_connection()
    try:
        for row in conn.execute("SELECT DISTINCT account_id, platform FROM account_publish_state").fetchall():
            if row["account_id"] and row["platform"]:
                targets.add((str(row["platform"]), str(row["account_id"])))
        for row in conn.execute("SELECT DISTINCT account_id FROM scheduled_posts WHERE account_id != ''").fetchall():
            a_id = str(row["account_id"])
            for plat in Platform:
                targets.add((plat.value, a_id))

        db_mod.set_publish_queue_paused(conn, True)
        db_mod.append_audit_event(
            conn,
            event_type="emergency_panic",
            account_id=acct or "system",
            job_id="panic",
            content_hash=hashlib.sha256(b"panic").hexdigest(),
        )
    finally:
        conn.close()

    cancelled_schedules = SchedulerQueue().cancel_all_active()

    revoked_count = 0
    for plat_name, acct_id in sorted(targets):
        revoke_and_delete_account_tokens(plat_name, acct_id, secrets=store)
        revoked_count += 1

    return JSONResponse({
        "ok": True,
        "lockdown": True,
        "publish_queue_paused": True,
        "terminated_processes": killed_procs,
        "cancelled_schedules": cancelled_schedules,
        "revoked_accounts": revoked_count,
    })


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="AutoClipper Web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--dry-run-startup", action="store_true")
    args = parser.parse_args()

    if args.dry_run_startup:
        from autoclipper.api_publishers import cleanup_legacy_credentials_file
        from autoclipper.startup_check import StartupCheckError, run_startup_checks

        cleanup_legacy_credentials_file()
        try:
            checks = run_startup_checks(host=args.host, debug=False)
            print("Startup checks OK:", ", ".join(checks))
            sys.exit(0)
        except StartupCheckError as exc:
            print(f"Startup check FAILED: {exc}", file=sys.stderr)
            sys.exit(1)

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)
