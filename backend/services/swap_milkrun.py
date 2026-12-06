"""Features 8 & 12: One-Van Milk-Run optimizer, preflight validation, and swap approvals."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import HTTPException

from backend.config import DEFAULT_DISTANCE_KM, MILK_RUN_COST_PER_KM_INR
from backend.database import get_db, record_audit_log, utc_now_iso
from backend.schemas import (
    ApproveSubstitutionRequest,
    UserResponse,
    ValidateTransferRequest,
)
from backend.services.fefo_coldchain import evaluate_transfer_guardrails, load_routes_map


def _compute_tour_distance(
    donor_id: int,
    stop_ids: list[int],
    stops_map: dict[int, list[dict[str, Any]]],
    routes_map: dict[tuple[int, int], dict[str, Any]],
    donor_code: str,
) -> tuple[float, float, list[str]]:
    """Compute separate round-trip distance vs nearest-neighbor milk-run tour."""
    def _d(a: int, b: int) -> float:
        """Return corridor distance between two facility IDs."""
        return float(routes_map[(a, b)]["distance_km"]) if (a, b) in routes_map else DEFAULT_DISTANCE_KM

    sep = sum(_d(donor_id, t) + _d(t, donor_id) for t in stop_ids)
    unvisited, curr, tour, milk = set(stop_ids), donor_id, [donor_code], 0.0
    while unvisited:
        nxt = min(unvisited, key=lambda s: _d(curr, s))
        milk += _d(curr, nxt)
        tour.append(stops_map[nxt][0]["target_facility_code"])
        curr = nxt
        unvisited.remove(nxt)
    tour.append(donor_code)
    return round(sep, 2), round(milk + _d(curr, donor_id), 2), tour


def compute_milk_run_bundles(
    conn: sqlite3.Connection, recommendations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Feature 12: Bundle >=2 outbound transfers from one donor into a 1-van milk-run."""
    routes_map = load_routes_map(conn)
    by_donor: dict[int, list[dict[str, Any]]] = {}
    for rec in recommendations:
        by_donor.setdefault(int(rec["source_facility_id"]), []).append(rec)

    bundles: list[dict[str, Any]] = []
    for donor_id, recs in by_donor.items():
        stops: dict[int, list[dict[str, Any]]] = {}
        for r in recs:
            stops.setdefault(int(r["target_facility_id"]), []).append(r)
        if len(stops) < 2:
            continue
        sep, milk, tour = _compute_tour_distance(donor_id, list(stops), stops, routes_map, recs[0]["source_facility_code"])
        saved_km = round(max(0.0, sep - milk), 2)
        bundles.append({
            "bundle_id": f"VAN-{recs[0]['source_facility_code']}", "donor_facility_id": donor_id,
            "donor_facility_code": recs[0]["source_facility_code"], "donor_facility_name": recs[0]["source_facility_name"],
            "donor_staff_name": recs[0]["source_staff_name"], "stop_count": len(stops),
            "total_transfers": len(recs), "total_units": round(sum(float(r["recommended_quantity"]) for r in recs), 2),
            "route_sequence": " → ".join(tour), "separate_trips_distance_km": sep, "milk_run_distance_km": milk,
            "distance_saved_km": saved_km, "transport_cost_saved_inr": round(saved_km * MILK_RUN_COST_PER_KM_INR, 2),
            "stops": [{"target_facility_code": stops[t][0]["target_facility_code"], "target_facility_name": stops[t][0]["target_facility_name"], "items": [f"{int(x['recommended_quantity'])} {x['unit']} {x['medicine_name']}" for x in stops[t]]} for t in stops],
        })
    bundles.sort(key=lambda b: -b["transport_cost_saved_inr"])
    return bundles


def validate_transfer_preflight(payload: ValidateTransferRequest) -> dict[str, Any]:
    """Run Features 6, 7, 10, 14, 16, and 17 guardrails without mutating SQLite."""
    if payload.source_facility_id == payload.target_facility_id:
        return {"found": False, "can_dispatch": False, "block_reasons": ["Source and target facilities must be different."]}
    with get_db() as conn:
        return evaluate_transfer_guardrails(
            conn, source_facility_id=payload.source_facility_id, target_facility_id=payload.target_facility_id,
            medicine_id=payload.medicine_id, source_batch_id=payload.source_batch_id, quantity=payload.quantity,
        )


def _deduct_substitute_fefo(conn: sqlite3.Connection, fac_id: int, sub_id: int, sub_name: str, fac_name: str, needed: float) -> None:
    """Deduct substitute stock via FEFO or raise 400 if insufficient."""
    batches = conn.execute("SELECT * FROM batches WHERE facility_id = ? AND medicine_id = ? AND quantity > 0 AND is_quarantined = 0 ORDER BY expiry_date ASC, id ASC", (fac_id, sub_id)).fetchall()
    avail = sum(float(b["quantity"]) for b in batches)
    if avail < needed:
        raise HTTPException(status_code=400, detail=f"Insufficient {sub_name} stock at {fac_name}: {avail:g} available, {needed:g} required.")
    rem = needed
    for b in batches:
        if rem <= 0:
            break
        take = min(float(b["quantity"]), rem)
        conn.execute("UPDATE batches SET quantity = ? WHERE id = ?", (round(float(b["quantity"]) - take, 4), int(b["id"])))
        rem = round(rem - take, 4)


def approve_substitution(payload: ApproveSubstitutionRequest, current_user: UserResponse) -> dict[str, Any]:
    """Feature 8: Approve a therapeutic substitute with pharmacist sign-off and FEFO deduction."""
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.facility_id,)).fetchone()
        pri = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.primary_medicine_id,)).fetchone()
        sub = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.substitute_medicine_id,)).fetchone()
        rule = conn.execute("SELECT * FROM therapeutic_substitutes WHERE primary_medicine_id = ? AND substitute_medicine_id = ?", (payload.primary_medicine_id, payload.substitute_medicine_id)).fetchone()
        if not fac or not pri or not sub:
            raise HTTPException(status_code=404, detail="Facility or medicine not found.")
        if not rule:
            raise HTTPException(status_code=400, detail="No approved clinical equivalence rule exists for this medicine pair.")
        needed = round(payload.primary_quantity_equivalent * float(rule["conversion_ratio"]), 4)
        _deduct_substitute_fefo(conn, payload.facility_id, payload.substitute_medicine_id, sub["name"], fac["name"], needed)
        now = utc_now_iso()
        cur = conn.execute("INSERT INTO substitution_approvals (facility_id, primary_medicine_id, substitute_medicine_id, primary_quantity_equivalent, substitute_quantity_allocated, dose_rule, pharmacist_notes, approved_by_user_id, approved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (payload.facility_id, payload.primary_medicine_id, payload.substitute_medicine_id, payload.primary_quantity_equivalent, needed, rule["dose_rule"], payload.pharmacist_notes.strip(), current_user.id, now))
        swap_id = int(cur.lastrowid)
        record_audit_log(conn, event_type="SUBSTITUTION_APPROVED", entity_type="substitution_approval", entity_id=swap_id, user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=payload.facility_id, summary=f"Approved therapeutic swap at {fac['name']}: {needed:g} {sub['unit']} of {sub['name']} for {payload.primary_quantity_equivalent:g} {pri['unit']} of {pri['name']}", details={"swap_id": swap_id, "dose_rule": rule["dose_rule"]})
        return {"swap_id": swap_id, "facility_name": fac["name"], "primary_medicine_name": pri["name"], "substitute_medicine_name": sub["name"], "primary_quantity_equivalent": payload.primary_quantity_equivalent, "substitute_quantity_allocated": needed, "dose_rule": rule["dose_rule"], "pharmacist_notes": payload.pharmacist_notes.strip(), "approved_by": current_user.full_name, "approved_at": now}
