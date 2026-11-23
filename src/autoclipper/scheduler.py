"""Local Publisher Scheduler and Persistent Queue for AutoClipper.

Governed by PLAN.md v3 Phase 10 (Task 10.1).
Features:
- Persistent JSON queue in data/schedules.json that survives system sleep and reboots.
- Time-based scheduling across YouTube Shorts, TikTok, Instagram Reels, and X.
- Status lifecycles: PENDING -> DUE -> PUBLISHED (or FAILED/CANCELLED).
- Thread-safe updates and queries.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import logging
from pathlib import Path
import threading
from typing import Any
import uuid

logger = logging.getLogger(__name__)


class ScheduleStatus(str, Enum):
    PENDING = "pending"
    DUE = "due"
    PUBLISHED = "published"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ScheduledItem:
    id: str
    video_id: str
    clip_idx: int
    clip_path: str
    platforms: list[str]
    scheduled_time: str  # ISO 8601 UTC string
    status: ScheduleStatus = ScheduleStatus.PENDING
    title: str = ""
    caption: str = ""
    hashtags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    published_at: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScheduledItem:
        raw_status = data.get("status", ScheduleStatus.PENDING.value)
        status = ScheduleStatus(raw_status) if raw_status in [s.value for s in ScheduleStatus] else ScheduleStatus.PENDING
        return cls(
            id=data["id"],
            video_id=data.get("video_id", ""),
            clip_idx=int(data.get("clip_idx", 0)),
            clip_path=data.get("clip_path", ""),
            platforms=data.get("platforms", []),
            scheduled_time=data.get("scheduled_time", ""),
            status=status,
            title=data.get("title", ""),
            caption=data.get("caption", ""),
            hashtags=data.get("hashtags", []),
            created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
            updated_at=data.get("updated_at", datetime.now(timezone.utc).isoformat()),
            published_at=data.get("published_at"),
            error=data.get("error"),
        )


class SchedulerQueue:
    """Thread-safe persistent scheduler queue backed by a JSON file."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        if storage_path is None:
            base_dir = Path(__file__).resolve().parent.parent.parent / "data"
            self.storage_path = base_dir / "schedules.json"
        else:
            self.storage_path = Path(storage_path).resolve()

        self._lock = threading.Lock()
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.storage_path.is_file():
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump([], f, indent=2)

    def _load_items(self) -> list[ScheduledItem]:
        try:
            if not self.storage_path.is_file():
                return []
            with open(self.storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return [ScheduledItem.from_dict(d) for d in data]
        except Exception as e:
            logger.error("Failed to load schedule storage from %s: %s", self.storage_path, e)
            return []

    def _save_items(self, items: list[ScheduledItem]) -> None:
        try:
            temp_path = self.storage_path.with_suffix(".tmp")
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump([item.to_dict() for item in items], f, indent=2)
            temp_path.replace(self.storage_path)
        except Exception as e:
            logger.error("Failed to save schedule storage to %s: %s", self.storage_path, e)

    def schedule_clip(
        self,
        video_id: str,
        clip_idx: int,
        clip_path: str | Path,
        platforms: list[str],
        scheduled_time: str | datetime,
        title: str = "",
        caption: str = "",
        hashtags: list[str] | None = None,
    ) -> ScheduledItem:
        """Add a clip publication to the schedule."""
        if isinstance(scheduled_time, datetime):
            # Ensure timezone-aware ISO string
            if scheduled_time.tzinfo is None:
                scheduled_time = scheduled_time.replace(tzinfo=timezone.utc)
            time_iso = scheduled_time.isoformat()
        else:
            time_iso = str(scheduled_time)

        item = ScheduledItem(
            id=str(uuid.uuid4())[:8],
            video_id=video_id,
            clip_idx=clip_idx,
            clip_path=str(clip_path),
            platforms=platforms,
            scheduled_time=time_iso,
            status=ScheduleStatus.PENDING,
            title=title,
            caption=caption,
            hashtags=hashtags or [],
        )

        with self._lock:
            items = self._load_items()
            items.append(item)
            self._save_items(items)

        logger.info("Scheduled clip %s (#%d) for %s on %s", video_id, clip_idx, time_iso, platforms)
        return item

    def list_schedules(
        self,
        status: ScheduleStatus | str | None = None,
        platform: str | None = None,
    ) -> list[ScheduledItem]:
        """List scheduled items with optional status and platform filters."""
        with self._lock:
            items = self._load_items()

        if status is not None:
            target_status = status.value if isinstance(status, ScheduleStatus) else str(status)
            items = [it for it in items if it.status.value == target_status]

        if platform is not None:
            target_plat = platform.lower().strip()
            items = [it for it in items if target_plat in [p.lower() for p in it.platforms]]

        # Sort by scheduled time ascending
        items.sort(key=lambda it: it.scheduled_time)
        return items

    def get_due_items(self, current_time: datetime | None = None) -> list[ScheduledItem]:
        """Return all items whose scheduled_time has passed and are still PENDING."""
        now = current_time or datetime.now(timezone.utc)
        now_iso = now.isoformat()

        due: list[ScheduledItem] = []
        with self._lock:
            items = self._load_items()
            changed = False
            for it in items:
                if it.status == ScheduleStatus.PENDING and it.scheduled_time <= now_iso:
                    it.status = ScheduleStatus.DUE
                    it.updated_at = now_iso
                    due.append(it)
                    changed = True
            if changed:
                self._save_items(items)

        return due

    def mark_published(self, item_id: str) -> ScheduledItem | None:
        """Mark a scheduled item as published."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            items = self._load_items()
            for it in items:
                if it.id == item_id:
                    it.status = ScheduleStatus.PUBLISHED
                    it.published_at = now_iso
                    it.updated_at = now_iso
                    self._save_items(items)
                    return it
        return None

    def mark_failed(self, item_id: str, error_msg: str) -> ScheduledItem | None:
        """Mark a scheduled item as failed with an error message."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            items = self._load_items()
            for it in items:
                if it.id == item_id:
                    it.status = ScheduleStatus.FAILED
                    it.error = error_msg
                    it.updated_at = now_iso
                    self._save_items(items)
                    return it
        return None

    def cancel_schedule(self, item_id: str) -> bool:
        """Cancel a pending or due scheduled item."""
        with self._lock:
            items = self._load_items()
            for it in items:
                if it.id == item_id:
                    it.status = ScheduleStatus.CANCELLED
                    it.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save_items(items)
                    return True
        return False

    def clear_completed(self) -> int:
        """Remove all PUBLISHED and CANCELLED items from the queue file."""
        with self._lock:
            items = self._load_items()
            initial_count = len(items)
            remaining = [it for it in items if it.status not in (ScheduleStatus.PUBLISHED, ScheduleStatus.CANCELLED)]
            self._save_items(remaining)
            return initial_count - len(remaining)
