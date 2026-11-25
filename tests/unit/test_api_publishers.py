import json
from pathlib import Path
from unittest.mock import patch

import pytest

from autoclipper.api_publishers import (
    InstagramReelsPublisher,
    TikTokPublisher,
    XPublisher,
    YouTubePublisher,
    publish_clip,
)
from autoclipper.models import Meta
from autoclipper.publisher import Platform
from autoclipper.security.secrets_store import SecretsStore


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


def test_secrets_store_per_account_isolation(tmp_path: Path):
    creds_file = tmp_path / "secrets.json"
    store = SecretsStore(storage_path=creds_file, use_keyring=False)

    store.set_account_secret("youtube_shorts", "acct_1", "access_token", "token_abc_123")
    assert store.get_account_secret("youtube_shorts", "acct_1", "access_token") == "token_abc_123"
    assert store.get_account_secret("youtube_shorts", "acct_2", "access_token") is None


def test_dry_run_all_platforms(sample_clip: Path, sample_meta: Meta):
    # YouTube Shorts dry-run
    yt_res = publish_clip(Platform.YOUTUBE_SHORTS, sample_clip, sample_meta, account_id="acct_1", dry_run=True)
    assert yt_res.success is True
    assert yt_res.platform == Platform.YOUTUBE_SHORTS
    assert yt_res.remote_id == "simulated_yt_12345"
    assert "youtube.com/shorts/" in yt_res.url

    # TikTok dry-run
    tt_res = publish_clip(Platform.TIKTOK, sample_clip, sample_meta, account_id="acct_1", dry_run=True)
    assert tt_res.success is True
    assert tt_res.platform == Platform.TIKTOK
    assert tt_res.remote_id == "simulated_tt_post_67890"

    # Instagram Reels dry-run
    ig_res = publish_clip(Platform.INSTAGRAM_REELS, sample_clip, sample_meta, account_id="acct_1", dry_run=True)
    assert ig_res.success is True
    assert ig_res.platform == Platform.INSTAGRAM_REELS
    assert ig_res.remote_id == "simulated_ig_media_112233"

    # X / Twitter dry-run
    x_res = publish_clip(Platform.X, sample_clip, sample_meta, account_id="acct_1", dry_run=True)
    assert x_res.success is True
    assert x_res.platform == Platform.X
    assert x_res.remote_id == "simulated_x_tweet_998877"


def test_missing_file_error(tmp_path: Path, sample_meta: Meta):
    non_existent = tmp_path / "does_not_exist.mp4"
    res = publish_clip(Platform.YOUTUBE_SHORTS, non_existent, sample_meta, account_id="acct_1")
    assert res.success is False
    assert "not found" in res.error.lower()


def test_missing_credentials_error(sample_clip: Path, sample_meta: Meta, tmp_path: Path):
    empty_store = SecretsStore(storage_path=tmp_path / "empty_secrets.json", use_keyring=False)

    yt = YouTubePublisher(secrets=empty_store).publish(sample_clip, sample_meta, account_id="acct_1")
    assert yt.success is False
    assert "Missing YouTube access token" in yt.error

    tt = TikTokPublisher(secrets=empty_store).publish(sample_clip, sample_meta, account_id="acct_1")
    assert tt.success is False
    assert "Missing TikTok access token" in tt.error

    ig = InstagramReelsPublisher(secrets=empty_store).publish(sample_clip, sample_meta, account_id="acct_1")
    assert ig.success is False
    assert "Missing Instagram access_token" in ig.error

    x = XPublisher(secrets=empty_store).publish(sample_clip, sample_meta, account_id="acct_1", visibility="public")
    assert x.success is False
    assert "Missing X access token" in x.error


def test_youtube_resumable_upload_flow(sample_clip: Path, sample_meta: Meta, tmp_path: Path):
    store = SecretsStore(storage_path=tmp_path / "creds.json", use_keyring=False)
    store.set_account_secret(Platform.YOUTUBE_SHORTS.value, "acct_yt", "access_token", "valid_yt_token")

    responses = [
        (200, {"Location": "https://www.googleapis.com/upload/youtube/v3/resumable_session_url"}, b""),
        (200, {}, json.dumps({"id": "real_yt_video_id_789"}).encode("utf-8")),
    ]

    with patch("autoclipper.api_publishers.http_client.request", side_effect=responses), \
         patch("autoclipper.api_publishers.verify_outbound_target", return_value=("www.googleapis.com", "142.250.0.1")):
        pub = YouTubePublisher(secrets=store)
        res = pub.publish(sample_clip, sample_meta, account_id="acct_yt")

    assert res.success is True
    assert res.remote_id == "real_yt_video_id_789"
    assert "youtube.com/shorts/real_yt_video_id_789" in res.url


def test_x_media_upload_and_tweet_flow(sample_clip: Path, sample_meta: Meta, tmp_path: Path):
    store = SecretsStore(storage_path=tmp_path / "creds.json", use_keyring=False)
    store.set_account_secret(Platform.X.value, "acct_x", "access_token", "valid_x_bearer")

    responses = [
        (200, {}, json.dumps({"media_id_string": "media_987"}).encode("utf-8")),
        (204, {}, b""),
        (201, {}, b"{}"),
        (201, {}, json.dumps({"data": {"id": "tweet_554433"}}).encode("utf-8")),
    ]

    with patch("autoclipper.api_publishers.http_client.request", side_effect=responses):
        pub = XPublisher(secrets=store)
        res = pub.publish(sample_clip, sample_meta, account_id="acct_x", visibility="public")

    assert res.success is True
    assert res.remote_id == "tweet_554433"
    assert "https://x.com/i/status/tweet_554433" in res.url
