"""Unit tests for autoclipper.ingest module."""

from pathlib import Path
from unittest.mock import patch

import pytest

from autoclipper.config import Config
from autoclipper.ingest import Ingested, ingest


def test_ingest_local_file_missing():
    cfg = Config()
    with pytest.raises(FileNotFoundError):
        ingest("nonexistent_video.mp4", cfg)


def test_ingest_local_file_requires_source(tmp_path: Path):
    cfg = Config(app_home=tmp_path)
    video_file = tmp_path / "sample.mp4"
    video_file.write_bytes(b"dummy video data")

    # No sources.yaml and unlisted_ok=False
    with pytest.raises(ValueError, match="requires --source"):
        ingest(str(video_file), cfg, source_name=None, unlisted_ok=False)


def test_ingest_local_file_unlisted_ok(tmp_path: Path):
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work")
    video_file = tmp_path / "sample.mp4"
    video_file.write_bytes(b"dummy video data " * 1000)

    with patch("autoclipper.ingest.get_duration", return_value=60.0):
        ingested = ingest(str(video_file), cfg, unlisted_ok=True)
        assert isinstance(ingested, Ingested)
        assert ingested.duration == 60.0
        assert ingested.video_id.startswith("L")
        assert ingested.heatmap is None


def test_ingest_local_file_with_valid_source(tmp_path: Path):
    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text(
        """
sources:
  - channel_id: UCxyz
    name: "Valid Creator"
    license: own
    proof: "Signed"
""",
        encoding="utf-8",
    )
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work")
    video_file = tmp_path / "sample.mp4"
    video_file.write_bytes(b"dummy video data " * 1000)

    with patch("autoclipper.ingest.get_duration", return_value=120.0):
        ingested = ingest(str(video_file), cfg, source_name="Valid Creator")
        assert ingested.channel_title == "Valid Creator"
        assert ingested.duration == 120.0


def test_ingest_url_allowlist_rejection(tmp_path: Path):
    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text(
        """
sources:
  - channel_id: UC_ALLOWED
    name: "Allowed Creator"
""",
        encoding="utf-8",
    )
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work")

    mock_info = {
        "id": "dQw4w9WgXcQ",
        "channel_id": "UC_DISALLOWED",
        "uploader": "Disallowed Uploader",
        "duration": 210.0,
    }

    import json

    mock_proc = type("Proc", (), {"returncode": 0, "stdout": json.dumps(mock_info), "stderr": ""})()

    with patch("autoclipper.security.proc.run", return_value=mock_proc):
        with pytest.raises(PermissionError, match="not listed in sources.yaml"):
            ingest("https://www.youtube.com/watch?v=dQw4w9WgXcQ", cfg)


def test_ingest_url_allowlist_accepted(tmp_path: Path):
    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text(
        """
sources:
  - channel_id: UC_ALLOWED
    name: "Allowed Creator"
""",
        encoding="utf-8",
    )
    work_dir = tmp_path / "work"
    cfg = Config(app_home=tmp_path, work_dir=work_dir)

    mock_info = {
        "id": "dQw4w9WgXcQ",
        "channel_id": "UC_ALLOWED",
        "uploader": "Allowed Creator",
        "duration": 210.0,
        "heatmap": [{"start_time": 0.0, "end_time": 10.0, "value": 0.8}],
    }

    def fake_safe_run(cmd, timeout=300, **kwargs):
        import json

        res = type("Proc", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        if "--dump-single-json" in cmd:
            res.stdout = json.dumps(mock_info)
        else:
            vid_dir = work_dir / "dQw4w9WgXcQ"
            vid_dir.mkdir(parents=True, exist_ok=True)
            (vid_dir / "source.mp4").write_bytes(b"dummy video")
        return res

    with patch("autoclipper.security.proc.run", side_effect=fake_safe_run), \
         patch("autoclipper.ingest.ensure_free"):
        res = ingest("https://www.youtube.com/watch?v=dQw4w9WgXcQ", cfg)
        assert isinstance(res, Ingested)
        assert res.video_id == "dQw4w9WgXcQ"
        assert res.channel_id == "UC_ALLOWED"
        assert res.heatmap is not None
        assert res.duration == 210.0


def test_ingest_with_cookies_file_passes_path(tmp_path: Path):
    """Regression: ingest() must pass cookies_path (not file text) to ephemeral_cookies_file and reuse cleanly."""
    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text(
        "sources:\n  - channel_id: UC_ALLOWED\n    name: Allowed Creator\n",
        encoding="utf-8",
    )
    cookies_file = tmp_path / "cookies.txt"
    cookies_file.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tsecret_val\n", encoding="utf-8")

    work_dir = tmp_path / "work"
    cfg = Config(app_home=tmp_path, work_dir=work_dir)
    mock_info = {
        "id": "dQw4w9WgXcQ",
        "channel_id": "UC_ALLOWED",
        "uploader": "Allowed Creator",
        "duration": 210.0,
    }

    calls: list[list[str]] = []

    def fake_safe_run(cmd, timeout=300, **kwargs):
        calls.append(list(cmd))
        res = type("Proc", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        if "--dump-single-json" in cmd:
            import json
            res.stdout = json.dumps(mock_info)
        else:
            vid_dir = work_dir / "dQw4w9WgXcQ"
            vid_dir.mkdir(parents=True, exist_ok=True)
            (vid_dir / "source.mp4").write_bytes(b"dummy video")
        return res

    with patch("autoclipper.security.proc.run", side_effect=fake_safe_run), \
         patch("autoclipper.ingest.ensure_free"):
        res = ingest("https://www.youtube.com/watch?v=dQw4w9WgXcQ", cfg, cookies_path=cookies_file)
        assert res.video_id == "dQw4w9WgXcQ"
        assert len(calls) == 2
        assert all("--cookies" in c for c in calls)
