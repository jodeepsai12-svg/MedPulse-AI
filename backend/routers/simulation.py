"""Simulation & operational control routes: thermal, disruptions, surges, admissions, quarantine."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from backend.schemas import (
    BatchQuarantineRequest,
    CreateAdmissionRequest,
    FacilityThermalUpdateRequest,
    RouteDisruptionUpdateRequest,
    SupplierDelayRequest,
    ToggleSurgeRequest,
)
from backend.services.auth_service import CurrentUser
from backend.services.simulation_service import (
    create_scheduled_admission,
    list_scheduled_admissions,
    list_surge_scenarios,
    set_batch_quarantine_state,
    toggle_surge_scenario,
    update_facility_thermal_state,
    update_medicine_supplier_delay,
    update_route_disruption_state,
)

router = APIRouter(prefix="/api", tags=["Simulation & Operations"])
LimitParam = Annotated[int, Query(ge=1, le=500)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.patch("/facilities/{facility_id}/thermal")
def update_facility_thermal(
    facility_id: int,
    payload: FacilityThermalUpdateRequest,
    current_user: CurrentUser,
) -> dict[str, dict[str, Any]]:
    """Feature 11: Update facility fridge reliability and heatwave alert status."""
    return update_facility_thermal_state(facility_id, payload, current_user)


@router.patch("/routes/{route_id}/disruption")
def update_route_disruption(
    route_id: int,
    payload: RouteDisruptionUpdateRequest,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Feature 14: Toggle flood/roadblock disruption on a Bengaluru courier route."""
    return update_route_disruption_state(route_id, payload, current_user)


@router.get("/surges")
def list_surges(_: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Feature 13: List outbreak/seasonal demand surge scenarios."""
    return list_surge_scenarios()


@router.patch("/surges/{surge_id}")
def toggle_surge(
    surge_id: int,
    payload: ToggleSurgeRequest,
    current_user: CurrentUser,
) -> dict[str, dict[str, Any]]:
    """Feature 13: Activate or deactivate an outbreak/seasonal surge multiplier."""
    return toggle_surge_scenario(surge_id, payload, current_user)


@router.get("/admissions")
def list_admissions(
    _: CurrentUser,
    limit: LimitParam = 100,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """Feature 15: List scheduled surgeries, maternity admissions, and chronic cycles."""
    return list_scheduled_admissions(limit, offset)


@router.post("/admissions", status_code=201)
def create_admission(payload: CreateAdmissionRequest, current_user: CurrentUser) -> dict[str, Any]:
    """Feature 15: Schedule a surgery, maternity admission, or chronic cycle."""
    return create_scheduled_admission(payload, current_user)


@router.patch("/batches/{batch_id}/quarantine")
def toggle_batch_quarantine(
    batch_id: int,
    payload: BatchQuarantineRequest,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Feature 17: Quarantine or release a medicine batch."""
    return set_batch_quarantine_state(batch_id, payload, current_user)


@router.patch("/medicines/{medicine_id}/delay")
def update_supplier_delay(
    medicine_id: int,
    payload: SupplierDelayRequest,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Feature 18: Shift supplier lead time by delay days and recalculate ROP."""
    return update_medicine_supplier_delay(medicine_id, payload, current_user)
