from pathlib import Path

from autoclipper.analytics import (
    get_analytics_summary,
    record_publication,
    sync_analytics_to_feedback_learner,
    update_clip_metrics,
)
from autoclipper.feedback import FeedbackStore


def test_record_publication_and_metrics_update(tmp_path: Path):
    csv_file = tmp_path / "posts.csv"

    # 1. Record publication of first clip
    record_publication(
        csv_path=csv_file,
        video_id="vid_123",
        clip_id="clip_0",
        platform="youtube_shorts",
        posted_date="2026-11-23T12:00:00Z",
        framing="FULL_FIT",
        title="Epic GTA Drift",
    )
    assert csv_file.is_file()

    # 2. Update metrics (15,000 views, 74.5% retention)
    updated = update_clip_metrics(
        csv_path=csv_file,
        video_id="vid_123",
        clip_id="clip_0",
        views_24h=15000,
        retention_pct=74.5,
        likes=1200,
        shares=350,
        views_7d=45000,
    )
    assert updated is True

    # 3. Record publication of second clip with different platform and framing
    record_publication(
        csv_path=csv_file,
        video_id="vid_123",
        clip_id="clip_1",
        platform="tiktok",
        posted_date="2026-11-23T13:00:00Z",
        framing="FACECAM_STACK",
        title="Reaction Moment",
    )

    update_clip_metrics(
        csv_path=csv_file,
        video_id="vid_123",
        clip_id="clip_1",
        views_24h=5000,
        retention_pct=82.0,
        likes=800,
        shares=120,
    )

    # 4. Check summary
    summary = get_analytics_summary(csv_file)
    assert summary["total_clips"] == 2
    assert summary["total_views"] == 20000
    assert summary["avg_retention_pct"] > 70.0
    assert "FULL_FIT" in summary["framing_performance"]
    assert "FACECAM_STACK" in summary["framing_performance"]
    assert summary["platform_breakdown"]["youtube_shorts"] == 1
    assert summary["platform_breakdown"]["tiktok"] == 1


def test_sync_analytics_to_feedback_learner(tmp_path: Path):
    csv_file = tmp_path / "posts.csv"
    feedback_file = tmp_path / "feedback.json"
    store = FeedbackStore(store_path=feedback_file)

    # Add a high-performing clip (retention 75%)
    record_publication(
        csv_path=csv_file,
        video_id="v_high",
        clip_id="clip_0",
        platform="youtube_shorts",
        posted_date="2026-11-23T12:00:00Z",
    )
    update_clip_metrics(
        csv_path=csv_file,
        video_id="v_high",
        clip_id="clip_0",
        views_24h=1000,
        retention_pct=75.0,
    )

    # Add a low-performing clip (retention 25%)
    record_publication(
        csv_path=csv_file,
        video_id="v_low",
        clip_id="clip_1",
        platform="tiktok",
        posted_date="2026-11-23T12:00:00Z",
    )
    update_clip_metrics(
        csv_path=csv_file,
        video_id="v_low",
        clip_id="clip_1",
        views_24h=500,
        retention_pct=25.0,
    )

    added = sync_analytics_to_feedback_learner(csv_file, feedback_store=store)
    assert added == 2
    records = store.get_records()
    assert len(records) == 2

    # High retention was mapped to 'accept'
    accept_recs = [r for r in records if r.decision == "accept"]
    assert len(accept_recs) == 1
    assert accept_recs[0].clip_id == "v_high_clip_0"

    # Low retention was mapped to 'reject'
    reject_recs = [r for r in records if r.decision == "reject"]
    assert len(reject_recs) == 1
    assert reject_recs[0].clip_id == "v_low_clip_1"
