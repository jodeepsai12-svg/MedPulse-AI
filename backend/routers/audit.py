"""Procurement execution and immutable audit log routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from backend.schemas import CreateProcurementOrderRequest
from backend.services.audit_service import (
    list_audit_logs_page,
    list_procurement_orders_page,
)
from backend.services.auth_service import CurrentUser
from backend.services.inventory_ops import (
    create_procurement_order,
    receive_procurement_order,
)

router = APIRouter(prefix="/api", tags=["Procurement & Audit"])
LimitParam = Annotated[int, Query(ge=1, le=500)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.get("/procurement/orders")
def list_procurement_orders(
    _: CurrentUser,
    limit: LimitParam = 100,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """List persisted purchase orders with approving user attribution."""
    return list_procurement_orders_page(limit, offset)


@router.post("/procurement/order", status_code=201)
def place_procurement_order(
    payload: CreateProcurementOrderRequest,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Approve and persist a procurement purchase order in SQLite."""
    return create_procurement_order(payload, current_user)


@router.post("/procurement/{order_id}/receive")
def mark_procurement_received(order_id: int, current_user: CurrentUser) -> dict[str, Any]:
    """Receive an ordered PO into SQLite batch inventory."""
    return receive_procurement_order(order_id, current_user)


@router.get("/audit-logs")
def list_audit_logs(
    _: CurrentUser,
    limit: LimitParam = 100,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """Return immutable SQLite audit log entries."""
    return list_audit_logs_page(limit, offset)
