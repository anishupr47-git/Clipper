"""Unit tests for Twitch Helix API and vod_offset Gaussian KDE heatmap generator.
"""
from autoclipper.scout.twitch import TwitchScout, compute_vod_offset_heatmap


def test_compute_vod_offset_heatmap_planted_peaks():
    # Plant two dense clusters: one around 100s, one around 300s
    offsets = [
        96, 98, 100, 101, 102, 105, 106,
        295, 298, 300, 302, 303, 305, 308,
    ]

    peaks = compute_vod_offset_heatmap(offsets, sigma_s=15.0, min_density=2.0)
    assert len(peaks) == 2

    peak_centers = [p.center_s for p in peaks]
    # Check that peaks are identified within +/- 5s of planted clusters
    assert any(abs(c - 100.0) <= 5.0 for c in peak_centers)
    assert any(abs(c - 300.0) <= 5.0 for c in peak_centers)

    for p in peaks:
        assert p.density >= 2.0
        assert p.duration_s == 30.0  # default window radius 15s -> 30s duration


def test_compute_vod_offset_heatmap_empty():
    assert compute_vod_offset_heatmap([]) == []
    assert compute_vod_offset_heatmap([100]) == []


def test_twitch_scout_fallback_and_extraction():
    scout = TwitchScout(client_id="", client_secret="", bearer_token="")
    assert not scout.is_configured()

    streams = scout.fetch_trending_streams()
    assert len(streams) >= 3
    assert any(s["user_name"] == "Shroud" for s in streams)

    clips = [
        {"id": "c1", "vod_offset": 120},
        {"id": "c2", "vod_offset": 50},
        {"id": "c3", "vod_offset": None},
        {"id": "c4", "vod_offset": 300},
    ]
    offsets = scout.extract_offsets_from_clips(clips)
    assert offsets == (50, 120, 300)
