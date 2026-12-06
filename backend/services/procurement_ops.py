"""Procurement purchase order creation and receipt transactions."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException

from backend.config import PO_DEFAULT_EXPIRY_DAYS
from backend.database import (
    fetch_facility_and_medicine,
    fetch_or_404,
    get_db,
    record_audit_log,
    utc_now_iso,
)
from backend.schemas import CreateProcurementOrderRequest, UserResponse
from backend.services.forecasting import compute_procurement_plan


def _insert_po_row(
    conn: sqlite3.Connection,
    payload: CreateProcurementOrderRequest,
    med: sqlite3.Row,
    rop: float,
    cost: float,
    user: UserResponse,
    now: str,
) -> int:
    """Insert a purchase order row and return its new primary key."""
    cur = conn.execute(
        "INSERT INTO procurement_orders (facility_id, medicine_id, quantity, reorder_point, unit_cost_inr, total_cost_inr, status, rationale, approved_by_user_id, approved_at) VALUES (?, ?, ?, ?, ?, ?, 'ORDERED', ?, ?, ?)",
        (
            payload.facility_id,
            payload.medicine_id,
            payload.quantity,
            rop,
            float(med["unit_cost_inr"]),
            cost,
            payload.rationale,
            user.id,
            now,
        ),
    )
    return int(cur.lastrowid)


def _po_response(
    oid: int, fac_name: str, med_name: str, qty: float, cost: float, approver: str, now: str
) -> dict[str, Any]:
    """Build procurement order creation API response."""
    return {
        "order_id": oid,
        "facility_name": fac_name,
        "medicine_name": med_name,
        "quantity": qty,
        "total_cost_inr": cost,
        "status": "ORDERED",
        "approved_by": approver,
        "approved_at": now,
    }


def create_procurement_order(
    payload: CreateProcurementOrderRequest, current_user: UserResponse
) -> dict[str, Any]:
    """Create a persisted purchase order in SQLite and record user attribution."""
    with get_db() as conn:
        fac, med = fetch_facility_and_medicine(conn, payload.facility_id, payload.medicine_id)
        plan = compute_procurement_plan(conn, prefs=current_user.preferences)
        row = next(
            (
                p
                for p in plan
                if p["facility_id"] == payload.facility_id
                and p["medicine_id"] == payload.medicine_id
            ),
            None,
        )
        rop = float(row["reorder_point"]) if row else 0.0
        cost, now = round(payload.quantity * float(med["unit_cost_inr"]), 2), utc_now_iso()
        oid = _insert_po_row(conn, payload, med, rop, cost, current_user, now)
        record_audit_log(
            conn,
            event_type="PROCUREMENT_ORDERED",
            entity_type="procurement_order",
            entity_id=oid,
            user_id=current_user.id,
            user_name=current_user.full_name,
            user_role=current_user.role,
            facility_id=payload.facility_id,
            summary=f"Approved PO #{oid} for {payload.quantity:g} {med['unit']} of {med['name']} at {fac['name']} (₹{cost:,.0f})",
            details={"order_id": oid, "reorder_point": rop, "total_cost_inr": cost},
        )
        return _po_response(
            oid, fac["name"], med["name"], payload.quantity, cost, current_user.full_name, now
        )


def _log_po_received(
    conn: sqlite3.Connection,
    order_id: int,
    order: sqlite3.Row,
    fac: sqlite3.Row,
    med: sqlite3.Row,
    batch_id: int,
    batch_code: str,
    exp_date: str,
    user: UserResponse,
) -> None:
    """Record procurement receipt audit log entry."""
    record_audit_log(
        conn,
        event_type="PROCUREMENT_RECEIVED",
        entity_type="procurement_order",
        entity_id=order_id,
        user_id=user.id,
        user_name=user.full_name,
        user_role=user.role,
        facility_id=int(order["facility_id"]),
        summary=f"Received PO #{order_id}: +{float(order['quantity']):g} {med['unit']} of {med['name']} into batch {batch_code} at {fac['name']}",
        details={"batch_id": batch_id, "batch_code": batch_code, "expiry_date": exp_date},
    )


def _receive_po_batch(
    conn: sqlite3.Connection,
    order: sqlite3.Row,
    order_id: int,
    fac: sqlite3.Row,
    med: sqlite3.Row,
    user: UserResponse,
) -> tuple[str, str]:
    """Mark PO received, insert fresh batch, and log audit event."""
    now, exp_date = (
        utc_now_iso(),
        (date.today() + timedelta(days=PO_DEFAULT_EXPIRY_DAYS)).isoformat(),
    )
    batch_code = f"PO-{order_id:04d}-{med['code']}"
    conn.execute(
        "UPDATE procurement_orders SET status = 'RECEIVED', received_at = ? WHERE id = ?",
        (now, order_id),
    )
    b_cur = conn.execute(
        "INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            batch_code,
            int(order["facility_id"]),
            int(order["medicine_id"]),
            float(order["quantity"]),
            exp_date,
            now,
            f"Supplier Delivery (PO #{order_id})",
        ),
    )
    _log_po_received(
        conn, order_id, order, fac, med, int(b_cur.lastrowid), batch_code, exp_date, user
    )
    return batch_code, exp_date


def receive_procurement_order(order_id: int, current_user: UserResponse) -> dict[str, Any]:
    """Mark an ORDERED purchase order as RECEIVED and insert fresh batch stock."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        order = fetch_or_404(conn, "procurement_orders", order_id, "Procurement order")
        if order["status"] == "RECEIVED":
            raise HTTPException(status_code=400, detail="Order has already been received.")
        fac, med = fetch_facility_and_medicine(
            conn, int(order["facility_id"]), int(order["medicine_id"])
        )
        batch_code, exp_date = _receive_po_batch(conn, order, order_id, fac, med, current_user)
        return {
            "order_id": order_id,
            "status": "RECEIVED",
            "batch_code": batch_code,
            "quantity": float(order["quantity"]),
            "expiry_date": exp_date,
        }
