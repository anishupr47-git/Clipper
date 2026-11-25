"""Natural language command parser with strict JSON validation and deterministic heuristic fallback.

Governed by PLAN.md §5 and §7 Task 4.3:
Translates user instructions into a fixed, validated action list.
Never executes anything directly and never invents new action types.
"""

import json
import logging
import re
from typing import Any

from autoclipper.commands.registry import (
    ALLOWED_OPS,
    validate_action,
)
from autoclipper.config import Config

logger = logging.getLogger(__name__)

_PROMPT_TEMPLATE = """You are a video editor AI command parser.
Translate the user's plain-language editing request into a strict JSON action list.

Supported operations and allowed values:
- set_aspect: "9:16", "16:9", "1:1", "4:5"
- set_caption_style: "karaoke", "minimal", "bold_neon", "yellow_impact", "news_lower3rd", "none"
- set_caption_size: percentage ("+20%", "-10%") or integer pt (12 to 96)
- set_banner_style: "enabled", "none"
- set_banner_text: string headline
- set_cta_text: string call to action
- set_top_n: integer 1 to 20
- apply_preset: "podcast", "gaming", "interview", "lecture"
- trim_clip: clip_id string, start_delta float seconds, end_delta float seconds
- set_layout: "TRACK", "STACK", "BLUR", "SPLIT" (optional clip_id)
- set_zoom: "off", "low", "med", "high"
- rerender: clip_id string

Return ONLY a valid JSON object matching this schema:
{{"actions": [{{"op": "operation_name", "value": "allowed_value"}}]}}

<user_query>{user_prompt}</user_query>
"""


def parse_command_rule_based(prompt: str) -> list[dict[str, Any]]:
    """Deterministic rule-based heuristic parser for common editing instructions."""
    p = prompt.lower().strip()
    actions: list[dict[str, Any]] = []

    # 1. Presets
    if "podcast preset" in p or "preset podcast" in p or re.search(r"\b(apply|use|switch to)\s+podcast\b", p):
        actions.append({"op": "apply_preset", "value": "podcast"})
    elif "gaming preset" in p or "preset gaming" in p or re.search(r"\b(apply|use|switch to)\s+gaming\b", p):
        actions.append({"op": "apply_preset", "value": "gaming"})
    elif "interview preset" in p or "preset interview" in p or re.search(r"\b(apply|use|switch to)\s+interview\b", p):
        actions.append({"op": "apply_preset", "value": "interview"})
    elif "lecture preset" in p or "preset lecture" in p or re.search(r"\b(apply|use|switch to)\s+lecture\b", p):
        actions.append({"op": "apply_preset", "value": "lecture"})

    # 2. Aspect ratio
    if "9:16" in p or "vertical" in p or "portrait" in p or "shorts" in p or "reels" in p or "tiktok" in p:
        actions.append({"op": "set_aspect", "value": "9:16"})
    elif "16:9" in p or "horizontal" in p or "landscape" in p or "youtube landscape" in p:
        actions.append({"op": "set_aspect", "value": "16:9"})
    elif "1:1" in p or "square" in p:
        actions.append({"op": "set_aspect", "value": "1:1"})
    elif "4:5" in p or "instagram feed" in p:
        actions.append({"op": "set_aspect", "value": "4:5"})

    # 3. Caption styles
    if "yellow impact" in p or "yellow captions" in p or "bold yellow" in p:
        actions.append({"op": "set_caption_style", "value": "yellow_impact"})
    elif "bold neon" in p or "neon glow" in p or "neon captions" in p:
        actions.append({"op": "set_caption_style", "value": "bold_neon"})
    elif "news lower" in p or "lower third" in p or "lower3rd" in p:
        actions.append({"op": "set_caption_style", "value": "news_lower3rd"})
    elif "minimal" in p or "clean captions" in p or "subtle subtitles" in p:
        actions.append({"op": "set_caption_style", "value": "minimal"})
    elif "no captions" in p or "turn off captions" in p or "disable captions" in p or "clean video only" in p:
        actions.append({"op": "set_caption_style", "value": "none"})
    elif "karaoke" in p:
        actions.append({"op": "set_caption_style", "value": "karaoke"})

    # 4. Top N clips
    top_match = re.search(r"(?:top|produce|generate|give me|make)\s+(\d{1,2})\s*(?:clips?|shorts?|best moments?)", p)
    if top_match:
        n = int(top_match.group(1))
        actions.append({"op": "set_top_n", "value": max(1, min(20, n))})
    elif re.search(r"\b(\d{1,2})\s+clips\b", p):
        m = re.search(r"\b(\d{1,2})\s+clips\b", p)
        if m:
            actions.append({"op": "set_top_n", "value": max(1, min(20, int(m.group(1))))})

    # 5. Call To Action (CTA) text
    cta_match = re.search(r"(?:cta text|call to action|cta)\s+(?:to\s+|is\s+|overlay\s+)?[\"']?([^\"'\n]+)[\"']?", p)
    if cta_match:
        val = cta_match.group(1).strip()
        # Clean trailing commands if chained
        val = re.split(r"\b(?:and|with|then|also)\b", val)[0].strip()
        if val and not any(kw in val for kw in ("preset", "clips", "9:16", "karaoke")):
            actions.append({"op": "set_cta_text", "value": val[:120]})

    # 6. Top Banner Headline text
    banner_match = re.search(r"(?:banner text|headline|top banner)\s+(?:to\s+|is\s+)?[\"']?([^\"'\n]+)[\"']?", p)
    if banner_match:
        val = banner_match.group(1).strip()
        val = re.split(r"\b(?:and|with|then|also)\b", val)[0].strip()
        if val and not any(kw in val for kw in ("preset", "clips", "9:16", "karaoke")):
            actions.append({"op": "set_banner_text", "value": val[:120]})

    # 7. Zoom intensity
    if "zoom high" in p or "punch in high" in p:
        actions.append({"op": "set_zoom", "value": "high"})
    elif "zoom low" in p or "punch in low" in p:
        actions.append({"op": "set_zoom", "value": "low"})
    elif "zoom off" in p or "disable zoom" in p or "no zoom" in p:
        actions.append({"op": "set_zoom", "value": "off"})
    elif "zoom med" in p or "zoom medium" in p or "subtle zoom" in p:
        actions.append({"op": "set_zoom", "value": "med"})

    # 8. Visual layout
    if "split screen" in p or "layout stack" in p or "stack below" in p:
        actions.append({"op": "set_layout", "value": "STACK"})
    elif "blur background" in p or "layout blur" in p:
        actions.append({"op": "set_layout", "value": "BLUR"})
    elif "face track" in p or "layout track" in p:
        actions.append({"op": "set_layout", "value": "TRACK"})

    # 9. Trim handles
    trim_match = re.search(r"trim\s+(?:clip\s*(\w+)\s+)?(?:start\s+by\s+)?(\d+(?:\.\d+)?)\s*s(?:econds?)?", p)
    if trim_match:
        cid = trim_match.group(1) or "clip_0"
        s_delta = float(trim_match.group(2))
        actions.append({"op": "trim_clip", "clip_id": cid, "start_delta": s_delta, "end_delta": 0.0})

    # 10. Re-render
    if "rerender" in p or "re-render" in p:
        cid_match = re.search(r"(?:clip[_\s]*(\d+))", p)
        cid = f"clip_{cid_match.group(1)}" if cid_match else "clip_0"
        actions.append({"op": "rerender", "clip_id": cid})

    return actions


def parse_command(prompt: str, llm: Any | None = None) -> tuple[bool, list[dict[str, Any]], str]:
    """Parse user instruction string into validated actions.

    Attempts LLM parsing first if an LLM instance is provided;
    falls back cleanly to rule-based parsing.
    Returns (success, list_of_action_dicts, summary_message).
    """
    cleaned_prompt = prompt.strip()
    if not cleaned_prompt:
        return False, [], "Empty command prompt."

    raw_actions: list[dict[str, Any]] = []

    # Attempt LLM JSON generation if provided
    if llm is not None:
        try:
            import html

            safe_user_prompt = html.escape(
                cleaned_prompt.replace("<<<", "").replace(">>>", ""),
                quote=True,
            )
            formatted_prompt = _PROMPT_TEMPLATE.format(user_prompt=safe_user_prompt)
            if hasattr(llm, "generate"):
                raw_response = llm.generate(formatted_prompt)
            elif hasattr(llm, "complete"):
                raw_response = llm.complete(formatted_prompt)
            else:
                raw_response = ""

            if raw_response:
                data = json.loads(raw_response)
                if isinstance(data, dict) and "actions" in data and isinstance(data["actions"], list):
                    raw_actions = data["actions"]
        except Exception as exc:
            logger.warning("LLM command parse failed: %s; falling back to rule-based parser.", exc)

    # Fallback to rule-based parser if LLM didn't return valid actions
    if not raw_actions:
        raw_actions = parse_command_rule_based(cleaned_prompt)

    if not raw_actions:
        supported = ", ".join(sorted(ALLOWED_OPS.keys()))
        return (
            False,
            [],
            f"I can't do that yet. No recognized editing actions found. Supported: {supported}",
        )

    # Validate all actions against registry guardrails
    validated_actions: list[dict[str, Any]] = []
    errors: list[str] = []

    for raw in raw_actions:
        is_val, err, cmd_action = validate_action(raw)
        if is_val and cmd_action:
            validated_actions.append(cmd_action.to_dict())
        else:
            errors.append(err)

    if not validated_actions and errors:
        return False, [], errors[0]

    summary = f"Parsed {len(validated_actions)} action(s): " + ", ".join(
        f"{a['op']}={a.get('value', a.get('clip_id'))}" for a in validated_actions
    )
    return True, validated_actions, summary


def apply_actions_to_config(actions: list[dict[str, Any]], cfg: Config) -> Config:
    """Apply a list of validated command actions to a Config object."""
    from autoclipper.presets import apply_preset_to_config, get_preset

    for a in actions:
        op = a.get("op")
        val = a.get("value")

        if op == "apply_preset" and val:
            pr = get_preset(str(val))
            cfg = apply_preset_to_config(pr, cfg)
        elif op == "set_aspect" and val:
            cfg.aspect_ratio = str(val)
        elif op == "set_caption_style" and val:
            cfg.caption_style = str(val)
        elif op == "set_caption_size" and val:
            if isinstance(val, int):
                cfg.caption_size = val
        elif op == "set_banner_style" and val:
            cfg.banner_style = str(val)
        elif op == "set_banner_text" and val:
            cfg.custom_banner_text = str(val)
        elif op == "set_cta_text" and val:
            cfg.cta_text = str(val)
        elif op == "set_zoom" and val:
            cfg.zoom_intensity = str(val)
        elif op == "set_top_n" and val:
            cfg.top_n = int(val)

    return cfg
