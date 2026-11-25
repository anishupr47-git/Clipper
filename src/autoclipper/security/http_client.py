"""Single outbound HTTP wrapper with host allowlist, DNS pinning, and byte limits (SECURITY.md N7, L1, D3, R5)."""
from __future__ import annotations

import ipaddress
import socket
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

import httpx


class HTTPPolicyError(ValueError):
    """Raised when an outbound HTTP request violates host, DNS/IP, scheme, redirect, or byte policies."""


ALLOWED_OUTBOUND_HOSTS = frozenset(
    {
        "api.twitch.tv",
        "id.twitch.tv",
        "www.googleapis.com",
        "youtube.googleapis.com",
        "oauth2.googleapis.com",
        "open.tiktokapis.com",
        "graph.facebook.com",
        "api.twitter.com",
        "api.x.com",
        "upload.twitter.com",
        "huggingface.co",
        "github.com",
        "objects.githubusercontent.com",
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
    if isinstance(body, dict):
        req_kwargs["json"] = body
    elif body is not None:
        req_kwargs["content"] = body

    with httpx.Client(follow_redirects=False, timeout=timeout_s) as client:
        with client.stream(method, pinned_url, **req_kwargs) as resp:
            resp_headers = dict(resp.headers)
            chunks = list(resp.iter_bytes())
            return resp.status_code, resp_headers, chunks


class HardenedHTTPClient:
    """Single outbound HTTP gateway enforcing allowlist, DNS pinning, redirect cap, and byte ceiling."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        content: bytes | None = None,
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
        current_url = url
        req_headers = dict(headers or {})
        body: bytes | dict[str, Any] | None = json_body if json_body is not None else content

        for hop in range(max_redirects + 1):
            _, pinned_ip = verify_outbound_target(
                current_url,
                resolver=resolver,
                extra_allowed_hosts=extra_allowed_hosts,
            )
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


http_client = HardenedHTTPClient()
