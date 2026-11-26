"""SQLite-backed Job Queue, Content-Hash Cache, and Resume Engine.

Implements PLAN.md §4.4 and §7 Task 4.2:
- Tables: jobs, stages, artifacts, clips, presets_used
- Stage content-addressed hashing and skip-if-cached logic
- Interruption recovery (crash / SIGKILL recovery)
- Queue with configurable concurrency (default 1 for GPU operations)
"""

import hashlib
import json
import logging
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)


def get_default_db_path(work_dir: Path | str | None = None) -> Path:
    """Resolve default SQLite database path."""
    if work_dir is not None:
        p = Path(work_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p / "jobs.db"
    base = Path("work")
    base.mkdir(parents=True, exist_ok=True)
    return base / "jobs.db"


def init_db(db_path: Path | str) -> sqlite3.Connection:
    """Initialize database tables with WAL mode and busy timeouts."""
    from autoclipper import db as db_mod

    path = Path(db_path)
    conn = db_mod.get_connection(path)
    with conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                source TEXT NOT NULL,
                video_id TEXT,
                preset_name TEXT,
                config_json TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                error_msg TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS stages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                stage_name TEXT NOT NULL,
                status TEXT NOT NULL,
                input_hash TEXT,
                output_hash TEXT,
                started_at REAL,
                completed_at REAL,
                duration REAL,
                error_msg TEXT,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS artifacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                stage_name TEXT NOT NULL,
                artifact_type TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_size INTEGER,
                content_hash TEXT,
                created_at REAL NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS clips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                clip_index INTEGER NOT NULL,
                title TEXT,
                start_time REAL NOT NULL,
                end_time REAL NOT NULL,
                duration REAL NOT NULL,
                score REAL,
                file_path TEXT NOT NULL,
                metadata_json TEXT,
                created_at REAL NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS presets_used (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                preset_name TEXT NOT NULL,
                preset_json TEXT NOT NULL,
                applied_at REAL NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            )
        """)

        # Indexes for fast querying
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_stages_job_id ON stages(job_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_stages_input_hash ON stages(stage_name, input_hash);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_job_id ON artifacts(job_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_clips_job_id ON clips(job_id);")

    return conn


def compute_stage_input_hash(stage_name: str, inputs: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash for stage inputs."""
    payload = {
        "stage": stage_name,
        "inputs": inputs,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class JobQueue:
    """Thread-safe SQLite-backed job queue and cache manager."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        concurrency: int = 1,
        max_queued_jobs: int = 20,
    ):
        self.db_path = Path(db_path) if db_path else get_default_db_path()
        self.concurrency = max(1, min(2, concurrency))
        self.max_queued_jobs = max(1, max_queued_jobs)
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._worker_threads: list[threading.Thread] = []
        self._running = False
        self._worker_fn: Callable[[str, dict[str, Any]], None] | None = None

        # Initialize tables
        self._conn = init_db(self.db_path)
        self.recover_interrupted_jobs()

    def count_active_and_queued_jobs(self) -> int:
        """Return number of jobs currently in pending or running state."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM jobs WHERE status IN ('pending', 'running')"
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def is_saturated(self, max_queued_jobs: int | None = None) -> bool:
        """Return True when active + queued heavy jobs reach max_queued_jobs."""
        cap = max_queued_jobs if max_queued_jobs is not None else self.max_queued_jobs
        return self.count_active_and_queued_jobs() >= cap

    def get_completed_stages(self, job_id: str) -> set[str]:
        """Return stage names already marked done or skipped for job_id."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT stage_name FROM stages WHERE job_id = ? AND status IN ('done', 'skipped')",
                (job_id,),
            ).fetchall()
            return {str(r["stage_name"]) for r in rows}

    def requeue_interrupted_jobs(self) -> list[str]:
        """Re-enqueue interrupted jobs that have persisted config_json/job_flags so workers resume them."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, config_json FROM jobs WHERE status = 'interrupted' ORDER BY created_at ASC"
            ).fetchall()
            requeued: list[str] = []
            now = time.time()
            with self._conn:
                for row in rows:
                    if row["config_json"]:
                        self._conn.execute(
                            "UPDATE jobs SET status = 'pending', error_msg = NULL, updated_at = ? WHERE id = ?",
                            (now, row["id"]),
                        )
                        requeued.append(str(row["id"]))
            return requeued

    def get_connection(self) -> sqlite3.Connection:
        """Get or create hardened SQLite connection with Row factory."""
        from autoclipper import db as db_mod

        return db_mod.get_connection(self.db_path)

    def recover_interrupted_jobs(self) -> list[str]:
        """Detect jobs left in 'running' state after process crash and mark 'interrupted'."""
        with self._lock:
            with self._conn:
                cursor = self._conn.execute(
                    "SELECT id FROM jobs WHERE status = 'running'"
                )
                running_ids = [row["id"] for row in cursor.fetchall()]
                if running_ids:
                    now = time.time()
                    self._conn.executemany(
                        """
                        UPDATE jobs
                        SET status = 'interrupted',
                            updated_at = ?,
                            error_msg = 'Process was interrupted or terminated prematurely.'
                        WHERE id = ?
                        """,
                        [(now, jid) for jid in running_ids],
                    )
                    self._conn.executemany(
                        """
                        UPDATE stages
                        SET status = 'interrupted',
                            error_msg = 'Process interrupted mid-stage'
                        WHERE job_id = ? AND status = 'running'
                        """,
                        [(jid,) for jid in running_ids],
                    )
                    logger.warning("Recovered %d crashed/interrupted jobs: %s", len(running_ids), running_ids)
                return running_ids

    def enqueue(
        self,
        job_id: str,
        source: str,
        config: Any,
        video_id: str | None = None,
        preset_name: str | None = None,
        preset_data: dict[str, Any] | None = None,
    ) -> str:
        """Enqueue a new job with pending status."""
        now = time.time()
        cfg_json = json.dumps(asdict(config) if hasattr(config, "__dataclass_fields__") else config, default=str)

        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO jobs (id, status, source, video_id, preset_name, config_json, created_at, updated_at)
                    VALUES (?, 'pending', ?, ?, ?, ?, ?, ?)
                    """,
                    (job_id, source, video_id, preset_name, cfg_json, now, now),
                )
                if preset_name and preset_data:
                    self._conn.execute(
                        """
                        INSERT INTO presets_used (job_id, preset_name, preset_json, applied_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (job_id, preset_name, json.dumps(preset_data), now),
                    )
        logger.info("Enqueued job %s for source %s", job_id, source)
        self._wake_event.set()
        return job_id

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Retrieve job record by ID."""
        with self._lock:
            cursor = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
            row = cursor.fetchone()
            if not row:
                return None
            job = dict(row)

            # Attach stages
            st_cursor = self._conn.execute(
                "SELECT * FROM stages WHERE job_id = ? ORDER BY id ASC", (job_id,)
            )
            job["stages"] = [dict(s) for s in st_cursor.fetchall()]

            # Attach clips
            cl_cursor = self._conn.execute(
                "SELECT * FROM clips WHERE job_id = ? ORDER BY clip_index ASC", (job_id,)
            )
            job["clips"] = [dict(c) for c in cl_cursor.fetchall()]
            return job

    def list_jobs(self, limit: int = 50, status: str | None = None) -> list[dict[str, Any]]:
        """List jobs ordered by created_at descending."""
        with self._lock:
            if status:
                cursor = self._conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                )
            else:
                cursor = self._conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                )
            rows = cursor.fetchall()
            return [dict(r) for r in rows]

    def update_job_status(
        self,
        job_id: str,
        status: str,
        video_id: str | None = None,
        error_msg: str | None = None,
    ) -> None:
        """Update overall status of a job."""
        now = time.time()
        with self._lock:
            with self._conn:
                if video_id:
                    self._conn.execute(
                        """
                        UPDATE jobs
                        SET status = ?, video_id = ?, error_msg = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (status, video_id, error_msg, now, job_id),
                    )
                else:
                    self._conn.execute(
                        """
                        UPDATE jobs
                        SET status = ?, error_msg = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (status, error_msg, now, job_id),
                    )

    def is_stage_cached(
        self,
        stage_name: str,
        input_hash: str,
        required_artifacts: list[Path | str] | None = None,
    ) -> bool:
        """Check if stage was previously computed with identical inputs and artifacts exist."""
        with self._lock:
            cursor = self._conn.execute(
                """
                SELECT id, output_hash FROM stages
                WHERE stage_name = ? AND input_hash = ? AND status IN ('done', 'skipped')
                ORDER BY completed_at DESC LIMIT 1
                """,
                (stage_name, input_hash),
            )
            row = cursor.fetchone()
            if not row:
                return False

            if required_artifacts:
                for art in required_artifacts:
                    p = Path(art)
                    if not p.is_file() or p.stat().st_size == 0:
                        return False
            return True

    def record_stage_start(self, job_id: str, stage_name: str, input_hash: str) -> int:
        """Record the start of a pipeline stage."""
        now = time.time()
        with self._lock:
            with self._conn:
                cursor = self._conn.execute(
                    """
                    INSERT INTO stages (job_id, stage_name, status, input_hash, started_at)
                    VALUES (?, ?, 'running', ?, ?)
                    """,
                    (job_id, stage_name, input_hash, now),
                )
                return cursor.lastrowid

    def record_stage_complete(
        self,
        job_id: str,
        stage_name: str,
        output_hash: str = "",
        status: str = "done",
        duration: float | None = None,
    ) -> None:
        """Record completion or skipped status of a stage."""
        now = time.time()
        with self._lock:
            with self._conn:
                # Find the running stage entry
                cursor = self._conn.execute(
                    """
                    SELECT id, started_at FROM stages
                    WHERE job_id = ? AND stage_name = ? AND status = 'running'
                    ORDER BY id DESC LIMIT 1
                    """,
                    (job_id, stage_name),
                )
                row = cursor.fetchone()
                if row:
                    stage_id = row["id"]
                    dur = duration if duration is not None else (now - (row["started_at"] or now))
                    self._conn.execute(
                        """
                        UPDATE stages
                        SET status = ?, output_hash = ?, completed_at = ?, duration = ?
                        WHERE id = ?
                        """,
                        (status, output_hash, now, max(0.0, dur), stage_id),
                    )
                else:
                    self._conn.execute(
                        """
                        INSERT INTO stages (job_id, stage_name, status, output_hash, started_at, completed_at, duration)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (job_id, stage_name, status, output_hash, now, now, max(0.0, duration or 0.0)),
                    )

    def record_stage_error(self, job_id: str, stage_name: str, error_msg: str) -> None:
        """Record stage failure."""
        now = time.time()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE stages
                    SET status = 'error', error_msg = ?, completed_at = ?
                    WHERE job_id = ? AND stage_name = ? AND status = 'running'
                    """,
                    (error_msg, now, job_id, stage_name),
                )

    def record_artifact(
        self,
        job_id: str,
        stage_name: str,
        artifact_type: str,
        file_path: Path | str,
        content_hash: str = "",
    ) -> None:
        """Register a generated artifact in the database."""
        p = Path(file_path)
        size = p.stat().st_size if p.is_file() else None
        now = time.time()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO artifacts (job_id, stage_name, artifact_type, file_path, file_size, content_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (job_id, stage_name, artifact_type, str(p), size, content_hash, now),
                )

    def get_artifact_path(self, job_id: str, artifact_type: str) -> str | None:
        """Return the most recent persisted file_path for a job artifact."""
        with self._lock:
            row = self._conn.execute(
                "SELECT file_path FROM artifacts WHERE job_id = ? AND artifact_type = ? ORDER BY id DESC LIMIT 1",
                (job_id, artifact_type),
            ).fetchone()
            return str(row["file_path"]) if row and row["file_path"] else None

    def record_clip(
        self,
        job_id: str,
        clip_index: int,
        title: str,
        start_time: float,
        end_time: float,
        file_path: Path | str,
        score: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Register a rendered clip in the database."""
        now = time.time()
        meta_json = json.dumps(metadata or {}, default=str)
        dur = max(0.0, end_time - start_time)
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO clips (job_id, clip_index, title, start_time, end_time, duration, score, file_path, metadata_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (job_id, clip_index, title, start_time, end_time, dur, score, str(file_path), meta_json, now),
                )

    def resume_job(self, job_id: str) -> bool:
        """Resume an interrupted or failed job by setting it back to 'pending'."""
        with self._lock:
            cursor = self._conn.execute(
                "SELECT id, status FROM jobs WHERE id = ?", (job_id,)
            )
            row = cursor.fetchone()
            if not row or row["status"] not in ("interrupted", "error"):
                return False
            now = time.time()
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'pending', error_msg = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (now, job_id),
                )
            logger.info("Resumed job %s (status reset to pending)", job_id)
            self._wake_event.set()
            return True

    def get_next_pending_job(self) -> dict[str, Any] | None:
        """Fetch the oldest pending job from queue."""
        with self._lock:
            cursor = self._conn.execute(
                "SELECT * FROM jobs WHERE status = 'pending' ORDER BY created_at ASC LIMIT 1"
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def start_worker(self, worker_fn: Callable[[str, dict[str, Any]], None]) -> None:
        """Start worker thread to process jobs sequentially."""
        self._worker_fn = worker_fn
        self._running = True
        for i in range(self.concurrency):
            t = threading.Thread(
                target=self._worker_loop,
                name=f"JobQueueWorker-{i}",
                daemon=True,
            )
            t.start()
            self._worker_threads.append(t)
        logger.info("Started %d queue worker thread(s)", self.concurrency)

    def stop_worker(self) -> None:
        """Signal queue workers to stop."""
        self._running = False
        self._wake_event.set()
        for t in self._worker_threads:
            if t.is_alive():
                t.join(timeout=2.0)
        self._worker_threads.clear()

    def _worker_loop(self) -> None:
        """Internal queue polling loop."""
        while self._running:
            job = self.get_next_pending_job()
            if not job:
                self._wake_event.wait(timeout=0.5)
                self._wake_event.clear()
                continue

            job_id = job["id"]
            self.update_job_status(job_id, "running")
            try:
                if self._worker_fn:
                    self._worker_fn(job_id, job)
            except Exception as exc:
                logger.exception("Job %s execution failed: %s", job_id, exc)
                self.update_job_status(job_id, "error", error_msg=str(exc))
