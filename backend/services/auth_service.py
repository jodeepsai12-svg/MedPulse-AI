"""Authentication, registration, demo-login, and user preference persistence."""

from __future__ import annotations

import json
import sqlite3

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.config import DEFAULT_USER_PREFERENCES
from backend.database import get_db, record_audit_log, utc_now_iso
from backend.schemas import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UpdatePreferencesRequest,
    UserPreferences,
    UserResponse,
)
from backend.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

bearer_scheme = HTTPBearer(auto_error=False)


def _parse_preferences(raw_json: str | None) -> UserPreferences:
    """Parse stored JSON preferences with safe defaults."""
    merged = dict(DEFAULT_USER_PREFERENCES)
    if raw_json:
        try:
            merged.update(json.loads(raw_json))
        except json.JSONDecodeError:
            pass
    return UserPreferences(**merged)


def _row_to_user_response(row: sqlite3.Row) -> UserResponse:
    """Convert a SQLite user join row into a UserResponse model."""
    return UserResponse(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        role=row["role"],
        facility_id=row["facility_id"],
        facility_name=row["facility_name"],
        facility_code=row["facility_code"],
        preferences=_parse_preferences(row["preferences_json"]),
        is_demo_user=bool(row["is_demo_user"]),
        created_at=row["created_at"],
    )


def fetch_user_by_id(conn: sqlite3.Connection, user_id: int) -> UserResponse | None:
    """Fetch a user profile and assigned facility metadata by primary key."""
    row = conn.execute(
        """
        SELECT u.*, f.name AS facility_name, f.code AS facility_code
        FROM users u
        LEFT JOIN facilities f ON u.facility_id = f.id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()
    return _row_to_user_response(row) if row else None


def _resolve_facility_id(conn: sqlite3.Connection, facility_id: int | None) -> int | None:
    """Validate requested facility_id or fall back to the first facility."""
    if facility_id is not None:
        if not conn.execute("SELECT id FROM facilities WHERE id = ?", (facility_id,)).fetchone():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected facility does not exist.",
            )
        return facility_id
    default_fac = conn.execute("SELECT id FROM facilities ORDER BY id LIMIT 1").fetchone()
    return int(default_fac["id"]) if default_fac else None


def register_user(payload: RegisterRequest) -> AuthResponse:
    """Create a new user with salted scrypt password hash and persist in SQLite."""
    email = payload.email.strip().lower()
    with get_db() as conn:
        if conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")
        facility_id = _resolve_facility_id(conn, payload.facility_id)
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, full_name, role, facility_id, preferences_json, is_demo_user, created_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (email, hash_password(payload.password), payload.full_name.strip(), payload.role, facility_id, json.dumps(DEFAULT_USER_PREFERENCES), utc_now_iso()),
        )
        uid = int(cur.lastrowid)
        record_audit_log(
            conn, event_type="USER_REGISTERED", entity_type="user", entity_id=uid,
            user_id=uid, user_name=payload.full_name.strip(), user_role=payload.role,
            facility_id=facility_id, summary=f"Registered new user {payload.full_name.strip()} ({payload.role})",
            details={"email": email},
        )
        user = fetch_user_by_id(conn, uid)
        assert user is not None
    return AuthResponse(access_token=create_access_token(user.id, user.email, user.role), user=user)


def authenticate_user(payload: LoginRequest) -> AuthResponse:
    """Verify credentials against SQLite password hash and return JWT."""
    normalized_email = payload.email.strip().lower()
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, password_hash FROM users WHERE LOWER(email) = ?",
            (normalized_email,),
        ).fetchone()
        if not row or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )
        user = fetch_user_by_id(conn, int(row["id"]))
        assert user is not None
    return AuthResponse(
        access_token=create_access_token(user.id, user.email, user.role),
        user=user,
    )


def demo_login(email: str | None = None) -> AuthResponse:
    """Authenticate immediately as the pre-seeded demo user or chosen account."""
    with get_db() as conn:
        if email:
            row = conn.execute(
                "SELECT id FROM users WHERE LOWER(email) = ?", (email.strip().lower(),)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM users WHERE is_demo_user = 1 ORDER BY id LIMIT 1"
            ).fetchone() or conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No pre-seeded demo user found.",
            )
        user = fetch_user_by_id(conn, int(row["id"]))
        assert user is not None
    return AuthResponse(
        access_token=create_access_token(user.id, user.email, user.role),
        user=user,
    )


def update_user_preferences(user_id: int, updates: UpdatePreferencesRequest) -> UserResponse:
    """Persist user preferences JSON in SQLite."""
    with get_db() as conn:
        row = conn.execute("SELECT preferences_json FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found.")
        current = _parse_preferences(row["preferences_json"]).model_dump()
        current.update(updates.model_dump(exclude_unset=True))
        validated = UserPreferences(**current)
        if validated.warning_days <= validated.critical_days:
            validated.warning_days = validated.critical_days + 1
        conn.execute(
            "UPDATE users SET preferences_json = ? WHERE id = ?",
            (validated.model_dump_json(), user_id),
        )
        updated = fetch_user_by_id(conn, user_id)
        assert updated is not None
        return updated


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> UserResponse:
    """FastAPI dependency enforcing valid bearer token backed by SQLite."""
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in or use One-Click Demo Login.",
        )
    payload = decode_access_token(credentials.credentials)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token.",
        )
    try:
        user_id = int(payload["sub"])
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token subject.",
        ) from exc
    with get_db() as conn:
        user = fetch_user_by_id(conn, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account no longer exists.",
        )
    return user
