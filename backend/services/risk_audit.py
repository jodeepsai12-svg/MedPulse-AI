"""Features 5, 18, and 20: AI Causal Decision Intelligence, anomaly detection, and crisis sandbox."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.config import (
    DEFAULT_USER_PREFERENCES,
    DIVERSION_CRITICAL_RATIO,
    DIVERSION_SPIKE_RATIO,
)
from backend.schemas import UserPreferences
from backend.services.fefo_coldchain import (
    compute_spoilage_alerts,
    compute_stockout_and_expiry,
    ven_rank,
)
from backend.services.forecasting import (
    compute_procurement_plan,
    compute_substitution_recommendations,
)
from backend.services.redistribution import (
    compute_milk_run_bundles,
    compute_transfer_recommendations,
)


def _get_coordinator_label(conn: sqlite3.Connection) -> str:
    """Fetch the regional coordinator display string from SQLite."""
    row = conn.execute(
        "SELECT lead_staff_name, name FROM facilities WHERE lead_staff_role = 'Regional Coordinator' LIMIT 1"
    ).fetchone()
    return f"{row['lead_staff_name']} ({row['name']})" if row else "Regional Coordinator"


def _build_transfer_insight(
    idx: int, rec: dict[str, Any], stockouts: list[dict[str, Any]], coord: str, critical_days: int
) -> dict[str, Any]:
    """Create a causal WHY/WHICH/HOW insight card for a redistribution transfer."""
    tgt = next((s for s in stockouts if s["facility_id"] == rec["target_facility_id"] and s["medicine_id"] == rec["medicine_id"]), None)
    rate, qty, med, unit = (tgt["daily_consumption_rate"] if tgt else 0.0), int(rec["recommended_quantity"]), rec["medicine_name"], rec["unit"]
    if rec["expiry_units_saved"] > 0:
        why = f"{rec['target_facility_name']} holds {rec['target_current_stock']:g} {unit} of {med} at {rate:g} {unit}/day (stockout in {rec['target_days_before']} days), while {rec['source_facility_name']} holds batch {rec['source_batch_code']} expiring {rec['batch_expiry_date']} ({rec['days_until_expiry']}d) with {int(rec['expiry_units_saved'])} {unit} excess."
        how = f"Approving & dispatching {qty} {unit} ({rec['transit_hours']:g}h transit, usable {rec['usable_units']:g}) lifts runway from {rec['target_days_before']}d to {rec['target_days_after']}d while preventing {int(rec['expiry_units_saved'])} expiry-waste {unit} (₹{rec['waste_value_saved_inr']:,.0f} saved). Donor buffer stays at {rec['donor_days_after']}d."
        title = f"FEFO Salvage Transfer: {med} -> {rec['target_facility_name']}"
    else:
        why = f"{rec['target_facility_name']} is down to {rec['target_current_stock']:g} {unit} of {med} ({rec['target_days_before']}d at {rate:g}/day), while {rec['source_facility_name']} holds surplus above its 21-day reserve."
        how = f"Redistributing {qty} {unit} ({rec['transit_hours']:g}h transit) extends coverage from {rec['target_days_before']}d to {rec['target_days_after']}d while keeping donor buffer at {rec['donor_days_after']}d."
        title = f"Surplus Redistribution: {med} -> {rec['target_facility_name']}"
    return {
        "id": f"AI-XFER-{idx:03d}", "severity": "CRITICAL" if rec["target_days_before"] <= critical_days else "HIGH",
        "ven_class": rec["ven_class"], "ven_label": rec["ven_label"], "requires_cold_chain": rec["requires_cold_chain"],
        "category": "REDISTRIBUTION", "title": title, "why": why, "how": how,
        "which": f"Source: {rec['source_facility_name']} ({rec['source_staff_name']}) | Target: {rec['target_facility_name']} ({rec['target_staff_name']}) | Batch: {rec['source_batch_code']} | Coordinator: {coord}",
        "action_type": "TRANSFER", "action_label": f"Approve & Dispatch {qty} {unit}",
        "action_payload": {"source_facility_id": rec["source_facility_id"], "target_facility_id": rec["target_facility_id"], "medicine_id": rec["medicine_id"], "source_batch_id": rec["source_batch_id"], "quantity": rec["recommended_quantity"], "rationale": rec["rationale"]},
    }


def _build_procurement_insight(
    idx: int,
    proc: dict[str, Any],
    stockouts: list[dict[str, Any]],
    coordinator_label: str,
    critical_days: int,
) -> dict[str, Any]:
    """Create a causal WHY/WHICH/HOW insight card for a required purchase order."""
    pair = next((s for s in stockouts if s["facility_id"] == proc["facility_id"] and s["medicine_id"] == proc["medicine_id"]), None)
    days_left = pair["days_to_stockout"] if pair else None
    days_txt = f"{days_left} days" if days_left is not None else "N/A"
    return {
        "id": f"AI-PROC-{idx:03d}",
        "severity": "CRITICAL" if (days_left is not None and days_left <= critical_days) else "MEDIUM",
        "ven_class": proc["ven_class"], "ven_label": proc["ven_label"],
        "requires_cold_chain": proc["requires_cold_chain"], "category": "PROCUREMENT",
        "title": f"Supplier Replenishment Needed: {proc['medicine_name']} at {proc['facility_name']}",
        "why": f"{proc['facility_name']} holds {proc['current_stock']:g} {proc['unit']} of {proc['medicine_name']} ({days_txt} at {proc['daily_consumption_rate']:g}/day), below ROP {proc['reorder_point']:g} ({proc['lead_time_days']}d lead + {proc['safety_stock_days']}d safety) with no peer surplus.",
        "which": f"Facility: {proc['facility_name']} ({proc['staff_name']}) | Medicine: {proc['medicine_name']} ({proc['medicine_code']}) | Oversight: {coordinator_label}",
        "how": f"Ordering {proc['recommended_order_qty']} {proc['unit']} (₹{proc['estimated_order_cost_inr']:,.0f}) restores {proc['target_cover_days']}-day cover ({proc['target_stock']:g} {proc['unit']}).",
        "action_type": "PROCURE", "action_label": f"Order {proc['recommended_order_qty']} {proc['unit']}",
        "action_payload": {"facility_id": proc["facility_id"], "medicine_id": proc["medicine_id"], "quantity": proc["recommended_order_qty"], "rationale": f"AI ROP replenishment: {proc['current_stock']:g} <= ROP {proc['reorder_point']:g}"},
    }


def compute_ai_insights(
    conn: sqlite3.Connection, prefs: UserPreferences | None = None, today: date | None = None
) -> list[dict[str, Any]]:
    """Feature 5: Plain-English WHY / WHICH / HOW causal decision intelligence."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs, today=today)
    recs = compute_transfer_recommendations(conn, prefs=prefs, today=today)
    procurement = compute_procurement_plan(conn, prefs=prefs, today=today, recs=recs)
    substitutions = compute_substitution_recommendations(conn, prefs=prefs, today=today, recs=recs)
    coord = _get_coordinator_label(conn)
    insights = [_build_transfer_insight(i, r, stockouts, coord, prefs.critical_days) for i, r in enumerate(recs, 1)]
    insights.extend(_build_procurement_insight(i, p, stockouts, coord, prefs.critical_days) for i, p in enumerate([x for x in procurement if x["status"] == "ORDER_REQUIRED"], 1))
    salvaged = {r["source_batch_id"] for r in recs if r["expiry_units_saved"] > 0}
    insights.extend({
        "id": f"AI-EXP-{i:03d}", "severity": "MEDIUM", "ven_class": b["ven_class"], "ven_label": b["ven_label"],
        "requires_cold_chain": b["requires_cold_chain"], "category": "EXPIRY_WATCH",
        "title": f"Unmatched FEFO Expiry Risk: {b['medicine_name']} ({b['batch_code']})",
        "why": f"Batch {b['batch_code']} expires in {b['days_until_expiry']}d ({b['expiry_date']}); only {b['expected_consumed_before_expiry']:g} {b['unit']} consumable locally.",
        "which": f"Facility: {b['facility_name']} ({b['staff_name']}) | Batch: {b['batch_code']}",
        "how": f"Prioritize FEFO dispensing for {int(b['at_risk_expiry_units'])} {b['unit']} to recover ₹{b['at_risk_value_inr']:,.0f}.",
        "action_type": "MONITOR", "action_label": "Flagged for FEFO Priority", "action_payload": {},
    } for i, b in enumerate([x for x in expiry if x["at_risk_expiry_units"] > 0 and x["batch_id"] not in salvaged], 1))
    insights.extend({
        "id": f"AI-SWAP-{i:03d}", "severity": "CRITICAL", "ven_class": s["ven_class"], "ven_label": s["ven_label"],
        "requires_cold_chain": False, "category": "THERAPEUTIC_SWAP",
        "title": f"Safe Medicine Swap: {s['primary_medicine_name']} -> {s['substitute_medicine_name']} at {s['facility_name']}",
        "why": f"{s['facility_name']} has {s['primary_stock']:g} {s['primary_unit']} ({s['primary_days_to_stockout']}d < 5d) with no viable transfer.",
        "which": f"Facility: {s['facility_name']} ({s['staff_name']}) | Swap: {s['primary_medicine_name']} -> {s['substitute_medicine_name']}",
        "how": f"Applying '{s['dose_rule']}' allocates {s['recommended_substitute_quantity']:g} {s['substitute_unit']} (+{s['bridge_days_gained']}d bridge).",
        "action_type": "MONITOR", "action_label": "Review in Safe Swaps Tab", "action_payload": {},
    } for i, s in enumerate(substitutions, 1))
    insights.sort(key=lambda item: (ven_rank(item.get("ven_class")), {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}.get(item["severity"], 3)))
    return insights


def compute_diversion_anomalies(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
) -> list[dict[str, Any]]:
    """Feature 18: Flag abnormal burn-rate spikes (>=1.8x peer average)."""
    stockouts, _ = compute_stockout_and_expiry(conn, prefs=prefs)
    by_med: dict[int, list[dict[str, Any]]] = {}
    for s in stockouts:
        by_med.setdefault(int(s["medicine_id"]), []).append(s)

    anomalies: list[dict[str, Any]] = []
    for med_id, rows in by_med.items():
        rates = [r["daily_consumption_rate"] for r in rows if r["daily_consumption_rate"] > 0]
        if len(rates) < 2:
            continue
        avg = sum(rates) / len(rates)
        for r in rows:
            ratio = round(r["daily_consumption_rate"] / avg, 2) if avg > 0 else 1.0
            if ratio >= DIVERSION_SPIKE_RATIO:
                anomalies.append({
                    "facility_id": r["facility_id"], "facility_code": r["facility_code"],
                    "facility_name": r["facility_name"], "staff_name": r["staff_name"],
                    "medicine_id": med_id, "medicine_name": r["medicine_name"],
                    "daily_rate": r["daily_consumption_rate"], "network_avg_rate": round(avg, 2),
                    "spike_ratio": ratio,
                    "severity": "CRITICAL" if ratio >= DIVERSION_CRITICAL_RATIO else "HIGH",
                    "summary": f"{r['facility_name']} burn rate ({r['daily_consumption_rate']}/d) is {ratio}x the network average ({avg:.2f}/d) for {r['medicine_name']}.",
                })
    return anomalies


def compute_counterfactual_sandbox(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
) -> dict[str, Any]:
    """Feature 20: Compare With MedPulse AI vs Without MedPulse AI baseline outcomes."""
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    recs = compute_transfer_recommendations(conn, prefs=prefs)
    milk_runs = compute_milk_run_bundles(conn, recs)
    spoilage = compute_spoilage_alerts(conn)
    disp = conn.execute(
        "SELECT COALESCE(SUM(expiry_units_saved), 0) AS exp_saved, COALESCE(SUM(days_gained_target), 0) AS days_gained FROM transfers"
    ).fetchone()

    exp_inr = sum(float(r["waste_value_saved_inr"]) for r in recs)
    milk_inr = sum(float(b["transport_cost_saved_inr"]) for b in milk_runs)
    return {
        "without_medpulse": {
            "critical_stockouts": sum(1 for s in stockouts if s["severity"] == "CRITICAL"),
            "expiry_waste_exposure_inr": round(sum(float(b["at_risk_value_inr"]) for b in expiry), 2),
            "spoilage_exposure_inr": round(sum(float(a["at_risk_spoilage_value_inr"]) for a in spoilage), 2),
            "separate_logistics_overhead_inr": round(milk_inr, 2),
        },
        "with_medpulse": {
            "stockout_days_protected": round(sum(float(r["days_gained_target"]) for r in recs) + float(disp["days_gained"]), 2),
            "expiry_units_salvaged": round(sum(float(r["expiry_units_saved"]) for r in recs) + float(disp["exp_saved"]), 2),
            "expiry_waste_saved_inr": round(exp_inr, 2),
            "milk_run_transport_saved_inr": round(milk_inr, 2),
            "total_value_protected_inr": round(exp_inr + milk_inr, 2),
        },
    }
