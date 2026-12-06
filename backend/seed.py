"""Idempotent database seeding functions for MedPulse AI."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from backend.config import DEFAULT_USER_PREFERENCES
from backend.database import get_db, init_db, record_audit_log, utc_now_iso
from backend.security import hash_password
from backend.seed_data import (
    ADMISSIONS_SEED,
    DEMO_PASSWORD,
    FACILITIES_SEED,
    INVENTORY_PLAN,
    MEDICINES_SEED,
    ROUTES_SEED,
    SUBSTITUTES_SEED,
    SURGES_SEED,
    USERS_SEED,
)


def _insert_facilities(conn: sqlite3.Connection) -> dict[str, int]:
    """Insert seeded Bengaluru facilities and return code-to-id map."""
    facility_ids: dict[str, int] = {}
    for fac in FACILITIES_SEED:
        cur = conn.execute(
            """
            INSERT INTO facilities (
                code, name, location, facility_type,
                lead_staff_name, lead_staff_role, latitude, longitude
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fac["code"], fac["name"], fac["location"], fac["facility_type"],
                fac["lead_staff_name"], fac["lead_staff_role"], fac["latitude"], fac["longitude"],
            ),
        )
        facility_ids[fac["code"]] = int(cur.lastrowid)
    return facility_ids


def _insert_users(conn: sqlite3.Connection, facility_ids: dict[str, int], now: str) -> int | None:
    """Insert pre-seeded staff accounts with salted scrypt password hashes."""
    demo_hash = hash_password(DEMO_PASSWORD)
    demo_user_id: int | None = None
    for user in USERS_SEED:
        cur = conn.execute(
            """
            INSERT INTO users (
                email, password_hash, full_name, role,
                facility_id, preferences_json, is_demo_user, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["email"], demo_hash, user["full_name"], user["role"],
                facility_ids[user["facility_code"]], json.dumps(DEFAULT_USER_PREFERENCES),
                user["is_demo_user"], now,
            ),
        )
        if user["is_demo_user"]:
            demo_user_id = int(cur.lastrowid)
    return demo_user_id


def _upsert_medicines(conn: sqlite3.Connection) -> dict[str, int]:
    """Insert or update all 13 medicines with VEN and cold-chain tags."""
    for med in MEDICINES_SEED:
        reserve = 4.0 if med["ven_class"] == "V" else 0.0
        if conn.execute("SELECT id FROM medicines WHERE code = ?", (med["code"],)).fetchone():
            conn.execute(
                "UPDATE medicines SET ven_class = ?, requires_cold_chain = ?, storage_temp_range = ?, crash_cart_reserve_units = CASE WHEN crash_cart_reserve_units = 0 THEN ? ELSE crash_cart_reserve_units END WHERE code = ?",
                (med["ven_class"], med["requires_cold_chain"], med["storage_temp_range"], reserve, med["code"]),
            )
            continue
        conn.execute(
            "INSERT INTO medicines (code, name, category, unit, unit_cost_inr, lead_time_days, safety_stock_days, target_cover_days, expiry_alert_days, ven_class, requires_cold_chain, storage_temp_range, crash_cart_reserve_units) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (med["code"], med["name"], med["category"], med["unit"], med["unit_cost_inr"], med["lead_time_days"], med["safety_stock_days"], med["target_cover_days"], med["expiry_alert_days"], med["ven_class"], med["requires_cold_chain"], med["storage_temp_range"], reserve),
        )
    return {r["name"]: int(r["id"]) for r in conn.execute("SELECT id, name FROM medicines").fetchall()}


def _seed_inventory_plan(conn: sqlite3.Connection, facility_ids: dict[str, int], med_ids: dict[str, int], today: date, now: str) -> None:
    """Seed facility consumption rates and initial FEFO batches idempotently."""
    for fac_code, med_name, daily_rate, batches in INVENTORY_PLAN:
        fac_id, med_id = facility_ids[fac_code], med_ids[med_name]
        if conn.execute("SELECT id FROM facility_consumption WHERE facility_id = ? AND medicine_id = ?", (fac_id, med_id)).fetchone():
            continue
        conn.execute("INSERT INTO facility_consumption (facility_id, medicine_id, daily_consumption_rate, updated_at) VALUES (?, ?, ?, ?)", (fac_id, med_id, daily_rate, now))
        for batch_code, qty, days_exp in batches:
            exp = (today + timedelta(days=days_exp)).isoformat()
            conn.execute("INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)", (batch_code, fac_id, med_id, float(qty), exp, now, "Karnataka State Medical Supplies Corp (KSMSC)"))


def _upsert_medicines_and_inventory(
    conn: sqlite3.Connection, facility_ids: dict[str, int], today: date, now: str
) -> dict[str, int]:
    """Ensure all medicines, consumption rates, and batches exist idempotently."""
    med_ids = _upsert_medicines(conn)
    _seed_inventory_plan(conn, facility_ids, med_ids, today, now)
    return med_ids


def _seed_operational_metadata(
    conn: sqlite3.Connection,
    facility_ids: dict[str, int],
    med_ids: dict[str, int],
    now: str,
) -> None:
    """Idempotently populate routes, substitutes, thermal status, surges, and admissions."""
    for src, tgt, dist, hrs, cc, hold, notes in ROUTES_SEED:
        conn.execute(
            "INSERT OR IGNORE INTO facility_routes (source_facility_id, target_facility_id, distance_km, transit_hours, transit_days, cold_chain_capable, insulated_box_holdover_hours, route_notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (facility_ids[src], facility_ids[tgt], dist, hrs, round(hrs / 24.0, 3), cc, hold, notes),
        )
    for pri, sub, eq_type, ratio, rule, notes in SUBSTITUTES_SEED:
        conn.execute(
            "INSERT OR IGNORE INTO therapeutic_substitutes (primary_medicine_id, substitute_medicine_id, equivalence_type, conversion_ratio, dose_rule, pharmacist_signoff_notes, requires_pharmacist_signoff) VALUES (?, ?, ?, ?, ?, ?, 1)",
            (med_ids[pri], med_ids[sub], eq_type, ratio, rule, notes),
        )
    conn.execute("UPDATE facilities SET fridge_status = 'DEGRADED', fridge_temp_c = 9.4, ambient_temp_c = 38.5, heatwave_alert = 1 WHERE id = ? AND fridge_status = 'HEALTHY'", (facility_ids["FAC-D"],))
    conn.execute("UPDATE facilities SET ambient_temp_c = 37.8, heatwave_alert = 1 WHERE id = ? AND heatwave_alert = 0", (facility_ids["FAC-A"],))
    for code, name, cat_pat, mult, active, notes in SURGES_SEED:
        conn.execute("INSERT OR IGNORE INTO outbreak_surges (code, name, category_pattern, demand_multiplier, is_active, notes, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (code, name, cat_pat, mult, active, notes, now))
    if conn.execute("SELECT COUNT(*) AS c FROM scheduled_admissions").fetchone()["c"] == 0:
        for fac_c, med_n, ev, pts, per_pt, days_ah, notes in ADMISSIONS_SEED:
            conn.execute("INSERT INTO scheduled_admissions (facility_id, medicine_id, event_type, patient_count, extra_units_per_patient, scheduled_days_ahead, notes, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, 1)", (facility_ids[fac_c], med_ids[med_n], ev, pts, per_pt, days_ah, notes))


def seed_database(db_path: str | None = None) -> None:
    """Initialize schema and idempotently seed Bengaluru supply network data."""
    init_db(db_path)
    with get_db(db_path) as conn:
        now, today = utc_now_iso(), date.today()
        fac_rows = conn.execute("SELECT id, code FROM facilities").fetchall()
        if fac_rows:
            fac_ids = {r["code"]: int(r["id"]) for r in fac_rows}
            med_ids = _upsert_medicines_and_inventory(conn, fac_ids, today, now)
            _seed_operational_metadata(conn, fac_ids, med_ids, now)
            return
        fac_ids = _insert_facilities(conn)
        demo_id = _insert_users(conn, fac_ids, now)
        med_ids = _upsert_medicines_and_inventory(conn, fac_ids, today, now)
        _seed_operational_metadata(conn, fac_ids, med_ids, now)
        record_audit_log(
            conn, event_type="SYSTEM_INITIALIZED", entity_type="network", entity_id=None,
            user_id=demo_id, user_name="Dr. Ananya Deshmukh", user_role="Regional Coordinator",
            facility_id=fac_ids["FAC-D"],
            summary="Initialized Bengaluru Last-Mile Medicine Supply Network (4 hospitals, 13 medicines)",
            details={"facilities": len(FACILITIES_SEED), "medicines": len(MEDICINES_SEED)},
        )


def ensure_seeded(conn: sqlite3.Connection) -> None:
    """Verify facilities exist inside a connection."""
    if conn.execute("SELECT COUNT(*) AS cnt FROM facilities").fetchone()["cnt"] == 0:
        raise RuntimeError("Database is not seeded. Call seed_database() first.")
