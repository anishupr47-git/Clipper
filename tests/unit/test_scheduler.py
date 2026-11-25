from datetime import datetime, timedelta, timezone
from pathlib import Path

from autoclipper.scheduler import ScheduledItem, SchedulerQueue, ScheduleStatus


def test_scheduled_item_roundtrip():
    item = ScheduledItem(
        id="test1234",
        video_id="vid_1",
        clip_idx=0,
        clip_path="/path/to/clip.mp4",
        platforms=["youtube_shorts", "tiktok"],
        scheduled_time="2026-11-23T15:00:00+00:00",
        status=ScheduleStatus.PENDING,
        title="Title 1",
        caption="Caption 1",
        hashtags=["#gaming"],
    )

    data = item.to_dict()
    assert data["status"] == "pending"
    assert data["platforms"] == ["youtube_shorts", "tiktok"]

    restored = ScheduledItem.from_dict(data)
    assert restored.id == "test1234"
    assert restored.video_id == "vid_1"
    assert restored.status == ScheduleStatus.PENDING
    assert restored.hashtags == ["#gaming"]


def test_scheduler_queue_persistence_and_filtering(tmp_path: Path):
    storage = tmp_path / "schedules.json"
    queue = SchedulerQueue(storage_path=storage)

    t1 = datetime.now(timezone.utc) + timedelta(hours=1)
    t2 = datetime.now(timezone.utc) + timedelta(hours=2)

    item1 = queue.schedule_clip(
        video_id="vid_1",
        clip_idx=0,
        clip_path=str(tmp_path / "c0.mp4"),
        platforms=["youtube_shorts"],
        scheduled_time=t1,
        title="Clip 0",
    )

    item2 = queue.schedule_clip(
        video_id="vid_1",
        clip_idx=1,
        clip_path=str(tmp_path / "c1.mp4"),
        platforms=["tiktok", "instagram_reels"],
        scheduled_time=t2,
        title="Clip 1",
    )

    assert len(queue.list_schedules()) == 2

    # Verify reloading from a fresh instance
    reloaded_queue = SchedulerQueue(storage_path=storage)
    assert len(reloaded_queue.list_schedules()) == 2

    # Test filtering by platform
    yt_items = reloaded_queue.list_schedules(platform="youtube_shorts")
    assert len(yt_items) == 1
    assert yt_items[0].id == item1.id

    tt_items = reloaded_queue.list_schedules(platform="tiktok")
    assert len(tt_items) == 1
    assert tt_items[0].id == item2.id


def test_scheduler_due_items_and_status_transitions(tmp_path: Path):
    storage = tmp_path / "schedules.json"
    queue = SchedulerQueue(storage_path=storage)

    past_time = datetime.now(timezone.utc) - timedelta(minutes=10)
    future_time = datetime.now(timezone.utc) + timedelta(minutes=10)

    due_item = queue.schedule_clip(
        video_id="vid_due",
        clip_idx=0,
        clip_path=str(tmp_path / "due.mp4"),
        platforms=["x"],
        scheduled_time=past_time,
        title="Due Clip",
    )

    future_item = queue.schedule_clip(
        video_id="vid_fut",
        clip_idx=1,
        clip_path=str(tmp_path / "fut.mp4"),
        platforms=["x"],
        scheduled_time=future_time,
        title="Future Clip",
    )

    # get_due_items should only trigger on past_time
    due_items = queue.get_due_items()
    assert len(due_items) == 1
    assert due_items[0].id == due_item.id
    assert due_items[0].status == ScheduleStatus.DUE

    # Mark published
    pub = queue.mark_published(due_item.id)
    assert pub is not None
    assert pub.status == ScheduleStatus.PUBLISHED
    assert pub.published_at is not None

    # Cancel future item
    cancelled = queue.cancel_schedule(future_item.id)
    assert cancelled is True
    assert queue.list_schedules(status=ScheduleStatus.CANCELLED)[0].id == future_item.id

    # Test clear_completed
    cleared = queue.clear_completed()
    assert cleared == 2
    assert len(queue.list_schedules()) == 0
