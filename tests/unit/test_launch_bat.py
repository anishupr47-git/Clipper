"""Regression tests for launch.bat quoting and parenthesized block safety (P5, E5)."""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCH_BAT = REPO_ROOT / "launch.bat"


def test_launch_bat_quotes_path_and_avoids_parenthesized_unquoted_vars() -> None:
    content = LAUNCH_BAT.read_text(encoding="utf-8")
    lines = content.splitlines()

    # 1. Every %PATH% expansion must be inside double quotes (e.g., "%PATH%")
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("::") or stripped.upper().startswith("REM "):
            continue
        if "%PATH%" in line.upper():
            # Ensure %PATH% does not appear outside quotes
            assert re.search(r'"[^"]*%PATH%[^"]*"', line, re.IGNORECASE), (
                f"launch.bat:{lineno}: unquoted %PATH% expansion: {line!r}"
            )

    # 2. No parenthesized (...) blocks containing %VAR% expansions (cmd.exe parses %VAR% at block parse time
    #    and breaks on paths containing parentheses like Program Files (x86)).
    paren_depth = 0
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("::") or stripped.upper().startswith("REM "):
            continue
        if paren_depth > 0 and re.search(r"%[A-Za-z_][A-Za-z0-9_]*%", stripped):
            # Allow %errorlevel% only if not inside a multiline block with PATH/paths, or ban all %VAR% in (...)
            raise AssertionError(
                f"launch.bat:{lineno}: %VAR% expansion inside parenthesized block: {line!r}"
            )
        # Track simple multiline block opens/closes at end/start of lines
        if stripped.endswith("("):
            paren_depth += 1
        elif stripped.startswith(")"):
            paren_depth = max(0, paren_depth - 1)
            if stripped.endswith("("):
                paren_depth += 1
