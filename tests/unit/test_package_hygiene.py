"""Package hygiene tests for autoclipper."""

import importlib
import os
import sys


def test_package_version() -> None:
    import autoclipper

    assert autoclipper.__version__ == "1.0.0-rc1"


def test_import_does_not_mutate_path(monkeypatch) -> None:
    before_path = os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", before_path)
    sys.modules.pop("autoclipper", None)
    importlib.import_module("autoclipper")
    assert os.environ.get("PATH") == before_path
