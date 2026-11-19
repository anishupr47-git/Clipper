"""Unit tests for autoclipper.hooks module.

Governed by PLAN.md §6.8, §7.4, and PROMPTS_GUIDE.md §6 & §7.
"""

from unittest.mock import MagicMock
import pytest

from autoclipper.models import Candidate, Meta
from autoclipper.hooks import (
    make_meta,
    verify_hook_fidelity,
    sanitize_hook_text,
    HOOKS_SCHEMA,
    FIDELITY_SCHEMA,
)


def test_sanitize_hook_text():
    """Verify uppercase conversion, emoji removal, and 3-5 word bounding."""
    raw = "🔥 this secret is completely insane bro 🚀"
    clean = sanitize_hook_text(raw)

    assert clean == "THIS SECRET IS COMPLETELY INSANE"
    assert len(clean.split()) <= 5
    assert len(clean.split()) >= 3
    assert clean.isupper()
    assert "🔥" not in clean


def test_verify_hook_fidelity():
    """Verify adversarial fact-checker query runs at temperature 0.0."""
    mock_llm = MagicMock()
    mock_llm.generate_json.return_value = {
        "reason": "The speaker literally says they lost 500 dollars",
        "supported": True,
    }

    supported = verify_hook_fidelity("LOST 500 DOLLARS", "We lost 500 dollars yesterday.", mock_llm)
    assert supported is True
    mock_llm.generate_json.assert_called_once()
    call_kwargs = mock_llm.generate_json.call_args.kwargs
    assert call_kwargs["temperature"] == 0.0


def test_make_meta_selects_first_fidelity_supported_hook():
    """Verify runner-up selection when the primary hook fails fidelity check."""
    cand = Candidate(
        start=0.0,
        end=30.0,
        text="Never eat sugar before sleep because your glucose spikes.",
        reason="Health tip",
        llm=0.85,
    )

    mock_llm = MagicMock()

    # Step 1: Hooks generation call
    mock_hooks_response = {
        "hooks": {
            "curiosity_gap": "THE SECRET TO DEEP SLEEP",
            "warning": "NEVER EAT SUGAR BEFORE SLEEP",
        },
        "title": "Why You Must Avoid Sugar at Night",
        "pinned_comment": "Do you eat snacks before bed?",
        "hashtags": ["#health", "#sleep", "#tips"],
    }

    # Step 2: Fidelity calls:
    # 1st hook ("THE SECRET TO DEEP SLEEP") -> unsupported
    # 2nd hook ("NEVER EAT SUGAR BEFORE SLEEP") -> supported
    fidelity_responses = [
        {"reason": "Deep sleep is not mentioned in text", "supported": False},
        {"reason": "Directly supported by the speaker's statement", "supported": True},
    ]

    def mock_gen(prompt, schema, **kwargs):
        if schema == HOOKS_SCHEMA:
            return mock_hooks_response
        elif schema == FIDELITY_SCHEMA:
            return fidelity_responses.pop(0)
        return {}

    mock_llm.generate_json.side_effect = mock_gen

    meta = make_meta(cand, mock_llm)

    assert isinstance(meta, Meta)
    # The runner-up supported hook was chosen
    assert meta.hook == "NEVER EAT SUGAR BEFORE SLEEP"
    assert meta.title == "Why You Must Avoid Sugar at Night"
    assert len(meta.hashtags) == 3


def test_make_meta_fallback_if_all_fail():
    """Verify fallback to first 3-5 words of transcript when all hooks fail verification."""
    cand = Candidate(
        start=0.0,
        end=30.0,
        text="Software engineers make big mistakes every single day.",
        reason="Tech insight",
        llm=0.80,
    )

    mock_llm = MagicMock()
    mock_hooks_response = {
        "hooks": {
            "curiosity_gap": "THE BILLION DOLLAR BUG",
        },
        "title": "Coding Mistakes",
        "pinned_comment": "Have you made this mistake?",
        "hashtags": ["#coding"],
    }

    def mock_gen(prompt, schema, **kwargs):
        if schema == HOOKS_SCHEMA:
            return mock_hooks_response
        elif schema == FIDELITY_SCHEMA:
            return {"reason": "Not supported", "supported": False}
        return {}

    mock_llm.generate_json.side_effect = mock_gen

    meta = make_meta(cand, mock_llm)

    assert isinstance(meta, Meta)
    # Fallback to first words of transcript
    assert meta.hook == "SOFTWARE ENGINEERS MAKE BIG MISTAKES"
