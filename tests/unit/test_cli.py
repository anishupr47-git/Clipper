"""Unit tests for autoclipper.cli module."""

from pathlib import Path
from unittest.mock import patch
import pytest
from typer.testing import CliRunner
from autoclipper.cli import app

runner = CliRunner()


def test_cli_help():
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0
    assert "AutoClipper" in res.stdout


def test_cli_doctor():
    with patch("autoclipper.doctor.diagnose", return_value=True) as mock_diag:
        res = runner.invoke(app, ["doctor"])
        assert res.exit_code == 0
        mock_diag.assert_called_once()


def test_cli_posted(tmp_path: Path):
    with patch("autoclipper.housekeeping.mark_posted") as mock_mark:
        res = runner.invoke(app, ["posted", "dQw4w9WgXcQ"])
        assert res.exit_code == 0
        mock_mark.assert_called_once()


def test_cli_clean():
    with patch("autoclipper.housekeeping.sweep", return_value=1024) as mock_sweep:
        res = runner.invoke(app, ["clean"])
        assert res.exit_code == 0
        mock_sweep.assert_called_once()
