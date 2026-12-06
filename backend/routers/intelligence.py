"""Intelligence API routes for dashboard, stockouts, expiry, procurement, and sandbox."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from backend.services.auth_service import CurrentUser
from backend.services.dashboard_service import build_dashboard_payload
from backend.services.inventory_queries import (
    get_ai_insights_payload,
    get_counterfactual_payload,
    get_expiry_payload,
    get_procurement_payload,
    get_stockouts_payload,
)

router = APIRouter(prefix="/api", tags=["Intelligence"])
LimitParam = Annotated[int, Query(ge=1, le=500)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.get("/dashboard")
def get_dashboard(
    current_user: CurrentUser,
    facility_id: int | None = None,
) -> dict[str, Any]:
    """Return unified live dashboard payload computed strictly from SQLite state."""
    return build_dashboard_payload(current_user.preferences, facility_id=facility_id)


@router.get("/stockouts")
def get_stockouts(
    current_user: CurrentUser,
    facility_id: int | None = None,
    limit: LimitParam = 200,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """Feature 1: Predictive Stockout Intelligence."""
    return get_stockouts_payload(current_user.preferences, facility_id, limit, offset)


@router.get("/expiry")
def get_expiry_intelligence(
    current_user: CurrentUser,
    facility_id: int | None = None,
    limit: LimitParam = 200,
    offset: OffsetParam = 0,
) -> dict[str, Any]:
    """Feature 2: Batch-level FEFO Expiry Intelligence."""
    return get_expiry_payload(current_user.preferences, facility_id, limit, offset)


@router.get("/procurement")
def get_procurement_plan(
    current_user: CurrentUser,
    facility_id: int | None = None,
    limit: LimitParam = 200,
    offset: OffsetParam = 0,
) -> dict[str, list[dict[str, Any]]]:
    """Feature 4: Intelligent Procurement Planning."""
    return get_procurement_payload(current_user.preferences, facility_id, limit, offset)


@router.get("/ai-insights")
def get_ai_insights(current_user: CurrentUser) -> dict[str, list[dict[str, Any]]]:
    """Feature 5: AI Decision Intelligence plain-English causal explainers."""
    return get_ai_insights_payload(current_user.preferences)


@router.get("/sandbox/counterfactual")
def get_counterfactual_sandbox(current_user: CurrentUser) -> dict[str, Any]:
    """Feature 20: Counterfactual What-If Crisis Sandbox comparison."""
    return get_counterfactual_payload(current_user.preferences)
