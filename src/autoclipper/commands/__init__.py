"""Natural-language command parsing and action registry.

Governed by PLAN.md §5 and §7 Task 4.3.
"""

from autoclipper.commands.parser import (
    apply_actions_to_config,
    parse_command,
    parse_command_rule_based,
)
from autoclipper.commands.registry import (
    ALLOWED_OPS,
    CommandAction,
    validate_action,
)

__all__ = [
    "ALLOWED_OPS",
    "CommandAction",
    "validate_action",
    "parse_command",
    "parse_command_rule_based",
    "apply_actions_to_config",
]
