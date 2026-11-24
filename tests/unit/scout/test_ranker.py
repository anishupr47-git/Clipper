"""Unit tests for velocity scoring, ranker, and Rising category filters.
"""
from autoclipper.scout.models import TrendItem
from autoclipper.scout.ranker import (
    categorize_and_explain,
    filter_rising_streams,
    rank_trends,
    score_stream_velocity,
)


def test_score_stream_velocity_prioritizes_acceleration():
    # Stagnant large stream: 20,000 viewers, avg 20,000 (growth = 1.0x)
    score_stagnant = score_stream_velocity(current_viewers=20000, historical_avg_viewers=20000, clip_count=2)

    # Viral breakout streamer: 2,000 viewers, avg 200 (growth = 10.0x)
    score_breakout = score_stream_velocity(current_viewers=2000, historical_avg_viewers=200, clip_count=10)

    # Breakout should have higher velocity score
    assert score_breakout > score_stagnant


def test_rank_trends_and_rising_filter():
    items = [
        TrendItem(
            platform="twitch",
            channel_id="c1",
            channel_name="GiantStreamer",
            stream_title="Just chatting",
            current_viewers=30000,
            historical_avg_viewers=30000,
            growth_ratio=1.0,
            top_clip_url=None,
            vod_url=None,
            vod_id=None,
            is_allowlisted=True,
            ai_category="IRL",
            why_trending="Normal stream",
        ),
        TrendItem(
            platform="twitch",
            channel_id="c2",
            channel_name="RisingStar",
            stream_title="WORLD RECORD ATTEMPT NO HIT",
            current_viewers=1200,
            historical_avg_viewers=300,
            growth_ratio=4.0,  # Rising criteria: 100 <= viewers <= 2000 and growth >= 2.0
            top_clip_url=None,
            vod_url=None,
            vod_id=None,
            is_allowlisted=False,
            ai_category="Speedrunning",
            why_trending="Surge in viewers",
        ),
    ]

    ranked = rank_trends(items)
    assert ranked[0].channel_name == "RisingStar"
    assert ranked[0].velocity_score > ranked[1].velocity_score

    rising = filter_rising_streams(items)
    assert len(rising) == 1
    assert rising[0].channel_name == "RisingStar"


def test_categorize_and_explain():
    cat1, exp1 = categorize_and_explain("NEW WR ELDEN RING NO HIT SPEEDRUN")
    assert cat1 == "Speedrunning"
    assert "world record" in exp1.lower()

    cat2, exp2 = categorize_and_explain("RANKED RADIANT 1V5 CLUTCH ACE")
    assert cat2 == "Competitive Gaming"

    cat3, exp3 = categorize_and_explain("THE DRAMA EXPOSED REACT")
    assert cat3 == "Drama / React"
