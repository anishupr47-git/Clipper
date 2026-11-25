"""Fuzz and boundary tests for ASS subtitle escaping (P2)."""
from __future__ import annotations

import pytest

from autoclipper.safety import ass_escape


@pytest.mark.parametrize(
    "payload",
    [
        r"Hello {\b1}world{\b0}!",
        r"Unclosed {brace",
        r"Closing brace} here",
        r"Backslash \ test \N newline \n test",
        "Line1\nLine2\r\nLine3\tTabbed",
        "Zero\u200bWidth\ufeffChars\u200fHere",
        "Filtergraph meta: 'colon:semi;brackets[0]comma,quote\"",
        "Control\x00\x01\x07\x1fchars",
        "Nested {{{\\pos(10,20)}}} injection",
    ],
)
def test_ass_escape_strips_unsafe_metacharacters(payload: str) -> None:
    out = ass_escape(payload)
    assert "{" not in out
    assert "}" not in out
    assert "\\" not in out
    assert "\n" not in out
    assert "\r" not in out
    assert r"\N" not in out
    assert r"\n" not in out
    for ch in out:
        assert ord(ch) >= 32, f"Control char {ord(ch)} survived in {out!r}"
