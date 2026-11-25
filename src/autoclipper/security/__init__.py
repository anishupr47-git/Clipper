"""Canonical security wrappers for AutoClipper (SECURITY.md v1.0 Section C)."""
from autoclipper.security.http_client import (
    MODEL_ASSET_HOSTS,
    PUBLISHING_API_HOSTS,
    SUBTITLE_CDN_HOSTS,
    HTTPPolicyError,
    IntegrityError,
    http_client,
    validate_ollama_url,
    verify_outbound_target,
)
from autoclipper.security.paths import (
    PathSecurityError,
    ensure_user_only_dir,
    resolve_video_dir,
    safe_join,
    verify_opened_file,
)
from autoclipper.security.proc import (
    SubprocessSecurityError,
    build_safe_env,
    prepare_command,
    resolve_binary,
    run,
)
from autoclipper.security.secrets_store import (
    SecretInstallError,
    SecretScrubFilter,
    SecretsStore,
    ephemeral_cookies_file,
    scrub_secrets,
    secrets_store,
    verify_token_constant_time,
)
from autoclipper.security.url_validator import (
    MediaURLValidationError,
    ValidatedMediaURL,
    build_hardened_ytdlp_opts,
    resolve_short_link,
    validate_media_url,
)

__all__ = [
    "HTTPPolicyError",
    "IntegrityError",
    "MODEL_ASSET_HOSTS",
    "PUBLISHING_API_HOSTS",
    "SUBTITLE_CDN_HOSTS",
    "http_client",
    "validate_ollama_url",
    "verify_outbound_target",
    "PathSecurityError",
    "ensure_user_only_dir",
    "resolve_video_dir",
    "safe_join",
    "verify_opened_file",
    "SubprocessSecurityError",
    "build_safe_env",
    "prepare_command",
    "resolve_binary",
    "run",
    "SecretInstallError",
    "SecretScrubFilter",
    "SecretsStore",
    "ephemeral_cookies_file",
    "scrub_secrets",
    "secrets_store",
    "verify_token_constant_time",
    "MediaURLValidationError",
    "ValidatedMediaURL",
    "build_hardened_ytdlp_opts",
    "resolve_short_link",
    "validate_media_url",
]
