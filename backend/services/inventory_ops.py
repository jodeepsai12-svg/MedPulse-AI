"""Transactional inventory operations: FEFO dispensing, burn rates, and batch receipts."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import HTTPException

from backend.database import fetch_facility_and_medicine, get_db, record_audit_log, utc_now_iso
from backend.schemas import (
    AddBatchRequest,
    ConsumeStockRequest,
    ConsumptionRateUpdateRequest,
    UserResponse,
)
from backend.services.procurement_ops import create_procurement_order, receive_procurement_order

__all__ = [
    "add_inventory_batch",
    "consume_stock_fefo",
    "create_procurement_order",
    "receive_procurement_order",
    "update_consumption_rate",
]


def _deduct_batches_fefo(
    conn: sqlite3.Connection, batches: list[sqlite3.Row], qty: float
) -> list[dict[str, Any]]:
    """Deduct requested quantity across batches in FEFO order."""
    rem, used = qty, []
    for b in batches:
        if rem <= 0:
            break
        take = min(float(b["quantity"]), rem)
        conn.execute(
            "UPDATE batches SET quantity = ? WHERE id = ?",
            (round(float(b["quantity"]) - take, 4), int(b["id"])),
        )
        used.append({"batch_code": b["batch_code"], "deducted": round(take, 2)})
        rem = round(rem - take, 4)
    return used


def consume_stock_fefo(payload: ConsumeStockRequest, current_user: UserResponse) -> dict[str, Any]:
    """Deduct dispensed stock strictly following FEFO (earliest expiry batch first)."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        fac, med = fetch_facility_and_medicine(conn, payload.facility_id, payload.medicine_id)
        batches = conn.execute(
            "SELECT * FROM batches WHERE facility_id = ? AND medicine_id = ? AND quantity > 0 AND is_quarantined = 0 ORDER BY expiry_date ASC, id ASC",
            (payload.facility_id, payload.medicine_id),
        ).fetchall()
        avail = sum(float(b["quantity"]) for b in batches)
        if avail < payload.quantity:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock to dispense {payload.quantity:g} {med['unit']} ({avail:g} available).",
            )
        used = _deduct_batches_fefo(conn, batches, payload.quantity)
        record_audit_log(
            conn,
            event_type="STOCK_CONSUMED",
            entity_type="inventory",
            entity_id=payload.medicine_id,
            user_id=current_user.id,
            user_name=current_user.full_name,
            user_role=current_user.role,
            facility_id=payload.facility_id,
            summary=f"Dispensed {payload.quantity:g} {med['unit']} of {med['name']} at {fac['name']} (FEFO)",
            details={"batches": used},
        )
        return {
            "facility_name": fac["name"],
            "medicine_name": med["name"],
            "dispensed_quantity": payload.quantity,
            "batches_used": used,
        }


def update_consumption_rate(
    payload: ConsumptionRateUpdateRequest, current_user: UserResponse
) -> dict[str, Any]:
    """Update a facility's daily consumption burn rate in SQLite."""
    with get_db() as conn:
        fac, med = fetch_facility_and_medicine(conn, payload.facility_id, payload.medicine_id)
        conn.execute(
            "INSERT INTO facility_consumption (facility_id, medicine_id, daily_consumption_rate, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT(facility_id, medicine_id) DO UPDATE SET daily_consumption_rate = excluded.daily_consumption_rate, updated_at = excluded.updated_at",
            (
                payload.facility_id,
                payload.medicine_id,
                payload.daily_consumption_rate,
                utc_now_iso(),
            ),
        )
        record_audit_log(
            conn,
            event_type="CONSUMPTION_RATE_UPDATED",
            entity_type="facility_consumption",
            entity_id=payload.medicine_id,
            user_id=current_user.id,
            user_name=current_user.full_name,
            user_role=current_user.role,
            facility_id=payload.facility_id,
            summary=f"Updated {med['name']} burn rate at {fac['name']} to {payload.daily_consumption_rate:g} {med['unit']}/day",
            details={"daily_consumption_rate": payload.daily_consumption_rate},
        )
        return {
            "facility_id": payload.facility_id,
            "medicine_id": payload.medicine_id,
            "daily_consumption_rate": payload.daily_consumption_rate,
        }


def add_inventory_batch(payload: AddBatchRequest, current_user: UserResponse) -> dict[str, Any]:
    """Add a new medicine batch to SQLite inventory."""
    code = payload.batch_code.strip()
    with get_db() as conn:
        fac, med = fetch_facility_and_medicine(conn, payload.facility_id, payload.medicine_id)
        cur = conn.execute(
            "INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                code,
                payload.facility_id,
                payload.medicine_id,
                payload.quantity,
                payload.expiry_date,
                utc_now_iso(),
                payload.source_info,
            ),
        )
        bid = int(cur.lastrowid)
        record_audit_log(
            conn,
            event_type="BATCH_ADDED",
            entity_type="batch",
            entity_id=bid,
            user_id=current_user.id,
            user_name=current_user.full_name,
            user_role=current_user.role,
            facility_id=payload.facility_id,
            summary=f"Received batch {code} (+{payload.quantity:g} {med['unit']} of {med['name']}, exp {payload.expiry_date}) at {fac['name']}",
            details={"batch_id": bid, "expiry_date": payload.expiry_date},
        )
    return {
        "batch_id": bid,
        "batch_code": code,
        "quantity": payload.quantity,
        "expiry_date": payload.expiry_date,
    }
