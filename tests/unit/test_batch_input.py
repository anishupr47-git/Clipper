"""Unit tests for playlist and batch input queue processing.

Governed by PLAN.md §7 Task 4.5:
Playlist/batch input. AC: processes a list sequentially via the queue.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from autoclipper.batch import (
    enqueue_batch,
    expand_batch_input,
    is_batch_input,
    is_playlist_url,
    process_batch_sequential,
)
from autoclipper.config import Config
from autoclipper.job_queue import JobQueue
from autoclipper.webapp import app as web_app


def test_is_playlist_url():
    assert is_playlist_url("https://www.youtube.com/playlist?list=PL1234567890")
    assert is_playlist_url("https://www.youtube.com/watch?v=abc12345678&list=PL1234567890")
    assert not is_playlist_url("https://www.youtube.com/watch?v=abc12345678")
    assert not is_playlist_url("C:/videos/sample.mp4")


def test_is_batch_input(tmp_path: Path):
    # Playlist URL
    assert is_batch_input("https://www.youtube.com/playlist?list=PLxyz")

    # Directory
    test_dir = tmp_path / "videos_dir"
    test_dir.mkdir()
    assert is_batch_input(test_dir)

    # Batch text file
    batch_txt = tmp_path / "batch.txt"
    batch_txt.write_text("https://youtube.com/watch?v=vid1\nhttps://youtube.com/watch?v=vid2\n")
    assert is_batch_input(batch_txt)

    # Single video file
    single_mp4 = tmp_path / "single.mp4"
    single_mp4.touch()
    assert not is_batch_input(single_mp4)


def test_expand_batch_directory_and_text_file(tmp_path: Path):
    # Directory expansion: filters only video extensions
    video_dir = tmp_path / "vids"
    video_dir.mkdir()
    (video_dir / "vid1.mp4").touch()
    (video_dir / "vid2.mkv").touch()
    (video_dir / "vid3.webm").touch()
    (video_dir / "readme.txt").touch()

    expanded_vids = expand_batch_input(video_dir)
    assert len(expanded_vids) == 3
    assert all(ext in str(v) for v in expanded_vids for ext in (".mp4", ".mkv", ".webm") if v.endswith(ext))
    assert not any("readme.txt" in str(v) for v in expanded_vids)

    # Text file expansion
    batch_file = tmp_path / "sources.txt"
    batch_file.write_text(
        "# Comment line\n"
        "https://www.youtube.com/watch?v=11111111111\n"
        "\n"
        "https://www.youtube.com/watch?v=22222222222\n"
        "C:/local/video.mp4\n"
    )
    expanded_txt = expand_batch_input(batch_file)
    assert len(expanded_txt) == 3
    assert "https://www.youtube.com/watch?v=11111111111" in expanded_txt
    assert "C:/local/video.mp4" in expanded_txt


def test_expand_playlist_mocked_ytdlp():
    import json

    playlist_info = {
        "entries": [
            {"id": "vid001", "url": "https://www.youtube.com/watch?v=vid001"},
            {"id": "vid002", "url": "https://www.youtube.com/watch?v=vid002"},
            {"id": "vid003", "url": "https://www.youtube.com/watch?v=vid003"},
        ]
    }
    mock_proc = MagicMock(returncode=0, stdout=json.dumps(playlist_info), stderr="")

    with patch("autoclipper.security.proc.run", return_value=mock_proc):
        urls = expand_batch_input("https://www.youtube.com/playlist?list=PL_TEST_LIST")
        assert len(urls) == 3
        assert urls[0] == "https://www.youtube.com/watch?v=vid001"
        assert urls[2] == "https://www.youtube.com/watch?v=vid003"


def test_enqueue_and_sequential_batch_processing(tmp_path: Path):
    db_file = tmp_path / "test_batch.db"
    queue = JobQueue(db_path=db_file)
    cfg = Config()

    sources = [
        "https://www.youtube.com/watch?v=video_001",
        "https://www.youtube.com/watch?v=video_002",
        "https://www.youtube.com/watch?v=video_003",
    ]

    job_ids = enqueue_batch(sources, cfg=cfg, preset_name="podcast", queue=queue)
    assert len(job_ids) == 3

    # Verify all jobs are recorded as pending
    for jid in job_ids:
        j = queue.get_job(jid)
        assert j is not None
        assert j["status"] == "pending"

    # Simulate sequential execution where video_002 fails, but video_001 and video_003 succeed
    execution_order = []

    def mock_pipeline_fn(jid: str, job_dict: dict):
        execution_order.append(jid)
        if "video_002" in job_dict["source"]:
            raise RuntimeError("Temporary network timeout on video 2")

    summary = process_batch_sequential(job_ids, mock_pipeline_fn, queue=queue)

    # Verify execution order was strictly sequential
    assert execution_order == job_ids
    assert summary["total"] == 3
    assert summary["completed"] == 2
    assert summary["failed"] == 1

    # Verify DB statuses
    assert queue.get_job(job_ids[0])["status"] == "done"
    assert queue.get_job(job_ids[1])["status"] == "error"
    assert queue.get_job(job_ids[2])["status"] == "done"


def test_webapp_batch_endpoint():
    from autoclipper.webapp import issue_bootstrap_otp

    client = TestClient(web_app, base_url="http://127.0.0.1:8000")
    boot = client.post(
        "/api/session/bootstrap",
        json={"otp": issue_bootstrap_otp()},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert boot.status_code == 200
    resp = client.post(
        "/api/batch",
        cookies=dict(boot.cookies),
        headers={"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"},
        json={
            "sources": [
                "https://www.youtube.com/watch?v=batch_01",
                "https://www.youtube.com/watch?v=batch_02",
            ],
            "preset": "gaming",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "enqueued"
    assert data["count"] == 2
    assert len(data["job_ids"]) == 2
