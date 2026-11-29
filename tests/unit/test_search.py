"""Unit tests for the local BM25 topic search engine and web API.

Governed by V3_PLAN.md Phase 7, Task 7.4.
"""

import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from autoclipper.cli import app as cli_app
from autoclipper.search import TranscriptSearchEngine, tokenize
from autoclipper.webapp import app as web_app

runner = CliRunner()
client = TestClient(web_app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_tokenize():
    """Verify tokenizer lowercases, removes punctuation, and splits words."""
    tokens = tokenize("RTX 5090 Ti & DLSS 4: Incredible Performance!")
    assert "rtx" in tokens
    assert "5090" in tokens
    assert "ti" in tokens
    assert "performance" in tokens
    assert "&" not in tokens
    assert "!" not in tokens


def test_bm25_search_scoring():
    """Verify BM25 engine ranks relevant sentences highest based on term frequency and IDF."""
    engine = TranscriptSearchEngine()

    sentences = [
        {"idx": 0, "s": 10.0, "e": 16.5, "text": "We ran intense gaming benchmarks on the NVIDIA RTX 5090 graphics card."},
        {"idx": 1, "s": 25.0, "e": 32.0, "text": "Today we dive deep into the ancient history of Rome and Caesar."},
        {"idx": 2, "s": 50.0, "e": 58.0, "text": "The power consumption on this new GPU reached four hundred watts."},
    ]

    engine.index_sentences(video_id="hardware_vid", sentences=sentences)

    # Search for GPU benchmark topic
    hits = engine.search("RTX 5090 benchmarks", top_k=2)
    assert len(hits) >= 1

    top_hit = hits[0]
    assert top_hit.sentence_idx == 0
    assert top_hit.video_id == "hardware_vid"
    assert "rtx" in top_hit.matched_terms
    assert "5090" in top_hit.matched_terms
    assert top_hit.score > 0.0

    # Search for Rome
    rome_hits = engine.search("history of Rome")
    assert len(rome_hits) >= 1
    assert rome_hits[0].sentence_idx == 1


def test_search_index_from_file(tmp_path: Path):
    """Verify engine can index directly from a sentences.json file."""
    s_file = tmp_path / "sentences.json"
    dummy_data = [
        {"idx": 0, "s": 5.0, "e": 12.0, "text": "First-time setup of AutoClipper takes less than ten minutes."},
        {"idx": 1, "s": 20.0, "e": 28.0, "text": "All processing happens 100% locally with zero cloud APIs."},
    ]
    s_file.write_text(json.dumps(dummy_data), encoding="utf-8")

    engine = TranscriptSearchEngine()
    count = engine.index_from_file("local_demo", s_file)
    assert count == 2

    hits = engine.search("locally zero cloud")
    assert len(hits) >= 1
    assert hits[0].sentence_idx == 1
    assert hits[0].clip_end_s - hits[0].clip_start_s == 30.0


def test_search_cli_help():
    """Verify autoclipper search is exposed in CLI help with options."""
    import re

    res = runner.invoke(cli_app, ["search", "--help"], env={"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"})
    assert res.exit_code == 0
    clean = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout)
    assert "--video-id" in clean or "-v" in clean
    assert "--top" in clean or "-n" in clean
    assert "--clip" in clean


def test_webapp_api_search():
    """Verify /api/search HTTP endpoint returns structured JSON hits."""
    response = client.get("/api/search?q=test")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["query"] == "test"
    assert isinstance(data["hits"], list)
