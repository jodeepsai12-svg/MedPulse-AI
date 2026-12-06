"""Idempotent operational metadata seeding helpers for MedPulse AI."""

from __future__ import annotations

import sqlite3

from backend.seed_data import ADMISSIONS_SEED, ROUTES_SEED, SUBSTITUTES_SEED, SURGES_SEED


def _seed_routes_and_subs(
    conn: sqlite3.Connection,
    facility_ids: dict[str, int],
    med_ids: dict[str, int],
) -> None:
    """Idempotently populate courier routes and therapeutic substitution rules."""
    for src, tgt, dist, hrs, cc, hold, notes in ROUTES_SEED:
        conn.execute(
            "INSERT OR IGNORE INTO facility_routes (source_facility_id, target_facility_id, distance_km, transit_hours, transit_days, cold_chain_capable, insulated_box_holdover_hours, route_notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                facility_ids[src],
                facility_ids[tgt],
                dist,
                hrs,
                round(hrs / 24.0, 3),
                cc,
                hold,
                notes,
            ),
        )
    for pri, sub, eq_type, ratio, rule, notes in SUBSTITUTES_SEED:
        conn.execute(
            "INSERT OR IGNORE INTO therapeutic_substitutes (primary_medicine_id, substitute_medicine_id, equivalence_type, conversion_ratio, dose_rule, pharmacist_signoff_notes, requires_pharmacist_signoff) VALUES (?, ?, ?, ?, ?, ?, 1)",
            (med_ids[pri], med_ids[sub], eq_type, ratio, rule, notes),
        )


def _seed_admissions(
    conn: sqlite3.Connection,
    facility_ids: dict[str, int],
    med_ids: dict[str, int],
) -> None:
    """Insert initial scheduled surgeries and admissions if table is empty."""
    if conn.execute("SELECT COUNT(*) AS c FROM scheduled_admissions").fetchone()["c"] != 0:
        return
    for fac_c, med_n, ev, pts, per_pt, days_ah, notes in ADMISSIONS_SEED:
        conn.execute(
            "INSERT INTO scheduled_admissions (facility_id, medicine_id, event_type, patient_count, extra_units_per_patient, scheduled_days_ahead, notes, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
            (facility_ids[fac_c], med_ids[med_n], ev, pts, per_pt, days_ah, notes),
        )


def seed_operational_metadata(
    conn: sqlite3.Connection,
    facility_ids: dict[str, int],
    med_ids: dict[str, int],
    now: str,
) -> None:
    """Idempotently populate routes, substitutes, thermal status, surges, and admissions."""
    _seed_routes_and_subs(conn, facility_ids, med_ids)
    conn.execute(
        "UPDATE facilities SET fridge_status = 'DEGRADED', fridge_temp_c = 9.4, ambient_temp_c = 38.5, heatwave_alert = 1 WHERE id = ? AND fridge_status = 'HEALTHY'",
        (facility_ids["FAC-D"],),
    )
    conn.execute(
        "UPDATE facilities SET ambient_temp_c = 37.8, heatwave_alert = 1 WHERE id = ? AND heatwave_alert = 0",
        (facility_ids["FAC-A"],),
    )
    for code, name, cat_pat, mult, active, notes in SURGES_SEED:
        conn.execute(
            "INSERT OR IGNORE INTO outbreak_surges (code, name, category_pattern, demand_multiplier, is_active, notes, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (code, name, cat_pat, mult, active, notes, now),
        )
    _seed_admissions(conn, facility_ids, med_ids)
