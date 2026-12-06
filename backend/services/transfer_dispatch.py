"""Atomic transfer dispatch execution and SQLite batch movement."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from fastapi import HTTPException, status

from backend.database import (
    fetch_facility_and_medicine,
    fetch_or_404,
    get_db,
    record_audit_log,
    utc_now_iso,
)
from backend.schemas import ApproveTransferRequest, UserResponse
from backend.services.batch_ledger import execute_stock_move_with_metrics
from backend.services.fefo_coldchain import evaluate_transfer_guardrails


def _insert_transfer_record(
    conn: sqlite3.Connection,
    payload: ApproveTransferRequest,
    src_batch: sqlite3.Row,
    guard: dict[str, Any],
    metrics: tuple[float, float],
    current_user: UserResponse,
    now: str,
) -> tuple[int, str]:
    """Insert transfer row and assign formatted Digital Transfer Challan number."""
    days_gained, exp_saved = metrics
    coord_id = current_user.id if current_user.role in ("Regional Coordinator", "Admin") else None
    cur = conn.execute(
        "INSERT INTO transfers (medicine_id, source_facility_id, target_facility_id, source_batch_id, batch_code, quantity, expiry_date, status, rationale, days_gained_target, expiry_units_saved, transit_hours, usable_units, donor_days_before, donor_days_after, cold_chain_verified, coordinator_approved_by_id, coordinator_approved_at, approved_by_user_id, approved_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'DISPATCHED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            payload.medicine_id,
            payload.source_facility_id,
            payload.target_facility_id,
            int(src_batch["id"]),
            src_batch["batch_code"],
            payload.quantity,
            src_batch["expiry_date"],
            payload.rationale,
            days_gained,
            exp_saved,
            guard["transit_hours"],
            guard["usable_units"],
            guard["donor_days_before"] or 0.0,
            guard["donor_days_after"] or 0.0,
            1 if guard["cold_chain_ok"] else 0,
            coord_id,
            now if coord_id else None,
            current_user.id,
            now,
        ),
    )
    tid = int(cur.lastrowid)
    challan_no = f"CHLN-{date.today().year}-{tid:04d}"
    conn.execute("UPDATE transfers SET challan_number = ? WHERE id = ?", (challan_no, tid))
    return tid, challan_no


def _dispatch_response(
    tid: int,
    challan_no: str,
    med: sqlite3.Row,
    src_batch: sqlite3.Row,
    payload: ApproveTransferRequest,
    guard: dict[str, Any],
    names: tuple[str, str, str],
    stats: tuple[float, float, float, float],
    now: str,
) -> dict[str, Any]:
    """Build transfer dispatch API response payload."""
    src_name, tgt_name, approver = names
    b_days, a_days, days_gained, exp_saved = stats
    return {
        "transfer_id": tid,
        "challan_number": challan_no,
        "status": "DISPATCHED",
        "medicine_name": med["name"],
        "batch_code": src_batch["batch_code"],
        "quantity": payload.quantity,
        "usable_units": guard["usable_units"],
        "viability_status": guard["viability_status"],
        "viability_reason": guard["viability_reason"],
        "donor_days_before": guard["donor_days_before"],
        "donor_days_after": guard["donor_days_after"],
        "cold_chain_status": guard["cold_chain_status"],
        "source_facility_name": src_name,
        "target_facility_name": tgt_name,
        "target_days_before": b_days,
        "target_days_after": a_days,
        "days_gained_target": days_gained,
        "expiry_units_saved": exp_saved,
        "approved_by": approver,
        "approved_at": now,
    }


def _validate_dispatch_inputs(
    conn: sqlite3.Connection, payload: ApproveTransferRequest
) -> tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row, sqlite3.Row, dict[str, Any]]:
    """Validate entities and guardrails before mutating SQLite stock."""
    src_fac, med = fetch_facility_and_medicine(
        conn, payload.source_facility_id, payload.medicine_id
    )
    tgt_fac = fetch_or_404(conn, "facilities", payload.target_facility_id, "Target facility")
    src_batch = conn.execute(
        "SELECT * FROM batches WHERE id = ? AND facility_id = ? AND medicine_id = ?",
        (payload.source_batch_id, payload.source_facility_id, payload.medicine_id),
    ).fetchone()
    if not src_batch:
        raise HTTPException(status_code=404, detail="Source batch not found.")
    guard = evaluate_transfer_guardrails(
        conn,
        source_facility_id=payload.source_facility_id,
        target_facility_id=payload.target_facility_id,
        medicine_id=payload.medicine_id,
        source_batch_id=payload.source_batch_id,
        quantity=payload.quantity,
    )
    if not guard["can_dispatch"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=" | ".join(guard["block_reasons"])
        )
    return src_fac, tgt_fac, med, src_batch, guard


def _log_dispatch_audit(
    conn: sqlite3.Connection,
    tid: int,
    ch: str,
    payload: ApproveTransferRequest,
    med: sqlite3.Row,
    src_batch: sqlite3.Row,
    src_name: str,
    tgt_name: str,
    guard: dict[str, Any],
    exp_saved: float,
    user: UserResponse,
) -> None:
    """Record transfer dispatch event in immutable SQLite audit log."""
    record_audit_log(
        conn,
        event_type="TRANSFER_APPROVED",
        entity_type="transfer",
        entity_id=tid,
        user_id=user.id,
        user_name=user.full_name,
        user_role=user.role,
        facility_id=payload.target_facility_id,
        summary=f"Approved & dispatched {payload.quantity:g} {med['unit']} of {med['name']} (batch {src_batch['batch_code']}) from {src_name} to {tgt_name}",
        details={
            "challan_number": ch,
            "usable_units": guard["usable_units"],
            "expiry_units_saved": exp_saved,
        },
    )


def _record_and_audit(
    conn: sqlite3.Connection,
    payload: ApproveTransferRequest,
    src_batch: sqlite3.Row,
    med: sqlite3.Row,
    src_name: str,
    tgt_name: str,
    guard: dict[str, Any],
    metrics: tuple[float, float],
    user: UserResponse,
    now: str,
) -> tuple[int, str]:
    """Insert transfer row and record audit log entry."""
    tid, ch = _insert_transfer_record(conn, payload, src_batch, guard, metrics, user, now)
    _log_dispatch_audit(
        conn, tid, ch, payload, med, src_batch, src_name, tgt_name, guard, metrics[1], user
    )
    return tid, ch


def _execute_transfer_tx(
    conn: sqlite3.Connection,
    payload: ApproveTransferRequest,
    current_user: UserResponse,
    entities: tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row, sqlite3.Row, dict[str, Any]],
) -> dict[str, Any]:
    """Execute stock move, transfer insert, and audit logging inside transaction."""
    src_fac, tgt_fac, med, src_batch, guard = entities
    now = utc_now_iso()
    stats = execute_stock_move_with_metrics(
        conn,
        src_batch,
        src_fac["name"],
        payload.source_facility_id,
        payload.target_facility_id,
        payload.medicine_id,
        payload.quantity,
        current_user.preferences,
        now,
    )
    tid, ch = _record_and_audit(
        conn,
        payload,
        src_batch,
        med,
        src_fac["name"],
        tgt_fac["name"],
        guard,
        (stats[2], stats[3]),
        current_user,
        now,
    )
    names = (src_fac["name"], tgt_fac["name"], current_user.full_name)
    return _dispatch_response(tid, ch, med, src_batch, payload, guard, names, stats, now)


def approve_and_dispatch_transfer(
    payload: ApproveTransferRequest, current_user: UserResponse
) -> dict[str, Any]:
    """Atomically execute transfer, enforce guardrails, update SQLite, and log audit."""
    if payload.source_facility_id == payload.target_facility_id:
        raise HTTPException(
            status_code=400, detail="Source and target facilities must be different."
        )
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        entities = _validate_dispatch_inputs(conn, payload)
        return _execute_transfer_tx(conn, payload, current_user, entities)
