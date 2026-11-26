"""Unit tests for autoclipper.rerank module.

Governed by PLAN.md §6.8, LLM_PLAYBOOK.md §1 & §2, and PROMPTS_GUIDE.md §3.
"""

from unittest.mock import MagicMock

from autoclipper.models import Candidate
from autoclipper.rerank import build_rerank_prompt, rerank


def test_rerank_short_circuit_if_few_candidates():
    """Verify rerank returns immediately if candidate count <= top_n."""
    cands = [
        Candidate(start=0.0, end=30.0, text="One", reason="r1", llm=0.8, final=0.8),
        Candidate(start=35.0, end=65.0, text="Two", reason="r2", llm=0.7, final=0.7),
    ]
    mock_llm = MagicMock()
    result = rerank(cands, mock_llm, top_n=3)

    assert result == cands
    mock_llm.generate_json.assert_not_called()


def test_rerank_orders_candidates_by_judge():
    """Verify candidate re-ordering based on listwise judge ratings."""
    c1 = Candidate(start=0.0, end=30.0, text="Intro thought", reason="initial 1", llm=0.9, final=0.85)
    c2 = Candidate(start=40.0, end=70.0, text="Mindblowing payoff", reason="initial 2", llm=0.8, final=0.80)
    c3 = Candidate(start=80.0, end=110.0, text="Third moment", reason="initial 3", llm=0.7, final=0.75)
    cands = [c1, c2, c3]

    mock_llm = MagicMock()
    # Mock LLM ranking c2 first, c1 second, c3 third
    def mock_gen(prompt, schema, **kwargs):
        # Identify which letter corresponds to each candidate after seed shuffle
        import re

        blocks = re.findall(r'Clip ([A-Z]):\s*"([^"]+)"', prompt)
        letter_for = {text: letter for letter, text in blocks}
        assert "Mindblowing payoff" in letter_for
        return {
            "rankings": [
                {"id": letter_for["Mindblowing payoff"], "reason": "Incredible hook and standalone payoff", "score": 5},
                {"id": letter_for["Intro thought"], "reason": "Strong but relies slightly on prior context", "score": 4},
                {"id": letter_for["Third moment"], "reason": "Weaker resolution", "score": 3},
            ]
        }

    mock_llm.generate_json.side_effect = mock_gen

    # Fixed seed ensures c1 -> A, c2 -> B, c3 -> C or deterministic mapping
    ranked = rerank(cands, mock_llm, top_n=2, seed=42)

    assert len(ranked) == 2
    # c2 was ranked #1 by the judge
    assert ranked[0].text == "Mindblowing payoff"
    assert "Incredible hook" in ranked[0].reason
    assert ranked[1].text == "Intro thought"


def test_rerank_fallback_on_llm_error():
    """Verify fallback to original final score order if LLM raises an error."""
    c1 = Candidate(start=0.0, end=30.0, text="First", reason="r1", llm=0.9, final=0.90)
    c2 = Candidate(start=40.0, end=70.0, text="Second", reason="r2", llm=0.8, final=0.80)
    c3 = Candidate(start=80.0, end=110.0, text="Third", reason="r3", llm=0.7, final=0.70)
    cands = [c2, c1, c3]

    mock_llm = MagicMock()
    mock_llm.generate_json.side_effect = RuntimeError("Ollama connection timed out")

    # Should fall back cleanly without raising
    res = rerank(cands, mock_llm, top_n=2)
    assert len(res) == 2
    # Falls back sorted descending by final score: c1 (0.90), then c2 (0.80)
    assert res[0].final == 0.90
    assert res[1].final == 0.80


def test_build_rerank_prompt_anonymization():
    """Verify candidate text is anonymized as letters without leak of IDs/timestamps."""
    cands = [
        Candidate(start=10.0, end=40.0, text="Text Alpha", reason="rA", llm=0.8, final=0.8),
        Candidate(start=50.0, end=80.0, text="Text Beta", reason="rB", llm=0.8, final=0.8),
    ]
    prompt, mapping = build_rerank_prompt(cands, seed=42)

    assert "Clip A:" in prompt
    assert "Clip B:" in prompt
    assert "Text Alpha" in prompt
    assert "Text Beta" in prompt
    assert len(mapping) == 2
    # Ensure raw start/end timestamps are not leaked to judge
    assert "10.0" not in prompt
    assert "40.0" not in prompt
