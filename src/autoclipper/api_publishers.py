"""Free Official API Connectors for Multi-Platform Video Publishing (S1-S3, A1, A2, A4, A5, A7).

Provides official developer API integrations for:
- YouTube Shorts (YouTube Data API v3)
- TikTok (TikTok Content Posting API v2)
- Instagram Reels (Meta Graph API v21.0)
- X / Twitter (X v1.1 Media Upload + v2 Tweet Create)

All credentials are strictly isolated per (platform, account_id) via SecretsStore.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.server
import json
import logging
import secrets
import threading
import time
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoclipper.models import Meta
from autoclipper.publisher import (
    Platform,
    format_platform_metadata,
    get_platform_enum,
)
from autoclipper.security.http_client import (
    PUBLISHING_API_HOSTS,
    http_client,
    verify_outbound_target,
)
from autoclipper.security.secrets_store import SecretsStore, secrets_store

logger = logging.getLogger(__name__)

_PKCE_STATE_TTL_S = 300.0
_PKCE_LOCK = threading.Lock()
_PKCE_PENDING: dict[str, dict[str, Any]] = {}


def iter_file_chunks(path: Path, chunk_size: int = 8 * 1024 * 1024) -> Iterator[bytes]:
    """Yield file bytes in fixed-size chunks to avoid loading entire videos into RAM."""
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            yield chunk


def cleanup_legacy_credentials_file(data_dir: Path | None = None) -> bool:
    """Delete legacy plaintext data/credentials.json on startup with a warning (S1)."""
    base = data_dir or (Path(__file__).resolve().parent.parent.parent / "data")
    legacy_path = base / "credentials.json"
    if legacy_path.is_file():
        logger.warning(
            "Removing legacy plaintext credentials file %s; tokens must live in SecretsStore.",
            legacy_path,
        )
        try:
            legacy_path.unlink(missing_ok=True)
            return True
        except OSError as exc:
            logger.error("Failed to delete legacy credentials file %s: %s", legacy_path, exc)
    return False


def _pkce_s256_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def create_pkce_session(
    platform: str,
    account_id: str,
    *,
    auth_url: str,
    token_url: str,
    client_id: str,
    redirect_uri: str,
    scope: str = "",
) -> dict[str, str]:
    """Create a server-side OAuth 2.0 PKCE session with 5-minute TTL and S256 challenge (S3)."""
    plat = platform.strip().lower()
    acct = account_id.strip()
    if not plat or not acct:
        raise ValueError("platform and account_id are required for PKCE OAuth")

    verifier = secrets.token_urlsafe(64)
    challenge = _pkce_s256_challenge(verifier)
    state = secrets.token_urlsafe(32)
    now = time.monotonic()

    with _PKCE_LOCK:
        expired = [k for k, v in _PKCE_PENDING.items() if v["expires_at"] < now]
        for k in expired:
            _PKCE_PENDING.pop(k, None)
        _PKCE_PENDING[state] = {
            "platform": plat,
            "account_id": acct,
            "verifier": verifier,
            "token_url": token_url,
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "expires_at": now + _PKCE_STATE_TTL_S,
        }

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if scope:
        params["scope"] = scope

    sep = "&" if "?" in auth_url else "?"
    full_url = f"{auth_url}{sep}{urllib.parse.urlencode(params)}"
    return {"authorization_url": full_url, "state": state}


def consume_pkce_state(provided_state: str | None) -> dict[str, Any] | None:
    """Verify and consume a single-use server-side PKCE state token (S3)."""
    if not provided_state:
        return None
    now = time.monotonic()
    matched_key: str | None = None
    with _PKCE_LOCK:
        for k, entry in list(_PKCE_PENDING.items()):
            if entry["expires_at"] < now:
                _PKCE_PENDING.pop(k, None)
                continue
            if hmac.compare_digest(provided_state, k):
                matched_key = k
        if matched_key is not None:
            return _PKCE_PENDING.pop(matched_key, None)
    return None


def exchange_pkce_code(
    *,
    code: str,
    state: str,
    secrets_client: SecretsStore | None = None,
) -> dict[str, Any]:
    """Exchange single-use authorization code + verifier for tokens stored in SecretsStore (S3)."""
    entry = consume_pkce_state(state)
    if entry is None:
        raise ValueError("Invalid or expired OAuth PKCE state")
    if not code or not code.strip():
        raise ValueError("Missing authorization code")

    store = secrets_client or secrets_store()
    token_url = entry["token_url"]
    verify_outbound_target(token_url, extra_allowed_hosts=PUBLISHING_API_HOSTS)

    form = {
        "grant_type": "authorization_code",
        "code": code.strip(),
        "redirect_uri": entry["redirect_uri"],
        "client_id": entry["client_id"],
        "code_verifier": entry["verifier"],
    }
    status, _, body = http_client.request(
        "POST",
        token_url,
        form_data=form,
        timeout_s=30.0,
        max_redirects=0,
        extra_allowed_hosts=PUBLISHING_API_HOSTS,
    )
    if status != 200:
        raise RuntimeError(f"OAuth token exchange failed with status {status}")

    token_data = json.loads(body.decode("utf-8"))
    access_token = str(token_data.get("access_token", "")).strip()
    if not access_token:
        raise RuntimeError("OAuth token response missing access_token")

    plat = entry["platform"]
    acct = entry["account_id"]
    ok_id, resolved_id = resolve_platform_identity(plat, access_token)
    if not ok_id:
        raise RuntimeError(f"OAuth identity resolution failed (A2 fail-closed): {resolved_id}")

    store.set_account_secret(plat, acct, "access_token", access_token)
    if token_data.get("refresh_token"):
        store.set_account_secret(plat, acct, "refresh_token", str(token_data["refresh_token"]))
    store.set_account_secret(plat, acct, "expected_platform_id", resolved_id)

    return {"ok": True, "platform": plat, "account_id": acct, "expected_platform_id": resolved_id}


class OneShotOAuthCallbackServer:
    """Ephemeral 127.0.0.1:0 OAuth callback listener that shuts down after one callback (S3)."""

    def __init__(self, expected_state: str) -> None:
        self.expected_state = expected_state
        self.received_code: str | None = None
        self.received_state: str | None = None
        self._done = threading.Event()
        outer = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                code = (qs.get("code") or [None])[0]
                state = (qs.get("state") or [None])[0]
                if not state or not hmac.compare_digest(state, outer.expected_state):
                    outer.received_code = None
                    outer.received_state = None
                    self.send_response(400)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"Invalid OAuth state.")
                    outer._done.set()
                    return
                outer.received_code = code
                outer.received_state = state
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"Authorization received. You may close this tab.")
                outer._done.set()

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.redirect_uri = f"http://127.0.0.1:{self.port}/callback"
        self._thread = threading.Thread(target=self._serve_once, daemon=True)

    def _serve_once(self) -> None:
        try:
            self._server.handle_request()
        finally:
            try:
                self._server.server_close()
            except Exception:
                pass

    def start(self) -> str:
        self._thread.start()
        return self.redirect_uri

    def wait_and_close(self, timeout_s: float = 300.0) -> tuple[str | None, str | None]:
        self._done.wait(timeout=timeout_s)
        self.close()
        return self.received_code, self.received_state

    def close(self) -> None:
        try:
            self._server.server_close()
        except Exception:
            pass


@dataclass
class PublishResult:
    """Standardized response from platform publication."""

    platform: Platform
    success: bool
    remote_id: str | None = None
    url: str | None = None
    status_code: int = 200
    error: str | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform.value,
            "success": self.success,
            "remote_id": self.remote_id,
            "url": self.url,
            "status_code": self.status_code,
            "error": self.error,
            "raw_response": self.raw_response,
        }


def resolve_platform_identity(
    platform: Platform | str,
    access_token: str,
) -> tuple[bool, str]:
    """Query live platform user-info/channel endpoint and return (True, platform_id) or (False, error)."""
    plat_enum = get_platform_enum(platform)
    plat = plat_enum.value
    tok = access_token.strip()
    if not tok:
        return False, f"Missing access_token for {plat}"

    headers = {"Authorization": f"Bearer {tok}"}
    if plat_enum == Platform.YOUTUBE_SHORTS:
        url = "https://www.googleapis.com/youtube/v3/channels?part=id&mine=true"
    elif plat_enum == Platform.TIKTOK:
        url = "https://open.tiktokapis.com/v2/user/info/?fields=open_id"
    elif plat_enum == Platform.INSTAGRAM_REELS:
        url = "https://graph.facebook.com/v21.0/me?fields=id"
    elif plat_enum == Platform.X:
        url = "https://api.twitter.com/2/users/me"
    else:
        return False, f"Unsupported platform: {plat}"

    status, _, body = http_client.request(
        "GET",
        url,
        headers=headers,
        timeout_s=15.0,
        max_redirects=0,
        extra_allowed_hosts=PUBLISHING_API_HOSTS,
    )
    if status != 200:
        return False, f"who_am_i check failed with HTTP {status}"

    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        return False, "who_am_i returned invalid JSON"

    actual_id: str | None = None
    if plat_enum == Platform.YOUTUBE_SHORTS:
        items = data.get("items") or []
        if items and isinstance(items[0], dict):
            actual_id = str(items[0].get("id") or "")
    elif plat_enum == Platform.TIKTOK:
        actual_id = str((data.get("data") or {}).get("user", {}).get("open_id") or "")
    elif plat_enum == Platform.INSTAGRAM_REELS:
        actual_id = str(data.get("id") or "")
    elif plat_enum == Platform.X:
        actual_id = str((data.get("data") or {}).get("id") or "")

    if not actual_id:
        return False, "who_am_i response did not include platform account id"
    return True, actual_id


def verify_who_am_i(
    platform: Platform | str,
    account_id: str,
    *,
    secrets: SecretsStore | None = None,
) -> tuple[bool, str | None]:
    """Verify live platform account identity matches stored expected_platform_id (A2)."""
    plat_enum = get_platform_enum(platform)
    plat = plat_enum.value
    acct = account_id.strip()
    if not acct:
        return False, "Missing account_id"

    store = secrets or secrets_store()
    access_token = store.get_account_secret(plat, acct, "access_token")
    if not access_token:
        return False, f"Missing access_token for {plat}:{acct}"

    expected_id = store.get_account_secret(plat, acct, "expected_platform_id")
    if not expected_id or not expected_id.strip():
        logger.warning("who_am_i_rejected: reason=unpinned_expected_platform_id platform=%s account_id=%s", plat, acct)
        return False, f"Missing expected_platform_id binding for {plat}:{acct} (A2 fail-closed)"

    ok, actual_or_err = resolve_platform_identity(plat_enum, access_token)
    if not ok:
        return False, actual_or_err

    if not hmac.compare_digest(actual_or_err, expected_id):
        return False, f"Account identity mismatch for {plat}:{acct}"

    return True, actual_or_err


def revoke_and_delete_account_tokens(
    platform: Platform | str,
    account_id: str,
    *,
    secrets: SecretsStore | None = None,
) -> None:
    """Revoke OAuth tokens via security.http_client and delete from SecretsStore (A5, OP2)."""
    plat = get_platform_enum(platform).value
    acct = account_id.strip()
    if not acct:
        return

    store = secrets or secrets_store()
    tok = store.get_account_secret(plat, acct, "access_token")
    if tok:
        try:
            if plat == Platform.YOUTUBE_SHORTS.value:
                http_client.request(
                    "POST",
                    "https://oauth2.googleapis.com/revoke",
                    form_data={"token": tok},
                    timeout_s=10.0,
                    max_redirects=0,
                    extra_allowed_hosts=PUBLISHING_API_HOSTS,
                )
            elif plat == Platform.TIKTOK.value:
                http_client.request(
                    "POST",
                    "https://open.tiktokapis.com/v2/oauth/revoke/",
                    form_data={"token": tok},
                    timeout_s=10.0,
                    max_redirects=0,
                    extra_allowed_hosts=PUBLISHING_API_HOSTS,
                )
        except Exception as exc:
            logger.debug("Best-effort OAuth revocation error for %s:%s: %s", plat, acct, exc)

    for field_name in ("access_token", "refresh_token", "expected_platform_id", "account_id"):
        store.delete_account_secret(plat, acct, field_name)


# ==============================================================================
# Platform Publisher Implementations (Strict Per-Account SecretsStore Isolation)
# ==============================================================================


def _validate_publish_target(
    platform: Platform,
    clip_path: Path | str,
    account_id: str,
) -> tuple[Path | None, PublishResult | None]:
    """Validate explicit account_id and clip file existence for all platform publishers."""
    if not account_id or not account_id.strip():
        return None, PublishResult(
            platform=platform,
            success=False,
            status_code=400,
            error="Missing explicit account_id",
        )
    file_path = Path(clip_path).resolve()
    if not file_path.is_file():
        return None, PublishResult(
            platform=platform,
            success=False,
            error=f"Video file not found: {file_path}",
        )
    return file_path, None


class YouTubePublisher:
    """Official YouTube Data API v3 publisher for YouTube Shorts."""

    def __init__(self, *, secrets: SecretsStore | None = None) -> None:
        self.secrets = secrets or secrets_store()

    def _get_token(self, account_id: str) -> str | None:
        return self.secrets.get_account_secret(Platform.YOUTUBE_SHORTS.value, account_id, "access_token")

    def publish(
        self,
        clip_path: Path | str,
        meta: Meta,
        *,
        account_id: str,
        dry_run: bool = False,
        visibility: str = "private",
    ) -> PublishResult:
        file_path, err = _validate_publish_target(Platform.YOUTUBE_SHORTS, clip_path, account_id)
        if err is not None:
            return err
        assert file_path is not None

        fmt = format_platform_metadata(meta, Platform.YOUTUBE_SHORTS)
        privacy_status = "public" if visibility == "public" else "private"

        if dry_run:
            logger.info("[Dry Run] YouTube Shorts upload validated for %s", file_path.name)
            return PublishResult(
                platform=Platform.YOUTUBE_SHORTS,
                success=True,
                remote_id="simulated_yt_12345",
                url="https://youtube.com/shorts/simulated_yt_12345",
                status_code=200,
                raw_response={"status": "dry_run", "title": fmt.title, "privacyStatus": privacy_status},
            )

        access_token = self._get_token(account_id)
        if not access_token:
            return PublishResult(
                platform=Platform.YOUTUBE_SHORTS,
                success=False,
                status_code=401,
                error="Missing YouTube access token for account.",
            )

        try:
            init_url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
            headers = {
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(file_path.stat().st_size),
            }
            body = {
                "snippet": {
                    "title": fmt.title[:100],
                    "description": fmt.formatted_text,
                    "tags": [t.lstrip("#") for t in fmt.hashtags],
                    "categoryId": "20",
                },
                "status": {
                    "privacyStatus": privacy_status,
                    "selfDeclaredMadeForKids": False,
                },
            }

            init_status, init_headers, init_body = http_client.request(
                "POST",
                init_url,
                headers=headers,
                json_body=body,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if init_status != 200:
                return PublishResult(
                    platform=Platform.YOUTUBE_SHORTS,
                    success=False,
                    status_code=init_status,
                    error=f"YouTube init upload failed: {init_body.decode('utf-8', errors='replace')}",
                )

            upload_url = next(
                (v for k, v in init_headers.items() if k.lower() == "location"),
                None,
            )
            if not upload_url:
                return PublishResult(
                    platform=Platform.YOUTUBE_SHORTS,
                    success=False,
                    error="YouTube did not return a resumable upload Location header",
                )

            verify_outbound_target(upload_url, extra_allowed_hosts=PUBLISHING_API_HOSTS)

            file_size = Path(file_path).stat().st_size
            upload_headers = {
                "Content-Type": "video/mp4",
                "Content-Length": str(file_size),
            }
            up_status, _, up_body = http_client.request(
                "PUT",
                upload_url,
                headers=upload_headers,
                content=iter_file_chunks(Path(file_path)),
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )

            if up_status in (200, 201):
                res_json = json.loads(up_body.decode("utf-8"))
                yt_id = res_json.get("id", "")
                return PublishResult(
                    platform=Platform.YOUTUBE_SHORTS,
                    success=True,
                    remote_id=yt_id,
                    url=f"https://youtube.com/shorts/{yt_id}",
                    status_code=up_status,
                    raw_response=res_json,
                )
            return PublishResult(
                platform=Platform.YOUTUBE_SHORTS,
                success=False,
                status_code=up_status,
                error=f"YouTube upload chunk failed: {up_body.decode('utf-8', errors='replace')}",
            )
        except Exception as e:
            logger.exception("YouTube publish exception: %s", e)
            return PublishResult(platform=Platform.YOUTUBE_SHORTS, success=False, error=str(e))


class TikTokPublisher:
    """Official TikTok Content Posting API v2 publisher."""

    def __init__(self, *, secrets: SecretsStore | None = None) -> None:
        self.secrets = secrets or secrets_store()

    def _get_token(self, account_id: str) -> str | None:
        return self.secrets.get_account_secret(Platform.TIKTOK.value, account_id, "access_token")

    def publish(
        self,
        clip_path: Path | str,
        meta: Meta,
        *,
        account_id: str,
        dry_run: bool = False,
        visibility: str = "private",
    ) -> PublishResult:
        file_path, err = _validate_publish_target(Platform.TIKTOK, clip_path, account_id)
        if err is not None:
            return err
        assert file_path is not None

        fmt = format_platform_metadata(meta, Platform.TIKTOK)
        privacy_level = "PUBLIC_TO_EVERYONE" if visibility == "public" else "SELF_ONLY"

        if dry_run:
            logger.info("[Dry Run] TikTok upload validated for %s", file_path.name)
            return PublishResult(
                platform=Platform.TIKTOK,
                success=True,
                remote_id="simulated_tt_post_67890",
                url="https://www.tiktok.com",
                status_code=200,
                raw_response={"status": "dry_run", "title": fmt.title, "privacy_level": privacy_level},
            )

        access_token = self._get_token(account_id)
        if not access_token:
            return PublishResult(
                platform=Platform.TIKTOK,
                success=False,
                status_code=401,
                error="Missing TikTok access token for account.",
            )

        file_size = file_path.stat().st_size
        init_url = "https://open.tiktokapis.com/v2/post/publish/video/init/"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }
        body = {
            "post_info": {
                "title": fmt.formatted_text[:2200],
                "privacy_level": privacy_level,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
                "video_cover_timestamp_ms": 1000,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": file_size,
                "total_chunk_count": 1,
            },
        }

        try:
            init_status, _, init_body = http_client.request(
                "POST",
                init_url,
                headers=headers,
                json_body=body,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if init_status != 200:
                return PublishResult(
                    platform=Platform.TIKTOK,
                    success=False,
                    status_code=init_status,
                    error=f"TikTok init failed: {init_body.decode('utf-8', errors='replace')}",
                )

            init_json = json.loads(init_body.decode("utf-8"))
            data = init_json.get("data", {})
            publish_id = data.get("publish_id")
            upload_url = data.get("upload_url")

            if not upload_url:
                return PublishResult(
                    platform=Platform.TIKTOK,
                    success=False,
                    error="TikTok response did not contain upload_url",
                    raw_response=init_json,
                )

            verify_outbound_target(upload_url, extra_allowed_hosts=PUBLISHING_API_HOSTS)

            put_headers = {
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes 0-{file_size - 1}/{file_size}",
            }
            up_status, _, up_body = http_client.request(
                "PUT",
                upload_url,
                headers=put_headers,
                content=iter_file_chunks(Path(file_path)),
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )

            if up_status in (200, 201):
                return PublishResult(
                    platform=Platform.TIKTOK,
                    success=True,
                    remote_id=publish_id,
                    url=f"https://www.tiktok.com/@me/video/{publish_id}" if publish_id else "https://www.tiktok.com",
                    status_code=up_status,
                    raw_response={"publish_id": publish_id},
                )
            return PublishResult(
                platform=Platform.TIKTOK,
                success=False,
                status_code=up_status,
                error=f"TikTok video upload failed: {up_body.decode('utf-8', errors='replace')}",
            )
        except Exception as e:
            logger.exception("TikTok publish exception: %s", e)
            return PublishResult(platform=Platform.TIKTOK, success=False, error=str(e))


class InstagramReelsPublisher:
    """Official Meta Graph API v21.0 publisher for Instagram Reels."""

    def __init__(self, *, secrets: SecretsStore | None = None) -> None:
        self.secrets = secrets or secrets_store()

    def _get_credentials(self, account_id: str) -> tuple[str | None, str | None]:
        tok = self.secrets.get_account_secret(Platform.INSTAGRAM_REELS.value, account_id, "access_token")
        ig_id = self.secrets.get_account_secret(Platform.INSTAGRAM_REELS.value, account_id, "account_id")
        return tok, ig_id

    def publish(
        self,
        clip_path: Path | str,
        meta: Meta,
        *,
        account_id: str,
        dry_run: bool = False,
        visibility: str = "private",
    ) -> PublishResult:
        file_path, err = _validate_publish_target(Platform.INSTAGRAM_REELS, clip_path, account_id)
        if err is not None:
            return err
        assert file_path is not None

        fmt = format_platform_metadata(meta, Platform.INSTAGRAM_REELS)
        published_flag = visibility == "public"

        if dry_run:
            logger.info("[Dry Run] Instagram Reels upload validated for %s", file_path.name)
            return PublishResult(
                platform=Platform.INSTAGRAM_REELS,
                success=True,
                remote_id="simulated_ig_media_112233",
                url="https://www.instagram.com/reels/",
                status_code=200,
                raw_response={"status": "dry_run", "caption": fmt.formatted_text, "published": published_flag},
            )

        access_token, ig_user_id = self._get_credentials(account_id)
        if not access_token or not ig_user_id:
            return PublishResult(
                platform=Platform.INSTAGRAM_REELS,
                success=False,
                status_code=401,
                error="Missing Instagram access_token or account_id for account.",
            )

        try:
            # 1. Create Media Container (S2: access_token passed in Authorization Bearer header, NEVER query params)
            container_url = f"https://graph.facebook.com/v21.0/{ig_user_id}/media"
            auth_headers = {"Authorization": f"Bearer {access_token}"}
            form_payload = {
                "media_type": "REELS",
                "caption": fmt.formatted_text[:2200],
                "upload_type": "resumable",
                "published": "true" if published_flag else "false",
            }
            res_status, _, res_body = http_client.request(
                "POST",
                container_url,
                headers=auth_headers,
                form_data=form_payload,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if res_status != 200:
                return PublishResult(
                    platform=Platform.INSTAGRAM_REELS,
                    success=False,
                    status_code=res_status,
                    error=f"Instagram container creation failed: {res_body.decode('utf-8', errors='replace')}",
                )

            container_data = json.loads(res_body.decode("utf-8"))
            creation_id = container_data.get("id")
            upload_uri = container_data.get("uri")

            if not creation_id:
                return PublishResult(
                    platform=Platform.INSTAGRAM_REELS,
                    success=False,
                    error="Instagram container response missing id",
                    raw_response=container_data,
                )

            # 2. Upload file bytes if resumable URI is returned
            if upload_uri:
                verify_outbound_target(upload_uri, extra_allowed_hosts=PUBLISHING_API_HOSTS)
                ig_file_size = Path(file_path).stat().st_size
                up_headers = {
                    "Authorization": f"Bearer {access_token}",
                    "offset": "0",
                    "file_size": str(ig_file_size),
                }
                up_status, _, up_body = http_client.request(
                    "POST",
                    upload_uri,
                    headers=up_headers,
                    content=iter_file_chunks(Path(file_path)),
                    timeout_s=60.0,
                    max_redirects=0,
                    extra_allowed_hosts=PUBLISHING_API_HOSTS,
                )
                if up_status not in (200, 201):
                    return PublishResult(
                        platform=Platform.INSTAGRAM_REELS,
                        success=False,
                        status_code=up_status,
                        error=f"Instagram video binary upload failed: {up_body.decode('utf-8', errors='replace')}",
                    )

            # 3. Publish Container only if visibility == "public", else remain draft container
            if not published_flag:
                return PublishResult(
                    platform=Platform.INSTAGRAM_REELS,
                    success=True,
                    remote_id=creation_id,
                    url="https://www.instagram.com/reels/",
                    status_code=200,
                    raw_response={"id": creation_id, "published": False},
                )

            publish_url = f"https://graph.facebook.com/v21.0/{ig_user_id}/media_publish"
            pub_form = {"creation_id": str(creation_id)}
            pub_status, _, pub_body = http_client.request(
                "POST",
                publish_url,
                headers=auth_headers,
                form_data=pub_form,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if pub_status == 200:
                pub_data = json.loads(pub_body.decode("utf-8"))
                media_id = pub_data.get("id", creation_id)
                return PublishResult(
                    platform=Platform.INSTAGRAM_REELS,
                    success=True,
                    remote_id=media_id,
                    url=f"https://www.instagram.com/reel/{media_id}/",
                    status_code=200,
                    raw_response=pub_data,
                )
            return PublishResult(
                platform=Platform.INSTAGRAM_REELS,
                success=False,
                status_code=pub_status,
                error=f"Instagram media_publish failed: {pub_body.decode('utf-8', errors='replace')}",
            )
        except Exception as e:
            logger.exception("Instagram Reels publish exception: %s", e)
            return PublishResult(platform=Platform.INSTAGRAM_REELS, success=False, error=str(e))


class XPublisher:
    """Official X / Twitter Media Upload and Tweet Creation publisher."""

    def __init__(self, *, secrets: SecretsStore | None = None) -> None:
        self.secrets = secrets or secrets_store()

    def _get_token(self, account_id: str) -> str | None:
        return self.secrets.get_account_secret(Platform.X.value, account_id, "access_token")

    def publish(
        self,
        clip_path: Path | str,
        meta: Meta,
        *,
        account_id: str,
        dry_run: bool = False,
        visibility: str = "private",
    ) -> PublishResult:
        file_path, err = _validate_publish_target(Platform.X, clip_path, account_id)
        if err is not None:
            return err
        assert file_path is not None

        fmt = format_platform_metadata(meta, Platform.X)

        if dry_run:
            logger.info("[Dry Run] X / Twitter post validated for %s", file_path.name)
            return PublishResult(
                platform=Platform.X,
                success=True,
                remote_id="simulated_x_tweet_998877",
                url="https://x.com/user/status/simulated_x_tweet_998877",
                status_code=200,
                raw_response={"status": "dry_run", "text": fmt.formatted_text},
            )

        if visibility != "public":
            return PublishResult(
                platform=Platform.X,
                success=False,
                status_code=400,
                error="X does not support private video posts; explicit visibility='public' required.",
            )

        bearer_token = self._get_token(account_id)
        if not bearer_token:
            return PublishResult(
                platform=Platform.X,
                success=False,
                status_code=401,
                error="Missing X access token for account.",
            )

        try:
            file_size = file_path.stat().st_size
            upload_url = "https://upload.twitter.com/1.1/media/upload.json"
            headers = {"Authorization": f"Bearer {bearer_token}"}

            init_data = {
                "command": "INIT",
                "total_bytes": str(file_size),
                "media_type": "video/mp4",
                "media_category": "tweet_video",
            }
            init_status, _, init_body = http_client.request(
                "POST",
                upload_url,
                headers=headers,
                form_data=init_data,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if init_status not in (200, 202):
                return PublishResult(
                    platform=Platform.X,
                    success=False,
                    status_code=init_status,
                    error=f"X media upload INIT failed: {init_body.decode('utf-8', errors='replace')}",
                )

            media_id = str(json.loads(init_body.decode("utf-8")).get("media_id_string"))

            app_status = 200
            app_body = b""
            for seg_idx, chunk in enumerate(iter_file_chunks(Path(file_path))):
                append_data = {
                    "command": "APPEND",
                    "media_id": media_id,
                    "segment_index": str(seg_idx),
                }
                append_files = {"media": chunk}
                app_status, _, app_body = http_client.request(
                    "POST",
                    upload_url,
                    headers=headers,
                    form_data=append_data,
                    files=append_files,
                    timeout_s=60.0,
                    max_redirects=0,
                    extra_allowed_hosts=PUBLISHING_API_HOSTS,
                )
                if app_status not in (200, 204):
                    break
            if app_status not in (200, 204):
                return PublishResult(
                    platform=Platform.X,
                    success=False,
                    status_code=app_status,
                    error=f"X media upload APPEND failed: {app_body.decode('utf-8', errors='replace')}",
                )

            fin_data = {"command": "FINALIZE", "media_id": media_id}
            fin_status, _, fin_body = http_client.request(
                "POST",
                upload_url,
                headers=headers,
                form_data=fin_data,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if fin_status not in (200, 201):
                return PublishResult(
                    platform=Platform.X,
                    success=False,
                    status_code=fin_status,
                    error=f"X media upload FINALIZE failed: {fin_body.decode('utf-8', errors='replace')}",
                )

            tweet_url = "https://api.twitter.com/2/tweets"
            tweet_body = {
                "text": fmt.formatted_text[:280],
                "media": {"media_ids": [media_id]},
            }
            tw_status, _, tw_body = http_client.request(
                "POST",
                tweet_url,
                headers=headers,
                json_body=tweet_body,
                timeout_s=60.0,
                max_redirects=0,
                extra_allowed_hosts=PUBLISHING_API_HOSTS,
            )
            if tw_status in (200, 201):
                res_json = json.loads(tw_body.decode("utf-8"))
                tweet_id = res_json.get("data", {}).get("id", media_id)
                return PublishResult(
                    platform=Platform.X,
                    success=True,
                    remote_id=tweet_id,
                    url=f"https://x.com/i/status/{tweet_id}",
                    status_code=tw_status,
                    raw_response=res_json,
                )
            return PublishResult(
                platform=Platform.X,
                success=False,
                status_code=tw_status,
                error=f"X create tweet failed: {tw_body.decode('utf-8', errors='replace')}",
            )
        except Exception as e:
            logger.exception("X publish exception: %s", e)
            return PublishResult(platform=Platform.X, success=False, error=str(e))


def publish_clip(
    platform: Platform | str,
    clip_path: Path | str,
    meta: Meta,
    *,
    account_id: str,
    secrets: SecretsStore | None = None,
    dry_run: bool = False,
    visibility: str = "private",
) -> PublishResult:
    """Unified entry point for publishing to any supported platform with strict account isolation."""
    plat_enum = get_platform_enum(platform)
    store = secrets or secrets_store()

    if plat_enum == Platform.YOUTUBE_SHORTS:
        return YouTubePublisher(secrets=store).publish(
            clip_path, meta, account_id=account_id, dry_run=dry_run, visibility=visibility
        )
    if plat_enum == Platform.TIKTOK:
        return TikTokPublisher(secrets=store).publish(
            clip_path, meta, account_id=account_id, dry_run=dry_run, visibility=visibility
        )
    if plat_enum == Platform.INSTAGRAM_REELS:
        return InstagramReelsPublisher(secrets=store).publish(
            clip_path, meta, account_id=account_id, dry_run=dry_run, visibility=visibility
        )
    if plat_enum == Platform.X:
        return XPublisher(secrets=store).publish(
            clip_path, meta, account_id=account_id, dry_run=dry_run, visibility=visibility
        )
    return PublishResult(
        platform=plat_enum,
        success=False,
        error=f"Unsupported platform: {platform}",
    )
