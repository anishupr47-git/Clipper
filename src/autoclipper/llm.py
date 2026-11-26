"""Local LLM client for AutoClipper.

Supports Ollama API, schema-constrained generation (reason-first),
and deterministic VRAM unloading before NVENC video rendering.
Governed by PLAN.md §6.7, MODULES.md §2.11, and FIX.md A1.
"""

import json
import logging
import re
from typing import Any

from autoclipper.housekeeping import wait_vram_below
from autoclipper.security.http_client import IntegrityError, http_client, validate_ollama_url
from autoclipper.security.secrets_store import verify_token_constant_time

logger = logging.getLogger(__name__)


class OllamaLLM:
    """Ollama client with schema-constrained JSON outputs and VRAM reclamation."""

    def __init__(
        self,
        model: str = "qwen2.5:14b",
        base_url: str = "http://127.0.0.1:11434",
        num_ctx: int = 8192,
        timeout_s: float = 300.0,
        *,
        host: str | None = None,
        allow_remote_https: bool = False,
        expected_digest: str | None = None,
        require_digest: bool = False,
    ) -> None:
        self.model = model
        self.allow_remote_https = allow_remote_https
        self.base_url = validate_ollama_url(host or base_url, allow_remote_https=allow_remote_https)
        self.num_ctx = num_ctx
        self.timeout_s = timeout_s
        self.expected_digest = expected_digest.strip().lower() if expected_digest else None
        self.require_digest = bool(require_digest)
        self._warned_unpinned = False

    @classmethod
    def list_models(
        cls,
        base_url: str = "http://127.0.0.1:11434",
        *,
        allow_remote_https: bool = False,
        timeout_s: float = 3.0,
    ) -> list[dict[str, Any]]:
        """Query Ollama /api/tags through validated http_client."""
        validated = validate_ollama_url(base_url, allow_remote_https=allow_remote_https)
        status, _, body = http_client.request_local_ollama(
            "GET",
            f"{validated}/api/tags",
            timeout_s=timeout_s,
            allow_remote_https=allow_remote_https,
        )
        if status >= 400:
            raise RuntimeError(f"Ollama /api/tags returned HTTP {status}")
        data = json.loads(body.decode("utf-8"))
        return list(data.get("models", []))

    @classmethod
    def has_model(
        cls,
        model_tag: str,
        base_url: str = "http://127.0.0.1:11434",
        *,
        allow_remote_https: bool = False,
        timeout_s: float = 3.0,
    ) -> bool:
        """Return True if model_tag is installed on the local Ollama daemon."""
        try:
            models = cls.list_models(base_url=base_url, allow_remote_https=allow_remote_https, timeout_s=timeout_s)
            names = [m.get("name", "") for m in models]
            return any(n == model_tag or n.startswith(model_tag) for n in names)
        except Exception:
            return False

    def verify_model_digest(self) -> None:
        """Verify pinned Ollama model digest when configured or required (M3, fail closed)."""
        if not self.expected_digest:
            if self.require_digest:
                raise IntegrityError(
                    f"Ollama model digest pinning required for {self.model!r}; set ollama_model_digest in config.yaml"
                )
            if not self._warned_unpinned:
                self._warned_unpinned = True
                logger.warning(
                    "Ollama model %r is running without a pinned ollama_model_digest (local dev mode); "
                    "set ollama_model_digest and require_ollama_digest=true in config.yaml to enforce M3 integrity.",
                    self.model,
                )
            return
        status, _, body = http_client.request_local_ollama(
            "GET",
            f"{self.base_url}/api/tags",
            timeout_s=10.0,
            allow_remote_https=self.allow_remote_https,
        )
        if status >= 400:
            raise IntegrityError(f"Failed to query Ollama tags for digest verification (HTTP {status})")
        models = json.loads(body.decode("utf-8")).get("models", [])
        match = next((m for m in models if m.get("name") == self.model), None)
        actual = str((match or {}).get("digest", "")).strip().lower()
        if not actual or not verify_token_constant_time(actual, self.expected_digest):
            raise IntegrityError(
                f"Ollama model digest mismatch for {self.model!r}: expected {self.expected_digest}, got {actual!r}"
            )

    def generate(
        self,
        prompt: str,
        schema: dict[str, Any] | None = None,
        system: str | None = None,
        temperature: float = 0.2,
    ) -> str:
        """Call Ollama /api/generate with optional schema and system prompt."""
        self.verify_model_digest()
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "tools": [],
            "options": {
                "temperature": temperature,
                "num_ctx": self.num_ctx,
            },
        }
        if system:
            payload["system"] = system
        if schema:
            payload["format"] = schema

        status, _, body = http_client.request_local_ollama(
            "POST",
            f"{self.base_url}/api/generate",
            json_body=payload,
            timeout_s=self.timeout_s,
            allow_remote_https=self.allow_remote_https,
        )
        if status >= 400:
            raise RuntimeError(f"Ollama /api/generate returned HTTP {status}")
        data = json.loads(body.decode("utf-8"))
        return str(data.get("response", ""))

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        system: str | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Generate structured JSON adhering to the given schema."""
        raw_text = self.generate(
            prompt=prompt,
            schema=schema,
            system=system,
            temperature=temperature,
        )

        clean = raw_text.strip()
        # Strip markdown fences if present
        if clean.startswith("```"):
            clean = re.sub(r"^```(?:json)?\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)

        try:
            return json.loads(clean)
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse JSON response from LLM: %s\nRaw output: %s", exc, raw_text)
            raise ValueError(f"Malformed LLM JSON response: {exc}") from exc

    def unload(self) -> None:
        """Evict model from VRAM immediately using keep_alive: 0 and wait for baseline."""
        payload = {
            "model": self.model,
            "keep_alive": 0,
            "tools": [],
        }
        try:
            http_client.request_local_ollama(
                "POST",
                f"{self.base_url}/api/generate",
                json_body=payload,
                timeout_s=10.0,
                allow_remote_https=self.allow_remote_https,
            )
        except Exception as exc:
            logger.debug("Ollama unload call encountered error: %s", exc)

        # Block until baseline VRAM is achieved
        wait_vram_below(limit_mb=1500, timeout_s=30.0)

    def warmup(self) -> None:
        """Background warm-up prompt with 5-minute keepalive."""
        payload = {
            "model": self.model,
            "prompt": "hi",
            "stream": False,
            "keep_alive": "5m",
            "tools": [],
            "options": {
                "num_ctx": self.num_ctx,
            },
        }
        try:
            http_client.request_local_ollama(
                "POST",
                f"{self.base_url}/api/generate",
                json_body=payload,
                timeout_s=10.0,
                allow_remote_https=self.allow_remote_https,
            )
        except Exception as exc:
            logger.debug("Ollama warmup call encountered error: %s", exc)
