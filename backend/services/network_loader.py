"""Network data loaders and VEN clinical priority helpers."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import VEN_LABELS, VEN_RANK


def ven_rank(ven_class: str | None) -> int:
    """Return numeric sort rank for VEN class (V=0, E=1, N=2)."""
    return VEN_RANK.get((ven_class or "E").upper(), 1)


def ven_label(ven_class: str | None) -> str:
    """Return human-readable label for a VEN code."""
    return VEN_LABELS.get((ven_class or "E").upper(), "Essential")


def _load_batches_by_pair(
    conn: sqlite3.Connection,
) -> dict[tuple[int, int], list[dict[str, Any]]]:
    """Fetch active non-quarantined batches grouped by (facility_id, medicine_id)."""
    batches_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    rows = conn.execute(
        "SELECT * FROM batches WHERE quantity > 0 AND is_quarantined = 0 ORDER BY expiry_date ASC, id ASC"
    ).fetchall()
    for r in rows:
        batches_by_pair.setdefault((int(r["facility_id"]), int(r["medicine_id"])), []).append(
            dict(r)
        )
    return batches_by_pair


def load_network_rows(
    conn: sqlite3.Connection,
) -> tuple[
    dict[int, dict[str, Any]],
    dict[int, dict[str, Any]],
    dict[tuple[int, int], float],
    dict[tuple[int, int], list[dict[str, Any]]],
    dict[tuple[int, int], float],
]:
    """Pre-fetch facilities, medicines, consumption, batches, and open POs."""
    facilities = {
        int(r["id"]): dict(r)
        for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()
    }
    medicines = {
        int(r["id"]): dict(r)
        for r in conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()
    }
    consumption = {
        (int(r["facility_id"]), int(r["medicine_id"])): float(r["daily_consumption_rate"])
        for r in conn.execute(
            "SELECT facility_id, medicine_id, daily_consumption_rate FROM facility_consumption"
        ).fetchall()
    }
    open_orders = {
        (int(r["facility_id"]), int(r["medicine_id"])): float(r["qty"])
        for r in conn.execute(
            "SELECT facility_id, medicine_id, COALESCE(SUM(quantity), 0) AS qty FROM procurement_orders WHERE status = 'ORDERED' GROUP BY facility_id, medicine_id"
        ).fetchall()
    }
    return facilities, medicines, consumption, _load_batches_by_pair(conn), open_orders


def load_demand_adjustments(
    conn: sqlite3.Connection, medicines: dict[int, dict[str, Any]]
) -> tuple[dict[int, float], dict[tuple[int, int], float]]:
    """Compute outbreak surge multipliers and scheduled admission daily demand."""
    surges = [
        dict(r)
        for r in conn.execute("SELECT * FROM outbreak_surges WHERE is_active = 1").fetchall()
    ]
    med_surge: dict[int, float] = {}
    for med_id, med in medicines.items():
        mult = 1.0
        for s in surges:
            if s["category_pattern"].lower() in med["category"].lower():
                mult = round(mult * float(s["demand_multiplier"]), 3)
        med_surge[med_id] = mult
    adm_extra = {
        (int(r["facility_id"]), int(r["medicine_id"])): round(float(r["extra_daily"]), 3)
        for r in conn.execute(
            "SELECT facility_id, medicine_id, SUM((patient_count * extra_units_per_patient) / scheduled_days_ahead) AS extra_daily FROM scheduled_admissions WHERE is_active = 1 GROUP BY facility_id, medicine_id"
        ).fetchall()
    }
    return med_surge, adm_extra
