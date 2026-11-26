"""Central hardened SQLite connector, core-dump suppression, and hash-chained audit log (DB1-DB3, A6, A8, PV1, OP2)."""
from __future__ import annotations

import csv
import hashlib
import hmac
import logging
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

from autoclipper.security.paths import ensure_user_only_dir

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64
_DB_LOCK = threading.Lock()


def default_db_path() -> Path:
    """Return canonical hardened SQLite database path under data/."""
    base = ensure_user_only_dir(Path(__file__).resolve().parent.parent.parent / "data")
    return base / "autoclipper.db"


def suppress_core_dumps() -> None:
    """Suppress OS core dumps and crash error dialogs at startup (DB2)."""
    if sys.platform == "win32":
        try:
            import ctypes

            # SEM_FAILCRITICALERRORS (0x0001) | SEM_NOGPFAULTERRORBOX (0x0002) | SEM_NOOPENFILEERRORBOX (0x0004)
            ctypes.windll.kernel32.SetErrorMode(0x0007)
        except Exception as exc:
            logger.debug("Windows SetErrorMode failed: %s", exc)
    else:
        try:
            import resource

            if hasattr(resource, "RLIMIT_CORE"):
                resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except Exception as exc:
            logger.debug("RLIMIT_CORE suppression failed: %s", exc)


def get_connection(path: Path | str | None = None) -> sqlite3.Connection:
    """Open a hardened SQLite connection with mandatory security PRAGMAs (DB1)."""
    if path is None:
        db_target = str(default_db_path())
    elif str(path) == ":memory:":
        db_target = ":memory:"
    else:
        p = Path(path).resolve()
        ensure_user_only_dir(p.parent)
        db_target = str(p)

    conn = sqlite3.connect(db_target, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA trusted_schema = OFF;")
    conn.execute("PRAGMA secure_delete = ON;")
    ensure_schema(conn)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Ensure core Phase 4 tables exist in the given SQLite connection."""
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduled_posts (
                id TEXT PRIMARY KEY,
                video_id TEXT NOT NULL,
                clip_idx INTEGER NOT NULL,
                clip_path TEXT NOT NULL,
                account_id TEXT NOT NULL DEFAULT '',
                platforms_json TEXT NOT NULL,
                scheduled_time TEXT NOT NULL,
                status TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                caption TEXT NOT NULL DEFAULT '',
                hashtags_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                published_at TEXT,
                error TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prev_sha256 TEXT NOT NULL,
                event_type TEXT NOT NULL,
                account_id TEXT NOT NULL,
                job_id TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                timestamp REAL NOT NULL,
                row_sha256 TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS publish_idempotency (
                idempotency_key TEXT PRIMARY KEY,
                job_id TEXT NOT NULL,
                account_id TEXT NOT NULL,
                platform TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                remote_id TEXT,
                created_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_consents (
                consent_type TEXT PRIMARY KEY,
                granted INTEGER NOT NULL,
                granted_at REAL NOT NULL,
                details TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS account_publish_state (
                account_id TEXT NOT NULL,
                platform TEXT NOT NULL,
                first_publish_confirmed INTEGER NOT NULL DEFAULT 0,
                expected_platform_id TEXT,
                updated_at REAL NOT NULL,
                PRIMARY KEY (account_id, platform)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runtime_flags (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS publish_daily_quota (
                platform TEXT NOT NULL,
                account_id TEXT NOT NULL,
                day_utc TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL,
                PRIMARY KEY (platform, account_id, day_utc)
            )
            """
        )


def _compute_row_sha256(
    prev_sha256: str,
    event_type: str,
    account_id: str,
    job_id: str,
    content_hash: str,
    timestamp: float,
) -> str:
    payload = f"{prev_sha256}|{event_type}|{account_id}|{job_id}|{content_hash}|{timestamp:.6f}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def append_audit_event(
    conn: sqlite3.Connection,
    *,
    event_type: str,
    account_id: str,
    job_id: str,
    content_hash: str,
    timestamp: float | None = None,
) -> str:
    """Append a hash-chained row to audit_log and return its row_sha256 (DB3)."""
    ts = float(timestamp if timestamp is not None else time.time())
    with _DB_LOCK:
        with conn:
            row = conn.execute(
                "SELECT row_sha256 FROM audit_log ORDER BY id DESC LIMIT 1"
            ).fetchone()
            prev_hash = str(row["row_sha256"]) if row else GENESIS_HASH
            row_hash = _compute_row_sha256(
                prev_hash, event_type, account_id, job_id, content_hash, ts
            )
            conn.execute(
                """
                INSERT INTO audit_log
                    (prev_sha256, event_type, account_id, job_id, content_hash, timestamp, row_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (prev_hash, event_type, account_id, job_id, content_hash, ts, row_hash),
            )
    return row_hash


def verify_audit_chain(conn: sqlite3.Connection) -> bool:
    """Verify full hash-chain integrity of audit_log (DB3)."""
    rows = conn.execute(
        "SELECT id, prev_sha256, event_type, account_id, job_id, content_hash, timestamp, row_sha256 "
        "FROM audit_log ORDER BY id ASC"
    ).fetchall()
    expected_prev = GENESIS_HASH
    for r in rows:
        if not hmac.compare_digest(str(r["prev_sha256"]), expected_prev):
            return False
        recomputed = _compute_row_sha256(
            str(r["prev_sha256"]),
            str(r["event_type"]),
            str(r["account_id"]),
            str(r["job_id"]),
            str(r["content_hash"]),
            float(r["timestamp"]),
        )
        if not hmac.compare_digest(str(r["row_sha256"]), recomputed):
            return False
        expected_prev = str(r["row_sha256"])
    return True


def migrate_legacy_posts_csv(conn: sqlite3.Connection, csv_path: Path) -> int:
    """Import legacy posts.csv rows into hash-chained audit_log and archive the CSV (DB3)."""
    if not csv_path.is_file():
        return 0
    count = 0
    try:
        with open(csv_path, "r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if not row:
                    continue
                ts_val = time.time()
                try:
                    ts_val = float(row[0])
                except (ValueError, IndexError):
                    pass
                vid = row[1] if len(row) > 1 else ""
                idx = row[2] if len(row) > 2 else ""
                plat = row[3] if len(row) > 3 else "legacy"
                append_audit_event(
                    conn,
                    event_type=f"legacy_post:{plat}",
                    account_id="legacy",
                    job_id=f"{vid}:{idx}",
                    content_hash=hashlib.sha256(",".join(row).encode("utf-8")).hexdigest(),
                    timestamp=ts_val,
                )
                count += 1
        archived = csv_path.with_name(f"{csv_path.name}.migrated")
        os.replace(csv_path, archived)
        logger.info("Migrated %d legacy posts.csv rows to audit_log and archived to %s", count, archived)
    except Exception as exc:
        logger.warning("Failed migrating legacy posts.csv: %s", exc)
    return count


def compute_idempotency_key(job_id: str, account_id: str, content_hash: str) -> str:
    """Compute canonical idempotency key sha256(job_id + account_id + content_hash) (A6)."""
    raw = f"{job_id}:{account_id}:{content_hash}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def reserve_idempotency_key(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    account_id: str,
    platform: str,
    content_hash: str,
) -> tuple[bool, str]:
    """Reserve a publish idempotency key; returns (True, key) if new, (False, key) if duplicate (A6)."""
    key = compute_idempotency_key(job_id, account_id, content_hash)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO publish_idempotency
                    (idempotency_key, job_id, account_id, platform, content_hash, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'in_progress', ?)
                """,
                (key, job_id, account_id, platform, content_hash, time.time()),
            )
        return True, key
    except sqlite3.IntegrityError:
        return False, key


def update_idempotency_status(
    conn: sqlite3.Connection,
    idempotency_key: str,
    *,
    status: str,
    remote_id: str | None = None,
) -> None:
    """Update status/remote_id of an existing idempotency record."""
    with conn:
        conn.execute(
            "UPDATE publish_idempotency SET status = ?, remote_id = ? WHERE idempotency_key = ?",
            (status, remote_id, idempotency_key),
        )


def delete_idempotency_key(conn: sqlite3.Connection, idempotency_key: str) -> None:
    """Remove an idempotency reservation (e.g. if dry_run or validation failed before send)."""
    with conn:
        conn.execute(
            "DELETE FROM publish_idempotency WHERE idempotency_key = ?",
            (idempotency_key,),
        )


def is_first_publish_confirmed(conn: sqlite3.Connection, *, account_id: str, platform: str) -> bool:
    """Check whether first-publish confirmation has been completed for (account_id, platform) (A8)."""
    row = conn.execute(
        "SELECT first_publish_confirmed FROM account_publish_state WHERE account_id = ? AND platform = ?",
        (account_id, platform),
    ).fetchone()
    return bool(row and row["first_publish_confirmed"])


def mark_first_publish_confirmed(conn: sqlite3.Connection, *, account_id: str, platform: str) -> None:
    """Persist first-publish confirmation for (account_id, platform) (A8)."""
    with conn:
        conn.execute(
            """
            INSERT INTO account_publish_state (account_id, platform, first_publish_confirmed, updated_at)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(account_id, platform) DO UPDATE SET
                first_publish_confirmed = 1,
                updated_at = excluded.updated_at
            """,
            (account_id, platform, time.time()),
        )


def has_biometric_consent(conn: sqlite3.Connection, consent_type: str = "biometric") -> bool:
    """Return True iff explicit biometric consent is currently granted (PV1)."""
    row = conn.execute(
        "SELECT granted FROM user_consents WHERE consent_type = ?",
        (consent_type,),
    ).fetchone()
    return bool(row and int(row["granted"]) == 1)


def set_biometric_consent(
    conn: sqlite3.Connection,
    granted: bool,
    *,
    consent_type: str = "biometric",
    details: str = "",
) -> None:
    """Persist biometric consent state in user_consents (PV1)."""
    with conn:
        conn.execute(
            """
            INSERT INTO user_consents (consent_type, granted, granted_at, details)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(consent_type) DO UPDATE SET
                granted = excluded.granted,
                granted_at = excluded.granted_at,
                details = excluded.details
            """,
            (consent_type, 1 if granted else 0, time.time(), details),
        )


def is_publish_queue_paused(conn: sqlite3.Connection) -> bool:
    """Return True if emergency panic mode paused the publish queue (OP2)."""
    row = conn.execute(
        "SELECT value FROM runtime_flags WHERE key = 'publish_queue_paused'"
    ).fetchone()
    return bool(row and row["value"] == "1")


def set_publish_queue_paused(conn: sqlite3.Connection, paused: bool) -> None:
    """Set or clear the publish_queue_paused runtime flag (OP2)."""
    with conn:
        conn.execute(
            """
            INSERT INTO runtime_flags (key, value, updated_at)
            VALUES ('publish_queue_paused', ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            ("1" if paused else "0", time.time()),
        )
