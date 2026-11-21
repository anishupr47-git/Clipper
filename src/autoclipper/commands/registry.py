"""Action registry and schema validator for natural-language commands.

Governed by PLAN.md §5:
The LLM translates words into a fixed, validated action list.
It never executes anything directly and never invents new action types.
"""

from dataclasses import dataclass
from typing import Any

ALLOWED_OPS = {
    "set_aspect": {
        "description": "Set video aspect ratio",
        "allowed_values": ["9:16", "16:9", "1:1", "4:5"],
    },
    "set_caption_style": {
        "description": "Choose subtitle style template",
        "allowed_values": ["karaoke", "minimal", "bold_neon", "yellow_impact", "news_lower3rd", "none"],
    },
    "set_caption_size": {
        "description": "Adjust font size percentage or point size",
        "min": 12,
        "max": 96,
    },
    "set_banner_style": {
        "description": "Enable or disable top hook banner pill",
        "allowed_values": ["enabled", "none"],
    },
    "set_banner_text": {
        "description": "Set custom hook banner headline text",
        "max_length": 120,
    },
    "set_cta_text": {
        "description": "Set Call-To-Action overlay text",
        "max_length": 120,
    },
    "set_top_n": {
        "description": "Number of viral clips to produce",
        "min": 1,
        "max": 20,
    },
    "apply_preset": {
        "description": "Apply a brand kit preset",
        "allowed_values": ["podcast", "gaming", "interview", "lecture"],
    },
    "trim_clip": {
        "description": "Adjust start/end boundary deltas for a specific clip",
        "bounds": (-60.0, 60.0),
    },
    "set_layout": {
        "description": "Set visual framing layout for a clip",
        "allowed_values": ["TRACK", "STACK", "BLUR", "SPLIT"],
    },
    "set_zoom": {
        "description": "Set subtle punch-in zoom intensity",
        "allowed_values": ["off", "low", "med", "high"],
    },
    "rerender": {
        "description": "Trigger re-render for a specific clip",
    },
}


@dataclass
class CommandAction:
    op: str
    value: Any = None
    clip_id: str | None = None
    start_delta: float = 0.0
    end_delta: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"op": self.op}
        if self.value is not None:
            d["value"] = self.value
        if self.clip_id is not None:
            d["clip_id"] = self.clip_id
        if self.op == "trim_clip":
            d["start_delta"] = self.start_delta
            d["end_delta"] = self.end_delta
        return d


def validate_action(action: dict[str, Any]) -> tuple[bool, str, CommandAction | None]:
    """Validate raw action dictionary against registry rules.

    Returns (is_valid, error_message, sanitized_command_action).
    """
    if not isinstance(action, dict):
        return False, "Action must be a JSON object", None

    op = action.get("op")
    if not op or op not in ALLOWED_OPS:
        supported = ", ".join(sorted(ALLOWED_OPS.keys()))
        return False, f"I can't do that yet. Unsupported op '{op}'. Supported: {supported}", None

    rules = ALLOWED_OPS[op]

    # Validate value constraints
    if "allowed_values" in rules:
        val = str(action.get("value", "")).lower().strip()
        # Normalization
        val_map = {v.lower(): v for v in rules["allowed_values"]}
        if val not in val_map:
            allowed = ", ".join(rules["allowed_values"])
            return False, f"Invalid value '{action.get('value')}' for op '{op}'. Allowed: {allowed}", None
        return True, "", CommandAction(op=op, value=val_map[val], clip_id=action.get("clip_id"))

    if op == "set_top_n":
        try:
            val = int(action.get("value", 3))
            val = max(rules["min"], min(rules["max"], val))
            return True, "", CommandAction(op=op, value=val)
        except (ValueError, TypeError):
            return False, f"Value for '{op}' must be an integer between {rules['min']} and {rules['max']}", None

    if op == "set_caption_size":
        raw_val = str(action.get("value", "")).strip()
        if raw_val.endswith("%"):
            return True, "", CommandAction(op=op, value=raw_val)
        try:
            val_int = int(raw_val)
            val_clamped = max(rules["min"], min(rules["max"], val_int))
            return True, "", CommandAction(op=op, value=val_clamped)
        except (ValueError, TypeError):
            return False, f"Invalid size '{raw_val}'. Expected pt size (12-96) or percentage (+20%)", None

    if op in ("set_banner_text", "set_cta_text"):
        txt = str(action.get("value", "")).strip()[:rules["max_length"]]
        return True, "", CommandAction(op=op, value=txt)

    if op == "trim_clip":
        clip_id = str(action.get("clip_id", "clip_0"))
        try:
            s_delta = float(action.get("start_delta", 0.0))
            e_delta = float(action.get("end_delta", 0.0))
            min_b, max_b = rules["bounds"]
            s_delta = max(min_b, min(max_b, s_delta))
            e_delta = max(min_b, min(max_b, e_delta))
            return True, "", CommandAction(op=op, clip_id=clip_id, start_delta=s_delta, end_delta=e_delta)
        except (ValueError, TypeError):
            return False, "trim_clip deltas must be numeric floats", None

    if op == "rerender":
        clip_id = str(action.get("clip_id", "clip_0"))
        return True, "", CommandAction(op=op, clip_id=clip_id)

    return True, "", CommandAction(op=op, value=action.get("value"), clip_id=action.get("clip_id"))


def list_supported_operations() -> list[dict[str, Any]]:
    """Return list of supported operations for help and UI autocompletion."""
    res = []
    for op, meta in ALLOWED_OPS.items():
        res.append({
            "op": op,
            "description": meta.get("description", ""),
            "allowed_values": meta.get("allowed_values"),
        })
    return res
