"""Negative & invariant tests for outbound http_client wrapper (N7, L1, D3, R5)."""
from __future__ import annotations

import pytest

from autoclipper.security.http_client import (
    HTTPPolicyError,
    http_client,
    validate_ollama_url,
    verify_outbound_target,
)


def test_unlisted_domain_rejected():
    """N7 & D3: Arbitrary domains not in allowlist are blocked before DNS or connect."""
    with pytest.raises(HTTPPolicyError, match="allowlist"):
        verify_outbound_target("https://evil-exfil.example.com/steal")


@pytest.mark.parametrize(
    "poisoned_ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "::1",
        "fe80::1",
        "fc00::1",
    ],
)
def test_dns_rebinding_non_global_ips_rejected(poisoned_ip: str):
    """N7: Fake resolver returning non-global/private IPs triggers SSRF block."""
    def fake_resolver(host: str, port: int) -> list[str]:
        return [poisoned_ip]

    with pytest.raises(HTTPPolicyError, match="non-global"):
        verify_outbound_target("https://api.twitch.tv/helix/streams", resolver=fake_resolver)


def test_http_scheme_rejected_for_remote_apis():
    """N7: Remote APIs must use HTTPS."""
    with pytest.raises(HTTPPolicyError, match="HTTPS"):
        verify_outbound_target("http://api.twitch.tv/helix/streams")


def test_ollama_host_lock():
    """N7 & L1: Local Ollama allowed only on loopback unless explicit HTTPS remote opt-in."""
    assert validate_ollama_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"
    assert validate_ollama_url("http://localhost:11434") == "http://localhost:11434"

    with pytest.raises(HTTPPolicyError):
        validate_ollama_url("http://192.168.1.50:11434")

    with pytest.raises(HTTPPolicyError):
        validate_ollama_url("http://remote-ollama.example.com:11434")

    # Explicit remote HTTPS opt-in allowed only if explicitly opted in
    assert validate_ollama_url("https://ollama.example.com", allow_remote_https=True) == "https://ollama.example.com"


def test_http_client_byte_ceiling_enforced():
    """R5: Streaming response byte cap aborts oversized replies even without Content-Length."""
    def fake_resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]  # public example IP

    # Simulate oversized chunk stream via transport hook
    def fake_transport(method, url, pinned_ip, headers, body, timeout_s):
        return 200, {}, [b"A" * 1024, b"B" * 1024, b"C" * 1024]

    with pytest.raises(HTTPPolicyError, match="byte cap"):
        http_client.request(
            "GET",
            "https://api.twitch.tv/helix/streams",
            max_bytes=2048,
            resolver=fake_resolver,
            transport=fake_transport,
        )
