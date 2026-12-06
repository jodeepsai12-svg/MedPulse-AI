"""SQLite connection management, schema initialization, migrations, and audit logging."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.config import get_db_path
from backend.db_schema import MIGRATIONS, SCHEMA_SQL


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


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


_FETCH_BY_ID_SQL: dict[str, str] = {
    "facilities": "SELECT * FROM facilities WHERE id = ?",
    "medicines": "SELECT * FROM medicines WHERE id = ?",
    "batches": "SELECT * FROM batches WHERE id = ?",
    "transfers": "SELECT * FROM transfers WHERE id = ?",
    "facility_routes": "SELECT * FROM facility_routes WHERE id = ?",
    "outbreak_surges": "SELECT * FROM outbreak_surges WHERE id = ?",
    "procurement_orders": "SELECT * FROM procurement_orders WHERE id = ?",
}


def fetch_or_404(
    conn: sqlite3.Connection,
    table: str,
    row_id: int,
    label: str,
) -> sqlite3.Row:
    """Fetch a row by primary key from an allowlisted table or raise HTTP 404."""
    from fastapi import HTTPException

    sql = _FETCH_BY_ID_SQL.get(table)
    if sql is None:
        raise ValueError(f"Unsupported lookup table: {table}")
    row = conn.execute(sql, (row_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"{label} not found.")
    return row


def fetch_facility_and_medicine(
    conn: sqlite3.Connection,
    facility_id: int,
    medicine_id: int,
) -> tuple[sqlite3.Row, sqlite3.Row]:
    """Fetch both facility and medicine rows or raise HTTP 404."""
    return (
        fetch_or_404(conn, "facilities", facility_id, "Facility"),
        fetch_or_404(conn, "medicines", medicine_id, "Medicine"),
    )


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
            event_type,
            entity_type,
            entity_id,
            user_id,
            user_name,
            user_role,
            facility_id,
            summary,
            json.dumps(details or {}),
            utc_now_iso(),
        ),
    )
    return int(cursor.lastrowid)
