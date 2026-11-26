"""Local Publisher Scheduler and Persistent SQLite Queue for AutoClipper (DB1, A1, A5)."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from autoclipper import db as db_mod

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
    account_id: str = ""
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
            account_id=data.get("account_id", ""),
            status=status,
            title=data.get("title", ""),
            caption=data.get("caption", ""),
            hashtags=data.get("hashtags", []),
            created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
            updated_at=data.get("updated_at", datetime.now(timezone.utc).isoformat()),
            published_at=data.get("published_at"),
            error=data.get("error"),
        )


def _row_to_item(row: sqlite3.Row) -> ScheduledItem:
    raw_status = str(row["status"])
    status = ScheduleStatus(raw_status) if raw_status in [s.value for s in ScheduleStatus] else ScheduleStatus.PENDING
    return ScheduledItem(
        id=str(row["id"]),
        video_id=str(row["video_id"]),
        clip_idx=int(row["clip_idx"]),
        clip_path=str(row["clip_path"]),
        platforms=json.loads(row["platforms_json"] or "[]"),
        scheduled_time=str(row["scheduled_time"]),
        account_id=str(row["account_id"] or ""),
        status=status,
        title=str(row["title"] or ""),
        caption=str(row["caption"] or ""),
        hashtags=json.loads(row["hashtags_json"] or "[]"),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        published_at=row["published_at"],
        error=row["error"],
    )


class SchedulerQueue:
    """Thread-safe persistent scheduler queue backed by SQLite scheduled_posts table."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        legacy_json: Path | None = None
        if storage_path is None:
            self.db_path = db_mod.default_db_path()
            legacy_json = self.db_path.parent / "schedules.json"
        else:
            p = Path(storage_path).resolve()
            if p.suffix.lower() == ".json":
                legacy_json = p
                self.db_path = p.with_suffix(".db")
            else:
                self.db_path = p

        self._lock = threading.Lock()
        self._conn = db_mod.get_connection(self.db_path)
        if legacy_json is not None and legacy_json.is_file():
            self._migrate_legacy_json(legacy_json)

    def _migrate_legacy_json(self, json_path: Path) -> None:
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                with self._conn:
                    for entry in data:
                        if not isinstance(entry, dict) or "id" not in entry:
                            continue
                        it = ScheduledItem.from_dict(entry)
                        self._conn.execute(
                            """
                            INSERT OR IGNORE INTO scheduled_posts
                                (id, video_id, clip_idx, clip_path, account_id, platforms_json,
                                 scheduled_time, status, title, caption, hashtags_json,
                                 created_at, updated_at, published_at, error)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                it.id,
                                it.video_id,
                                it.clip_idx,
                                it.clip_path,
                                it.account_id,
                                json.dumps(it.platforms),
                                it.scheduled_time,
                                it.status.value,
                                it.title,
                                it.caption,
                                json.dumps(it.hashtags),
                                it.created_at,
                                it.updated_at,
                                it.published_at,
                                it.error,
                            ),
                        )
            json_path.rename(json_path.with_name(f"{json_path.name}.migrated"))
        except Exception as exc:
            logger.warning("Failed to migrate legacy schedules.json: %s", exc)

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
        account_id: str = "",
    ) -> ScheduledItem:
        """Add a clip publication to the SQLite schedule."""
        if isinstance(scheduled_time, datetime):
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
            account_id=account_id,
            status=ScheduleStatus.PENDING,
            title=title,
            caption=caption,
            hashtags=hashtags or [],
        )

        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO scheduled_posts
                        (id, video_id, clip_idx, clip_path, account_id, platforms_json,
                         scheduled_time, status, title, caption, hashtags_json,
                         created_at, updated_at, published_at, error)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.id,
                        item.video_id,
                        item.clip_idx,
                        item.clip_path,
                        item.account_id,
                        json.dumps(item.platforms),
                        item.scheduled_time,
                        item.status.value,
                        item.title,
                        item.caption,
                        json.dumps(item.hashtags),
                        item.created_at,
                        item.updated_at,
                        item.published_at,
                        item.error,
                    ),
                )

        logger.info("Scheduled clip %s (#%d) for %s on %s", video_id, clip_idx, time_iso, platforms)
        return item

    def list_schedules(
        self,
        status: ScheduleStatus | str | None = None,
        platform: str | None = None,
    ) -> list[ScheduledItem]:
        """List scheduled items with optional status and platform filters."""
        with self._lock:
            if status is not None:
                target_status = status.value if isinstance(status, ScheduleStatus) else str(status)
                rows = self._conn.execute(
                    "SELECT * FROM scheduled_posts WHERE status = ? ORDER BY scheduled_time ASC",
                    (target_status,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM scheduled_posts ORDER BY scheduled_time ASC"
                ).fetchall()

        items = [_row_to_item(r) for r in rows]
        if platform is not None:
            target_plat = platform.lower().strip()
            items = [it for it in items if target_plat in [p.lower() for p in it.platforms]]
        return items

    @staticmethod
    def _parse_utc(ts: str) -> datetime:
        raw = ts.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def get_due_items(self, current_time: datetime | None = None) -> list[ScheduledItem]:
        """Return all items whose scheduled_time has passed and are still PENDING."""
        now = current_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        else:
            now = now.astimezone(timezone.utc)
        now_iso = now.isoformat()

        with self._lock:
            with self._conn:
                rows = self._conn.execute(
                    "SELECT * FROM scheduled_posts WHERE status = ? ORDER BY scheduled_time ASC",
                    (ScheduleStatus.PENDING.value,),
                ).fetchall()
                due: list[ScheduledItem] = []
                for r in rows:
                    try:
                        sched_dt = self._parse_utc(str(r["scheduled_time"]))
                    except ValueError:
                        continue
                    if sched_dt <= now:
                        it = _row_to_item(r)
                        it.status = ScheduleStatus.DUE
                        it.updated_at = now_iso
                        self._conn.execute(
                            "UPDATE scheduled_posts SET status = ?, updated_at = ? WHERE id = ?",
                            (ScheduleStatus.DUE.value, now_iso, it.id),
                        )
                        due.append(it)
        return due

    def mark_published(self, item_id: str) -> ScheduledItem | None:
        """Mark a scheduled item as published."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "UPDATE scheduled_posts SET status = ?, published_at = ?, updated_at = ? WHERE id = ?",
                    (ScheduleStatus.PUBLISHED.value, now_iso, now_iso, item_id),
                )
            row = self._conn.execute("SELECT * FROM scheduled_posts WHERE id = ?", (item_id,)).fetchone()
            return _row_to_item(row) if row else None

    def mark_failed(self, item_id: str, error_msg: str) -> ScheduledItem | None:
        """Mark a scheduled item as failed with an error message."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "UPDATE scheduled_posts SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                    (ScheduleStatus.FAILED.value, error_msg, now_iso, item_id),
                )
            row = self._conn.execute("SELECT * FROM scheduled_posts WHERE id = ?", (item_id,)).fetchone()
            return _row_to_item(row) if row else None

    def cancel_schedule(self, item_id: str) -> bool:
        """Cancel a pending or due scheduled item."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE scheduled_posts SET status = ?, updated_at = ? WHERE id = ?",
                    (ScheduleStatus.CANCELLED.value, now_iso, item_id),
                )
                return cur.rowcount > 0

    def cancel_by_account(self, account_id: str) -> int:
        """Cancel all PENDING or DUE scheduled posts for a disconnected account (A5)."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    """
                    UPDATE scheduled_posts
                    SET status = ?, updated_at = ?
                    WHERE account_id = ? AND status IN (?, ?)
                    """,
                    (
                        ScheduleStatus.CANCELLED.value,
                        now_iso,
                        account_id,
                        ScheduleStatus.PENDING.value,
                        ScheduleStatus.DUE.value,
                    ),
                )
                return int(cur.rowcount)

    def cancel_all_active(self) -> int:
        """Cancel all PENDING or DUE scheduled posts across all accounts (OP2 panic lockdown)."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    """
                    UPDATE scheduled_posts
                    SET status = ?, updated_at = ?
                    WHERE status IN (?, ?)
                    """,
                    (
                        ScheduleStatus.CANCELLED.value,
                        now_iso,
                        ScheduleStatus.PENDING.value,
                        ScheduleStatus.DUE.value,
                    ),
                )
                return int(cur.rowcount)

    def clear_completed(self) -> int:
        """Remove all PUBLISHED and CANCELLED items from the SQLite queue."""
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "DELETE FROM scheduled_posts WHERE status IN (?, ?)",
                    (ScheduleStatus.PUBLISHED.value, ScheduleStatus.CANCELLED.value),
                )
                return int(cur.rowcount)
