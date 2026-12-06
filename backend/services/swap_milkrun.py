"""Features 8 & 12: Preflight validation, therapeutic swap approvals, and milk-run facade."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import HTTPException

from backend.database import (
    fetch_facility_and_medicine,
    fetch_or_404,
    get_db,
    record_audit_log,
    utc_now_iso,
)
from backend.schemas import (
    ApproveSubstitutionRequest,
    UserResponse,
    ValidateTransferRequest,
)
from backend.services.fefo_coldchain import evaluate_transfer_guardrails
from backend.services.milkrun import compute_milk_run_bundles

__all__ = [
    "approve_substitution",
    "compute_milk_run_bundles",
    "validate_transfer_preflight",
]


def validate_transfer_preflight(payload: ValidateTransferRequest) -> dict[str, Any]:
    """Run Features 6, 7, 10, 14, 16, and 17 guardrails without mutating SQLite."""
    if payload.source_facility_id == payload.target_facility_id:
        return {
            "found": False,
            "can_dispatch": False,
            "block_reasons": ["Source and target facilities must be different."],
        }
    with get_db() as conn:
        return evaluate_transfer_guardrails(
            conn,
            source_facility_id=payload.source_facility_id,
            target_facility_id=payload.target_facility_id,
            medicine_id=payload.medicine_id,
            source_batch_id=payload.source_batch_id,
            quantity=payload.quantity,
        )


def _deduct_substitute_fefo(
    conn: sqlite3.Connection, fac_id: int, sub_id: int, sub_name: str, fac_name: str, needed: float
) -> None:
    """Deduct substitute stock via FEFO or raise 400 if insufficient."""
    batches = conn.execute(
        "SELECT * FROM batches WHERE facility_id = ? AND medicine_id = ? AND quantity > 0 AND is_quarantined = 0 ORDER BY expiry_date ASC, id ASC",
        (fac_id, sub_id),
    ).fetchall()
    avail = sum(float(b["quantity"]) for b in batches)
    if avail < needed:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient {sub_name} stock at {fac_name}: {avail:g} available, {needed:g} required.",
        )
    rem = needed
    for b in batches:
        if rem <= 0:
            break
        take = min(float(b["quantity"]), rem)
        conn.execute(
            "UPDATE batches SET quantity = ? WHERE id = ?",
            (round(float(b["quantity"]) - take, 4), int(b["id"])),
        )
        rem = round(rem - take, 4)


def _record_substitution(
    conn: sqlite3.Connection,
    payload: ApproveSubstitutionRequest,
    fac: sqlite3.Row,
    pri: sqlite3.Row,
    sub: sqlite3.Row,
    rule: sqlite3.Row,
    needed: float,
    user: UserResponse,
    now: str,
) -> int:
    """Persist substitution approval row and write audit log."""
    cur = conn.execute(
        "INSERT INTO substitution_approvals (facility_id, primary_medicine_id, substitute_medicine_id, primary_quantity_equivalent, substitute_quantity_allocated, dose_rule, pharmacist_notes, approved_by_user_id, approved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            payload.facility_id,
            payload.primary_medicine_id,
            payload.substitute_medicine_id,
            payload.primary_quantity_equivalent,
            needed,
            rule["dose_rule"],
            payload.pharmacist_notes.strip(),
            user.id,
            now,
        ),
    )
    swap_id = int(cur.lastrowid)
    record_audit_log(
        conn,
        event_type="SUBSTITUTION_APPROVED",
        entity_type="substitution_approval",
        entity_id=swap_id,
        user_id=user.id,
        user_name=user.full_name,
        user_role=user.role,
        facility_id=payload.facility_id,
        summary=f"Approved therapeutic swap at {fac['name']}: {needed:g} {sub['unit']} of {sub['name']} for {payload.primary_quantity_equivalent:g} {pri['unit']} of {pri['name']}",
        details={"swap_id": swap_id, "dose_rule": rule["dose_rule"]},
    )
    return swap_id


def _swap_response(
    swap_id: int,
    fac_name: str,
    pri_name: str,
    sub_name: str,
    payload: ApproveSubstitutionRequest,
    needed: float,
    dose_rule: str,
    approver: str,
    now: str,
) -> dict[str, Any]:
    """Assemble therapeutic substitution API response."""
    return {
        "swap_id": swap_id,
        "facility_name": fac_name,
        "primary_medicine_name": pri_name,
        "substitute_medicine_name": sub_name,
        "primary_quantity_equivalent": payload.primary_quantity_equivalent,
        "substitute_quantity_allocated": needed,
        "dose_rule": dose_rule,
        "pharmacist_notes": payload.pharmacist_notes.strip(),
        "approved_by": approver,
        "approved_at": now,
    }


def _load_swap_rule(
    conn: sqlite3.Connection, payload: ApproveSubstitutionRequest
) -> tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row, sqlite3.Row]:
    """Load facility, medicines, and clinical equivalence rule or raise HTTP 400/404."""
    fac, pri = fetch_facility_and_medicine(conn, payload.facility_id, payload.primary_medicine_id)
    sub = fetch_or_404(conn, "medicines", payload.substitute_medicine_id, "Substitute medicine")
    rule = conn.execute(
        "SELECT * FROM therapeutic_substitutes WHERE primary_medicine_id = ? AND substitute_medicine_id = ?",
        (payload.primary_medicine_id, payload.substitute_medicine_id),
    ).fetchone()
    if not rule:
        raise HTTPException(
            status_code=400,
            detail="No approved clinical equivalence rule exists for this medicine pair.",
        )
    return fac, pri, sub, rule


def approve_substitution(
    payload: ApproveSubstitutionRequest, current_user: UserResponse
) -> dict[str, Any]:
    """Feature 8: Approve a therapeutic substitute with pharmacist sign-off and FEFO deduction."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        fac, pri, sub, rule = _load_swap_rule(conn, payload)
        needed = round(payload.primary_quantity_equivalent * float(rule["conversion_ratio"]), 4)
        _deduct_substitute_fefo(
            conn,
            payload.facility_id,
            payload.substitute_medicine_id,
            sub["name"],
            fac["name"],
            needed,
        )
        now = utc_now_iso()
        swap_id = _record_substitution(
            conn, payload, fac, pri, sub, rule, needed, current_user, now
        )
        return _swap_response(
            swap_id,
            fac["name"],
            pri["name"],
            sub["name"],
            payload,
            needed,
            rule["dose_rule"],
            current_user.full_name,
            now,
        )
