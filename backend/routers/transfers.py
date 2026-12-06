"""Redistribution, guardrails, routes, and therapeutic substitution routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.database import get_db, record_audit_log, utc_now_iso
from backend.schemas import (
    ApproveSubstitutionRequest,
    ApproveTransferRequest,
    UserResponse,
    ValidateTransferRequest,
)
from backend.services.auth_service import get_current_user
from backend.services.forecasting import compute_substitution_recommendations
from backend.services.redistribution import (
    approve_and_dispatch_transfer,
    approve_substitution,
    compute_transfer_recommendations,
    validate_transfer_preflight,
)

router = APIRouter(prefix="/api", tags=["Redistribution & Guardrails"])


@router.get("/transfers/recommendations")
def get_transfer_recommendations(
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return dynamic FEFO and surplus redistribution recommendations with guardrails."""
    with get_db() as conn:
        recs = compute_transfer_recommendations(conn, prefs=current_user.preferences)
    return {"recommendations": recs}


@router.post("/transfers/validate")
def validate_transfer(
    payload: ValidateTransferRequest,
    _: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Run pre-flight checks for viability, donor shield, and cold-chain guardrails."""
    return validate_transfer_preflight(payload)


@router.get("/transfers")
def list_transfers(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return persisted transfer history with user attribution."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT t.*, m.name AS medicine_name, m.unit, m.ven_class, m.requires_cold_chain,
                   sf.name AS source_facility_name, tf.name AS target_facility_name,
                   u.full_name AS approved_by_name, u.role AS approved_by_role
            FROM transfers t
            JOIN medicines m ON t.medicine_id = m.id
            JOIN facilities sf ON t.source_facility_id = sf.id
            JOIN facilities tf ON t.target_facility_id = tf.id
            JOIN users u ON t.approved_by_user_id = u.id
            ORDER BY t.id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
    return {"transfers": [dict(r) for r in rows]}


@router.post("/transfers/approve", status_code=201)
def approve_transfer(
    payload: ApproveTransferRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Atomically execute transfer, enforce guardrails, update SQLite, and log audit."""
    return approve_and_dispatch_transfer(payload, current_user)


@router.post("/transfers/{transfer_id}/coordinator-signoff")
def coordinator_signoff(transfer_id: int, current_user: UserResponse = Depends(get_current_user)) -> dict[str, Any]:
    """Feature 19: Record dual-tier Regional Coordinator sign-off on a transfer."""
    if current_user.role not in ("Regional Coordinator", "Admin"):
        raise HTTPException(status_code=403, detail="Only Regional Coordinator or Admin can perform dual-tier sign-off.")
    with get_db() as conn:
        xfer = conn.execute("SELECT * FROM transfers WHERE id = ?", (transfer_id,)).fetchone()
        if not xfer:
            raise HTTPException(status_code=404, detail="Transfer not found.")
        now = utc_now_iso()
        conn.execute("UPDATE transfers SET coordinator_approved_by_id = ?, coordinator_approved_at = ? WHERE id = ?", (current_user.id, now, transfer_id))
        record_audit_log(
            conn, event_type="COORDINATOR_SIGNOFF", entity_type="transfer", entity_id=transfer_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role,
            facility_id=int(xfer["target_facility_id"]),
            summary=f"Dual-tier coordinator sign-off on transfer #{transfer_id} ({xfer['challan_number']})",
        )
        return {"transfer_id": transfer_id, "challan_number": xfer["challan_number"], "coordinator_approved_by": current_user.full_name, "coordinator_approved_at": now}


@router.get("/transfers/{transfer_id}/challan")
def get_transfer_challan(
    transfer_id: int,
    _: UserResponse = Depends(get_current_user),
) -> dict[str, dict[str, Any]]:
    """Feature 19: Generate structured Digital Transfer Challan for download."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT t.*, m.name AS medicine_name, m.code AS medicine_code, m.unit,
                   sf.name AS source_facility_name, sf.lead_staff_name AS source_staff,
                   tf.name AS target_facility_name, tf.lead_staff_name AS target_staff,
                   u.full_name AS approved_by_name, u.role AS approved_by_role,
                   cu.full_name AS coordinator_name
            FROM transfers t
            JOIN medicines m ON t.medicine_id = m.id
            JOIN facilities sf ON t.source_facility_id = sf.id
            JOIN facilities tf ON t.target_facility_id = tf.id
            JOIN users u ON t.approved_by_user_id = u.id
            LEFT JOIN users cu ON t.coordinator_approved_by_id = cu.id
            WHERE t.id = ?
            """,
            (transfer_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Transfer not found.")
        return {"challan": dict(row)}


@router.get("/routes")
def list_routes(_: UserResponse = Depends(get_current_user)) -> dict[str, list[dict[str, Any]]]:
    """Return Bengaluru hospital courier routes with transit and cold-chain capabilities."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT r.*, sf.code AS source_code, sf.name AS source_name,
                   tf.code AS target_code, tf.name AS target_name
            FROM facility_routes r
            JOIN facilities sf ON r.source_facility_id = sf.id
            JOIN facilities tf ON r.target_facility_id = tf.id
            ORDER BY sf.code, tf.code
            """
        ).fetchall()
    return {"routes": [dict(r) for r in rows]}


@router.get("/substitutions")
def get_substitutions(current_user: UserResponse = Depends(get_current_user)) -> dict[str, list[dict[str, Any]]]:
    """Feature 8: Return recommended safe therapeutic swaps and approval history."""
    with get_db() as conn:
        recs = compute_substitution_recommendations(conn, prefs=current_user.preferences)
        history = conn.execute(
            """
            SELECT sa.*, f.name AS facility_name,
                   m1.name AS primary_medicine_name, m1.unit AS primary_unit,
                   m2.name AS substitute_medicine_name, m2.unit AS substitute_unit,
                   u.full_name AS approved_by_name, u.role AS approved_by_role
            FROM substitution_approvals sa
            JOIN facilities f ON sa.facility_id = f.id
            JOIN medicines m1 ON sa.primary_medicine_id = m1.id
            JOIN medicines m2 ON sa.substitute_medicine_id = m2.id
            JOIN users u ON sa.approved_by_user_id = u.id
            ORDER BY sa.id DESC
            """
        ).fetchall()
    return {"substitutions": recs, "history": [dict(r) for r in history]}


@router.post("/substitutions/approve", status_code=201)
def approve_clinical_substitution(
    payload: ApproveSubstitutionRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Feature 8: Approve and record a pharmacist-signed therapeutic substitution."""
    return approve_substitution(payload, current_user)
