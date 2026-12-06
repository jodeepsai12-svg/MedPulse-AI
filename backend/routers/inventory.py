"""Facility, medicine, and batch inventory routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from backend.schemas import (
    AddBatchRequest,
    ConsumeStockRequest,
    ConsumptionRateUpdateRequest,
)
from backend.services.auth_service import CurrentUser
from backend.services.inventory_ops import (
    add_inventory_batch,
    consume_stock_fefo,
    update_consumption_rate,
)
from backend.services.inventory_queries import (
    list_batches_payload,
    list_facilities_payload,
    list_medicines_payload,
)

router = APIRouter(prefix="/api", tags=["Inventory"])
LimitParam = Annotated[int, Query(ge=1, le=500)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.get("/facilities")
def get_facilities(current_user: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Return all facilities with live dynamically computed inventory health metrics."""
    return list_facilities_payload(current_user.preferences)


@router.get("/medicines")
def get_medicines(_: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Return all tracked essential clinical medicines."""
    return list_medicines_payload()


@router.get("/batches")
def get_batches(
    current_user: CurrentUser,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    limit: LimitParam = 200,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """Return batch-level inventory sorted by FEFO risk."""
    return list_batches_payload(
        current_user.preferences,
        facility_id,
        medicine_id,
        limit,
        offset,
    )


@router.post("/inventory/batches", status_code=201)
def create_batch(payload: AddBatchRequest, current_user: CurrentUser) -> dict[str, Any]:
    """Receive a new medicine batch into SQLite inventory."""
    return add_inventory_batch(payload, current_user)


@router.post("/inventory/consume")
def dispense_stock(payload: ConsumeStockRequest, current_user: CurrentUser) -> dict[str, Any]:
    """Dispense stock using FEFO batch deduction."""
    return consume_stock_fefo(payload, current_user)


@router.patch("/inventory/consumption-rate")
def patch_consumption_rate(
    payload: ConsumptionRateUpdateRequest,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Update a facility's daily consumption burn rate for a medicine."""
    return update_consumption_rate(payload, current_user)
