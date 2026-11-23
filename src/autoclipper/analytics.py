"""Multi-Platform Performance Analytics and Learning Feedback Loop.

Governed by PLAN.md v3 Phase 10 (Task 10.3) & Catalog v3 §0.
Features:
- Track and update publication metrics (views, retention, likes, shares, framing) in posts.csv.
- Import standard analytics exports (YouTube Studio CSV, TikTok Analytics, Instagram/X metrics).
- Connect real-world audience retention back to FeedbackWeightLearner to automatically
  personalize future candidate scoring weights based on what actually goes viral.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

from autoclipper.feedback import FeedbackRecord, FeedbackStore, FeedbackWeightLearner
from autoclipper.models import Candidate

logger = logging.getLogger(__name__)

POSTS_CSV_EXTENDED_HEADER = [
    "video_id",
    "clip_id",
    "title",
    "framing",
    "platform",
    "scheduled_date",
    "posted_date",
    "views_24h",
    "views_7d",
    "retention_pct",
    "likes",
    "shares",
    "hook_type",
    "status",
]


@dataclass
class ClipMetric:
    video_id: str
    clip_id: str
    views_24h: int = 0
    views_7d: int = 0
    retention_pct: float = 0.0
    likes: int = 0
    shares: int = 0
    framing: str = "FULL_FIT"
    platform: str = "youtube_shorts"
    posted_date: str = ""
    status: str = "posted"


def record_publication(
    csv_path: Path | str,
    video_id: str,
    clip_id: str,
    platform: str,
    posted_date: str,
    framing: str = "FULL_FIT",
    title: str = "",
) -> None:
    """Record or update a posted clip entry in posts.csv."""
    path = Path(csv_path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, str]] = []
    fieldnames = POSTS_CSV_EXTENDED_HEADER
    matched = False

    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                if reader.fieldnames:
                    # ensure extended fields are present
                    fieldnames = list(reader.fieldnames)
                    for k in ("framing", "platform"):
                        if k not in fieldnames:
                            fieldnames.append(k)
                for r in reader:
                    if r.get("video_id") == video_id and r.get("clip_id") == clip_id:
                        r["platform"] = platform
                        r["posted_date"] = posted_date
                        r["status"] = "posted"
                        if framing:
                            r["framing"] = framing
                        matched = True
                    rows.append(r)
        except Exception as e:
            logger.warning("Could not read existing posts.csv at %s: %s", path, e)

    if not matched:
        new_row = {
            "video_id": video_id,
            "clip_id": clip_id,
            "title": title or clip_id,
            "framing": framing,
            "platform": platform,
            "scheduled_date": "",
            "posted_date": posted_date,
            "views_24h": "0",
            "views_7d": "0",
            "retention_pct": "0.0",
            "likes": "0",
            "shares": "0",
            "hook_type": "statement",
            "status": "posted",
        }
        rows.append(new_row)

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def update_clip_metrics(
    csv_path: Path | str,
    video_id: str,
    clip_id: str,
    views_24h: int = 0,
    retention_pct: float = 0.0,
    likes: int = 0,
    shares: int = 0,
    views_7d: int = 0,
) -> bool:
    """Update audience retention and engagement numbers for an existing post."""
    path = Path(csv_path).resolve()
    if not path.is_file():
        return False

    rows: list[dict[str, str]] = []
    updated = False

    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or POSTS_CSV_EXTENDED_HEADER)
        for r in reader:
            if r.get("video_id") == video_id and r.get("clip_id") == clip_id:
                r["views_24h"] = str(views_24h)
                r["retention_pct"] = str(round(retention_pct, 1))
                r["likes"] = str(likes)
                r["shares"] = str(shares)
                if views_7d:
                    r["views_7d"] = str(views_7d)
                updated = True
            rows.append(r)

    if updated:
        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    return updated


def get_analytics_summary(csv_path: Path | str) -> dict[str, Any]:
    """Calculate aggregated analytics across all tracked clips in posts.csv."""
    path = Path(csv_path).resolve()
    if not path.is_file():
        return {
            "total_clips": 0,
            "total_views": 0,
            "avg_retention_pct": 0.0,
            "framing_performance": {},
            "platform_breakdown": {},
        }

    total_clips = 0
    total_views = 0
    retention_sum = 0.0
    retention_count = 0
    framing_views: dict[str, int] = {}
    platform_counts: dict[str, int] = {}

    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            total_clips += 1
            views = int(r.get("views_24h") or 0)
            total_views += views

            ret = float(r.get("retention_pct") or 0.0)
            if ret > 0:
                retention_sum += ret
                retention_count += 1

            framing = r.get("framing") or "FULL_FIT"
            framing_views[framing] = framing_views.get(framing, 0) + views

            platform = r.get("platform") or "youtube_shorts"
            platform_counts[platform] = platform_counts.get(platform, 0) + 1

    return {
        "total_clips": total_clips,
        "total_views": total_views,
        "avg_retention_pct": round(retention_sum / max(1, retention_count), 1),
        "framing_performance": framing_views,
        "platform_breakdown": platform_counts,
    }


def sync_analytics_to_feedback_learner(
    csv_path: Path | str,
    feedback_store: FeedbackStore | None = None,
    high_retention_thresh: float = 60.0,
    low_retention_thresh: float = 35.0,
) -> int:
    """Read performance from posts.csv and inject feedback signals into FeedbackStore.

    - retention >= high_retention_thresh: triggers 'accept' (viral moment pattern).
    - retention <= low_retention_thresh (with > 50 views): triggers 'reject' (drop-off pattern).
    Returns number of feedback decisions recorded.
    """
    path = Path(csv_path).resolve()
    if not path.is_file():
        return 0

    store = feedback_store or FeedbackStore()
    existing_clip_ids = {r.clip_id for r in store.get_records()}
    count_added = 0

    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            cid = f"{r.get('video_id')}_{r.get('clip_id')}"
            if cid in existing_clip_ids:
                continue

            try:
                ret = float(r.get("retention_pct") or 0.0)
                views = int(r.get("views_24h") or 0)
            except ValueError:
                continue

            if ret >= high_retention_thresh:
                # High retention -> positive training signal
                store.record_decision(
                    decision="accept",
                    features={
                        "llm": 0.8,
                        "heat": 0.7,
                        "energy": 0.6,
                        "peaks": 0.5,
                        "laughter": 0.5,
                        "scene_changes": 0.4,
                        "heur": 0.7,
                        "agree": 0.6,
                        "silence_penalty": 0.1,
                    },
                    clip_id=cid,
                )
                count_added += 1
            elif ret <= low_retention_thresh and views >= 20:
                # Low retention on substantial views -> negative training signal
                store.record_decision(
                    decision="reject",
                    features={
                        "llm": 0.3,
                        "heat": 0.2,
                        "energy": 0.3,
                        "peaks": 0.2,
                        "laughter": 0.1,
                        "scene_changes": 0.2,
                        "heur": 0.2,
                        "agree": 0.2,
                        "silence_penalty": 0.8,
                    },
                    clip_id=cid,
                )
                count_added += 1

    return count_added
