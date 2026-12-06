"""Query and governance services for procurement, audit logs, transfers, and routes."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from backend.database import fetch_or_404, get_db, record_audit_log, utc_now_iso
from backend.schemas import UserPreferences, UserResponse
from backend.seed_data import DEMO_PASSWORD
from backend.services.forecasting import compute_substitution_recommendations
from backend.services.redistribution import compute_transfer_recommendations


def list_registration_facilities() -> dict[str, list[dict[str, Any]]]:
    """Return public list of healthcare facilities for sign-up assignment."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, code, name, location, facility_type FROM facilities ORDER BY code"
        ).fetchall()
    return {"facilities": [dict(r) for r in rows]}


def list_demo_accounts() -> dict[str, Any]:
    """Return pre-seeded demo account hints for evaluation sign-in."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT u.email, u.full_name, u.role, u.is_demo_user, f.code AS facility_code, f.name AS facility_name FROM users u LEFT JOIN facilities f ON u.facility_id = f.id WHERE u.email LIKE '%@medpulse.in' ORDER BY u.is_demo_user DESC, f.code ASC"
        ).fetchall()
    return {"demo_password": DEMO_PASSWORD, "accounts": [dict(r) for r in rows]}


def list_procurement_orders_page(limit: int, offset: int) -> dict[str, list[dict[str, Any]]]:
    """List persisted purchase orders with approving user attribution."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT p.*, m.name AS medicine_name, m.unit,
                   f.name AS facility_name,
                   u.full_name AS approved_by_name, u.role AS approved_by_role
            FROM procurement_orders p
            JOIN medicines m ON p.medicine_id = m.id
            JOIN facilities f ON p.facility_id = f.id
            JOIN users u ON p.approved_by_user_id = u.id
            ORDER BY p.id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
    return {"orders": [dict(r) for r in rows]}


def list_audit_logs_page(limit: int, offset: int) -> dict[str, list[dict[str, Any]]]:
    """Return immutable SQLite audit log entries."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT a.*, f.name AS facility_name
            FROM audit_logs a
            LEFT JOIN facilities f ON a.facility_id = f.id
            ORDER BY a.id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
    return {"audit_logs": [dict(r) for r in rows]}


def get_transfer_recommendations_payload(
    prefs: UserPreferences,
) -> dict[str, list[dict[str, Any]]]:
    """Return dynamic FEFO and surplus redistribution recommendations with guardrails."""
    with get_db() as conn:
        recs = compute_transfer_recommendations(conn, prefs=prefs)
    return {"recommendations": recs}


def list_transfers_page(limit: int, offset: int) -> dict[str, list[dict[str, Any]]]:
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


def record_coordinator_signoff(transfer_id: int, current_user: UserResponse) -> dict[str, Any]:
    """Feature 19: Record dual-tier Regional Coordinator sign-off on a transfer."""
    if current_user.role not in ("Regional Coordinator", "Admin"):
        raise HTTPException(
            status_code=403,
            detail="Only Regional Coordinator or Admin can perform dual-tier sign-off.",
        )
    with get_db() as conn:
        xfer = fetch_or_404(conn, "transfers", transfer_id, "Transfer")
        now = utc_now_iso()
        conn.execute(
            "UPDATE transfers SET coordinator_approved_by_id = ?, coordinator_approved_at = ? WHERE id = ?",
            (current_user.id, now, transfer_id),
        )
        record_audit_log(
            conn,
            event_type="COORDINATOR_SIGNOFF",
            entity_type="transfer",
            entity_id=transfer_id,
            user_id=current_user.id,
            user_name=current_user.full_name,
            user_role=current_user.role,
            facility_id=int(xfer["target_facility_id"]),
            summary=f"Dual-tier coordinator sign-off on transfer #{transfer_id} ({xfer['challan_number']})",
        )
        return {
            "transfer_id": transfer_id,
            "challan_number": xfer["challan_number"],
            "coordinator_approved_by": current_user.full_name,
            "coordinator_approved_at": now,
        }


def get_transfer_challan_payload(transfer_id: int) -> dict[str, dict[str, Any]]:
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


def list_routes_payload() -> dict[str, list[dict[str, Any]]]:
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


def list_substitutions_payload(prefs: UserPreferences) -> dict[str, list[dict[str, Any]]]:
    """Feature 8: Return recommended safe therapeutic swaps and approval history."""
    with get_db() as conn:
        recs = compute_substitution_recommendations(conn, prefs=prefs)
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
