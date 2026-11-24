"""Tests for search/engine.py and CLI 'ask' command.

Governed by FINAL_PLAN.md Section 2.1, Section 4, and Section 5.
Verifies SearchEngine retrieval pipeline, find vs all modes, audio intent boosting,
empty query handling, and CLI command execution.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from autoclipper.cli import app as cli_app
from autoclipper.search.core import Sent
from autoclipper.search.embed import MockEmbedder
from autoclipper.search.engine import SearchEngine, SearchHit, SearchRequest, SearchResponse
from autoclipper.search.index import build_search_index

runner = CliRunner()


def _build_test_index(tmp_path: Path, energy: bool = False):
    idx_dir = tmp_path / "search_index"
    sents = [
        Sent(0.0, 5.0, "Hello welcome everyone to our regular stream today."),
        Sent(6.0, 12.0, "We talk about calm things like cooking and morning coffee."),
        Sent(15.0, 22.0, "He screams loudly and slams the desk in sheer gaming rage!"),
        Sent(23.0, 28.0, "The match was completely lost after that disastrous play."),
        Sent(35.0, 42.0, "Now the chat is cracking hilarious jokes and laughing nonstop."),
        Sent(50.0, 58.0, "Final round begins with a very quiet stealth approach."),
    ]
    embedder = MockEmbedder(model_name="test-emb", dim=32, seed=99)
    energy_arr = np.zeros(65, dtype=np.float32)
    if energy:
        # High energy peak at 15-22s
        energy_arr[15:22] = 2.5
        # Moderate energy at 35-42s
        energy_arr[35:42] = 1.2

    idx = build_search_index(
        idx_dir,
        sents,
        embedder,
        passage_params={"target_words": 10, "overlap": 1},
        energy_series=energy_arr if energy else None,
    )
    return idx, embedder


def test_search_engine_basic_query(tmp_path: Path):
    idx, embedder = _build_test_index(tmp_path)
    engine = SearchEngine(idx, embedder)

    req = SearchRequest(query="screams gaming rage", mode="find", top_k=3)
    resp = engine.search(req)

    assert isinstance(resp, SearchResponse)
    assert len(resp.hits) >= 1
    top_hit = resp.hits[0]
    assert isinstance(top_hit, SearchHit)
    assert top_hit.start_s <= 15.0 <= top_hit.end_s
    assert "screams" in top_hit.matched_terms or "rage" in top_hit.matched_terms
    assert "words" in top_hit.evidence
    assert 0.0 <= top_hit.score <= 1.0


def test_search_engine_find_vs_all_mode(tmp_path: Path):
    idx, embedder = _build_test_index(tmp_path)
    engine = SearchEngine(idx, embedder)

    # find mode capped to top_k
    req_find = SearchRequest(query="stream", mode="find", top_k=1)
    resp_find = engine.search(req_find)
    assert len(resp_find.hits) == 1

    # all mode uses elbow knee
    req_all = SearchRequest(query="stream", mode="all", top_k=5)
    resp_all = engine.search(req_all)
    assert len(resp_all.hits) >= 1


def test_search_engine_audio_intent_boost(tmp_path: Path):
    idx, embedder = _build_test_index(tmp_path, energy=True)
    engine = SearchEngine(idx, embedder)

    # Search with audio_intent="loud"
    req_loud = SearchRequest(query="screams", audio_intent="loud", top_k=2)
    resp_loud = engine.search(req_loud)
    assert len(resp_loud.hits) >= 1
    # Check that "loud" is present in evidence for the top loud moment
    assert any("loud" in h.evidence for h in resp_loud.hits)


def test_search_engine_empty_query(tmp_path: Path):
    idx, embedder = _build_test_index(tmp_path)
    engine = SearchEngine(idx, embedder)

    resp = engine.search(SearchRequest(query="   "))
    assert len(resp.hits) == 0
    assert not resp.partial


def test_cli_ask_command(tmp_path: Path):
    # Setup mock video directory structure
    work_dir = tmp_path / "work"
    vid_dir = work_dir / "vid123"
    vid_dir.mkdir(parents=True, exist_ok=True)

    sents_data = [
        {"s": 0.0, "e": 5.0, "text": "First intro sentence of the video stream."},
        {"s": 10.0, "e": 16.0, "text": "He suddenly screams and throws the mouse!"},
    ]
    (vid_dir / "sentences.json").write_text(json.dumps(sents_data), encoding="utf-8")

    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(f"work_dir: \"{work_dir.as_posix()}\"\n", encoding="utf-8")

    # Run cli ask --help
    res_help = runner.invoke(cli_app, ["ask", "--help"])
    assert res_help.exit_code == 0

    # Run cli ask with missing video
    res_missing = runner.invoke(cli_app, ["ask", "missing_id", "query", "-c", str(cfg_file)])
    assert res_missing.exit_code != 0

    # With mocked OllamaEmbedder to avoid live model pull during test
    from unittest.mock import patch
    with patch("autoclipper.search.embed.OllamaEmbedder", return_value=MockEmbedder(model_name="nomic-embed-text", dim=768)):
        res = runner.invoke(
            cli_app,
            ["ask", "vid123", "screams", "--json", "-c", str(cfg_file)],
        )
        assert res.exit_code == 0
        data = json.loads(res.stdout)
        assert "hits" in data
        assert len(data["hits"]) >= 1
        assert "screams" in data["hits"][0]["snippet"].lower()
