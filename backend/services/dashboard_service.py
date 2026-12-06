"""Dashboard aggregation and intelligence query services."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.database import get_db
from backend.schemas import UserPreferences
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


def _fetch_static_ledgers(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Fetch facilities, medicines, routes, surges, and scheduled admissions."""
    return {
        "facilities": [
            dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()
        ],
        "medicines": [
            dict(r) for r in conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()
        ],
        "routes": [
            dict(r)
            for r in conn.execute(
                "SELECT r.*, sf.code AS source_code, sf.name AS source_name, tf.code AS target_code, tf.name AS target_name FROM facility_routes r JOIN facilities sf ON r.source_facility_id = sf.id JOIN facilities tf ON r.target_facility_id = tf.id ORDER BY sf.code, tf.code"
            ).fetchall()
        ],
        "surges": [
            dict(r) for r in conn.execute("SELECT * FROM outbreak_surges ORDER BY id").fetchall()
        ],
        "admissions": [
            dict(r)
            for r in conn.execute(
                "SELECT sa.*, f.code AS facility_code, f.name AS facility_name, m.name AS medicine_name, m.unit FROM scheduled_admissions sa JOIN facilities f ON sa.facility_id = f.id JOIN medicines m ON sa.medicine_id = m.id WHERE sa.is_active = 1 ORDER BY sa.scheduled_days_ahead ASC, sa.id DESC"
            ).fetchall()
        ],
    }


def _fetch_tx_ledgers(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Fetch recent swaps, transfers, purchase orders, and audit logs."""
    return {
        "swap_history": [
            dict(r)
            for r in conn.execute(
                "SELECT sa.*, f.name AS facility_name, m1.name AS primary_medicine_name, m1.unit AS primary_unit, m2.name AS substitute_medicine_name, m2.unit AS substitute_unit, u.full_name AS approved_by_name, u.role AS approved_by_role FROM substitution_approvals sa JOIN facilities f ON sa.facility_id = f.id JOIN medicines m1 ON sa.primary_medicine_id = m1.id JOIN medicines m2 ON sa.substitute_medicine_id = m2.id JOIN users u ON sa.approved_by_user_id = u.id ORDER BY sa.id DESC LIMIT 25"
            ).fetchall()
        ],
        "recent_transfers": [
            dict(r)
            for r in conn.execute(
                "SELECT t.*, m.name AS medicine_name, m.unit, sf.name AS source_facility_name, tf.name AS target_facility_name, u.full_name AS approved_by_name, u.role AS approved_by_role FROM transfers t JOIN medicines m ON t.medicine_id = m.id JOIN facilities sf ON t.source_facility_id = sf.id JOIN facilities tf ON t.target_facility_id = tf.id JOIN users u ON t.approved_by_user_id = u.id ORDER BY t.id DESC LIMIT 25"
            ).fetchall()
        ],
        "procurement_orders": [
            dict(r)
            for r in conn.execute(
                "SELECT p.*, m.name AS medicine_name, m.unit, f.name AS facility_name, u.full_name AS approved_by_name, u.role AS approved_by_role FROM procurement_orders p JOIN medicines m ON p.medicine_id = m.id JOIN facilities f ON p.facility_id = f.id JOIN users u ON p.approved_by_user_id = u.id ORDER BY p.id DESC LIMIT 25"
            ).fetchall()
        ],
        "audit_logs": [
            dict(r)
            for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 30").fetchall()
        ],
    }


def enrich_facilities(
    facilities: list[dict[str, Any]],
    stockouts: list[dict[str, Any]],
    expiry: list[dict[str, Any]],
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
    req_proc = [p for p in f_proc if p["status"] == "ORDER_REQUIRED"]
    return {
        "total_facilities": len(ledgers["facilities"]),
        "total_medicines": len(ledgers["medicines"]),
        "total_usable_units": round(sum(s["current_stock"] for s in f_stock), 2),
        "critical_stockouts": sum(1 for s in f_stock if s["severity"] == "CRITICAL"),
        "warning_stockouts": sum(1 for s in f_stock if s["severity"] == "WARNING"),
        "at_risk_expiry_units": round(sum(e["at_risk_expiry_units"] for e in f_exp), 2),
        "at_risk_expiry_value_inr": round(sum(e["at_risk_value_inr"] for e in f_exp), 2),
        "recommended_transfers": len(f_recs),
        "salvageable_expiry_units": round(sum(r["expiry_units_saved"] for r in f_recs), 2),
        "procurement_orders_needed": len(req_proc),
        "procurement_estimated_inr": round(sum(p["estimated_order_cost_inr"] for p in req_proc), 2),
        "completed_transfers_count": len(ledgers["recent_transfers"]),
        "safe_swaps_available": len(f_subs),
        "vital_critical_count": sum(
            1 for s in f_stock if s["ven_class"] == "V" and s["severity"] == "CRITICAL"
        ),
        "spoilage_risk_units": round(sum(a["at_risk_spoilage_units"] for a in spoilage), 2),
        "milk_run_savings_inr": round(sum(b["transport_cost_saved_inr"] for b in milk_runs), 2),
        "active_surges_count": sum(1 for s in ledgers["surges"] if s["is_active"]),
        "disrupted_routes_count": sum(1 for r in ledgers["routes"] if r["is_disrupted"]),
    }


def _compute_analytics(conn: sqlite3.Connection, prefs: UserPreferences) -> dict[str, Any]:
    """Compute all intelligence and simulation datasets for the dashboard."""
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    recs = compute_transfer_recommendations(conn, prefs=prefs)
    return {
        "stockouts": stockouts,
        "expiry": expiry,
        "recs": recs,
        "proc": compute_procurement_plan(conn, prefs=prefs, recs=recs),
        "subs": compute_substitution_recommendations(conn, prefs=prefs, recs=recs),
        "spoilage": compute_spoilage_alerts(conn),
        "milk_runs": compute_milk_run_bundles(conn, recs),
        "anomalies": compute_diversion_anomalies(conn, prefs=prefs),
        "counterfactual": compute_counterfactual_sandbox(conn, prefs=prefs),
        "ai_insights": compute_ai_insights(conn, prefs=prefs),
    }


def _filter_datasets(
    data: dict[str, Any], facility_id: int | None
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """Filter stockouts, expiry, procurement, transfers, and swaps by facility."""
    return (
        [s for s in data["stockouts"] if facility_id is None or s["facility_id"] == facility_id],
        [e for e in data["expiry"] if facility_id is None or e["facility_id"] == facility_id],
        [p for p in data["proc"] if facility_id is None or p["facility_id"] == facility_id],
        [
            r
            for r in data["recs"]
            if facility_id is None
            or facility_id in (r["source_facility_id"], r["target_facility_id"])
        ],
        [s for s in data["subs"] if facility_id is None or s["facility_id"] == facility_id],
    )


def _assemble_dashboard(
    ledgers: dict[str, list[dict[str, Any]]],
    data: dict[str, Any],
    facility_id: int | None,
) -> dict[str, Any]:
    """Filter dashboard datasets by facility and assemble the final response."""
    f_stock, f_exp, f_proc, f_recs, f_subs = _filter_datasets(data, facility_id)
    enrich_facilities(ledgers["facilities"], data["stockouts"], data["expiry"])
    kpis = _build_kpis(
        ledgers, f_stock, f_exp, f_recs, f_proc, f_subs, data["spoilage"], data["milk_runs"]
    )
    return {
        "kpis": kpis,
        "facilities": ledgers["facilities"],
        "medicines": ledgers["medicines"],
        "stockouts": f_stock,
        "expiry_batches": f_exp,
        "transfer_recommendations": f_recs,
        "procurement_plan": f_proc,
        "substitutions": f_subs,
        "substitution_history": ledgers["swap_history"],
        "routes": ledgers["routes"],
        "spoilage_alerts": data["spoilage"],
        "milk_run_bundles": data["milk_runs"],
        "diversion_anomalies": data["anomalies"],
        "counterfactual": data["counterfactual"],
        "surges": ledgers["surges"],
        "admissions": ledgers["admissions"],
        "ai_insights": data["ai_insights"],
        "recent_transfers": ledgers["recent_transfers"],
        "procurement_orders": ledgers["procurement_orders"],
        "audit_logs": ledgers["audit_logs"],
    }


def build_dashboard_payload(
    prefs: UserPreferences, facility_id: int | None = None
) -> dict[str, Any]:
    """Compute unified live dashboard payload from SQLite state."""
    with get_db() as conn:
        ledgers = {**_fetch_static_ledgers(conn), **_fetch_tx_ledgers(conn)}
        data = _compute_analytics(conn, prefs)
    return _assemble_dashboard(ledgers, data, facility_id)
