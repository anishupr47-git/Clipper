"""Unit tests for SQLite-backed Job Queue, Content-Hash Cache, and Crash Recovery.

Governed by PLAN.md §4.4 and §7 Task 4.2.
"""

import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from autoclipper.job_queue import (
    JobQueue,
    compute_stage_input_hash,
    init_db,
)
from autoclipper.webapp import app


def test_init_db_creates_all_tables(tmp_path: Path):
    db_file = tmp_path / "test_jobs.db"
    conn = init_db(db_file)
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in cursor.fetchall()}

    expected_tables = {"jobs", "stages", "artifacts", "clips", "presets_used"}
    assert expected_tables.issubset(tables)
    conn.close()


def test_deterministic_stage_input_hash():
    inputs1 = {"source": "video.mp4", "model": "large-v3-turbo", "preset": "podcast"}
    inputs2 = {"preset": "podcast", "source": "video.mp4", "model": "large-v3-turbo"}
    inputs3 = {"source": "video.mp4", "model": "base", "preset": "podcast"}

    h1 = compute_stage_input_hash("transcribe", inputs1)
    h2 = compute_stage_input_hash("transcribe", inputs2)
    h3 = compute_stage_input_hash("transcribe", inputs3)

    assert len(h1) == 64
    assert h1 == h2  # Order-independent dict serialization
    assert h1 != h3  # Different parameters produce different hash


def test_enqueue_update_and_get_job(tmp_path: Path):
    db_file = tmp_path / "test_jobs.db"
    q = JobQueue(db_path=db_file)

    job_id = "test_job_123"
    q.enqueue(
        job_id=job_id,
        source="https://youtube.com/watch?v=sample",
        config={"model": "qwen2.5:14b"},
        video_id="sample",
        preset_name="gaming",
        preset_data={"aspect": "9:16"},
    )

    job = q.get_job(job_id)
    assert job is not None
    assert job["id"] == job_id
    assert job["status"] == "pending"
    assert job["preset_name"] == "gaming"

    # Update to running
    q.update_job_status(job_id, "running")
    job = q.get_job(job_id)
    assert job["status"] == "running"

    # Record clip
    clip_file = tmp_path / "clip_0.mp4"
    clip_file.write_bytes(b"dummy clip data")
    q.record_clip(
        job_id=job_id,
        clip_index=0,
        title="Epic Kill",
        start_time=10.0,
        end_time=35.0,
        file_path=clip_file,
        score=0.95,
        metadata={"hook": "Watch this shot"},
    )

    # Complete job
    q.update_job_status(job_id, "done", video_id="sample")
    job = q.get_job(job_id)
    assert job["status"] == "done"
    assert len(job["clips"]) == 1
    assert job["clips"][0]["title"] == "Epic Kill"
    assert job["clips"][0]["score"] == 0.95


def test_stage_caching_and_artifact_check(tmp_path: Path):
    db_file = tmp_path / "test_jobs.db"
    q = JobQueue(db_path=db_file)

    job_id = "cache_job_001"
    q.enqueue(job_id, "source.mp4", {})

    inp_hash = compute_stage_input_hash("transcribe", {"model": "large-v3-turbo"})
    art_file = tmp_path / "transcribe.json"

    # Not cached initially
    assert not q.is_stage_cached("transcribe", inp_hash, required_artifacts=[art_file])

    # Record stage start and complete
    q.record_stage_start(job_id, "transcribe", inp_hash)
    q.record_stage_complete(job_id, "transcribe", output_hash=str(art_file))

    # Still false because art_file doesn't exist yet on disk
    assert not q.is_stage_cached("transcribe", inp_hash, required_artifacts=[art_file])

    # Create artifact on disk
    art_file.write_text('{"dummy": true}', encoding="utf-8")
    q.record_artifact(job_id, "transcribe", "transcript", art_file)

    # Now cache hit succeeds
    assert q.is_stage_cached("transcribe", inp_hash, required_artifacts=[art_file])


def test_crashed_process_recovery_and_resume(tmp_path: Path):
    db_file = tmp_path / "test_jobs.db"
    conn = init_db(db_file)
    # Simulate a process that died mid-execution while running job_crashed
    conn.execute(
        """
        INSERT INTO jobs (id, status, source, created_at, updated_at)
        VALUES ('job_crashed', 'running', 'stream.mp4', 100.0, 100.0)
        """
    )
    conn.execute(
        """
        INSERT INTO stages (job_id, stage_name, status, started_at)
        VALUES ('job_crashed', 'render', 'running', 105.0)
        """
    )
    conn.commit()
    conn.close()

    # Re-open JobQueue as would happen upon application restart
    q = JobQueue(db_path=db_file)
    job = q.get_job("job_crashed")
    assert job["status"] == "interrupted"
    assert "interrupted" in job["error_msg"].lower()
    assert job["stages"][0]["status"] == "interrupted"

    # Resume the job
    resumed = q.resume_job("job_crashed")
    assert resumed is True

    job_after = q.get_job("job_crashed")
    assert job_after["status"] == "pending"
    assert job_after["error_msg"] is None


def test_webapp_job_queue_and_resume_endpoints(tmp_path: Path):
    from autoclipper.webapp import issue_bootstrap_otp as _issue_otp
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    _boot = client.post("/api/session/bootstrap", json={"otp": _issue_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(_boot.cookies)
    client.headers.update({"X-CSRF-Token": _boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})

    # Test /api/jobs list endpoint
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    data = resp.json()
    assert "jobs" in data
    assert isinstance(data["jobs"], list)

    # Test status fallback from SQLite queue
    from autoclipper.webapp import _QUEUE
    test_id = f"sqltst_{uuid.uuid4().hex[:8]}"
    _QUEUE.enqueue(test_id, "test_video.mp4", {}, video_id="vid01")
    _QUEUE.update_job_status(test_id, "interrupted", error_msg="Simulated crash")

    st_resp = client.get(f"/api/status/{test_id}")
    assert st_resp.status_code == 200
    st_data = st_resp.json()
    assert st_data["state"] == "interrupted"

    # Test /api/job/{job_id}/resume endpoint
    with patch("autoclipper.webapp._run_pipeline"):
        res_resp = client.post(f"/api/job/{test_id}/resume")
        assert res_resp.status_code == 200
        assert res_resp.json()["status"] == "resumed"
