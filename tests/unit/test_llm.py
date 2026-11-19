"""Unit tests for autoclipper.llm module."""

import json
from unittest.mock import patch, MagicMock
import pytest
from autoclipper.llm import OllamaLLM


def test_generate_plain_text():
    llm = OllamaLLM(model="qwen2.5:14b")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": "Hello world!"}

    with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
        res = llm.generate("Say hello")
        assert res == "Hello world!"
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert kwargs["json"]["model"] == "qwen2.5:14b"
        assert kwargs["json"]["prompt"] == "Say hello"


def test_generate_json_schema():
    llm = OllamaLLM(model="qwen2.5:14b")
    expected_data = {"reason": "Great hook", "score": 9}
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": json.dumps(expected_data)}

    schema = {
        "type": "object",
        "properties": {
            "reason": {"type": "string"},
            "score": {"type": "integer"},
        },
        "required": ["reason", "score"],
    }

    with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
        res = llm.generate_json("Evaluate this", schema=schema)
        assert res == expected_data
        _, kwargs = mock_post.call_args
        assert kwargs["json"]["format"] == schema


def test_generate_json_markdown_fences():
    llm = OllamaLLM(model="qwen2.5:14b")
    fenced_response = "```json\n{\"score\": 8}\n```"
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": fenced_response}

    with patch("httpx.Client.post", return_value=mock_resp):
        res = llm.generate_json("Evaluate this", schema={})
        assert res == {"score": 8}


def test_unload_calls_keep_alive_zero_and_wait_vram():
    llm = OllamaLLM(model="qwen2.5:14b")
    mock_resp = MagicMock()
    mock_resp.status_code = 200

    with patch("httpx.Client.post", return_value=mock_resp) as mock_post, \
         patch("autoclipper.housekeeping.wait_vram_below", return_value=True) as mock_wait:
        llm.unload()
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["json"]["keep_alive"] == 0
        mock_wait.assert_called_once()


def test_warmup_calls_api():
    llm = OllamaLLM(model="qwen2.5:14b")
    mock_resp = MagicMock()
    mock_resp.status_code = 200

    with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
        llm.warmup()
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["json"]["model"] == "qwen2.5:14b"
        assert kwargs["json"]["keep_alive"] == "5m"
