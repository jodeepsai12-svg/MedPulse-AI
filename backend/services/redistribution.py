"""Features 3, 7, 16, 17, and 19: Smart redistribution matching and atomic dispatch."""

from __future__ import annotations

import math
import sqlite3
from datetime import date
from typing import Any

from fastapi import HTTPException, status

from backend.config import (
    DEFAULT_USER_PREFERENCES,
    DONOR_SAFETY_MIN_DAYS,
    MIN_VIABLE_EXPIRY_DAYS,
    SURPLUS_FLOOR_DAYS,
)
from backend.database import get_db, record_audit_log, utc_now_iso
from backend.schemas import ApproveTransferRequest, UserPreferences, UserResponse
from backend.services.fefo_coldchain import (
    compute_stockout_and_expiry,
    evaluate_transfer_guardrails,
    load_routes_map,
    resolve_effective_route,
    ven_rank,
)
from backend.services.swap_milkrun import (
    approve_substitution,
    compute_milk_run_bundles,
    validate_transfer_preflight,
)

__all__ = [
    "approve_and_dispatch_transfer",
    "approve_substitution",
    "compute_milk_run_bundles",
    "compute_transfer_recommendations",
    "validate_transfer_preflight",
]


def _collect_donor_pool(
    rows: list[dict[str, Any]], batches_map: dict[tuple[int, int], list[dict[str, Any]]],
    med_id: int, warning_days: int,
) -> tuple[list[dict[str, Any]], dict[int, float], dict[int, float], dict[int, float]]:
    """Collect eligible donor batches respecting the 14-day Donor Safety Shield."""
    cands, buf, stock, rates = [], {}, {}, {}
    for r in rows:
        fid, rate = int(r["facility_id"]), float(r["daily_consumption_rate"])
        if r["days_to_stockout"] is not None and r["days_to_stockout"] < warning_days:
            continue
        f_batches = batches_map.get((fid, med_id), [])
        floor = DONOR_SAFETY_MIN_DAYS if any(b["at_risk_expiry_units"] > 0 for b in f_batches) else SURPLUS_FLOOR_DAYS
        avail = min(max(0.0, round(r["current_stock"] - rate * DONOR_SAFETY_MIN_DAYS, 2)), max(0.0, round(r["current_stock"] - rate * floor, 2)))
        if avail < 1.0:
            continue
        buf[fid], stock[fid], rates[fid] = avail, float(r["current_stock"]), rate
        for b in f_batches:
            if b["days_until_expiry"] >= MIN_VIABLE_EXPIRY_DAYS:
                cands.append({
                    "priority": 0 if b["at_risk_expiry_units"] > 0 else 1, "facility_id": fid,
                    "facility_code": r["facility_code"], "facility_name": r["facility_name"],
                    "staff_name": r["staff_name"], "batch_id": b["batch_id"], "batch_code": b["batch_code"],
                    "batch_qty": b["quantity"], "expiry_date": b["expiry_date"],
                    "days_until_expiry": b["days_until_expiry"], "at_risk_units": b["at_risk_expiry_units"],
                })
    cands.sort(key=lambda c: (c["priority"], -c["at_risk_units"], c["days_until_expiry"]))
    return cands, buf, stock, rates


def _compute_send_quantity(
    cand: dict[str, Any], need: float, avail_donor: float, max_usable: float
) -> float:
    """Calculate whole units to transfer without exceeding donor buffer or shelf-life."""
    cap = max_usable if cand["priority"] == 0 else need
    desired = min(need, avail_donor, cand["batch_qty"], max(1.0, cap))
    if cand["at_risk_units"] > 0:
        desired = min(max(cand["at_risk_units"], min(need, cap)), avail_donor, cand["batch_qty"], max_usable)
        if desired > need + 3:
            desired = min(need, avail_donor, cand["batch_qty"], max_usable)
    qty = float(int(round(desired)))
    return float(int(math.floor(min(qty, cand["batch_qty"], avail_donor, max_usable))))


def _build_rec_dict(
    rec_id: int, med_id: int, cand: dict[str, Any], target: dict[str, Any], route: dict[str, Any],
    qty: float, donor_before: float, donor_rate: float, proj_stock: float,
) -> dict[str, Any]:
    """Assemble a transfer recommendation payload with full guardrail metrics."""
    eff_days = max(0.0, cand["days_until_expiry"] - route["transit_days"])
    usable = round(min(qty, eff_days * target["daily_consumption_rate"]), 2)
    donor_after = round(donor_before - qty, 2)
    before_d = round(proj_stock / target["daily_consumption_rate"], 2)
    after_d = round((proj_stock + qty) / target["daily_consumption_rate"], 2)
    exp_saved = round(min(qty, cand["at_risk_units"]), 2)
    tag = "FEFO Expiry Salvage" if exp_saved > 0 else "Surplus Rebalancing"
    rationale = f"{tag} [{target['ven_class']}-{target['ven_label']}]: Move {int(qty)} {target['unit']} of {target['medicine_name']} (batch {cand['batch_code']}, exp {cand['expiry_date']}) from {cand['facility_name']} to {target['facility_name']} ({route['transit_hours']:g}h transit), lifting runway from {before_d}d to {after_d}d" + (f" and preventing {int(exp_saved)} at-risk expiry units." if exp_saved > 0 else ".")
    return {
        "recommendation_id": f"REC-{rec_id:03d}", "priority_type": "FEFO_SALVAGE" if exp_saved > 0 else "SURPLUS_REBALANCE",
        "medicine_id": med_id, "medicine_code": target["medicine_code"], "medicine_name": target["medicine_name"],
        "ven_class": target["ven_class"], "ven_label": target["ven_label"], "requires_cold_chain": target["requires_cold_chain"],
        "storage_temp_range": target["storage_temp_range"], "unit": target["unit"], "unit_cost_inr": float(target["unit_cost_inr"]),
        "source_facility_id": cand["facility_id"], "source_facility_code": cand["facility_code"], "source_facility_name": cand["facility_name"],
        "source_staff_name": cand["staff_name"], "source_batch_id": cand["batch_id"], "source_batch_code": cand["batch_code"],
        "batch_expiry_date": cand["expiry_date"], "days_until_expiry": cand["days_until_expiry"], "target_facility_id": target["facility_id"],
        "target_facility_code": target["facility_code"], "target_facility_name": target["facility_name"], "target_staff_name": target["staff_name"],
        "recommended_quantity": qty, "usable_units": usable, "viability_status": "VIABLE" if usable >= qty else "WARNING",
        "transit_hours": route["transit_hours"], "transit_days": route["transit_days"], "rerouted": route["rerouted"],
        "route_path": " -> ".join(route["path_codes"]), "disruption_reason": route["disruption_reason"],
        "insulated_box_holdover_hours": route["insulated_box_holdover_hours"], "cold_chain_status": "VERIFIED" if target["requires_cold_chain"] else "NOT_REQUIRED",
        "donor_stock_before": round(donor_before, 2), "donor_stock_after": donor_after,
        "donor_days_before": round(donor_before / donor_rate, 2) if donor_rate > 0 else None,
        "donor_days_after": round(donor_after / donor_rate, 2) if donor_rate > 0 else None,
        "donor_min_buffer_days": DONOR_SAFETY_MIN_DAYS, "donor_min_buffer_units": round(donor_rate * DONOR_SAFETY_MIN_DAYS, 2),
        "target_current_stock": round(proj_stock, 2), "target_days_before": before_d, "target_days_after": after_d,
        "days_gained_target": round(after_d - before_d, 2), "expiry_units_saved": exp_saved,
        "waste_value_saved_inr": round(exp_saved * float(target["unit_cost_inr"]), 2), "rationale": rationale,
    }


def _match_medicine_transfers(
    med_id: int, rows: list[dict[str, Any]], batches_map: dict[tuple[int, int], list[dict[str, Any]]],
    routes_map: dict[tuple[int, int], dict[str, Any]], fac_map: dict[int, dict[str, Any]], warning_days: int, start_id: int,
) -> list[dict[str, Any]]:
    """Match all eligible donor batches to deficit facilities for a single medicine."""
    deficits = sorted([dict(r) for r in rows if r["days_to_stockout"] is not None and r["days_to_stockout"] < warning_days and r["daily_consumption_rate"] > 0], key=lambda x: x["days_to_stockout"])
    if not deficits:
        return []
    target_days = max(warning_days + 8, 22)
    rem_need = {d["facility_id"]: max(0.0, round(target_days * d["daily_consumption_rate"] - d["current_stock"], 2)) for d in deficits}
    proj = {d["facility_id"]: d["current_stock"] for d in deficits}
    cands, d_buf, d_stock, d_rates = _collect_donor_pool(rows, batches_map, med_id, warning_days)
    out: list[dict[str, Any]] = []
    for cand in cands:
        sfid = cand["facility_id"]
        for tgt in deficits:
            tfid = tgt["facility_id"]
            if d_buf.get(sfid, 0.0) < 1.0 or cand["batch_qty"] < 1.0 or rem_need[tfid] < 1.0:
                continue
            route = resolve_effective_route(routes_map, sfid, tfid, fac_map)
            if not route["viable"] or (tgt["requires_cold_chain"] and (not route["cold_chain_capable"] or route["transit_hours"] > route["insulated_box_holdover_hours"])):
                continue
            max_use = round(max(0.0, cand["days_until_expiry"] - route["transit_days"]) * tgt["daily_consumption_rate"], 2)
            qty = _compute_send_quantity(cand, rem_need[tfid], d_buf[sfid], max_use)
            if qty < 1.0 or (d_rates[sfid] > 0 and d_stock[sfid] - qty < d_rates[sfid] * DONOR_SAFETY_MIN_DAYS - 1e-6):
                continue
            out.append(_build_rec_dict(start_id + len(out), med_id, cand, tgt, route, qty, d_stock[sfid], d_rates[sfid], proj[tfid]))
            cand["batch_qty"], cand["at_risk_units"] = round(cand["batch_qty"] - qty, 2), max(0.0, round(cand["at_risk_units"] - qty, 2))
            d_buf[sfid], d_stock[sfid] = round(d_buf[sfid] - qty, 2), round(d_stock[sfid] - qty, 2)
            proj[tfid], rem_need[tfid] = round(proj[tfid] + qty, 2), max(0.0, round(rem_need[tfid] - qty, 2))
    return out


def compute_transfer_recommendations(
    conn: sqlite3.Connection, prefs: UserPreferences | None = None, today: date | None = None
) -> list[dict[str, Any]]:
    """Match near-expiry and surplus batches to deficit hospitals enforcing all guardrails."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs, today=today)
    routes_map = load_routes_map(conn)
    fac_map = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()}
    batches_map: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for b in sorted(expiry, key=lambda x: (x["days_until_expiry"], x["batch_id"])):
        if b["days_until_expiry"] > 0 and b["quantity"] > 0:
            batches_map.setdefault((b["facility_id"], b["medicine_id"]), []).append(dict(b))
    by_med: dict[int, list[dict[str, Any]]] = {}
    for r in stockouts:
        by_med.setdefault(r["medicine_id"], []).append(r)
    recs: list[dict[str, Any]] = []
    for mid, rows in by_med.items():
        recs.extend(_match_medicine_transfers(mid, rows, batches_map, routes_map, fac_map, prefs.warning_days, len(recs) + 1))
    recs.sort(key=lambda r: (ven_rank(r["ven_class"]), 0 if r["expiry_units_saved"] > 0 else 1, r["target_days_before"], -r["expiry_units_saved"]))
    return recs


def _move_batch_stock(conn: sqlite3.Connection, src_batch: sqlite3.Row, src_name: str, tgt_fac_id: int, med_id: int, qty: float, now: str) -> None:
    """Deduct from source batch and merge/insert matching FEFO batch at destination."""
    conn.execute("UPDATE batches SET quantity = ? WHERE id = ?", (round(float(src_batch["quantity"]) - qty, 4), int(src_batch["id"])))
    existing = conn.execute("SELECT id, quantity FROM batches WHERE facility_id = ? AND medicine_id = ? AND batch_code = ? AND expiry_date = ?", (tgt_fac_id, med_id, src_batch["batch_code"], src_batch["expiry_date"])).fetchone()
    if existing:
        conn.execute("UPDATE batches SET quantity = ? WHERE id = ?", (round(float(existing["quantity"]) + qty, 4), int(existing["id"])))
    else:
        conn.execute("INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)", (src_batch["batch_code"], tgt_fac_id, med_id, qty, src_batch["expiry_date"], now, f"Redistributed from {src_name}"))


def _pair_snapshot(conn: sqlite3.Connection, src_id: int, tgt_id: int, med_id: int, prefs: UserPreferences) -> tuple[float, float]:
    """Capture source at-risk expiry units and target days-to-stockout snapshot."""
    so, ex = compute_stockout_and_expiry(conn, prefs=prefs)
    risk = sum(b["at_risk_expiry_units"] for b in ex if b["facility_id"] == src_id and b["medicine_id"] == med_id)
    tgt = next((s for s in so if s["facility_id"] == tgt_id and s["medicine_id"] == med_id), None)
    return risk, (tgt["days_to_stockout"] or 0.0) if tgt else 0.0


def approve_and_dispatch_transfer(payload: ApproveTransferRequest, current_user: UserResponse) -> dict[str, Any]:
    """Atomically execute transfer, enforce guardrails, update SQLite, and log audit."""
    if payload.source_facility_id == payload.target_facility_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Source and target facilities must be different.")
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        src_fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.source_facility_id,)).fetchone()
        tgt_fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.target_facility_id,)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.medicine_id,)).fetchone()
        src_batch = conn.execute("SELECT * FROM batches WHERE id = ? AND facility_id = ? AND medicine_id = ?", (payload.source_batch_id, payload.source_facility_id, payload.medicine_id)).fetchone()
        if not src_fac or not tgt_fac or not med or not src_batch:
            raise HTTPException(status_code=404, detail="Facility, medicine, or source batch not found.")
        guard = evaluate_transfer_guardrails(conn, source_facility_id=payload.source_facility_id, target_facility_id=payload.target_facility_id, medicine_id=payload.medicine_id, source_batch_id=payload.source_batch_id, quantity=payload.quantity)
        if not guard["can_dispatch"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=" | ".join(guard["block_reasons"]))
        b_risk, b_days = _pair_snapshot(conn, payload.source_facility_id, payload.target_facility_id, payload.medicine_id, current_user.preferences)
        now = utc_now_iso()
        _move_batch_stock(conn, src_batch, src_fac["name"], payload.target_facility_id, payload.medicine_id, payload.quantity, now)
        a_risk, a_days = _pair_snapshot(conn, payload.source_facility_id, payload.target_facility_id, payload.medicine_id, current_user.preferences)
        days_gained, exp_saved = round(a_days - b_days, 2), round(max(0.0, b_risk - a_risk), 2)
        coord_id = current_user.id if current_user.role in ("Regional Coordinator", "Admin") else None
        cur = conn.execute("INSERT INTO transfers (medicine_id, source_facility_id, target_facility_id, source_batch_id, batch_code, quantity, expiry_date, status, rationale, days_gained_target, expiry_units_saved, transit_hours, usable_units, donor_days_before, donor_days_after, cold_chain_verified, coordinator_approved_by_id, coordinator_approved_at, approved_by_user_id, approved_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'DISPATCHED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (payload.medicine_id, payload.source_facility_id, payload.target_facility_id, int(src_batch["id"]), src_batch["batch_code"], payload.quantity, src_batch["expiry_date"], payload.rationale, days_gained, exp_saved, guard["transit_hours"], guard["usable_units"], guard["donor_days_before"] or 0.0, guard["donor_days_after"] or 0.0, 1 if guard["cold_chain_ok"] else 0, coord_id, now if coord_id else None, current_user.id, now))
        tid = int(cur.lastrowid)
        challan_no = f"CHLN-{date.today().year}-{tid:04d}"
        conn.execute("UPDATE transfers SET challan_number = ? WHERE id = ?", (challan_no, tid))
        record_audit_log(conn, event_type="TRANSFER_APPROVED", entity_type="transfer", entity_id=tid, user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=payload.target_facility_id, summary=f"Approved & dispatched {payload.quantity:g} {med['unit']} of {med['name']} (batch {src_batch['batch_code']}) from {src_fac['name']} to {tgt_fac['name']}", details={"challan_number": challan_no, "usable_units": guard["usable_units"], "expiry_units_saved": exp_saved})
        return {"transfer_id": tid, "challan_number": challan_no, "status": "DISPATCHED", "medicine_name": med["name"], "batch_code": src_batch["batch_code"], "quantity": payload.quantity, "usable_units": guard["usable_units"], "viability_status": guard["viability_status"], "viability_reason": guard["viability_reason"], "donor_days_before": guard["donor_days_before"], "donor_days_after": guard["donor_days_after"], "cold_chain_status": guard["cold_chain_status"], "source_facility_name": src_fac["name"], "target_facility_name": tgt_fac["name"], "target_days_before": b_days, "target_days_after": a_days, "days_gained_target": days_gained, "expiry_units_saved": exp_saved, "approved_by": current_user.full_name, "approved_at": now}
