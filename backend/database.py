"""SQLite connection management, schema initialization, migrations, and audit logging."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import get_db_path
from backend.db_schema import MIGRATIONS, SCHEMA_SQL


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def create_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with WAL mode and foreign keys enabled."""
    target = db_path or get_db_path()
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if target != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


@contextmanager
def get_db(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a transactional SQLite connection, committing on success."""
    conn = create_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Idempotently add missing columns when upgrading older SQLite databases."""
    table_cols: dict[str, set[str]] = {}
    for table, column, definition in MIGRATIONS:
        if table not in table_cols:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
            table_cols[table] = {str(r["name"]) for r in rows}
        if column not in table_cols[table]:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            table_cols[table].add(column)


def init_db(db_path: str | None = None) -> None:
    """Create all MedPulse AI database tables and indexes if absent."""
    with get_db(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        _migrate_schema(conn)


def record_audit_log(
    conn: sqlite3.Connection,
    *,
    event_type: str,
    entity_type: str,
    entity_id: int | None,
    user_id: int | None,
    user_name: str,
    user_role: str,
    facility_id: int | None,
    summary: str,
    details: dict[str, Any] | None = None,
) -> int:
    """Insert an immutable audit trail entry within the active transaction."""
    cursor = conn.execute(
        """
        INSERT INTO audit_logs (
            event_type, entity_type, entity_id, user_id, user_name,
            user_role, facility_id, summary, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_type, entity_type, entity_id, user_id, user_name,
            user_role, facility_id, summary, json.dumps(details or {}), utc_now_iso(),
        ),
    )
    return int(cursor.lastrowid)
