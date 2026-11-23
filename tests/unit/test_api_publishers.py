from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoclipper.api_publishers import (
    CredentialsManager,
    InstagramReelsPublisher,
    TikTokPublisher,
    XPublisher,
    YouTubePublisher,
    publish_clip,
)
from autoclipper.models import Meta
from autoclipper.publisher import Platform


@pytest.fixture
def sample_meta():
    return Meta(
        title="Epic Speedrun World Record",
        hook="He actually pulled this off!",
        pinned_comment="Follow for more daily clips!",
        caption="Full broadcast highlight",
        hashtags=["#gaming", "#speedrun", "#worldrecord"],
    )


@pytest.fixture
def sample_clip(tmp_path: Path):
    clip = tmp_path / "highlight.mp4"
    clip.write_bytes(b"dummy video data for testing" * 100)
    return clip


def test_credentials_manager(tmp_path: Path, monkeypatch):
    creds_file = tmp_path / "credentials.json"
    mgr = CredentialsManager(storage_path=creds_file, use_keyring=False)

    # Set and get from file
    mgr.set_credentials({"YOUTUBE_ACCESS_TOKEN": "token_abc_123"})
    assert mgr.get_credential("YOUTUBE_ACCESS_TOKEN") == "token_abc_123"

    # Environment variable override
    monkeypatch.setenv("YOUTUBE_ACCESS_TOKEN", "env_override_456")
    assert mgr.get_credential("YOUTUBE_ACCESS_TOKEN") == "env_override_456"


def test_dry_run_all_platforms(sample_clip: Path, sample_meta: Meta):
    # YouTube Shorts dry-run
    yt_res = publish_clip(Platform.YOUTUBE_SHORTS, sample_clip, sample_meta, dry_run=True)
    assert yt_res.success is True
    assert yt_res.platform == Platform.YOUTUBE_SHORTS
    assert yt_res.remote_id == "simulated_yt_12345"
    assert "youtube.com/shorts/" in yt_res.url

    # TikTok dry-run
    tt_res = publish_clip(Platform.TIKTOK, sample_clip, sample_meta, dry_run=True)
    assert tt_res.success is True
    assert tt_res.platform == Platform.TIKTOK
    assert tt_res.remote_id == "simulated_tt_post_67890"

    # Instagram Reels dry-run
    ig_res = publish_clip(Platform.INSTAGRAM_REELS, sample_clip, sample_meta, dry_run=True)
    assert ig_res.success is True
    assert ig_res.platform == Platform.INSTAGRAM_REELS
    assert ig_res.remote_id == "simulated_ig_media_112233"

    # X / Twitter dry-run
    x_res = publish_clip(Platform.X, sample_clip, sample_meta, dry_run=True)
    assert x_res.success is True
    assert x_res.platform == Platform.X
    assert x_res.remote_id == "simulated_x_tweet_998877"


def test_missing_file_error(tmp_path: Path, sample_meta: Meta):
    non_existent = tmp_path / "does_not_exist.mp4"
    res = publish_clip(Platform.YOUTUBE_SHORTS, non_existent, sample_meta)
    assert res.success is False
    assert "not found" in res.error.lower()


def test_missing_credentials_error(sample_clip: Path, sample_meta: Meta, tmp_path: Path):
    empty_creds = CredentialsManager(storage_path=tmp_path / "empty_creds.json", use_keyring=False)

    yt = YouTubePublisher(credentials=empty_creds).publish(sample_clip, sample_meta)
    assert yt.success is False
    assert "Missing YOUTUBE_ACCESS_TOKEN" in yt.error

    tt = TikTokPublisher(credentials=empty_creds).publish(sample_clip, sample_meta)
    assert tt.success is False
    assert "Missing TIKTOK_ACCESS_TOKEN" in tt.error

    ig = InstagramReelsPublisher(credentials=empty_creds).publish(sample_clip, sample_meta)
    assert ig.success is False
    assert "Missing INSTAGRAM_ACCESS_TOKEN" in ig.error

    x = XPublisher(credentials=empty_creds).publish(sample_clip, sample_meta)
    assert x.success is False
    assert "Missing X_BEARER_TOKEN" in x.error


@patch("httpx.Client")
def test_youtube_resumable_upload_flow(mock_client_cls, sample_clip: Path, sample_meta: Meta, tmp_path: Path):
    creds = CredentialsManager(storage_path=tmp_path / "creds.json", use_keyring=False)
    creds.set_credentials({"YOUTUBE_ACCESS_TOKEN": "valid_yt_token"})

    mock_client = MagicMock()
    mock_client_cls.return_value.__enter__.return_value = mock_client

    # 1. Init response with Location header
    init_response = MagicMock()
    init_response.status_code = 200
    init_response.headers = {"Location": "https://upload.youtube.com/resumable_session_url"}

    # 2. Upload chunk response with Video JSON
    upload_response = MagicMock()
    upload_response.status_code = 200
    upload_response.json.return_value = {"id": "real_yt_video_id_789"}

    mock_client.post.return_value = init_response
    mock_client.put.return_value = upload_response

    pub = YouTubePublisher(credentials=creds)
    res = pub.publish(sample_clip, sample_meta)

    assert res.success is True
    assert res.remote_id == "real_yt_video_id_789"
    assert "youtube.com/shorts/real_yt_video_id_789" in res.url


@patch("httpx.Client")
def test_x_media_upload_and_tweet_flow(mock_client_cls, sample_clip: Path, sample_meta: Meta, tmp_path: Path):
    creds = CredentialsManager(storage_path=tmp_path / "creds.json", use_keyring=False)
    creds.set_credentials({"X_BEARER_TOKEN": "valid_x_bearer"})

    mock_client = MagicMock()
    mock_client_cls.return_value.__enter__.return_value = mock_client

    # INIT
    init_resp = MagicMock()
    init_resp.status_code = 200
    init_resp.json.return_value = {"media_id_string": "media_987"}

    # APPEND
    app_resp = MagicMock()
    app_resp.status_code = 204

    # FINALIZE
    fin_resp = MagicMock()
    fin_resp.status_code = 201

    # TWEET
    tweet_resp = MagicMock()
    tweet_resp.status_code = 201
    tweet_resp.json.return_value = {"data": {"id": "tweet_554433"}}

    mock_client.post.side_effect = [init_resp, app_resp, fin_resp, tweet_resp]

    pub = XPublisher(credentials=creds)
    res = pub.publish(sample_clip, sample_meta)

    assert res.success is True
    assert res.remote_id == "tweet_554433"
    assert "https://x.com/i/status/tweet_554433" in res.url
