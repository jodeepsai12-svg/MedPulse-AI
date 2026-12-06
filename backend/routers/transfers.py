"""Redistribution, guardrails, routes, and therapeutic substitution routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from backend.schemas import (
    ApproveSubstitutionRequest,
    ApproveTransferRequest,
    ValidateTransferRequest,
)
from backend.services.audit_service import (
    get_transfer_challan_payload,
    get_transfer_recommendations_payload,
    list_routes_payload,
    list_substitutions_payload,
    list_transfers_page,
    record_coordinator_signoff,
)
from backend.services.auth_service import CurrentUser
from backend.services.redistribution import (
    approve_and_dispatch_transfer,
    approve_substitution,
    validate_transfer_preflight,
)

router = APIRouter(prefix="/api", tags=["Redistribution & Guardrails"])
LimitParam = Annotated[int, Query(ge=1, le=500)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.get("/transfers/recommendations")
def get_transfer_recommendations(current_user: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Return dynamic FEFO and surplus redistribution recommendations with guardrails."""
    return get_transfer_recommendations_payload(current_user.preferences)


@router.post("/transfers/validate")
def validate_transfer(payload: ValidateTransferRequest, _: CurrentUser) -> dict[str, Any]:
    """Run pre-flight checks for viability, donor shield, and cold-chain guardrails."""
    return validate_transfer_preflight(payload)


@router.get("/transfers")
def list_transfers(
    _: CurrentUser,
    limit: LimitParam = 100,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """Return persisted transfer history with user attribution."""
    return list_transfers_page(limit, offset)


@router.post("/transfers/approve", status_code=201)
def approve_transfer(payload: ApproveTransferRequest, current_user: CurrentUser) -> dict[str, Any]:
    """Atomically execute transfer, enforce guardrails, update SQLite, and log audit."""
    return approve_and_dispatch_transfer(payload, current_user)


@router.post("/transfers/{transfer_id}/coordinator-signoff")
def coordinator_signoff(transfer_id: int, current_user: CurrentUser) -> dict[str, Any]:
    """Feature 19: Record dual-tier Regional Coordinator sign-off on a transfer."""
    return record_coordinator_signoff(transfer_id, current_user)


@router.get("/transfers/{transfer_id}/challan")
def get_transfer_challan(transfer_id: int, _: CurrentUser) -> dict[str, dict[str, Any]]:
    """Feature 19: Generate structured Digital Transfer Challan for download."""
    return get_transfer_challan_payload(transfer_id)


@router.get("/routes")
def list_routes(_: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Return Bengaluru hospital courier routes with transit and cold-chain capabilities."""
    return list_routes_payload()


@router.get("/substitutions")
def get_substitutions(current_user: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Feature 8: Return recommended safe therapeutic swaps and approval history."""
    return list_substitutions_payload(current_user.preferences)


@router.post("/substitutions/approve", status_code=201)
def approve_clinical_substitution(
    payload: ApproveSubstitutionRequest,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Feature 8: Approve and record a pharmacist-signed therapeutic substitution."""
    return approve_substitution(payload, current_user)
