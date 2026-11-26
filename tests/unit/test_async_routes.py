"""Phase 5.1 tests: Zero-blocking async routes, bounded GPU queue (503 + Retry-After), and cold-restart recovery."""
from __future__ import annotations

import ast
import json
import pathlib
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autoclipper import webapp
from autoclipper.config import Config
from autoclipper.job_queue import JobQueue


def _auth_headers(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    otp = webapp.issue_bootstrap_otp()
    res = client.post(
        "/api/session/bootstrap",
        json={"otp": otp},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200, res.text
    csrf = res.json()["csrf_token"]
    return dict(res.cookies), {"X-CSRF-Token": csrf, "Sec-Fetch-Site": "same-origin"}


def test_no_blocking_calls_in_async_def() -> None:
    """AST invariant: zero blocking calls directly inside any async def in src/autoclipper/."""
    bad: list[str] = []
    for f in pathlib.Path("src/autoclipper").rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.AsyncFunctionDef):
                for c in ast.walk(n):
                    if isinstance(c, ast.Call) and any(
                        k in ast.dump(c.func)
                        for k in ("subprocess", "Popen", "time.sleep", "np.load", "cv2")
                    ):
                        bad.append(f"{f}:{c.lineno}:{ast.dump(c.func)}")
    assert not bad, f"Blocking calls found in async def: {bad}"


def test_heavy_job_queue_saturation_returns_503_with_retry_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5.1: When queued + running heavy jobs reach max_queued_jobs, /api/run returns 503 + Retry-After."""
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr(webapp, "_get_config", lambda: cfg)

    q: JobQueue = webapp._QUEUE
    for i in range(20):
        q.enqueue(f"sat_{i}", "https://youtube.com/watch?v=dQw4w9WgXcQ", {})

    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    cookies, headers = _auth_headers(client)

    res = client.post(
        "/api/run",
        cookies=cookies,
        headers=headers,
        data={"source": "https://youtube.com/watch?v=dQw4w9WgXcQ", "rights_attested": "true"},
    )
    assert res.status_code == 503, f"Expected 503 on saturated queue, got {res.status_code}: {res.text}"
    assert "retry-after" in {k.lower(): v for k, v in res.headers.items()}
    assert int(res.headers["Retry-After"]) >= 1


def test_bounded_worker_concurrency_never_exceeds_limit(tmp_path: Path) -> None:
    """5.1: JobQueue worker pool never runs more than max_concurrent_heavy_jobs concurrently."""
    q = JobQueue(db_path=tmp_path / "jobs.db", concurrency=1)
    active = 0
    peak = 0
    lock = threading.Lock()
    done_evt = threading.Event()
    completed = 0

    def _worker(job_id: str, job: dict) -> None:
        nonlocal active, peak, completed
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
            completed += 1
            if completed == 4:
                done_evt.set()
        q.update_job_status(job_id, "done")

    for i in range(4):
        q.enqueue(f"job_{i}", f"src_{i}.mp4", {"job_flags": {"aspect_ratio": "16:9"}})

    q.start_worker(_worker)
    try:
        assert done_evt.wait(timeout=5.0), "Bounded worker did not complete all 4 jobs"
        assert peak == 1, f"Expected max 1 concurrent heavy job, observed {peak}"
    finally:
        q.stop_worker()
        q._conn.close()


def test_cold_restart_resume_preserves_job_flags_and_stage_checkpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5.1/5.4: Cold-restart resume preserves original job_flags and skips completed stage checkpoints."""
    db_file = tmp_path / "cold_jobs.db"
    q1 = JobQueue(db_path=db_file, concurrency=1)
    job_flags = {
        "top_n": 5,
        "min_dur": 18.0,
        "max_dur": 45.0,
        "caption_style": "minimal",
        "banner_style": "disabled",
        "aspect_ratio": "16:9",
        "cta_text": "Subscribe!",
        "rights_attested": True,
    }
    q1.enqueue(
        "cold_01",
        "https://youtube.com/watch?v=dQw4w9WgXcQ",
        {"job_flags": job_flags},
        video_id="dQw4w9WgXcQ",
    )
    q1.update_job_status("cold_01", "running")
    q1.record_stage_start("cold_01", "ingested", "h1")
    q1.record_stage_complete("cold_01", "ingested", output_hash="src.mp4")
    q1.record_stage_start("cold_01", "transcribed", "h2")
    q1.record_stage_complete("cold_01", "transcribed", output_hash="words.json")
    q1._conn.close()

    # Simulate cold restart: new JobQueue instance, empty _JOBS
    q2 = JobQueue(db_path=db_file, concurrency=1)
    monkeypatch.setattr(webapp, "_QUEUE", q2)
    with webapp._JOBS_LOCK:
        webapp._JOBS.clear()

    reloaded = q2.get_job("cold_01")
    assert reloaded is not None
    assert reloaded["status"] == "interrupted"
    assert q2.get_completed_stages("cold_01") == {"ingested", "transcribed"}
    parsed_cfg = json.loads(reloaded["config_json"])
    assert parsed_cfg["job_flags"]["aspect_ratio"] == "16:9"
    assert parsed_cfg["job_flags"]["top_n"] == 5

    captured: dict = {}

    def _fake_enqueue_or_dispatch(job_id: str, job: dict) -> None:
        captured["job_id"] = job_id
        captured["job"] = job

    monkeypatch.setattr(webapp, "_dispatch_queued_job", _fake_enqueue_or_dispatch)

    client = TestClient(webapp.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    cookies, headers = _auth_headers(client)
    res = client.post("/api/job/cold_01/resume", cookies=cookies, headers=headers)
    assert res.status_code == 200, res.text
    resumed_job = q2.get_job("cold_01")
    assert resumed_job is not None
    assert json.loads(resumed_job["config_json"])["job_flags"]["caption_style"] == "minimal"
    q2.stop_worker()
    q2._conn.close()

