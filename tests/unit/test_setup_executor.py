"""Tests for AutoClipper Guided Setup Executor.

Governed by V3_PLAN.md Phase 1A Task 1.5.
Verifies consent handling, allowlisted URL filtering, checksum verification,
atomic file renaming, dry-run mode, and offline execution.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoclipper.setup.executor import (
    SetupExecutor,
)
from autoclipper.setup.plan import ActionItem, ActionStatus, SetupActionPlan


def test_url_validation():
    executor = SetupExecutor()
    # Allowed
    executor.validate_download_url("https://raw.githubusercontent.com/opencv/opencv_zoo/main/model.onnx")
    executor.validate_download_url("https://github.com/opencv/opencv_zoo/releases/download/v1/model.onnx")
    executor.validate_download_url("https://ollama.com/download")

    # Insecure HTTP
    with pytest.raises(ValueError, match="Insecure download scheme"):
        executor.validate_download_url("http://raw.githubusercontent.com/model.onnx")

    # Disallowed host
    with pytest.raises(ValueError, match="not in allowlisted"):
        executor.validate_download_url("https://malicious.site/model.onnx")


def test_dry_run_mode():
    executor = SetupExecutor(dry_run=True)
    item = ActionItem(
        id="test_dry",
        title="Test Action",
        why="Dry run test",
        status=ActionStatus.PENDING,
        blocking=False,
        est_download_size_mb=10.0,
        exact_command="echo hello",
    )
    res = executor.execute_item(item)
    assert res.success is True
    assert res.skipped is True
    assert "[DRY-RUN]" in res.message


def test_offline_mode():
    executor = SetupExecutor(offline=True)
    item = ActionItem(
        id="test_offline",
        title="Download Model",
        why="Offline test",
        status=ActionStatus.PENDING,
        blocking=False,
        est_download_size_mb=10.0,
        source_url="https://raw.githubusercontent.com/test.onnx",
        destination_path="models/test.onnx",
    )
    res = executor.execute_item(item)
    assert res.success is False
    assert res.skipped is True
    assert "[OFFLINE]" in res.message


def test_user_consent_denial():
    executor = SetupExecutor(confirm_fn=lambda prompt: False)
    item = ActionItem(
        id="test_consent",
        title="Consent Action",
        why="Testing user refusal",
        status=ActionStatus.PENDING,
        blocking=False,
        est_download_size_mb=0.0,
        exact_command="echo test",
    )
    res = executor.execute_item(item)
    assert res.success is False
    assert res.skipped is True
    assert "Skipped by user" in res.message


def test_download_with_checksum(tmp_path: Path):
    dest = tmp_path / "model.onnx"
    test_content = b"fake model binary data 123456"
    import hashlib
    expected_sha = hashlib.sha256(test_content).hexdigest()

    mock_resp = MagicMock()
    mock_resp.headers = {"Content-Length": str(len(test_content))}
    mock_resp.read.side_effect = [test_content, b""]
    mock_resp.__enter__.return_value = mock_resp

    executor = SetupExecutor(auto_yes=True)

    with patch("urllib.request.urlopen", return_value=mock_resp):
        success = executor.download_file(
            url="https://raw.githubusercontent.com/fake.onnx",
            dest_path=dest,
            expected_sha256=expected_sha,
        )
        assert success is True
        assert dest.is_file()
        assert dest.read_bytes() == test_content
        # Part file should be cleaned up
        assert not dest.with_suffix(dest.suffix + ".part").exists()


def test_download_checksum_mismatch(tmp_path: Path):
    dest = tmp_path / "model.onnx"
    test_content = b"fake model content"

    mock_resp = MagicMock()
    mock_resp.headers = {"Content-Length": str(len(test_content))}
    mock_resp.read.side_effect = [test_content, b""]
    mock_resp.__enter__.return_value = mock_resp

    executor = SetupExecutor(auto_yes=True)

    with patch("urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(ValueError, match="checksum mismatch"):
            executor.download_file(
                url="https://raw.githubusercontent.com/fake.onnx",
                dest_path=dest,
                expected_sha256="wrong_hash_12345",
            )
        assert not dest.exists()
        assert not dest.with_suffix(dest.suffix + ".part").exists()


def test_execute_plan_stops_on_blocking_failure():
    executor = SetupExecutor(auto_yes=True)
    item1 = ActionItem(
        id="blocker",
        title="Blocking Task",
        why="Must succeed",
        status=ActionStatus.PENDING,
        blocking=True,
        est_download_size_mb=0.0,
        exact_command="exit 1",  # Will fail
    )
    item2 = ActionItem(
        id="subsequent",
        title="Subsequent Task",
        why="Should not run",
        status=ActionStatus.PENDING,
        blocking=False,
        est_download_size_mb=0.0,
        exact_command="echo should_not_run",
    )
    plan = SetupActionPlan(items=[item1, item2])

    with patch("autoclipper.setup.executor.safe_run") as mock_run:
        failed_proc = MagicMock()
        failed_proc.returncode = 1
        failed_proc.stderr = "Process crashed"
        mock_run.return_value = failed_proc

        results = executor.execute_plan(plan)
        assert len(results) == 1
        assert results[0].success is False


def test_command_autoclipper_resolution():
    import sys
    executor = SetupExecutor(auto_yes=True)
    item = ActionItem(
        id="smoke",
        title="Smoke Test",
        why="Verify binary resolution",
        status=ActionStatus.PENDING,
        blocking=False,
        est_download_size_mb=0.0,
        exact_command="autoclipper setup --verify",
    )

    with patch("autoclipper.setup.executor.safe_run") as mock_run:
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = "OK"
        mock_proc.stderr = ""
        mock_run.return_value = mock_proc

        res = executor.execute_item(item)
        assert res.success is True
        mock_run.assert_called_once()
        invoked_cmd = mock_run.call_args[0][0]
        assert invoked_cmd == [sys.executable, "-m", "autoclipper", "setup", "--verify"]


def test_command_python_resolution():
    import sys
    executor = SetupExecutor(auto_yes=True)
    item = ActionItem(
        id="py_task",
        title="Python Task",
        why="Verify python resolution",
        status=ActionStatus.PENDING,
        blocking=False,
        est_download_size_mb=0.0,
        exact_command="python -m unittest",
    )

    with patch("autoclipper.setup.executor.safe_run") as mock_run:
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = "OK"
        mock_proc.stderr = ""
        mock_run.return_value = mock_proc

        res = executor.execute_item(item)
        assert res.success is True
        mock_run.assert_called_once()
        invoked_cmd = mock_run.call_args[0][0]
        assert invoked_cmd == [sys.executable, "-m", "unittest"]

