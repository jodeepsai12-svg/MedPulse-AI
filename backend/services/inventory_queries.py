"""Read-only inventory and intelligence query services."""

from __future__ import annotations

from typing import Any

from backend.database import get_db
from backend.schemas import UserPreferences
from backend.services.dashboard_service import enrich_facilities
from backend.services.fefo_coldchain import compute_stockout_and_expiry
from backend.services.forecasting import compute_procurement_plan
from backend.services.risk_audit import compute_ai_insights, compute_counterfactual_sandbox


def list_facilities_payload(prefs: UserPreferences) -> dict[str, list[dict[str, Any]]]:
    """Return all facilities with live dynamically computed inventory health metrics."""
    with get_db() as conn:
        facilities = [
            dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()
        ]
        stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    enrich_facilities(facilities, stockouts, expiry)
    return {"facilities": facilities}


def list_medicines_payload() -> dict[str, list[dict[str, Any]]]:
    """Return all tracked essential clinical medicines."""
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()
    return {"medicines": [dict(r) for r in rows]}


def list_batches_payload(
    prefs: UserPreferences,
    facility_id: int | None,
    medicine_id: int | None,
    limit: int,
    offset: int,
) -> dict[str, list[dict[str, Any]]]:
    """Return paginated batch-level inventory sorted by FEFO risk."""
    with get_db() as conn:
        _, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    if facility_id is not None:
        expiry = [b for b in expiry if b["facility_id"] == facility_id]
    if medicine_id is not None:
        expiry = [b for b in expiry if b["medicine_id"] == medicine_id]
    return {"batches": expiry[offset : offset + limit]}


def get_stockouts_payload(
    prefs: UserPreferences, facility_id: int | None, limit: int, offset: int
) -> dict[str, list[dict[str, Any]]]:
    """Return paginated predictive stockout rows."""
    with get_db() as conn:
        stockouts, _ = compute_stockout_and_expiry(conn, prefs=prefs)
    if facility_id is not None:
        stockouts = [s for s in stockouts if s["facility_id"] == facility_id]
    return {"stockouts": stockouts[offset : offset + limit]}


def get_expiry_payload(
    prefs: UserPreferences, facility_id: int | None, limit: int, offset: int
) -> dict[str, Any]:
    """Return paginated batch-level FEFO expiry intelligence."""
    with get_db() as conn:
        _, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    if facility_id is not None:
        expiry = [b for b in expiry if b["facility_id"] == facility_id]
    return {
        "expiry_batches": expiry[offset : offset + limit],
        "total_at_risk_units": round(sum(b["at_risk_expiry_units"] for b in expiry), 2),
        "total_at_risk_value_inr": round(sum(b["at_risk_value_inr"] for b in expiry), 2),
    }


def get_procurement_payload(
    prefs: UserPreferences, facility_id: int | None, limit: int, offset: int
) -> dict[str, list[dict[str, Any]]]:
    """Return paginated intelligent procurement plan."""
    with get_db() as conn:
        plan = compute_procurement_plan(conn, prefs=prefs)
    if facility_id is not None:
        plan = [p for p in plan if p["facility_id"] == facility_id]
    return {"procurement_plan": plan[offset : offset + limit]}


def get_ai_insights_payload(prefs: UserPreferences) -> dict[str, list[dict[str, Any]]]:
    """Return plain-English causal AI decision intelligence explainers."""
    with get_db() as conn:
        return {"ai_insights": compute_ai_insights(conn, prefs=prefs)}


def get_counterfactual_payload(prefs: UserPreferences) -> dict[str, Any]:
    """Return counterfactual crisis sandbox comparison."""
    with get_db() as conn:
        return compute_counterfactual_sandbox(conn, prefs=prefs)
