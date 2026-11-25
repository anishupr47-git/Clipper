"""Unit tests and 50-phrase accuracy benchmark for natural-language command engine.

Governed by PLAN.md §5 and §7 Task 4.3.
"""

from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from autoclipper.cli import app as cli_app
from autoclipper.commands.parser import (
    apply_actions_to_config,
    parse_command,
    parse_command_rule_based,
)
from autoclipper.commands.registry import (
    ALLOWED_OPS,
    list_supported_operations,
    validate_action,
)
from autoclipper.config import Config
from autoclipper.webapp import app as web_app


def test_registry_validation_and_guardrails():
    # Valid op
    is_val, err, act = validate_action({"op": "set_aspect", "value": "9:16"})
    assert is_val is True
    assert act is not None
    assert act.op == "set_aspect"
    assert act.value == "9:16"

    # Unsupported / malicious op rejected safely
    is_val, err, act = validate_action({"op": "drop_tables", "value": "all"})
    assert is_val is False
    assert "I can't do that yet" in err
    assert act is None

    # Invalid value for valid op rejected
    is_val, err, act = validate_action({"op": "set_aspect", "value": "21:9"})
    assert is_val is False
    assert "Invalid value" in err

    # Bounds clamping for set_top_n
    is_val, err, act = validate_action({"op": "set_top_n", "value": 999})
    assert is_val is True
    assert act.value == 20

    is_val, err, act = validate_action({"op": "set_top_n", "value": -5})
    assert is_val is True
    assert act.value == 1

    # Operations list
    ops_list = list_supported_operations()
    assert len(ops_list) == len(ALLOWED_OPS)


def test_50_phrase_benchmark_accuracy():
    """Verify natural language parser achieves >=90% accuracy across 50 diverse phrases."""
    test_suite = [
        # 1-5: Aspect ratio
        ("make it vertical 9:16", {"set_aspect": "9:16"}),
        ("convert to 16:9 landscape", {"set_aspect": "16:9"}),
        ("format as square 1:1", {"set_aspect": "1:1"}),
        ("make it 4:5 instagram feed", {"set_aspect": "4:5"}),
        ("switch to shorts format", {"set_aspect": "9:16"}),
        # 6-12: Captions
        ("use karaoke captions", {"set_caption_style": "karaoke"}),
        ("turn on yellow impact captions", {"set_caption_style": "yellow_impact"}),
        ("bold neon subtitles please", {"set_caption_style": "bold_neon"}),
        ("documentary news lower third style", {"set_caption_style": "news_lower3rd"}),
        ("minimal clean subtitles", {"set_caption_style": "minimal"}),
        ("disable captions completely", {"set_caption_style": "none"}),
        ("clean video only no captions", {"set_caption_style": "none"}),
        # 13-16: Presets
        ("apply podcast preset", {"apply_preset": "podcast"}),
        ("switch to gaming preset", {"apply_preset": "gaming"}),
        ("use interview preset", {"apply_preset": "interview"}),
        ("lecture preset", {"apply_preset": "lecture"}),
        # 17-20: Clip count
        ("give me top 5 clips", {"set_top_n": 5}),
        ("generate 10 clips", {"set_top_n": 10}),
        ("make 3 shorts", {"set_top_n": 3}),
        ("produce 7 best moments", {"set_top_n": 7}),
        # 21-23: CTA text
        ("cta text follow for part 2", {"set_cta_text": "follow for part 2"}),
        ("call to action subscribe to channel", {"set_cta_text": "subscribe to channel"}),
        ("cta is link in bio", {"set_cta_text": "link in bio"}),
        # 24-26: Banner headline
        ("headline watch till the end", {"set_banner_text": "watch till the end"}),
        ("banner text wait for it", {"set_banner_text": "wait for it"}),
        ("top banner unbelievable moment", {"set_banner_text": "unbelievable moment"}),
        # 27-30: Zoom
        ("zoom high", {"set_zoom": "high"}),
        ("punch in low", {"set_zoom": "low"}),
        ("subtle zoom", {"set_zoom": "med"}),
        ("disable zoom", {"set_zoom": "off"}),
        # 31-33: Layout
        ("split screen video", {"set_layout": "STACK"}),
        ("blur background", {"set_layout": "BLUR"}),
        ("face track layout", {"set_layout": "TRACK"}),
        # 34-35: Trim & rerender
        ("trim clip 1 start by 5 seconds", {"trim_clip": 5.0}),
        ("rerender clip 2", {"rerender": "clip_2"}),
        # 36-50: Combinations
        ("vertical 9:16 with karaoke captions", {"set_aspect": "9:16", "set_caption_style": "karaoke"}),
        ("gaming preset with top 5 clips", {"apply_preset": "gaming", "set_top_n": 5}),
        ("podcast preset in 9:16", {"apply_preset": "podcast", "set_aspect": "9:16"}),
        ("switch to landscape and turn off captions", {"set_aspect": "16:9", "set_caption_style": "none"}),
        ("yellow captions with 10 clips", {"set_caption_style": "yellow_impact", "set_top_n": 10}),
        ("reels format with cta text check bio", {"set_aspect": "9:16", "set_cta_text": "check bio"}),
        ("tiktok format with headline crazy ending", {"set_aspect": "9:16", "set_banner_text": "crazy ending"}),
        ("square video with minimal captions", {"set_aspect": "1:1", "set_caption_style": "minimal"}),
        ("interview preset with 4 clips", {"apply_preset": "interview", "set_top_n": 4}),
        ("lecture preset in 16:9 format", {"apply_preset": "lecture", "set_aspect": "16:9"}),
        ("bold neon glow with high punch in", {"set_caption_style": "bold_neon", "set_zoom": "high"}),
        ("lower third with no zoom", {"set_caption_style": "news_lower3rd", "set_zoom": "off"}),
        ("top 8 clips in vertical format", {"set_top_n": 8, "set_aspect": "9:16"}),
        ("produce 4 clips with split screen", {"set_top_n": 4, "set_layout": "STACK"}),
        ("re-render clip 0", {"rerender": "clip_0"}),
    ]

    assert len(test_suite) == 50

    passed = 0
    for phrase, expected in test_suite:
        actions = parse_command_rule_based(phrase)
        action_map = {}
        for a in actions:
            if a["op"] == "trim_clip":
                action_map["trim_clip"] = a.get("start_delta")
            elif a["op"] == "rerender":
                action_map["rerender"] = a.get("clip_id")
            else:
                action_map[a["op"]] = a.get("value")

        all_matched = True
        for k, v in expected.items():
            if k not in action_map or action_map[k] != v:
                all_matched = False
                break
        if all_matched:
            passed += 1

    accuracy = passed / len(test_suite)
    # AC: >= 90% accuracy
    assert accuracy >= 0.90, f"Accuracy was {accuracy * 100:.1f}%, expected >= 90%"


def test_mocked_llm_json_command_parsing():
    mock_llm = MagicMock()
    mock_llm.generate.return_value = '{"actions": [{"op": "set_aspect", "value": "9:16"}, {"op": "set_caption_style", "value": "bold_neon"}]}'

    success, actions, summary = parse_command("make it look like tiktok with glow", llm=mock_llm)
    assert success is True
    assert len(actions) == 2
    assert actions[0] == {"op": "set_aspect", "value": "9:16"}
    assert actions[1] == {"op": "set_caption_style", "value": "bold_neon"}


def test_apply_actions_to_config():
    cfg = Config()
    actions = [
        {"op": "set_aspect", "value": "1:1"},
        {"op": "set_caption_style", "value": "yellow_impact"},
        {"op": "set_top_n", "value": 5},
        {"op": "set_cta_text", "value": "Subscribe!"},
        {"op": "set_zoom", "value": "high"},
    ]

    updated = apply_actions_to_config(actions, cfg)
    assert updated.aspect_ratio == "1:1"
    assert updated.caption_style == "yellow_impact"
    assert updated.top_n == 5
    assert updated.cta_text == "Subscribe!"
    assert updated.zoom_intensity == "high"


def test_cli_instruct_command():
    runner = CliRunner()
    result = runner.invoke(
        cli_app,
        ["instruct", "make it 9:16 vertical with yellow captions", "--yes"],
    )
    assert result.exit_code == 0
    assert "set_aspect" in result.output
    assert "9:16" in result.output
    assert "set_caption_style" in result.output


def test_webapp_command_parse_endpoint():
    from autoclipper.webapp import issue_bootstrap_otp as _issue_otp
    client = TestClient(web_app, base_url="http://127.0.0.1:8000")
    _boot = client.post("/api/session/bootstrap", json={"otp": _issue_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(_boot.cookies)
    client.headers.update({"X-CSRF-Token": _boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})
    resp = client.post("/api/commands/parse", json={"prompt": "convert to 9:16 vertical with top 5 clips"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    ops = [a["op"] for a in data["actions"]]
    assert "set_aspect" in ops
    assert "set_top_n" in ops
