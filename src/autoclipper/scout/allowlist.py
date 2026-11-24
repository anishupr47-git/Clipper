"""Creator copyright allowlist gate and outreach message generator.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Set

_DEFAULT_ALLOWLIST = {"shroud", "kyedae", "ludwig", "moistcr1tikal"}
_DEFAULT_CONFIG_PATH = Path("config") / "allowlist.json"


def load_allowlist(config_path: Path | None = None) -> set[str]:
    """Loads approved channel names from JSON config, falling back to sovereign defaults."""
    target_path = config_path or _DEFAULT_CONFIG_PATH
    if not target_path.exists():
        return set(_DEFAULT_ALLOWLIST)

    try:
        data = json.loads(target_path.read_text(encoding="utf-8"))
        channels = data.get("allowed_channels", [])
        return {c.strip().lower() for c in channels if isinstance(c, str)}
    except Exception:
        return set(_DEFAULT_ALLOWLIST)


def save_allowlist(channels: Set[str], config_path: Path | None = None) -> None:
    """Persists approved channel names to JSON config file."""
    target_path = config_path or _DEFAULT_CONFIG_PATH
    target_path.parent.mkdir(parents=True, exist_ok=True)
    clean_list = sorted({c.strip().lower() for c in channels if c.strip()})
    target_path.write_text(json.dumps({"allowed_channels": clean_list}, indent=2), encoding="utf-8")


def is_channel_allowed(channel_name_or_id: str, allowlist: Set[str] | None = None) -> bool:
    """Verifies if a streamer or channel is approved for clip ingestion."""
    al = allowlist if allowlist is not None else load_allowlist()
    return channel_name_or_id.strip().lower() in al


def generate_outreach_message(channel_name: str, clip_title: str) -> str:
    """Generates standard polite creator rights clearance text for unlisted channels."""
    sanitized_name = channel_name.strip() or "there"
    sanitized_title = clip_title.strip() or "your stream moment"

    return (
        f"Hey {sanitized_name}, loved your stream today! "
        f"I run a highlights channel and'd love to edit and feature your moment \"{sanitized_title}\" "
        f"with prominent on-screen credit and your channel links in the description and bio. "
        f"Let me know if that sounds good with you!"
    )
