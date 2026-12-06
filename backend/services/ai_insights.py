"""Feature 5: AI Causal Decision Intelligence plain-English insight generation."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import DEFAULT_USER_PREFERENCES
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
from backend.services.redistribution import compute_transfer_recommendations


def _get_coordinator_label(conn: sqlite3.Connection) -> str:
    """Fetch the regional coordinator display string from SQLite."""
    row = conn.execute(
        "SELECT lead_staff_name, name FROM facilities WHERE lead_staff_role = 'Regional Coordinator' LIMIT 1"
    ).fetchone()
    return f"{row['lead_staff_name']} ({row['name']})" if row else "Regional Coordinator"


def _transfer_copy(rec: dict[str, Any], rate: float) -> tuple[str, str, str]:
    """Build title, why, and how strings for a redistribution insight."""
    qty, med, unit = int(rec["recommended_quantity"]), rec["medicine_name"], rec["unit"]
    if rec["expiry_units_saved"] > 0:
        return (
            f"FEFO Salvage Transfer: {med} -> {rec['target_facility_name']}",
            f"{rec['target_facility_name']} holds {rec['target_current_stock']:g} {unit} of {med} at {rate:g} {unit}/day (stockout in {rec['target_days_before']} days), while {rec['source_facility_name']} holds batch {rec['source_batch_code']} expiring {rec['batch_expiry_date']} ({rec['days_until_expiry']}d) with {int(rec['expiry_units_saved'])} {unit} excess.",
            f"Approving & dispatching {qty} {unit} ({rec['transit_hours']:g}h transit, usable {rec['usable_units']:g}) lifts runway from {rec['target_days_before']}d to {rec['target_days_after']}d while preventing {int(rec['expiry_units_saved'])} expiry-waste {unit} (₹{rec['waste_value_saved_inr']:,.0f} saved). Donor buffer stays at {rec['donor_days_after']}d.",
        )
    return (
        f"Surplus Redistribution: {med} -> {rec['target_facility_name']}",
        f"{rec['target_facility_name']} is down to {rec['target_current_stock']:g} {unit} of {med} ({rec['target_days_before']}d at {rate:g}/day), while {rec['source_facility_name']} holds surplus above its 21-day reserve.",
        f"Redistributing {qty} {unit} ({rec['transit_hours']:g}h transit) extends coverage from {rec['target_days_before']}d to {rec['target_days_after']}d while keeping donor buffer at {rec['donor_days_after']}d.",
    )


def _build_transfer_insight(
    idx: int, rec: dict[str, Any], stockouts: list[dict[str, Any]], coord: str, critical_days: int
) -> dict[str, Any]:
    """Create a causal WHY/WHICH/HOW insight card for a redistribution transfer."""
    tgt = next(
        (
            s
            for s in stockouts
            if s["facility_id"] == rec["target_facility_id"]
            and s["medicine_id"] == rec["medicine_id"]
        ),
        None,
    )
    rate = tgt["daily_consumption_rate"] if tgt else 0.0
    title, why, how = _transfer_copy(rec, rate)
    return {
        "id": f"AI-XFER-{idx:03d}",
        "severity": "CRITICAL" if rec["target_days_before"] <= critical_days else "HIGH",
        "ven_class": rec["ven_class"],
        "ven_label": rec["ven_label"],
        "requires_cold_chain": rec["requires_cold_chain"],
        "category": "REDISTRIBUTION",
        "title": title,
        "why": why,
        "how": how,
        "which": f"Source: {rec['source_facility_name']} ({rec['source_staff_name']}) | Target: {rec['target_facility_name']} ({rec['target_staff_name']}) | Batch: {rec['source_batch_code']} | Coordinator: {coord}",
        "action_type": "TRANSFER",
        "action_label": f"Approve & Dispatch {int(rec['recommended_quantity'])} {rec['unit']}",
        "action_payload": {
            "source_facility_id": rec["source_facility_id"],
            "target_facility_id": rec["target_facility_id"],
            "medicine_id": rec["medicine_id"],
            "source_batch_id": rec["source_batch_id"],
            "quantity": rec["recommended_quantity"],
            "rationale": rec["rationale"],
        },
    }


def _build_procurement_insight(
    idx: int,
    proc: dict[str, Any],
    stockouts: list[dict[str, Any]],
    coordinator_label: str,
    critical_days: int,
) -> dict[str, Any]:
    """Create a causal WHY/WHICH/HOW insight card for a required purchase order."""
    pair = next(
        (
            s
            for s in stockouts
            if s["facility_id"] == proc["facility_id"] and s["medicine_id"] == proc["medicine_id"]
        ),
        None,
    )
    days_left = pair["days_to_stockout"] if pair else None
    days_txt = f"{days_left} days" if days_left is not None else "N/A"
    sev = "CRITICAL" if (days_left is not None and days_left <= critical_days) else "MEDIUM"
    return {
        "id": f"AI-PROC-{idx:03d}",
        "severity": sev,
        "ven_class": proc["ven_class"],
        "ven_label": proc["ven_label"],
        "requires_cold_chain": proc["requires_cold_chain"],
        "category": "PROCUREMENT",
        "title": f"Supplier Replenishment Needed: {proc['medicine_name']} at {proc['facility_name']}",
        "why": f"{proc['facility_name']} holds {proc['current_stock']:g} {proc['unit']} of {proc['medicine_name']} ({days_txt} at {proc['daily_consumption_rate']:g}/day), below ROP {proc['reorder_point']:g} ({proc['lead_time_days']}d lead + {proc['safety_stock_days']}d safety) with no peer surplus.",
        "which": f"Facility: {proc['facility_name']} ({proc['staff_name']}) | Medicine: {proc['medicine_name']} ({proc['medicine_code']}) | Oversight: {coordinator_label}",
        "how": f"Ordering {proc['recommended_order_qty']} {proc['unit']} (₹{proc['estimated_order_cost_inr']:,.0f}) restores {proc['target_cover_days']}-day cover ({proc['target_stock']:g} {proc['unit']}).",
        "action_type": "PROCURE",
        "action_label": f"Approve PO ({proc['recommended_order_qty']} {proc['unit']})",
        "action_payload": {
            "facility_id": proc["facility_id"],
            "medicine_id": proc["medicine_id"],
            "quantity": proc["recommended_order_qty"],
            "rationale": f"AI ROP Replenishment: stock {proc['current_stock']} <= ROP {proc['reorder_point']}",
        },
    }


def _spoilage_insight(i: int, a: dict[str, Any]) -> dict[str, Any]:
    """Build causal insight dict for a cold-chain spoilage alert."""
    return {
        "id": f"AI-COLD-{i:03d}",
        "severity": "CRITICAL" if a["risk_level"] == "CRITICAL" else "HIGH",
        "ven_class": "V",
        "ven_label": "Vital",
        "requires_cold_chain": True,
        "category": "COLD_CHAIN_SPOILAGE",
        "title": f"Cold-Chain Alert: {a['facility_name']} ({a['fridge_status']} {a['fridge_temp_c']}°C)",
        "why": f"{a['facility_name']} fridge is {a['fridge_status']} at {a['fridge_temp_c']}°C (ambient {a['ambient_temp_c']}°C), putting {int(a['at_risk_spoilage_units'])} cold-chain units (₹{a['at_risk_spoilage_value_inr']:,.0f}) at risk.",
        "which": f"Facility: {a['facility_name']} ({a['staff_name']}) | Medicines: {', '.join(a['medicines_affected'])}",
        "how": a["recommended_action"],
        "action_type": "MONITOR",
        "action_label": "Thermal Escalation Active",
        "action_payload": {},
    }


def _fefo_monitor_card(i: int, b: dict[str, Any]) -> dict[str, Any]:
    """Build FEFO local priority monitor insight card."""
    return {
        "id": f"AI-FEFO-{i:03d}",
        "severity": "HIGH",
        "ven_class": b["ven_class"],
        "ven_label": b["ven_label"],
        "requires_cold_chain": b["requires_cold_chain"],
        "category": "FEFO_EXPIRY",
        "title": f"Local FEFO Priority: {b['medicine_name']} ({b['batch_code']})",
        "why": f"{b['facility_name']} has {int(b['at_risk_expiry_units'])} {b['unit']} excess in batch {b['batch_code']} expiring {b['expiry_date']}.",
        "which": f"Facility: {b['facility_name']} ({b['staff_name']}) | Batch: {b['batch_code']}",
        "how": f"Prioritize FEFO dispensing for {int(b['at_risk_expiry_units'])} {b['unit']} to recover ₹{b['at_risk_value_inr']:,.0f}.",
        "action_type": "MONITOR",
        "action_label": "Flagged for FEFO Priority",
        "action_payload": {},
    }


def _swap_monitor_card(i: int, s: dict[str, Any]) -> dict[str, Any]:
    """Build therapeutic swap monitor insight card."""
    return {
        "id": f"AI-SWAP-{i:03d}",
        "severity": "CRITICAL",
        "ven_class": s["ven_class"],
        "ven_label": s["ven_label"],
        "requires_cold_chain": False,
        "category": "THERAPEUTIC_SWAP",
        "title": f"Safe Medicine Swap: {s['primary_medicine_name']} -> {s['substitute_medicine_name']} at {s['facility_name']}",
        "why": f"{s['facility_name']} has {s['primary_stock']:g} {s['primary_unit']} ({s['primary_days_to_stockout']}d < 5d) with no viable transfer.",
        "which": f"Facility: {s['facility_name']} ({s['staff_name']}) | Swap: {s['primary_medicine_name']} -> {s['substitute_medicine_name']}",
        "how": f"Applying '{s['dose_rule']}' allocates {s['recommended_substitute_quantity']:g} {s['substitute_unit']} (+{s['bridge_days_gained']}d bridge).",
        "action_type": "MONITOR",
        "action_label": "Review in Safe Swaps Tab",
        "action_payload": {},
    }


def _expiry_and_swap_insights(
    expiry: list[dict[str, Any]], salvaged: set[int], substitutions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Build FEFO monitor and therapeutic swap insight cards."""
    unsalvaged = [
        x for x in expiry if x["at_risk_expiry_units"] > 0 and x["batch_id"] not in salvaged
    ]
    out = [_fefo_monitor_card(i, b) for i, b in enumerate(unsalvaged, 1)]
    out.extend(_swap_monitor_card(i, s) for i, s in enumerate(substitutions, 1))
    return out


def compute_ai_insights(
    conn: sqlite3.Connection, prefs: UserPreferences | None = None
) -> list[dict[str, Any]]:
    """Feature 5: Generate plain-English WHY/WHICH/HOW causal explainers."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    recs = compute_transfer_recommendations(conn, prefs=prefs)
    proc_plan = compute_procurement_plan(conn, prefs=prefs, recs=recs)
    substitutions = compute_substitution_recommendations(conn, prefs=prefs, recs=recs)
    coord = _get_coordinator_label(conn)
    insights = [
        _build_transfer_insight(i, r, stockouts, coord, prefs.critical_days)
        for i, r in enumerate(recs, 1)
    ]
    insights.extend(
        [_spoilage_insight(i, a) for i, a in enumerate(compute_spoilage_alerts(conn), 1)]
    )
    req_proc = [p for p in proc_plan if p["status"] == "ORDER_REQUIRED"]
    insights.extend(
        [
            _build_procurement_insight(i, p, stockouts, coord, prefs.critical_days)
            for i, p in enumerate(req_proc, 1)
        ]
    )
    salvaged = {int(r["source_batch_id"]) for r in recs if r["expiry_units_saved"] > 0}
    insights.extend(_expiry_and_swap_insights(expiry, salvaged, substitutions))
    insights.sort(
        key=lambda item: (
            ven_rank(item.get("ven_class")),
            {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}.get(item["severity"], 3),
        )
    )
    return insights
