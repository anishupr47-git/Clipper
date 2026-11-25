"""Unit tests for autoclipper.llm module."""

import json
from unittest.mock import patch

from autoclipper.llm import OllamaLLM


def test_generate_plain_text():
    llm = OllamaLLM(model="qwen2.5:14b")
    payload = json.dumps({"response": "Hello world!"}).encode("utf-8")

    with patch("autoclipper.llm.http_client.request_local_ollama", return_value=(200, {}, payload)) as mock_req:
        res = llm.generate("Say hello")
        assert res == "Hello world!"
        mock_req.assert_called_once()
        _, kwargs = mock_req.call_args
        assert kwargs["json_body"]["model"] == "qwen2.5:14b"
        assert kwargs["json_body"]["prompt"] == "Say hello"


def test_generate_json_schema():
    llm = OllamaLLM(model="qwen2.5:14b")
    expected_data = {"reason": "Great hook", "score": 9}
    payload = json.dumps({"response": json.dumps(expected_data)}).encode("utf-8")

    schema = {
        "type": "object",
        "properties": {
            "reason": {"type": "string"},
            "score": {"type": "integer"},
        },
        "required": ["reason", "score"],
    }

    with patch("autoclipper.llm.http_client.request_local_ollama", return_value=(200, {}, payload)) as mock_req:
        res = llm.generate_json("Evaluate this", schema=schema)
        assert res == expected_data
        _, kwargs = mock_req.call_args
        assert kwargs["json_body"]["format"] == schema


def test_generate_json_markdown_fences():
    llm = OllamaLLM(model="qwen2.5:14b")
    fenced_response = "```json\n{\"score\": 8}\n```"
    payload = json.dumps({"response": fenced_response}).encode("utf-8")

    with patch("autoclipper.llm.http_client.request_local_ollama", return_value=(200, {}, payload)):
        res = llm.generate_json("Evaluate this", schema={})
        assert res == {"score": 8}


def test_unload_calls_keep_alive_zero_and_wait_vram():
    llm = OllamaLLM(model="qwen2.5:14b")

    with patch("autoclipper.llm.http_client.request_local_ollama", return_value=(200, {}, b"{}")) as mock_req, \
         patch("autoclipper.llm.wait_vram_below", return_value=True) as mock_wait:
        llm.unload()
        mock_req.assert_called_once()
        _, kwargs = mock_req.call_args
        assert kwargs["json_body"]["keep_alive"] == 0
        mock_wait.assert_called_once()


def test_warmup_calls_api():
    llm = OllamaLLM(model="qwen2.5:14b")

    with patch("autoclipper.llm.http_client.request_local_ollama", return_value=(200, {}, b"{}")) as mock_req:
        llm.warmup()
        mock_req.assert_called_once()
        _, kwargs = mock_req.call_args
        assert kwargs["json_body"]["model"] == "qwen2.5:14b"
        assert kwargs["json_body"]["keep_alive"] == "5m"
