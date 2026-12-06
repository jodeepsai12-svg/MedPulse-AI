"""Feature 4 & Feature 8: Transfer-aware ROP procurement and therapeutic substitution."""

from __future__ import annotations

import math
import sqlite3
from datetime import date
from typing import Any

from backend.config import CRITICAL_SWAP_DAYS, DEFAULT_USER_PREFERENCES
from backend.schemas import UserPreferences
from backend.services.fefo_coldchain import (
    compute_stockout_and_expiry,
    load_network_rows,
    ven_rank,
)


def _procurement_status(
    open_po: float, needs_order: bool, in_xfer: float, stock: float, rop: float
) -> str:
    """Determine procurement row status."""
    if open_po > 0 and not needs_order:
        return "PO_IN_TRANSIT"
    if needs_order:
        return "ORDER_REQUIRED"
    return "COVERED_BY_TRANSFER" if (in_xfer > 0 and stock <= rop) else "SUFFICIENT"


def _procurement_meta(row: dict[str, Any], med: dict[str, Any]) -> dict[str, Any]:
    """Build facility and medicine metadata fields for a procurement row."""
    return {
        "facility_id": int(row["facility_id"]),
        "facility_code": row["facility_code"],
        "facility_name": row["facility_name"],
        "staff_name": row["staff_name"],
        "medicine_id": int(row["medicine_id"]),
        "medicine_code": row["medicine_code"],
        "medicine_name": row["medicine_name"],
        "ven_class": row["ven_class"],
        "ven_label": row["ven_label"],
        "requires_cold_chain": row["requires_cold_chain"],
        "storage_temp_range": row["storage_temp_range"],
        "unit": row["unit"],
        "unit_cost_inr": float(med["unit_cost_inr"]),
    }


def _build_procurement_row(
    row: dict[str, Any], med: dict[str, Any], in_xfer: float, out_xfer: float, open_po: float
) -> dict[str, Any]:
    """Compute transfer-adjusted ROP, safety stock, and net order quantity for one pair."""
    rate = float(row["daily_consumption_rate"])
    lead_days = int(med["lead_time_days"]) + int(med.get("supplier_delay_days", 0))
    safety_days, target_days = int(med["safety_stock_days"]), int(med["target_cover_days"])
    rop, target_stock = (
        round(rate * lead_days + rate * safety_days, 2),
        round(rate * target_days, 2),
    )
    effective = round(row["current_stock"] + in_xfer - out_xfer + open_po, 2)
    net_def = max(0.0, round(target_stock - effective, 2))
    needs_order = rate > 0 and effective <= rop and net_def > 0
    rec_qty = int(math.ceil(net_def)) if needs_order else 0
    return {
        **_procurement_meta(row, med),
        "current_stock": row["current_stock"],
        "daily_consumption_rate": rate,
        "lead_time_days": lead_days,
        "safety_stock_days": safety_days,
        "target_cover_days": target_days,
        "lead_time_demand": round(rate * lead_days, 2),
        "safety_stock": round(rate * safety_days, 2),
        "reorder_point": rop,
        "target_stock": target_stock,
        "pending_transfer_in": in_xfer,
        "pending_transfer_out": out_xfer,
        "open_purchase_order_qty": open_po,
        "effective_stock": effective,
        "raw_deficit": max(0.0, round(target_stock - row["current_stock"], 2)),
        "remaining_deficit_after_transfers": net_def,
        "recommended_order_qty": rec_qty,
        "estimated_order_cost_inr": round(rec_qty * float(med["unit_cost_inr"]), 2),
        "status": _procurement_status(open_po, needs_order, in_xfer, row["current_stock"], rop),
    }


def _aggregate_transfer_flows(
    recs: list[dict[str, Any]],
) -> tuple[dict[tuple[int, int], float], dict[tuple[int, int], float]]:
    """Sum incoming and outgoing transfer quantities per (facility_id, medicine_id)."""
    incoming: dict[tuple[int, int], float] = {}
    outgoing: dict[tuple[int, int], float] = {}
    for rec in recs:
        qty, mid = float(rec["recommended_quantity"]), int(rec["medicine_id"])
        tk, sk = (int(rec["target_facility_id"]), mid), (int(rec["source_facility_id"]), mid)
        incoming[tk] = incoming.get(tk, 0.0) + qty
        outgoing[sk] = outgoing.get(sk, 0.0) + qty
    return incoming, outgoing


def compute_procurement_plan(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
    today: date | None = None,
    recs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Compute Feature 4 ROP procurement recommendations accounting for transfers."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    _, medicines, _, _, open_orders = load_network_rows(conn)
    stockouts, _ = compute_stockout_and_expiry(conn, prefs=prefs, today=today)
    if recs is None:
        from backend.services.redistribution import compute_transfer_recommendations

        recs = compute_transfer_recommendations(conn, prefs=prefs, today=today)
    incoming, outgoing = _aggregate_transfer_flows(recs)
    plan = [
        _build_procurement_row(
            r,
            medicines[int(r["medicine_id"])],
            round(incoming.get((int(r["facility_id"]), int(r["medicine_id"])), 0.0), 2),
            round(outgoing.get((int(r["facility_id"]), int(r["medicine_id"])), 0.0), 2),
            round(open_orders.get((int(r["facility_id"]), int(r["medicine_id"])), 0.0), 2),
        )
        for r in stockouts
    ]
    plan.sort(
        key=lambda p: (
            0
            if p["status"] == "ORDER_REQUIRED"
            else (1 if p["status"] == "COVERED_BY_TRANSFER" else 2),
            ven_rank(p["ven_class"]),
            -p["recommended_order_qty"],
            p["facility_code"],
        )
    )
    return plan


def _build_substitution_row(
    stock_row: dict[str, Any], rule: dict[str, Any], sub_stock: dict[str, Any]
) -> dict[str, Any] | None:
    """Build a Safe Medicine Swap recommendation if local substitute stock is available."""
    ratio, sub_avail = float(rule["conversion_ratio"]), float(sub_stock["current_stock"])
    if sub_avail < ratio:
        return None
    rate = float(stock_row["daily_consumption_rate"])
    needed = max(1.0, round(max(0.0, rate * 14.0 - stock_row["current_stock"]), 2))
    equiv = float(int(max(1, min(needed, round(sub_avail / ratio, 2)))))
    return {
        "facility_id": int(stock_row["facility_id"]),
        "facility_code": stock_row["facility_code"],
        "facility_name": stock_row["facility_name"],
        "staff_name": stock_row["staff_name"],
        "staff_role": stock_row["staff_role"],
        "primary_medicine_id": int(stock_row["medicine_id"]),
        "primary_medicine_code": stock_row["medicine_code"],
        "primary_medicine_name": stock_row["medicine_name"],
        "primary_unit": stock_row["unit"],
        "primary_stock": stock_row["current_stock"],
        "primary_days_to_stockout": stock_row["days_to_stockout"],
        "ven_class": stock_row["ven_class"],
        "ven_label": stock_row["ven_label"],
        "substitute_medicine_id": int(rule["substitute_medicine_id"]),
        "substitute_medicine_code": rule["sub_code"],
        "substitute_medicine_name": rule["sub_name"],
        "substitute_unit": rule["sub_unit"],
        "substitute_available_stock": sub_avail,
        "equivalence_type": rule["equivalence_type"],
        "conversion_ratio": ratio,
        "dose_rule": rule["dose_rule"],
        "pharmacist_signoff_notes": rule["pharmacist_signoff_notes"],
        "recommended_primary_equivalent": equiv,
        "recommended_substitute_quantity": round(equiv * ratio, 2),
        "bridge_days_gained": round(equiv / rate, 2) if rate > 0 else 0.0,
    }


def compute_substitution_recommendations(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
    today: date | None = None,
    recs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Feature 8: Recommend therapeutic substitutes when <5d stockout has no valid transfer."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    stockouts, _ = compute_stockout_and_expiry(conn, prefs=prefs, today=today)
    if recs is None:
        from backend.services.redistribution import compute_transfer_recommendations

        recs = compute_transfer_recommendations(conn, prefs=prefs, today=today)
    covered = {(int(r["target_facility_id"]), int(r["medicine_id"])) for r in recs}
    stock_idx = {(int(s["facility_id"]), int(s["medicine_id"])): s for s in stockouts}
    rules: dict[int, list[dict[str, Any]]] = {}
    for r in conn.execute(
        "SELECT ts.*, m2.name AS sub_name, m2.code AS sub_code, m2.unit AS sub_unit FROM therapeutic_substitutes ts JOIN medicines m2 ON ts.substitute_medicine_id = m2.id"
    ).fetchall():
        rules.setdefault(int(r["primary_medicine_id"]), []).append(dict(r))
    swaps = [
        b
        for s in stockouts
        if s["days_to_stockout"] is not None
        and s["days_to_stockout"] < CRITICAL_SWAP_DAYS
        and (int(s["facility_id"]), int(s["medicine_id"])) not in covered
        for rule in rules.get(int(s["medicine_id"]), [])
        if (sub := stock_idx.get((int(s["facility_id"]), int(rule["substitute_medicine_id"]))))
        and (b := _build_substitution_row(s, rule, sub))
    ]
    swaps.sort(key=lambda item: (ven_rank(item["ven_class"]), item["primary_days_to_stockout"]))
    return swaps
