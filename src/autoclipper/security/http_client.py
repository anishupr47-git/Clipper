"""Single outbound HTTP wrapper with host allowlist, DNS pinning, and byte limits (SECURITY.md N7, L1, D3, R5)."""
from __future__ import annotations

import hashlib
import ipaddress
import os
import socket
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode, urlparse, urlunparse

import httpx


class HTTPPolicyError(ValueError):
    """Raised when an outbound HTTP request violates host, DNS/IP, scheme, redirect, or byte policies."""


class IntegrityError(ValueError):
    """Raised when a downloaded artifact fails SHA-256 integrity verification or lacks a digest."""


SUBTITLE_CDN_HOSTS = frozenset(
    {
        "googlevideo.com",
        "youtube.com",
        "twitch.tv",
        "ttvnw.net",
        "akamaized.net",
    }
)

PUBLISHING_API_HOSTS = frozenset(
    {
        "www.googleapis.com",
        "youtube.googleapis.com",
        "oauth2.googleapis.com",
        "open.tiktokapis.com",
        "open-upload.tiktokapis.com",
        "upload.tiktokapis.com",
        "graph.facebook.com",
        "rupload.facebook.com",
        "graph.instagram.com",
        "api.twitter.com",
        "api.x.com",
        "upload.twitter.com",
    }
)

MODEL_ASSET_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "objects.githubusercontent.com",
        "raw.githubusercontent.com",
        "huggingface.co",
        "cdn-lfs.huggingface.co",
        "cdn-lfs-us-1.huggingface.co",
        "ollama.com",
        "www.gyan.dev",
    }
)

ALLOWED_OUTBOUND_HOSTS = frozenset(
    {
        "api.twitch.tv",
        "id.twitch.tv",
        *PUBLISHING_API_HOSTS,
        *MODEL_ASSET_HOSTS,
    }
)

ALLOWED_SHORTENERS = frozenset({"youtu.be", "bit.ly"})


def _default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ips.append(sockaddr[0])
    return ips


def _host_matches_allowlist(host: str, allowlist: Iterable[str]) -> bool:
    for d in allowlist:
        if host == d or host.endswith("." + d):
            return True
    return False


def validate_ollama_url(url: str, *, allow_remote_https: bool = False) -> str:
    """Lock Ollama base URL to loopback unless user explicitly opts into remote HTTPS (N7, L1)."""
    if not isinstance(url, str) or not url.strip():
        raise HTTPPolicyError("Empty Ollama URL")
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()

    if host in ("127.0.0.1", "localhost", "::1"):
        if scheme not in ("http", "https"):
            raise HTTPPolicyError(f"Unsupported Ollama scheme: {scheme!r}")
        return url.strip().rstrip("/")

    if allow_remote_https and scheme == "https" and host:
        return url.strip().rstrip("/")

    raise HTTPPolicyError(
        f"Remote or non-loopback Ollama host rejected ({host!r}); set allow_remote_https=True with HTTPS to opt in."
    )


def verify_outbound_target(
    url: str,
    *,
    resolver: Callable[[str, int], list[str]] | None = None,
    extra_allowed_hosts: Iterable[str] = (),
) -> tuple[str, str]:
    """Verify HTTPS, allowlisted hostname, and global-only DNS resolution before connecting (N7)."""
    if not isinstance(url, str) or not url.strip():
        raise HTTPPolicyError("Outbound URL must be a non-empty string")

    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise HTTPPolicyError(f"Outbound API requests require HTTPS (got {parsed.scheme!r})")

    host = (parsed.hostname or "").lower()
    allowlist = set(ALLOWED_OUTBOUND_HOSTS) | {h.lower() for h in extra_allowed_hosts}
    if not host or not _host_matches_allowlist(host, allowlist):
        raise HTTPPolicyError(f"Outbound host {host!r} is not on the domain allowlist")

    port = parsed.port or 443
    dns_fn = resolver or _default_resolver
    ips = dns_fn(host, port)
    if not ips:
        raise HTTPPolicyError(f"DNS lookup returned no addresses for {host!r}")

    # Threat N7: Reject any private, loopback, link-local, or reserved IP (DNS rebinding guard).
    verified_ip: str | None = None
    for raw_ip in ips:
        addr = ipaddress.ip_address(raw_ip.split("%")[0])
        if not addr.is_global:
            raise HTTPPolicyError(f"DNS resolved {host!r} to non-global IP {raw_ip!r}")
        if verified_ip is None:
            verified_ip = str(addr)

    assert verified_ip is not None
    return host, verified_ip


def _default_transport(
    method: str,
    url: str,
    pinned_ip: str,
    headers: dict[str, str],
    body: bytes | dict[str, Any] | None,
    timeout_s: float,
    *,
    form_data: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    max_bytes: int | None = None,
    httpx_transport: httpx.BaseTransport | None = None,
) -> tuple[int, dict[str, str], Iterable[bytes]]:
    parsed = urlparse(url)
    port = parsed.port or 443
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    pinned_url = parsed._replace(netloc=f"{ip_host}:{port}").geturl()

    req_headers = dict(headers)
    req_headers.setdefault("Host", parsed.netloc)

    req_kwargs: dict[str, Any] = {
        "headers": req_headers,
        "extensions": {"sni_hostname": parsed.hostname},
    }
    if files is not None:
        req_kwargs["files"] = files
        if form_data is not None:
            req_kwargs["data"] = form_data
    elif form_data is not None:
        req_kwargs["data"] = form_data
    elif isinstance(body, dict):
        req_kwargs["json"] = body
    elif body is not None:
        req_kwargs["content"] = body

    client_kwargs: dict[str, Any] = {"follow_redirects": False, "timeout": timeout_s}
    if httpx_transport is not None:
        client_kwargs["transport"] = httpx_transport

    with httpx.Client(**client_kwargs) as client:
        with client.stream(method, pinned_url, **req_kwargs) as resp:
            resp_headers = dict(resp.headers)
            buf = bytearray()
            for chunk in resp.iter_bytes():
                if max_bytes is not None and len(buf) + len(chunk) > max_bytes:
                    resp.close()
                    raise HTTPPolicyError(f"Response exceeded {max_bytes}-byte cap")
                buf.extend(chunk)
            return resp.status_code, resp_headers, [bytes(buf)]


def _append_query_params(url: str, params: dict[str, Any] | None) -> str:
    if not params:
        return url
    parsed = urlparse(url)
    qs = urlencode(params)
    new_query = f"{parsed.query}&{qs}" if parsed.query else qs
    return urlunparse(parsed._replace(query=new_query))


class HardenedHTTPClient:
    """Single outbound HTTP gateway enforcing allowlist, DNS pinning, redirect cap, and byte ceiling."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        content: bytes | None = None,
        form_data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout_s: float = 15.0,
        max_bytes: int = 10 * 1024 * 1024,
        max_redirects: int = 3,
        resolver: Callable[[str, int], list[str]] | None = None,
        transport: Callable[..., tuple[int, dict[str, str], Iterable[bytes]]] | None = None,
        extra_allowed_hosts: Iterable[str] = (),
    ) -> tuple[int, dict[str, str], bytes]:
        if timeout_s <= 0:
            raise HTTPPolicyError("timeout_s must be positive")
        if max_bytes <= 0:
            raise HTTPPolicyError("max_bytes must be positive")

        tx = transport or _default_transport
        current_url = _append_query_params(url, params)
        req_headers = dict(headers or {})
        body: bytes | dict[str, Any] | None = json_body if json_body is not None else content

        for hop in range(max_redirects + 1):
            _, pinned_ip = verify_outbound_target(
                current_url,
                resolver=resolver,
                extra_allowed_hosts=extra_allowed_hosts,
            )
            if transport is None:
                status, resp_headers, chunk_iter = _default_transport(
                    method,
                    current_url,
                    pinned_ip,
                    req_headers,
                    body,
                    timeout_s,
                    form_data=form_data,
                    files=files,
                    max_bytes=max_bytes,
                )
            elif form_data is not None or files is not None:
                status, resp_headers, chunk_iter = tx(
                    method,
                    current_url,
                    pinned_ip,
                    req_headers,
                    body,
                    timeout_s,
                    form_data=form_data,
                    files=files,
                )
            else:
                status, resp_headers, chunk_iter = tx(
                    method,
                    current_url,
                    pinned_ip,
                    req_headers,
                    body,
                    timeout_s,
                )

            # Threat R5: Stream byte counter guards against missing or spoofed Content-Length.
            buf = bytearray()
            for chunk in chunk_iter:
                if len(buf) + len(chunk) > max_bytes:
                    raise HTTPPolicyError(f"Response exceeded {max_bytes}-byte cap")
                buf.extend(chunk)

            if 300 <= status < 400 and max_redirects > 0:
                location = None
                for k, v in resp_headers.items():
                    if k.lower() == "location":
                        location = v
                        break
                if location and hop < max_redirects:
                    current_url = location
                    continue
                if location and hop >= max_redirects:
                    raise HTTPPolicyError(f"Exceeded max redirects ({max_redirects})")

            return status, resp_headers, bytes(buf)

        raise HTTPPolicyError("Exceeded max redirects")

    def request_local_ollama(
        self,
        method: str,
        url: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout_s: float = 15.0,
        max_bytes: int = 10 * 1024 * 1024,
        allow_remote_https: bool = False,
    ) -> tuple[int, dict[str, str], bytes]:
        """Execute a strictly loopback (or opted-in HTTPS) Ollama HTTP request."""
        validated_url = validate_ollama_url(url, allow_remote_https=allow_remote_https)
        req_kwargs: dict[str, Any] = {}
        if json_body is not None:
            req_kwargs["json"] = json_body

        with httpx.Client(follow_redirects=False, timeout=timeout_s) as client:
            with client.stream(method, validated_url, **req_kwargs) as resp:
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    if len(buf) + len(chunk) > max_bytes:
                        raise HTTPPolicyError(f"Ollama response exceeded {max_bytes}-byte cap")
                    buf.extend(chunk)
                return resp.status_code, dict(resp.headers), bytes(buf)

    def download_verified(
        self,
        url: str,
        dest_path: Path | str,
        *,
        expected_sha256: str,
        headers: dict[str, str] | None = None,
        timeout_s: float = 30.0,
        max_bytes: int = 512 * 1024 * 1024,
        max_redirects: int = 3,
        extra_allowed_hosts: Iterable[str] = MODEL_ASSET_HOSTS,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> str:
        """Download an allowlisted artifact, verify SHA-256 before committing to disk, and atomically rename."""
        digest_norm = (expected_sha256 or "").strip().lower()
        if len(digest_norm) != 64 or any(c not in "0123456789abcdef" for c in digest_norm):
            raise IntegrityError(f"Missing or invalid expected SHA-256 digest: {expected_sha256!r}")

        status, resp_headers, data = self.request(
            "GET",
            url,
            headers=headers,
            timeout_s=timeout_s,
            max_bytes=max_bytes,
            max_redirects=max_redirects,
            extra_allowed_hosts=extra_allowed_hosts,
        )
        if status != 200:
            raise HTTPPolicyError(f"Download failed with HTTP {status} for {url}")

        dest = Path(dest_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest.with_suffix(dest.suffix + ".part")

        hasher = hashlib.sha256()
        hasher.update(data)
        computed_sha = hasher.hexdigest().lower()

        if on_progress is not None:
            total_len = int(resp_headers.get("content-length") or resp_headers.get("Content-Length") or len(data))
            on_progress(len(data), total_len)

        if computed_sha != digest_norm:
            part_path.unlink(missing_ok=True)
            raise IntegrityError(
                f"SHA-256 checksum mismatch for {dest.name}: expected {digest_norm}, got {computed_sha}"
            )

        part_path.write_bytes(data)
        os.replace(part_path, dest)
        return computed_sha


http_client = HardenedHTTPClient()
