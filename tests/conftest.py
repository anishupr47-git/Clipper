"""Pytest global fixtures isolating SQLite databases, job queues, and rate limiters per test."""
from __future__ import annotations

from pathlib import Path

import pytest

from autoclipper import db as db_mod
from autoclipper import webapp
from autoclipper.job_queue import JobQueue


@pytest.fixture(autouse=True)
def _isolate_test_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolate webapp._QUEUE, db_mod.default_db_path, and rate limiters per test."""
    state_dir = tmp_path / "_test_state"
    data_dir = state_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "autoclipper.db"
    monkeypatch.setattr(db_mod, "default_db_path", lambda: db_path)

    jobs_db = state_dir / "work" / "jobs.db"
    isolated_queue = JobQueue(db_path=jobs_db, concurrency=1)
    monkeypatch.setattr(webapp, "_QUEUE", isolated_queue)

    with webapp._JOBS_LOCK:
        webapp._JOBS.clear()

    try:
        from autoclipper import rate_limit

        rate_limit.reset_state()
    except ImportError:
        pass

    yield

    isolated_queue.stop_worker()
    try:
        isolated_queue._conn.close()
    except Exception:
        pass
    with webapp._JOBS_LOCK:
        webapp._JOBS.clear()
    try:
        from autoclipper import rate_limit

        rate_limit.reset_state()
    except ImportError:
        pass
