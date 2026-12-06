"""Procurement execution and immutable audit log routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from backend.database import get_db
from backend.schemas import CreateProcurementOrderRequest, UserResponse
from backend.services.auth_service import get_current_user
from backend.services.inventory_ops import (
    create_procurement_order,
    receive_procurement_order,
)

router = APIRouter(prefix="/api", tags=["Procurement & Audit"])


@router.get("/procurement/orders")
def list_procurement_orders(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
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


@router.post("/procurement/order", status_code=201)
def place_procurement_order(
    payload: CreateProcurementOrderRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Approve and persist a procurement purchase order in SQLite."""
    return create_procurement_order(payload, current_user)


@router.post("/procurement/{order_id}/receive")
def mark_procurement_received(
    order_id: int,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Receive an ordered PO into SQLite batch inventory."""
    return receive_procurement_order(order_id, current_user)


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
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
