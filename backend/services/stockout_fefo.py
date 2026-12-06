"""Features 1, 2, 9, 13, 15: Stockout prediction, FEFO batch simulation, and demand adjustments."""

from __future__ import annotations

import math
import sqlite3
from datetime import date, timedelta
from typing import Any

from backend.config import DEFAULT_USER_PREFERENCES, VEN_LABELS, VEN_RANK
from backend.schemas import UserPreferences


def ven_rank(ven_class: str | None) -> int:
    """Return numeric sort rank for VEN class (V=0, E=1, N=2)."""
    return VEN_RANK.get((ven_class or "E").upper(), 1)


def ven_label(ven_class: str | None) -> str:
    """Return human-readable label for a VEN code."""
    return VEN_LABELS.get((ven_class or "E").upper(), "Essential")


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
    facilities = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()}
    medicines = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()}
    consumption = {
        (int(r["facility_id"]), int(r["medicine_id"])): float(r["daily_consumption_rate"])
        for r in conn.execute("SELECT facility_id, medicine_id, daily_consumption_rate FROM facility_consumption").fetchall()
    }
    batches_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for r in conn.execute(
        "SELECT * FROM batches WHERE quantity > 0 AND is_quarantined = 0 ORDER BY expiry_date ASC, id ASC"
    ).fetchall():
        batches_by_pair.setdefault((int(r["facility_id"]), int(r["medicine_id"])), []).append(dict(r))
    open_orders = {
        (int(r["facility_id"]), int(r["medicine_id"])): float(r["qty"])
        for r in conn.execute(
            "SELECT facility_id, medicine_id, COALESCE(SUM(quantity), 0) AS qty FROM procurement_orders WHERE status = 'ORDERED' GROUP BY facility_id, medicine_id"
        ).fetchall()
    }
    return facilities, medicines, consumption, batches_by_pair, open_orders


def load_demand_adjustments(
    conn: sqlite3.Connection, medicines: dict[int, dict[str, Any]]
) -> tuple[dict[int, float], dict[tuple[int, int], float]]:
    """Compute outbreak surge multipliers and scheduled admission daily demand."""
    surges = [dict(r) for r in conn.execute("SELECT * FROM outbreak_surges WHERE is_active = 1").fetchall()]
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


def _batch_status(at_risk: float, days_left: int, window_days: int) -> str:
    """Determine batch expiry risk classification."""
    if days_left <= 0:
        return "EXPIRED"
    if at_risk > 0:
        return "AT_RISK_HIGH" if days_left <= window_days else "AT_RISK_EXCESS"
    return "EXPIRING_SOON" if days_left <= window_days else "SAFE"


def _evaluate_batch_fefo(
    batch: dict[str, Any], fac: dict[str, Any], med: dict[str, Any],
    daily_rate: float, used_demand: float, ref_today: date, window_days: int,
) -> tuple[dict[str, Any], float, float, float]:
    """Simulate FEFO consumption for one batch and return row plus counters."""
    qty = float(batch["quantity"])
    days_left = (date.fromisoformat(batch["expiry_date"]) - ref_today).days
    window = max(0.0, days_left * daily_rate - used_demand) if (days_left > 0 and daily_rate > 0) else 0.0
    consumable = min(qty, window) if days_left > 0 else 0.0
    at_risk = round(max(0.0, qty - consumable), 2)
    used_demand += consumable
    row = {
        "batch_id": int(batch["id"]), "batch_code": batch["batch_code"], "facility_id": int(fac["id"]),
        "facility_code": fac["code"], "facility_name": fac["name"], "staff_name": fac["lead_staff_name"],
        "staff_role": fac["lead_staff_role"], "medicine_id": int(med["id"]), "medicine_code": med["code"],
        "medicine_name": med["name"], "ven_class": med.get("ven_class", "E"),
        "ven_label": ven_label(med.get("ven_class")), "requires_cold_chain": bool(med.get("requires_cold_chain", 0)),
        "storage_temp_range": med.get("storage_temp_range", "15°C–25°C"), "unit": med["unit"],
        "unit_cost_inr": float(med["unit_cost_inr"]), "quantity": round(qty, 2),
        "daily_consumption_rate": round(daily_rate, 2), "expiry_date": batch["expiry_date"],
        "days_until_expiry": days_left, "expected_consumed_before_expiry": round(consumable, 2),
        "at_risk_expiry_units": at_risk, "at_risk_value_inr": round(at_risk * float(med["unit_cost_inr"]), 2),
        "status": _batch_status(at_risk, days_left, window_days), "source_info": batch["source_info"],
    }
    return row, used_demand, (qty if days_left > 0 else 0.0), (qty if days_left <= 0 else 0.0)


def _build_stockout_row(
    fac: dict[str, Any], med: dict[str, Any], totals: tuple[float, float, float, float, int],
    rates: tuple[float, float, float], prefs: UserPreferences, ref_today: date,
) -> dict[str, Any]:
    """Construct a stockout prediction dictionary with VEN and severity tags."""
    usable, expired, risk_u, risk_v, b_cnt = totals
    base_rate, surge_mult, sched_extra = rates
    rate = round(base_rate * surge_mult + sched_extra, 2)
    days = round(usable / rate, 2) if rate > 0 else None
    proj = (ref_today + timedelta(days=int(math.floor(days)))).isoformat() if days is not None else None
    sev = "CRITICAL" if (days is not None and days <= prefs.critical_days) else ("WARNING" if (days is not None and days <= prefs.warning_days) else "HEALTHY")
    return {
        "facility_id": int(fac["id"]), "facility_code": fac["code"], "facility_name": fac["name"],
        "staff_name": fac["lead_staff_name"], "staff_role": fac["lead_staff_role"],
        "medicine_id": int(med["id"]), "medicine_code": med["code"], "medicine_name": med["name"],
        "category": med["category"], "ven_class": med.get("ven_class", "E"),
        "ven_label": ven_label(med.get("ven_class")), "requires_cold_chain": bool(med.get("requires_cold_chain", 0)),
        "storage_temp_range": med.get("storage_temp_range", "15°C–25°C"), "unit": med["unit"],
        "unit_cost_inr": float(med["unit_cost_inr"]), "current_stock": round(usable, 2),
        "expired_stock": round(expired, 2), "base_daily_rate": round(base_rate, 2),
        "surge_multiplier": surge_mult, "scheduled_extra_daily": round(sched_extra, 2),
        "daily_consumption_rate": rate, "days_to_stockout": days, "projected_stockout_date": proj,
        "severity": sev, "at_risk_expiry_units": round(risk_u, 2),
        "at_risk_value_inr": round(risk_v, 2), "batch_count": b_cnt,
    }


def compute_stockout_and_expiry(
    conn: sqlite3.Connection, prefs: UserPreferences | None = None, today: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute Feature 1 (stockouts) and Feature 2 (FEFO expiry) dynamically from SQLite."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    ref_today = today or date.today()
    facilities, medicines, consumption, batches_by_pair, _ = load_network_rows(conn)
    med_surge, adm_extra = load_demand_adjustments(conn, medicines)
    stockouts, expiry_batches = [], []
    for fid, fac in facilities.items():
        for mid, med in medicines.items():
            pair = batches_by_pair.get((fid, mid), [])
            base, mult, extra = consumption.get((fid, mid), 0.0), med_surge.get(mid, 1.0), adm_extra.get((fid, mid), 0.0)
            rate = round(base * mult + extra, 2)
            usable, expired, used, r_u, r_v = 0.0, 0.0, 0.0, 0.0, 0.0
            for b in pair:
                row, used, ui, ei = _evaluate_batch_fefo(b, fac, med, rate, used, ref_today, prefs.expiry_window_days)
                usable, expired, r_u, r_v = usable + ui, expired + ei, r_u + row["at_risk_expiry_units"], r_v + row["at_risk_value_inr"]
                expiry_batches.append(row)
            stockouts.append(_build_stockout_row(fac, med, (usable, expired, r_u, r_v, len(pair)), (base, mult, extra), prefs, ref_today))
    stockouts.sort(key=lambda x: (0 if x["severity"] in ("CRITICAL", "WARNING") else 1, ven_rank(x["ven_class"]), 0 if x["severity"] == "CRITICAL" else 1, x["days_to_stockout"] or 99999.0))
    expiry_batches.sort(key=lambda b: (-b["at_risk_expiry_units"], ven_rank(b["ven_class"]), b["days_until_expiry"]))
    return stockouts, expiry_batches
