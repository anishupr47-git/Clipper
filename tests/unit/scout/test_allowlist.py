"""Unit tests for creator allowlist permissions and outreach generator.
"""
from pathlib import Path

from autoclipper.scout.allowlist import (
    generate_outreach_message,
    is_channel_allowed,
    load_allowlist,
    save_allowlist,
)


def test_allowlist_persistence_and_matching(tmp_path: Path):
    cfg_file = tmp_path / "allowlist.json"
    save_allowlist({"Shroud", "Kyedae"}, config_path=cfg_file)

    loaded = load_allowlist(config_path=cfg_file)
    assert "shroud" in loaded
    assert "kyedae" in loaded
    assert "ninja" not in loaded

    # Case-insensitive checks
    assert is_channel_allowed("SHROUD", allowlist=loaded)
    assert is_channel_allowed("kyedae", allowlist=loaded)
    assert not is_channel_allowed("UnapprovedStreamer", allowlist=loaded)


def test_generate_outreach_message():
    msg = generate_outreach_message(
        channel_name="Summit1g",
        clip_title="Insane 1v4 Molotov Clutch",
    )
    assert "Summit1g" in msg
    assert "Insane 1v4 Molotov Clutch" in msg
    assert "prominent on-screen credit" in msg
    assert "description and bio" in msg
