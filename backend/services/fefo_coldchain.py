"""Route resolution, cold-chain thermal guardrails, and spoilage early warning."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.config import (
    DEFAULT_DISTANCE_KM,
    DEFAULT_HOLDOVER_HOURS,
    DEFAULT_TRANSIT_HOURS,
    DONOR_SAFETY_MIN_DAYS,
)
from backend.services.stockout_fefo import (
    compute_stockout_and_expiry,
    load_demand_adjustments,
    load_network_rows,
    ven_label,
    ven_rank,
)

__all__ = [
    "compute_spoilage_alerts",
    "compute_stockout_and_expiry",
    "evaluate_transfer_guardrails",
    "load_demand_adjustments",
    "load_network_rows",
    "load_routes_map",
    "resolve_effective_route",
    "ven_label",
    "ven_rank",
]


def load_routes_map(conn: sqlite3.Connection) -> dict[tuple[int, int], dict[str, Any]]:
    """Load directed courier routes indexed by (source_id, target_id)."""
    return {
        (int(r["source_facility_id"]), int(r["target_facility_id"])): dict(r)
        for r in conn.execute("SELECT * FROM facility_routes").fetchall()
    }


def resolve_effective_route(
    routes_map: dict[tuple[int, int], dict[str, Any]],
    src_id: int,
    tgt_id: int,
    facilities: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    """Return direct courier route or best 2-hop alternate when direct corridor is disrupted."""
    direct = routes_map.get((src_id, tgt_id))
    src_c = facilities.get(src_id, {}).get("code", str(src_id))
    tgt_c = facilities.get(tgt_id, {}).get("code", str(tgt_id))
    if not direct:
        return {"viable": True, "rerouted": False, "path_codes": [src_c, tgt_c], "distance_km": DEFAULT_DISTANCE_KM, "transit_hours": DEFAULT_TRANSIT_HOURS, "transit_days": round(DEFAULT_TRANSIT_HOURS / 24.0, 3), "cold_chain_capable": True, "insulated_box_holdover_hours": DEFAULT_HOLDOVER_HOURS, "route_notes": "Standard Intra-City Corridor", "disruption_reason": ""}
    if not bool(direct.get("is_disrupted", 0)):
        return {"viable": True, "rerouted": False, "path_codes": [src_c, tgt_c], "distance_km": float(direct["distance_km"]), "transit_hours": float(direct["transit_hours"]), "transit_days": float(direct["transit_days"]), "cold_chain_capable": bool(direct["cold_chain_capable"]), "insulated_box_holdover_hours": float(direct["insulated_box_holdover_hours"]), "route_notes": direct["route_notes"], "disruption_reason": ""}
    return _find_two_hop_route(routes_map, src_id, tgt_id, facilities, direct, src_c, tgt_c)


def _find_two_hop_route(
    routes_map: dict[tuple[int, int], dict[str, Any]], src_id: int, tgt_id: int,
    facilities: dict[int, dict[str, Any]], direct: dict[str, Any], src_c: str, tgt_c: str,
) -> dict[str, Any]:
    """Search non-disrupted 2-hop corridors minimizing total transit hours."""
    best: dict[str, Any] | None = None
    reason = direct.get("disruption_reason") or "Route Disrupted"
    for mid_id, mid_fac in facilities.items():
        if mid_id in (src_id, tgt_id):
            continue
        l1, l2 = routes_map.get((src_id, mid_id)), routes_map.get((mid_id, tgt_id))
        if not l1 or not l2 or bool(l1.get("is_disrupted", 0)) or bool(l2.get("is_disrupted", 0)):
            continue
        hrs = round(float(l1["transit_hours"]) + float(l2["transit_hours"]), 2)
        if best is None or hrs < best["transit_hours"]:
            best = {
                "viable": True, "rerouted": True, "path_codes": [src_c, mid_fac["code"], tgt_c],
                "distance_km": round(float(l1["distance_km"]) + float(l2["distance_km"]), 2),
                "transit_hours": hrs, "transit_days": round(hrs / 24.0, 3),
                "cold_chain_capable": bool(l1["cold_chain_capable"]) and bool(l2["cold_chain_capable"]),
                "insulated_box_holdover_hours": min(float(l1["insulated_box_holdover_hours"]), float(l2["insulated_box_holdover_hours"])),
                "disruption_reason": reason, "route_notes": f"Rerouted via {mid_fac['code']} ({reason})",
            }
    return best if best else {"viable": False, "rerouted": False, "path_codes": [src_c, tgt_c], "distance_km": float(direct["distance_km"]), "transit_hours": float(direct["transit_hours"]), "transit_days": float(direct["transit_days"]), "cold_chain_capable": False, "insulated_box_holdover_hours": 0.0, "disruption_reason": reason, "route_notes": f"Blocked: {reason}"}


def evaluate_transfer_guardrails(
    conn: sqlite3.Connection, *, source_facility_id: int, target_facility_id: int,
    medicine_id: int, source_batch_id: int, quantity: float, today: date | None = None,
) -> dict[str, Any]:
    """Evaluate Features 6, 7, 10, 14, 16, and 17 guardrails for a candidate transfer."""
    ref_today = today or date.today()
    src_fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (source_facility_id,)).fetchone()
    tgt_fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (target_facility_id,)).fetchone()
    med = conn.execute("SELECT * FROM medicines WHERE id = ?", (medicine_id,)).fetchone()
    batch = conn.execute("SELECT * FROM batches WHERE id = ? AND facility_id = ? AND medicine_id = ?", (source_batch_id, source_facility_id, medicine_id)).fetchone()
    if not src_fac or not tgt_fac or not med or not batch:
        return {"found": False, "can_dispatch": False, "block_reasons": ["Facility, medicine, or source batch not found."]}
    fac_map = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM facilities").fetchall()}
    route = resolve_effective_route(load_routes_map(conn), source_facility_id, target_facility_id, fac_map)
    if not route["viable"]:
        return {"found": True, "can_dispatch": False, "block_reasons": [f"Route disrupted ({route['disruption_reason']}) with no alternate corridor available."], "viability_status": "BLOCKED", "viability_reason": route["route_notes"], "donor_shield_ok": True, "donor_shield_reason": "Not evaluated due to route disruption.", "cold_chain_ok": False, "cold_chain_status": "BLOCKED", "cold_chain_reason": route["route_notes"], "transit_hours": route["transit_hours"], "transit_days": route["transit_days"], "usable_units": 0.0, "donor_days_before": None, "donor_days_after": None}
    donor_stock, donor_rate, recv_rate = _load_pair_metrics(conn, source_facility_id, target_facility_id, medicine_id, ref_today)
    v_res = _check_viability(batch, med, tgt_fac, route, quantity, recv_rate, ref_today)
    d_res = _check_donor_shield(src_fac, med, donor_stock, donor_rate, quantity)
    c_res = _check_cold_chain(src_fac, tgt_fac, med, route)
    blocks = _collect_block_reasons(batch, med, src_fac, donor_stock, quantity, v_res, d_res, c_res)
    return {"found": True, "can_dispatch": len(blocks) == 0, "block_reasons": blocks, **route, **v_res, **d_res, **c_res}


def _load_pair_metrics(conn: sqlite3.Connection, src_id: int, tgt_id: int, med_id: int, ref_today: date) -> tuple[float, float, float]:
    """Fetch donor usable stock and donor/receiver daily consumption rates."""
    donor_stock = float(conn.execute("SELECT COALESCE(SUM(quantity), 0) AS s FROM batches WHERE facility_id = ? AND medicine_id = ? AND quantity > 0 AND is_quarantined = 0 AND expiry_date >= ?", (src_id, med_id, ref_today.isoformat())).fetchone()["s"])
    dr = conn.execute("SELECT daily_consumption_rate FROM facility_consumption WHERE facility_id = ? AND medicine_id = ?", (src_id, med_id)).fetchone()
    rr = conn.execute("SELECT daily_consumption_rate FROM facility_consumption WHERE facility_id = ? AND medicine_id = ?", (tgt_id, med_id)).fetchone()
    return donor_stock, (float(dr["daily_consumption_rate"]) if dr else 0.0), (float(rr["daily_consumption_rate"]) if rr else 0.0)


def _check_viability(batch: sqlite3.Row, med: sqlite3.Row, tgt_fac: sqlite3.Row, route: dict[str, Any], qty: float, recv_rate: float, ref_today: date) -> dict[str, Any]:
    """Compute Feature 6 shelf-life vs travel-time usable units and status."""
    days_exp = (date.fromisoformat(batch["expiry_date"]) - ref_today).days
    eff_days = max(0.0, round(days_exp - route["transit_days"], 3))
    usable = 0.0 if days_exp <= route["transit_days"] else round(min(qty, eff_days * recv_rate) if recv_rate > 0 else qty, 2)
    wasted = round(max(0.0, qty - usable), 2)
    if days_exp <= route["transit_days"] or usable <= 0:
        status_v, msg = "BLOCKED", f"Shelf-life check blocked: batch {batch['batch_code']} expires in {days_exp}d against {route['transit_days']}d transit; usable units = 0."
    elif usable < qty:
        status_v, msg = "WARNING", f"Partial expiry warning: {usable:g} of {qty:g} {med['unit']} consumable at {tgt_fac['name']} before expiry ({wasted:g} at risk)."
    else:
        status_v, msg = "VIABLE", f"Viable: all {usable:g} {med['unit']} consumable before expiry ({days_exp}d shelf life vs {route['transit_hours']:g}h transit)."
    return {"days_to_expiry": days_exp, "usable_units": usable, "wasted_units": wasted, "viability_status": status_v, "viability_reason": msg}


def _check_donor_shield(src_fac: sqlite3.Row, med: sqlite3.Row, donor_stock: float, donor_rate: float, qty: float) -> dict[str, Any]:
    """Enforce Feature 7 minimum 14-day local safety stock buffer at donor."""
    min_buf = round(donor_rate * DONOR_SAFETY_MIN_DAYS, 2)
    after_stock = round(donor_stock - qty, 2)
    d_before = round(donor_stock / donor_rate, 2) if donor_rate > 0 else None
    d_after = round(after_stock / donor_rate, 2) if donor_rate > 0 else None
    ok = (donor_rate == 0.0) or (after_stock >= min_buf - 1e-6)
    reason = f"Donor Safety Shield passed: {src_fac['name']} keeps {d_after}d ({after_stock:g} {med['unit']}) >= {int(DONOR_SAFETY_MIN_DAYS)}d buffer." if ok else f"Donor Safety Shield blocked: transfer drains {src_fac['name']} from {d_before}d to {d_after}d (< {int(DONOR_SAFETY_MIN_DAYS)}d / {min_buf:g} {med['unit']} buffer)."
    return {"donor_stock_before": round(donor_stock, 2), "donor_stock_after": after_stock, "donor_days_before": d_before, "donor_days_after": d_after, "donor_min_buffer_days": DONOR_SAFETY_MIN_DAYS, "donor_min_buffer_units": min_buf, "donor_shield_ok": ok, "donor_shield_reason": reason}


def _check_cold_chain(src_fac: sqlite3.Row, tgt_fac: sqlite3.Row, med: sqlite3.Row, route: dict[str, Any]) -> dict[str, Any]:
    """Enforce Feature 10 fridge-safe 2C-8C capability and holdover window."""
    req, temp, hold, hrs = bool(med["requires_cold_chain"]), med["storage_temp_range"], route["insulated_box_holdover_hours"], route["transit_hours"]
    margin = round(hold - hrs, 2)
    if not req:
        return {"requires_cold_chain": False, "storage_temp_range": temp, "thermal_margin_hours": margin, "cold_chain_status": "NOT_REQUIRED", "cold_chain_ok": True, "cold_chain_reason": f"Ambient product ({temp}); standard courier permitted."}
    if not route["cold_chain_capable"]:
        return {"requires_cold_chain": True, "storage_temp_range": temp, "thermal_margin_hours": margin, "cold_chain_status": "BLOCKED", "cold_chain_ok": False, "cold_chain_reason": f"Thermal guardrail blocked: {src_fac['code']} -> {tgt_fac['code']} lacks cold-chain transport for {temp} biologic {med['name']}."}
    if hrs > hold:
        return {"requires_cold_chain": True, "storage_temp_range": temp, "thermal_margin_hours": margin, "cold_chain_status": "BLOCKED", "cold_chain_ok": False, "cold_chain_reason": f"Thermal window exceeded: transit {hrs:g}h > insulated box holdover {hold:g}h for {temp} biologic {med['name']}."}
    return {"requires_cold_chain": True, "storage_temp_range": temp, "thermal_margin_hours": margin, "cold_chain_status": "VERIFIED", "cold_chain_ok": True, "cold_chain_reason": f"Fridge-safe {temp} verified: {hrs:g}h transit <= {hold:g}h box holdover (+{margin:g}h margin)."}


def _collect_block_reasons(batch: sqlite3.Row, med: sqlite3.Row, src_fac: sqlite3.Row, donor_stock: float, qty: float, v: dict[str, Any], d: dict[str, Any], c: dict[str, Any]) -> list[str]:
    """Aggregate all blocking guardrail violations."""
    blocks: list[str] = []
    if bool(batch["is_quarantined"]):
        blocks.append(f"Batch {batch['batch_code']} is quarantined ({batch['quarantine_reason'] or 'Quality Hold'}).")
    if float(batch["quantity"]) < qty:
        blocks.append(f"Insufficient stock in batch {batch['batch_code']}: {float(batch['quantity']):g} available, {qty:g} requested.")
    reserve = float(med["crash_cart_reserve_units"] or 0.0)
    if (donor_stock - qty) < (reserve - 1e-6):
        blocks.append(f"Crash-cart emergency reserve lock: {src_fac['name']} must retain >= {reserve:g} {med['unit']} of {med['name']}.")
    if v["viability_status"] == "BLOCKED":
        blocks.append(v["viability_reason"])
    if not d["donor_shield_ok"]:
        blocks.append(d["donor_shield_reason"])
    if not c["cold_chain_ok"]:
        blocks.append(c["cold_chain_reason"])
    return blocks


def compute_spoilage_alerts(conn: sqlite3.Connection, today: date | None = None) -> list[dict[str, Any]]:
    """Feature 11: Flag 2C-8C cold-chain stock at risk from broken/degraded fridges or heatwaves."""
    ref_today = today or date.today()
    facilities = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()}
    batches = [dict(r) for r in conn.execute("SELECT b.*, m.name AS medicine_name, m.unit_cost_inr FROM batches b JOIN medicines m ON b.medicine_id = m.id WHERE b.quantity > 0 AND b.is_quarantined = 0 AND m.requires_cold_chain = 1 AND b.expiry_date >= ?", (ref_today.isoformat(),)).fetchall()]
    alerts: list[dict[str, Any]] = []
    for fid, fac in facilities.items():
        fs, ft, hw = fac.get("fridge_status", "HEALTHY"), float(fac.get("fridge_temp_c", 4.5)), bool(fac.get("heatwave_alert", 0))
        if fs == "HEALTHY" and not hw and ft <= 8.0:
            continue
        f_batches = [b for b in batches if int(b["facility_id"]) == fid]
        if not f_batches:
            continue
        risk = "CRITICAL" if (fs == "BROKEN" or ft > 10.0) else ("HIGH" if (fs == "DEGRADED" or ft > 8.0) else "WARNING")
        action = "Immediate cold-chain evacuation required within 2 hours." if risk == "CRITICAL" else ("Dispatch mobile reefer technician and shift 2C-8C stock to insulated carriers." if risk == "HIGH" else "Monitor fridge compressor load during heatwave (>35C).")
        alerts.append({
            "facility_id": fid, "facility_code": fac["code"], "facility_name": fac["name"],
            "staff_name": fac["lead_staff_name"], "staff_role": fac["lead_staff_role"],
            "fridge_status": fs, "fridge_temp_c": ft, "ambient_temp_c": float(fac.get("ambient_temp_c", 29.0)),
            "heatwave_alert": hw, "risk_level": risk, "affected_batch_count": len(f_batches),
            "at_risk_spoilage_units": round(sum(float(b["quantity"]) for b in f_batches), 2),
            "at_risk_spoilage_value_inr": round(sum(float(b["quantity"]) * float(b["unit_cost_inr"]) for b in f_batches), 2),
            "medicines_affected": sorted({b["medicine_name"] for b in f_batches}), "recommended_action": action,
        })
    alerts.sort(key=lambda a: ({"CRITICAL": 0, "HIGH": 1, "WARNING": 2}.get(a["risk_level"], 3), -a["at_risk_spoilage_value_inr"]))
    return alerts
