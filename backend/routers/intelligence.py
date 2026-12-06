"""Intelligence API routes for dashboard, stockouts, expiry, procurement, and sandbox."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from backend.database import get_db
from backend.schemas import UserResponse
from backend.services.auth_service import get_current_user
from backend.services.fefo_coldchain import compute_spoilage_alerts, compute_stockout_and_expiry
from backend.services.forecasting import (
    compute_procurement_plan,
    compute_substitution_recommendations,
)
from backend.services.redistribution import (
    compute_milk_run_bundles,
    compute_transfer_recommendations,
)
from backend.services.risk_audit import (
    compute_ai_insights,
    compute_counterfactual_sandbox,
    compute_diversion_anomalies,
)

router = APIRouter(prefix="/api", tags=["Intelligence"])


def _fetch_ledgers(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Fetch static tables and recent operational ledgers in a single connection."""
    return {
        "facilities": [dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()],
        "medicines": [dict(r) for r in conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()],
        "routes": [dict(r) for r in conn.execute("SELECT r.*, sf.code AS source_code, sf.name AS source_name, tf.code AS target_code, tf.name AS target_name FROM facility_routes r JOIN facilities sf ON r.source_facility_id = sf.id JOIN facilities tf ON r.target_facility_id = tf.id ORDER BY sf.code, tf.code").fetchall()],
        "surges": [dict(r) for r in conn.execute("SELECT * FROM outbreak_surges ORDER BY id").fetchall()],
        "admissions": [dict(r) for r in conn.execute("SELECT sa.*, f.code AS facility_code, f.name AS facility_name, m.name AS medicine_name, m.unit FROM scheduled_admissions sa JOIN facilities f ON sa.facility_id = f.id JOIN medicines m ON sa.medicine_id = m.id WHERE sa.is_active = 1 ORDER BY sa.scheduled_days_ahead ASC, sa.id DESC").fetchall()],
        "swap_history": [dict(r) for r in conn.execute("SELECT sa.*, f.name AS facility_name, m1.name AS primary_medicine_name, m1.unit AS primary_unit, m2.name AS substitute_medicine_name, m2.unit AS substitute_unit, u.full_name AS approved_by_name, u.role AS approved_by_role FROM substitution_approvals sa JOIN facilities f ON sa.facility_id = f.id JOIN medicines m1 ON sa.primary_medicine_id = m1.id JOIN medicines m2 ON sa.substitute_medicine_id = m2.id JOIN users u ON sa.approved_by_user_id = u.id ORDER BY sa.id DESC LIMIT 25").fetchall()],
        "recent_transfers": [dict(r) for r in conn.execute("SELECT t.*, m.name AS medicine_name, m.unit, sf.name AS source_facility_name, tf.name AS target_facility_name, u.full_name AS approved_by_name, u.role AS approved_by_role FROM transfers t JOIN medicines m ON t.medicine_id = m.id JOIN facilities sf ON t.source_facility_id = sf.id JOIN facilities tf ON t.target_facility_id = tf.id JOIN users u ON t.approved_by_user_id = u.id ORDER BY t.id DESC LIMIT 25").fetchall()],
        "procurement_orders": [dict(r) for r in conn.execute("SELECT p.*, m.name AS medicine_name, m.unit, f.name AS facility_name, u.full_name AS approved_by_name, u.role AS approved_by_role FROM procurement_orders p JOIN medicines m ON p.medicine_id = m.id JOIN facilities f ON p.facility_id = f.id JOIN users u ON p.approved_by_user_id = u.id ORDER BY p.id DESC LIMIT 25").fetchall()],
        "audit_logs": [dict(r) for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 30").fetchall()],
    }


def _enrich_facilities(
    facilities: list[dict[str, Any]], stockouts: list[dict[str, Any]], expiry: list[dict[str, Any]]
) -> None:
    """Attach live stock, critical alert, and expiry metrics to each facility card."""
    for fac in facilities:
        f_rows = [s for s in stockouts if s["facility_id"] == fac["id"]]
        f_exp = [e for e in expiry if e["facility_id"] == fac["id"]]
        fac["total_units"] = round(sum(s["current_stock"] for s in f_rows), 2)
        fac["critical_count"] = sum(1 for s in f_rows if s["severity"] == "CRITICAL")
        fac["warning_count"] = sum(1 for s in f_rows if s["severity"] == "WARNING")
        fac["at_risk_expiry_units"] = round(sum(e["at_risk_expiry_units"] for e in f_exp), 2)
        fac["at_risk_value_inr"] = round(sum(e["at_risk_value_inr"] for e in f_exp), 2)


def _build_kpis(
    ledgers: dict[str, list[dict[str, Any]]],
    f_stock: list[dict[str, Any]],
    f_exp: list[dict[str, Any]],
    f_recs: list[dict[str, Any]],
    f_proc: list[dict[str, Any]],
    f_subs: list[dict[str, Any]],
    spoilage: list[dict[str, Any]],
    milk_runs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble live summary KPI counts and monetary totals."""
    return {
        "total_facilities": len(ledgers["facilities"]), "total_medicines": len(ledgers["medicines"]),
        "total_usable_units": round(sum(s["current_stock"] for s in f_stock), 2),
        "critical_stockouts": sum(1 for s in f_stock if s["severity"] == "CRITICAL"),
        "warning_stockouts": sum(1 for s in f_stock if s["severity"] == "WARNING"),
        "at_risk_expiry_units": round(sum(e["at_risk_expiry_units"] for e in f_exp), 2),
        "at_risk_expiry_value_inr": round(sum(e["at_risk_value_inr"] for e in f_exp), 2),
        "recommended_transfers": len(f_recs),
        "salvageable_expiry_units": round(sum(r["expiry_units_saved"] for r in f_recs), 2),
        "procurement_orders_needed": sum(1 for p in f_proc if p["status"] == "ORDER_REQUIRED"),
        "procurement_estimated_inr": round(sum(p["estimated_order_cost_inr"] for p in f_proc if p["status"] == "ORDER_REQUIRED"), 2),
        "completed_transfers_count": len(ledgers["recent_transfers"]),
        "safe_swaps_available": len(f_subs),
        "vital_critical_count": sum(1 for s in f_stock if s["ven_class"] == "V" and s["severity"] == "CRITICAL"),
        "spoilage_risk_units": round(sum(a["at_risk_spoilage_units"] for a in spoilage), 2),
        "milk_run_savings_inr": round(sum(b["transport_cost_saved_inr"] for b in milk_runs), 2),
        "active_surges_count": sum(1 for s in ledgers["surges"] if s["is_active"]),
        "disrupted_routes_count": sum(1 for r in ledgers["routes"] if r["is_disrupted"]),
    }


@router.get("/dashboard")
def get_dashboard(
    facility_id: int | None = Query(default=None),
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Return unified live dashboard payload computed strictly from SQLite state."""
    prefs = current_user.preferences
    with get_db() as conn:
        ledgers = _fetch_ledgers(conn)
        stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
        recs = compute_transfer_recommendations(conn, prefs=prefs)
        proc = compute_procurement_plan(conn, prefs=prefs, recs=recs)
        subs = compute_substitution_recommendations(conn, prefs=prefs, recs=recs)
        spoilage, milk_runs = compute_spoilage_alerts(conn), compute_milk_run_bundles(conn, recs)
        anomalies, counterfactual, ai_insights = compute_diversion_anomalies(conn, prefs=prefs), compute_counterfactual_sandbox(conn, prefs=prefs), compute_ai_insights(conn, prefs=prefs)

    f_stock = [s for s in stockouts if facility_id is None or s["facility_id"] == facility_id]
    f_exp = [e for e in expiry if facility_id is None or e["facility_id"] == facility_id]
    f_proc = [p for p in proc if facility_id is None or p["facility_id"] == facility_id]
    f_recs = [r for r in recs if facility_id is None or facility_id in (r["source_facility_id"], r["target_facility_id"])]
    f_subs = [s for s in subs if facility_id is None or s["facility_id"] == facility_id]
    _enrich_facilities(ledgers["facilities"], stockouts, expiry)
    return {
        "kpis": _build_kpis(ledgers, f_stock, f_exp, f_recs, f_proc, f_subs, spoilage, milk_runs),
        "facilities": ledgers["facilities"], "medicines": ledgers["medicines"],
        "stockouts": f_stock, "expiry_batches": f_exp, "transfer_recommendations": f_recs,
        "procurement_plan": f_proc, "substitutions": f_subs, "substitution_history": ledgers["swap_history"],
        "routes": ledgers["routes"], "spoilage_alerts": spoilage, "milk_run_bundles": milk_runs,
        "diversion_anomalies": anomalies, "counterfactual": counterfactual,
        "surges": ledgers["surges"], "admissions": ledgers["admissions"], "ai_insights": ai_insights,
        "recent_transfers": ledgers["recent_transfers"], "procurement_orders": ledgers["procurement_orders"], "audit_logs": ledgers["audit_logs"],
    }


@router.get("/stockouts")
def get_stockouts(
    facility_id: int | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    """Feature 1: Predictive Stockout Intelligence."""
    with get_db() as conn:
        stockouts, _ = compute_stockout_and_expiry(conn, prefs=current_user.preferences)
    if facility_id is not None:
        stockouts = [s for s in stockouts if s["facility_id"] == facility_id]
    return {"stockouts": stockouts[offset : offset + limit]}


@router.get("/expiry")
def get_expiry_intelligence(
    facility_id: int | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Feature 2: Batch-level FEFO Expiry Intelligence."""
    with get_db() as conn:
        _, expiry = compute_stockout_and_expiry(conn, prefs=current_user.preferences)
    if facility_id is not None:
        expiry = [b for b in expiry if b["facility_id"] == facility_id]
    return {
        "expiry_batches": expiry[offset : offset + limit],
        "total_at_risk_units": round(sum(b["at_risk_expiry_units"] for b in expiry), 2),
        "total_at_risk_value_inr": round(sum(b["at_risk_value_inr"] for b in expiry), 2),
    }


@router.get("/procurement")
def get_procurement_plan(
    facility_id: int | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    """Feature 4: Intelligent Procurement Planning."""
    with get_db() as conn:
        plan = compute_procurement_plan(conn, prefs=current_user.preferences)
    if facility_id is not None:
        plan = [p for p in plan if p["facility_id"] == facility_id]
    return {"procurement_plan": plan[offset : offset + limit]}


@router.get("/ai-insights")
def get_ai_insights(current_user: UserResponse = Depends(get_current_user)) -> dict[str, list[dict[str, Any]]]:
    """Feature 5: AI Decision Intelligence plain-English causal explainers."""
    with get_db() as conn:
        return {"ai_insights": compute_ai_insights(conn, prefs=current_user.preferences)}


@router.get("/sandbox/counterfactual")
def get_counterfactual_sandbox(current_user: UserResponse = Depends(get_current_user)) -> dict[str, Any]:
    """Feature 20: Counterfactual What-If Crisis Sandbox comparison."""
    with get_db() as conn:
        return compute_counterfactual_sandbox(conn, prefs=current_user.preferences)
