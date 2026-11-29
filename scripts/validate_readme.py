"""Validation script for README.md.

Ensures:
1. All relative links resolve to real files on disk.
2. All Mermaid diagrams and xychart-beta blocks are structurally valid (equal array lengths).
3. Zero forbidden words (audits, internal scanners, letter grades, low-level security tokens/APIs).
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"


def _github_slug(heading: str) -> str:
    slug = heading.strip().lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"\s", "-", slug)
    return slug


def validate_links(content: str) -> list[str]:
    errors = []
    headings = {
        _github_slug(m.group(1))
        for m in re.finditer(r"^#{1,6}\s+(.+)$", content, flags=re.MULTILINE)
    }
    # Match markdown links: [text](target)
    link_pattern = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
    for match in link_pattern.finditer(content):
        _, target = match.groups()
        target = target.strip()
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        if target.startswith("#"):
            anchor = target[1:]
            if anchor not in headings:
                errors.append(f"Broken anchor '{target}' -> no matching heading slug")
            continue
        rel_target = target.split("#")[0]
        if not rel_target:
            continue
        target_path = ROOT / rel_target.replace("/", os.sep)
        if not target_path.exists():
            errors.append(f"Broken link '{target}' -> '{target_path}' does not exist")
    return errors


def validate_mermaid(content: str) -> list[str]:
    errors = []
    # Match ```mermaid blocks
    mermaid_blocks = re.findall(r'```mermaid([\s\S]*?)```', content)
    for i, block in enumerate(mermaid_blocks):
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if not lines:
            continue
        if lines[0].startswith("xychart-beta"):
            # Validate x-axis and series
            x_count = None
            for line in lines:
                if line.startswith("x-axis"):
                    # Extract list items
                    bracket_match = re.search(r'\[(.*?)\]', line)
                    if bracket_match:
                        items = [x.strip() for x in bracket_match.group(1).split(",") if x.strip()]
                        x_count = len(items)
                elif line.startswith(("bar", "line")):
                    bracket_match = re.search(r'\[(.*?)\]', line)
                    if bracket_match:
                        items = [x.strip() for x in bracket_match.group(1).split(",") if x.strip()]
                        if x_count is not None and len(items) != x_count:
                            errors.append(
                                f"Mermaid chart {i+1} length mismatch: x-axis has {x_count} items, "
                                f"but '{line[:20]}...' has {len(items)} items"
                            )
    return errors


def validate_forbidden_words(content: str) -> list[str]:
    errors = []
    # Strict forbidden terms: Semgrep, Bandit, Ruff, /100, Grade A/B/C, AppContainer, CreateRestrictedToken, CSRF, OTP
    forbidden_patterns = [
        (r'(?i)\bsemgrep\b', "Semgrep"),
        (r'(?i)\bbandit\b', "Bandit"),
        (r'(?i)\bruff\b', "Ruff"),
        (r'/\s*100\b', "/100"),
        (r'(?i)\bgrade\s+[a-f]\b', "Letter grade"),
        (r'(?i)\bappcontainer\b', "AppContainer"),
        (r'(?i)\bcreaterestrictedtoken\b', "CreateRestrictedToken"),
        (r'(?i)\bjobobject\b', "JobObject"),
        (r'(?i)\bcsrf\b', "CSRF"),
        (r'(?i)\botp\b', "OTP"),
        (r'(?i)badge/tests-', "Test count badge"),
        (r'(?i)\b\d+\s+passing\b', "Passing test count"),
        (r'(?i)\b(test suite|tests passed|tests failed)\b', "Test suite metrics"),
    ]
    for pattern, name in forbidden_patterns:
        matches = re.findall(pattern, content)
        if matches:
            errors.append(f"Forbidden term/pattern '{name}' found: {matches[:3]}")
    return errors


def main():
    if not README_PATH.exists():
        print(f"Error: {README_PATH} not found.")
        sys.exit(1)

    content = README_PATH.read_text(encoding="utf-8")
    link_errors = validate_links(content)
    mermaid_errors = validate_mermaid(content)
    word_errors = validate_forbidden_words(content)

    all_errors = link_errors + mermaid_errors + word_errors
    if all_errors:
        print("Validation FAILED:")
        for err in all_errors:
            print(f"  - {err}")
        sys.exit(1)
    else:
        print("Validation PASSED: All links, Mermaid charts, and editorial rules are clean!")
        sys.exit(0)


if __name__ == "__main__":
    main()
