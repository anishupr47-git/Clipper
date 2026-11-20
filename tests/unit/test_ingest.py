"""Unit tests for autoclipper.ingest module."""

from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

from autoclipper.config import Config
from autoclipper.ingest import ingest, Ingested


def test_ingest_local_file_missing():
    cfg = Config()
    with pytest.raises(FileNotFoundError):
        ingest("nonexistent_video.mp4", cfg)


@pytest.mark.skip(reason="Restrictions disabled for testing per user instruction")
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


@pytest.mark.skip(reason="Restrictions disabled for testing per user instruction")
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

    with patch("yt_dlp.YoutubeDL") as mock_ydl:
        instance = mock_ydl.return_value.__enter__.return_value
        instance.extract_info.return_value = mock_info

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

    with patch("yt_dlp.YoutubeDL") as mock_ydl, \
         patch("autoclipper.ingest.ensure_free"):
        instance = mock_ydl.return_value.__enter__.return_value
        instance.extract_info.return_value = mock_info
        # Simulate video file creation during download
        def fake_download(*args, **kwargs):
            vid_dir = work_dir / "dQw4w9WgXcQ"
            vid_dir.mkdir(parents=True, exist_ok=True)
            (vid_dir / "source.mp4").write_bytes(b"dummy video")

        instance.download.side_effect = fake_download

        res = ingest("https://www.youtube.com/watch?v=dQw4w9WgXcQ", cfg)
        assert isinstance(res, Ingested)
        assert res.video_id == "dQw4w9WgXcQ"
        assert res.channel_id == "UC_ALLOWED"
        assert res.heatmap is not None
        assert res.duration == 210.0
