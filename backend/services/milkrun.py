"""Feature 12: One-Van Milk-Run nearest-neighbor bundling optimizer."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import DEFAULT_DISTANCE_KM, MILK_RUN_COST_PER_KM_INR
from backend.services.fefo_coldchain import load_routes_map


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
        return (
            float(routes_map[(a, b)]["distance_km"])
            if (a, b) in routes_map
            else DEFAULT_DISTANCE_KM
        )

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


def _build_milk_run_bundle(
    donor_id: int,
    recs: list[dict[str, Any]],
    stops: dict[int, list[dict[str, Any]]],
    routes_map: dict[tuple[int, int], dict[str, Any]],
) -> dict[str, Any]:
    """Assemble one 1-van milk-run bundle dictionary for a donor facility."""
    sep, milk, tour = _compute_tour_distance(
        donor_id, list(stops), stops, routes_map, recs[0]["source_facility_code"]
    )
    saved_km = round(max(0.0, sep - milk), 2)
    return {
        "bundle_id": f"VAN-{recs[0]['source_facility_code']}",
        "donor_facility_id": donor_id,
        "donor_facility_code": recs[0]["source_facility_code"],
        "donor_facility_name": recs[0]["source_facility_name"],
        "donor_staff_name": recs[0]["source_staff_name"],
        "stop_count": len(stops),
        "total_transfers": len(recs),
        "total_units": round(sum(float(r["recommended_quantity"]) for r in recs), 2),
        "route_sequence": " → ".join(tour),
        "separate_trips_distance_km": sep,
        "milk_run_distance_km": milk,
        "distance_saved_km": saved_km,
        "transport_cost_saved_inr": round(saved_km * MILK_RUN_COST_PER_KM_INR, 2),
        "stops": [
            {
                "target_facility_code": stops[t][0]["target_facility_code"],
                "target_facility_name": stops[t][0]["target_facility_name"],
                "items": [
                    f"{int(x['recommended_quantity'])} {x['unit']} {x['medicine_name']}"
                    for x in stops[t]
                ],
            }
            for t in stops
        ],
    }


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
        if len(stops) >= 2:
            bundles.append(_build_milk_run_bundle(donor_id, recs, stops, routes_map))
    bundles.sort(key=lambda b: -b["transport_cost_saved_inr"])
    return bundles
