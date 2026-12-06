"""Facility, medicine, and batch inventory routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from backend.database import get_db
from backend.schemas import (
    AddBatchRequest,
    ConsumeStockRequest,
    ConsumptionRateUpdateRequest,
    UserResponse,
)
from backend.services.auth_service import get_current_user
from backend.services.fefo_coldchain import compute_stockout_and_expiry
from backend.services.inventory_ops import (
    add_inventory_batch,
    consume_stock_fefo,
    update_consumption_rate,
)

router = APIRouter(prefix="/api", tags=["Inventory"])


@router.get("/facilities")
def get_facilities(current_user: UserResponse = Depends(get_current_user)) -> dict[str, list[dict[str, Any]]]:
    """Return all facilities with live dynamically computed inventory health metrics."""
    with get_db() as conn:
        facilities = [dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()]
        stockouts, expiry = compute_stockout_and_expiry(conn, prefs=current_user.preferences)

    for fac in facilities:
        fac_rows = [s for s in stockouts if s["facility_id"] == fac["id"]]
        fac_exp = [e for e in expiry if e["facility_id"] == fac["id"]]
        fac["total_units"] = round(sum(s["current_stock"] for s in fac_rows), 2)
        fac["critical_count"] = sum(1 for s in fac_rows if s["severity"] == "CRITICAL")
        fac["warning_count"] = sum(1 for s in fac_rows if s["severity"] == "WARNING")
        fac["at_risk_expiry_units"] = round(sum(e["at_risk_expiry_units"] for e in fac_exp), 2)
        fac["at_risk_value_inr"] = round(sum(e["at_risk_value_inr"] for e in fac_exp), 2)
    return {"facilities": facilities}


@router.get("/medicines")
def get_medicines(_: UserResponse = Depends(get_current_user)) -> dict[str, list[dict[str, Any]]]:
    """Return all tracked essential clinical medicines."""
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()
    return {"medicines": [dict(r) for r in rows]}


@router.get("/batches")
def get_batches(
    facility_id: int | None = Query(default=None),
    medicine_id: int | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    """Return batch-level inventory sorted by FEFO risk."""
    with get_db() as conn:
        _, expiry = compute_stockout_and_expiry(conn, prefs=current_user.preferences)
    if facility_id is not None:
        expiry = [b for b in expiry if b["facility_id"] == facility_id]
    if medicine_id is not None:
        expiry = [b for b in expiry if b["medicine_id"] == medicine_id]
    return {"batches": expiry[offset : offset + limit]}


@router.post("/inventory/batches", status_code=201)
def create_batch(payload: AddBatchRequest, current_user: UserResponse = Depends(get_current_user)) -> dict[str, Any]:
    """Receive a new medicine batch into SQLite inventory."""
    return add_inventory_batch(payload, current_user)


@router.post("/inventory/consume")
def dispense_stock(payload: ConsumeStockRequest, current_user: UserResponse = Depends(get_current_user)) -> dict[str, Any]:
    """Dispense stock using FEFO batch deduction."""
    return consume_stock_fefo(payload, current_user)


@router.patch("/inventory/consumption-rate")
def patch_consumption_rate(
    payload: ConsumptionRateUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Update a facility's daily consumption burn rate for a medicine."""
    return update_consumption_rate(payload, current_user)
