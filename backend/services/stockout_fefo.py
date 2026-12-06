"""Features 1, 2, 9, 13, 15: Stockout prediction and FEFO batch simulation."""

from __future__ import annotations

import math
import sqlite3
from datetime import date, timedelta
from typing import Any

from backend.config import DEFAULT_USER_PREFERENCES
from backend.schemas import UserPreferences
from backend.services.network_loader import (
    load_demand_adjustments,
    load_network_rows,
    ven_label,
    ven_rank,
)

__all__ = [
    "compute_stockout_and_expiry",
    "load_demand_adjustments",
    "load_network_rows",
    "ven_label",
    "ven_rank",
]


def _batch_status(at_risk: float, days_left: int, window_days: int) -> str:
    """Determine batch expiry risk classification."""
    if days_left <= 0:
        return "EXPIRED"
    if at_risk > 0:
        return "AT_RISK_HIGH" if days_left <= window_days else "AT_RISK_EXCESS"
    return "EXPIRING_SOON" if days_left <= window_days else "SAFE"


def _pair_identity(fac: dict[str, Any], med: dict[str, Any]) -> dict[str, Any]:
    """Build shared facility and medicine metadata fields."""
    return {
        "facility_id": int(fac["id"]),
        "facility_code": fac["code"],
        "facility_name": fac["name"],
        "staff_name": fac["lead_staff_name"],
        "staff_role": fac["lead_staff_role"],
        "medicine_id": int(med["id"]),
        "medicine_code": med["code"],
        "medicine_name": med["name"],
        "ven_class": med.get("ven_class", "E"),
        "ven_label": ven_label(med.get("ven_class")),
        "requires_cold_chain": bool(med.get("requires_cold_chain", 0)),
        "storage_temp_range": med.get("storage_temp_range", "15°C–25°C"),
        "unit": med["unit"],
        "unit_cost_inr": float(med["unit_cost_inr"]),
    }


def _evaluate_batch_fefo(
    batch: dict[str, Any],
    fac: dict[str, Any],
    med: dict[str, Any],
    daily_rate: float,
    used_demand: float,
    ref_today: date,
    window_days: int,
) -> tuple[dict[str, Any], float, float, float]:
    """Simulate FEFO consumption for one batch and return row plus counters."""
    qty = float(batch["quantity"])
    days_left = (date.fromisoformat(batch["expiry_date"]) - ref_today).days
    window = (
        max(0.0, days_left * daily_rate - used_demand)
        if (days_left > 0 and daily_rate > 0)
        else 0.0
    )
    consumable = min(qty, window) if days_left > 0 else 0.0
    at_risk = round(max(0.0, qty - consumable), 2)
    row = {
        "batch_id": int(batch["id"]),
        "batch_code": batch["batch_code"],
        **_pair_identity(fac, med),
        "quantity": round(qty, 2),
        "daily_consumption_rate": round(daily_rate, 2),
        "expiry_date": batch["expiry_date"],
        "days_until_expiry": days_left,
        "expected_consumed_before_expiry": round(consumable, 2),
        "at_risk_expiry_units": at_risk,
        "at_risk_value_inr": round(at_risk * float(med["unit_cost_inr"]), 2),
        "status": _batch_status(at_risk, days_left, window_days),
        "source_info": batch["source_info"],
    }
    return (
        row,
        used_demand + consumable,
        (qty if days_left > 0 else 0.0),
        (qty if days_left <= 0 else 0.0),
    )


def _stockout_severity(days: float | None, prefs: UserPreferences) -> str:
    """Classify stockout severity against user thresholds."""
    if days is not None and days <= prefs.critical_days:
        return "CRITICAL"
    if days is not None and days <= prefs.warning_days:
        return "WARNING"
    return "HEALTHY"


def _build_stockout_row(
    fac: dict[str, Any],
    med: dict[str, Any],
    totals: tuple[float, float, float, float, int],
    rates: tuple[float, float, float],
    prefs: UserPreferences,
    ref_today: date,
) -> dict[str, Any]:
    """Construct a stockout prediction dictionary with VEN and severity tags."""
    usable, expired, risk_u, risk_v, b_cnt = totals
    base_rate, surge_mult, sched_extra = rates
    rate = round(base_rate * surge_mult + sched_extra, 2)
    days = round(usable / rate, 2) if rate > 0 else None
    proj = (
        (ref_today + timedelta(days=int(math.floor(days)))).isoformat()
        if days is not None
        else None
    )
    return {
        **_pair_identity(fac, med),
        "category": med["category"],
        "current_stock": round(usable, 2),
        "expired_stock": round(expired, 2),
        "base_daily_rate": round(base_rate, 2),
        "surge_multiplier": surge_mult,
        "scheduled_extra_daily": round(sched_extra, 2),
        "daily_consumption_rate": rate,
        "days_to_stockout": days,
        "projected_stockout_date": proj,
        "severity": _stockout_severity(days, prefs),
        "at_risk_expiry_units": round(risk_u, 2),
        "at_risk_value_inr": round(risk_v, 2),
        "batch_count": b_cnt,
    }


def _simulate_pair(
    fac: dict[str, Any],
    med: dict[str, Any],
    pair: list[dict[str, Any]],
    rates: tuple[float, float, float],
    prefs: UserPreferences,
    ref_today: date,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Simulate FEFO expiry and stockout for one (facility, medicine) pair."""
    rate = round(rates[0] * rates[1] + rates[2], 2)
    usable, expired, used, r_u, r_v = 0.0, 0.0, 0.0, 0.0, 0.0
    rows: list[dict[str, Any]] = []
    for b in pair:
        row, used, ui, ei = _evaluate_batch_fefo(
            b, fac, med, rate, used, ref_today, prefs.expiry_window_days
        )
        usable, expired = usable + ui, expired + ei
        r_u, r_v = r_u + row["at_risk_expiry_units"], r_v + row["at_risk_value_inr"]
        rows.append(row)
    return (
        _build_stockout_row(
            fac, med, (usable, expired, r_u, r_v, len(pair)), rates, prefs, ref_today
        ),
        rows,
    )


def compute_stockout_and_expiry(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute Feature 1 (stockouts) and Feature 2 (FEFO expiry) dynamically from SQLite."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    ref_today = today or date.today()
    facilities, medicines, consumption, batches_by_pair, _ = load_network_rows(conn)
    med_surge, adm_extra = load_demand_adjustments(conn, medicines)
    stockouts, expiry_batches = [], []
    for fid, fac in facilities.items():
        for mid, med in medicines.items():
            rates = (
                consumption.get((fid, mid), 0.0),
                med_surge.get(mid, 1.0),
                adm_extra.get((fid, mid), 0.0),
            )
            so_row, exp_rows = _simulate_pair(
                fac, med, batches_by_pair.get((fid, mid), []), rates, prefs, ref_today
            )
            stockouts.append(so_row)
            expiry_batches.extend(exp_rows)
    stockouts.sort(
        key=lambda x: (
            0 if x["severity"] in ("CRITICAL", "WARNING") else 1,
            ven_rank(x["ven_class"]),
            0 if x["severity"] == "CRITICAL" else 1,
            x["days_to_stockout"] or 99999.0,
        )
    )
    expiry_batches.sort(
        key=lambda b: (-b["at_risk_expiry_units"], ven_rank(b["ven_class"]), b["days_until_expiry"])
    )
    return stockouts, expiry_batches
