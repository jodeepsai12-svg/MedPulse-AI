"""Transactional inventory operations: purchase orders, FEFO dispensing, and batch receipts."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException

from backend.database import get_db, record_audit_log, utc_now_iso
from backend.schemas import (
    AddBatchRequest,
    ConsumeStockRequest,
    ConsumptionRateUpdateRequest,
    CreateProcurementOrderRequest,
    UserResponse,
)
from backend.services.forecasting import compute_procurement_plan


def create_procurement_order(payload: CreateProcurementOrderRequest, current_user: UserResponse) -> dict[str, Any]:
    """Create a persisted purchase order in SQLite and record user attribution."""
    with get_db() as conn:
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.facility_id,)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.medicine_id,)).fetchone()
        if not fac or not med:
            raise HTTPException(status_code=404, detail="Facility or medicine not found.")
        plan = compute_procurement_plan(conn, prefs=current_user.preferences)
        row = next((p for p in plan if p["facility_id"] == payload.facility_id and p["medicine_id"] == payload.medicine_id), None)
        rop = float(row["reorder_point"]) if row else 0.0
        total_cost, now = round(payload.quantity * float(med["unit_cost_inr"]), 2), utc_now_iso()
        cur = conn.execute("INSERT INTO procurement_orders (facility_id, medicine_id, quantity, reorder_point, unit_cost_inr, total_cost_inr, status, rationale, approved_by_user_id, approved_at) VALUES (?, ?, ?, ?, ?, ?, 'ORDERED', ?, ?, ?)", (payload.facility_id, payload.medicine_id, payload.quantity, rop, float(med["unit_cost_inr"]), total_cost, payload.rationale, current_user.id, now))
        oid = int(cur.lastrowid)
        record_audit_log(conn, event_type="PROCUREMENT_ORDERED", entity_type="procurement_order", entity_id=oid, user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=payload.facility_id, summary=f"Approved PO #{oid} for {payload.quantity:g} {med['unit']} of {med['name']} at {fac['name']} (₹{total_cost:,.0f})", details={"order_id": oid, "reorder_point": rop, "total_cost_inr": total_cost})
        return {"order_id": oid, "facility_name": fac["name"], "medicine_name": med["name"], "quantity": payload.quantity, "total_cost_inr": total_cost, "status": "ORDERED", "approved_by": current_user.full_name, "approved_at": now}


def receive_procurement_order(order_id: int, current_user: UserResponse) -> dict[str, Any]:
    """Mark an ORDERED purchase order as RECEIVED and insert fresh batch stock."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute("SELECT * FROM procurement_orders WHERE id = ?", (order_id,)).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="Procurement order not found.")
        if order["status"] == "RECEIVED":
            raise HTTPException(status_code=400, detail="Order has already been received.")

        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (order["facility_id"],)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (order["medicine_id"],)).fetchone()
        now = utc_now_iso()
        exp_date = (date.today() + timedelta(days=365)).isoformat()
        batch_code = f"PO-{order_id:04d}-{med['code']}"

        conn.execute("UPDATE procurement_orders SET status = 'RECEIVED', received_at = ? WHERE id = ?", (now, order_id))
        batch_cur = conn.execute(
            "INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (batch_code, int(order["facility_id"]), int(order["medicine_id"]), float(order["quantity"]), exp_date, now, f"Supplier Delivery (PO #{order_id})"),
        )
        record_audit_log(
            conn,
            event_type="PROCUREMENT_RECEIVED",
            entity_type="procurement_order",
            entity_id=order_id,
            user_id=current_user.id,
            user_name=current_user.full_name,
            user_role=current_user.role,
            facility_id=int(order["facility_id"]),
            summary=f"Received PO #{order_id}: +{float(order['quantity']):g} {med['unit']} of {med['name']} into batch {batch_code} at {fac['name']}",
            details={"batch_id": int(batch_cur.lastrowid), "batch_code": batch_code, "expiry_date": exp_date},
        )
        return {"order_id": order_id, "status": "RECEIVED", "batch_code": batch_code, "quantity": float(order["quantity"]), "expiry_date": exp_date}


def consume_stock_fefo(payload: ConsumeStockRequest, current_user: UserResponse) -> dict[str, Any]:
    """Deduct dispensed stock strictly following FEFO (earliest expiry batch first)."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.facility_id,)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.medicine_id,)).fetchone()
        if not fac or not med:
            raise HTTPException(status_code=404, detail="Facility or medicine not found.")
        batches = conn.execute("SELECT * FROM batches WHERE facility_id = ? AND medicine_id = ? AND quantity > 0 AND is_quarantined = 0 ORDER BY expiry_date ASC, id ASC", (payload.facility_id, payload.medicine_id)).fetchall()
        avail = sum(float(b["quantity"]) for b in batches)
        if avail < payload.quantity:
            raise HTTPException(status_code=400, detail=f"Insufficient stock to dispense {payload.quantity:g} {med['unit']} ({avail:g} available).")
        rem, used = payload.quantity, []
        for b in batches:
            if rem <= 0:
                break
            take = min(float(b["quantity"]), rem)
            conn.execute("UPDATE batches SET quantity = ? WHERE id = ?", (round(float(b["quantity"]) - take, 4), int(b["id"])))
            used.append({"batch_code": b["batch_code"], "deducted": round(take, 2)})
            rem = round(rem - take, 4)
        record_audit_log(conn, event_type="STOCK_CONSUMED", entity_type="inventory", entity_id=payload.medicine_id, user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=payload.facility_id, summary=f"Dispensed {payload.quantity:g} {med['unit']} of {med['name']} at {fac['name']} (FEFO)", details={"batches": used})
        return {"facility_name": fac["name"], "medicine_name": med["name"], "dispensed_quantity": payload.quantity, "batches_used": used}


def update_consumption_rate(payload: ConsumptionRateUpdateRequest, current_user: UserResponse) -> dict[str, Any]:
    """Update a facility's daily consumption burn rate in SQLite."""
    with get_db() as conn:
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.facility_id,)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.medicine_id,)).fetchone()
        if not fac or not med:
            raise HTTPException(status_code=404, detail="Facility or medicine not found.")
        conn.execute(
            """
            INSERT INTO facility_consumption (facility_id, medicine_id, daily_consumption_rate, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(facility_id, medicine_id)
            DO UPDATE SET daily_consumption_rate = excluded.daily_consumption_rate, updated_at = excluded.updated_at
            """,
            (payload.facility_id, payload.medicine_id, payload.daily_consumption_rate, utc_now_iso()),
        )
        record_audit_log(
            conn, event_type="CONSUMPTION_RATE_UPDATED", entity_type="facility_consumption",
            entity_id=payload.medicine_id, user_id=current_user.id, user_name=current_user.full_name,
            user_role=current_user.role, facility_id=payload.facility_id,
            summary=f"Updated {med['name']} burn rate at {fac['name']} to {payload.daily_consumption_rate:g} {med['unit']}/day",
            details={"daily_consumption_rate": payload.daily_consumption_rate},
        )
        return {"facility_id": payload.facility_id, "medicine_id": payload.medicine_id, "daily_consumption_rate": payload.daily_consumption_rate}


def add_inventory_batch(payload: AddBatchRequest, current_user: UserResponse) -> dict[str, Any]:
    """Add a new medicine batch to SQLite inventory."""
    with get_db() as conn:
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.facility_id,)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.medicine_id,)).fetchone()
        if not fac or not med:
            raise HTTPException(status_code=404, detail="Facility or medicine not found.")
        cur = conn.execute(
            "INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (payload.batch_code.strip(), payload.facility_id, payload.medicine_id, payload.quantity, payload.expiry_date, utc_now_iso(), payload.source_info),
        )
        batch_id = int(cur.lastrowid)
        record_audit_log(
            conn, event_type="BATCH_ADDED", entity_type="batch", entity_id=batch_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role,
            facility_id=payload.facility_id,
            summary=f"Received batch {payload.batch_code.strip()} (+{payload.quantity:g} {med['unit']} of {med['name']}, exp {payload.expiry_date}) at {fac['name']}",
            details={"batch_id": batch_id, "expiry_date": payload.expiry_date},
        )
        return {"batch_id": batch_id, "batch_code": payload.batch_code.strip(), "quantity": payload.quantity, "expiry_date": payload.expiry_date}
