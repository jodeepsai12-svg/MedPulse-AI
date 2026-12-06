"""Courier route loading and 2-hop flood/disruption rerouting (Feature 14)."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import DEFAULT_DISTANCE_KM, DEFAULT_HOLDOVER_HOURS, DEFAULT_TRANSIT_HOURS


def load_routes_map(conn: sqlite3.Connection) -> dict[tuple[int, int], dict[str, Any]]:
    """Load directed courier routes indexed by (source_id, target_id)."""
    return {
        (int(r["source_facility_id"]), int(r["target_facility_id"])): dict(r)
        for r in conn.execute("SELECT * FROM facility_routes").fetchall()
    }


def _direct_route_dict(direct: dict[str, Any] | None, src_c: str, tgt_c: str) -> dict[str, Any]:
    """Build route summary for a non-disrupted or default direct corridor."""
    if not direct:
        return {
            "viable": True,
            "rerouted": False,
            "path_codes": [src_c, tgt_c],
            "distance_km": DEFAULT_DISTANCE_KM,
            "transit_hours": DEFAULT_TRANSIT_HOURS,
            "transit_days": round(DEFAULT_TRANSIT_HOURS / 24.0, 3),
            "cold_chain_capable": True,
            "insulated_box_holdover_hours": DEFAULT_HOLDOVER_HOURS,
            "route_notes": "Standard Intra-City Corridor",
            "disruption_reason": "",
        }
    return {
        "viable": True,
        "rerouted": False,
        "path_codes": [src_c, tgt_c],
        "distance_km": float(direct["distance_km"]),
        "transit_hours": float(direct["transit_hours"]),
        "transit_days": float(direct["transit_days"]),
        "cold_chain_capable": bool(direct["cold_chain_capable"]),
        "insulated_box_holdover_hours": float(direct["insulated_box_holdover_hours"]),
        "route_notes": direct["route_notes"],
        "disruption_reason": "",
    }


def _two_hop_candidate(
    src_c: str, mid_c: str, tgt_c: str, l1: dict[str, Any], l2: dict[str, Any], reason: str
) -> dict[str, Any]:
    """Assemble one 2-hop rerouted corridor candidate."""
    hrs = round(float(l1["transit_hours"]) + float(l2["transit_hours"]), 2)
    return {
        "viable": True,
        "rerouted": True,
        "path_codes": [src_c, mid_c, tgt_c],
        "distance_km": round(float(l1["distance_km"]) + float(l2["distance_km"]), 2),
        "transit_hours": hrs,
        "transit_days": round(hrs / 24.0, 3),
        "cold_chain_capable": bool(l1["cold_chain_capable"]) and bool(l2["cold_chain_capable"]),
        "insulated_box_holdover_hours": min(
            float(l1["insulated_box_holdover_hours"]), float(l2["insulated_box_holdover_hours"])
        ),
        "disruption_reason": reason,
        "route_notes": f"Rerouted via {mid_c} ({reason})",
    }


def _find_two_hop_route(
    routes_map: dict[tuple[int, int], dict[str, Any]],
    src_id: int,
    tgt_id: int,
    facilities: dict[int, dict[str, Any]],
    direct: dict[str, Any],
    src_c: str,
    tgt_c: str,
) -> dict[str, Any]:
    """Search non-disrupted 2-hop corridors minimizing total transit hours."""
    reason = direct.get("disruption_reason") or "Route Disrupted"
    candidates: list[dict[str, Any]] = []
    for mid_id, mid_fac in facilities.items():
        l1, l2 = routes_map.get((src_id, mid_id)), routes_map.get((mid_id, tgt_id))
        if mid_id in (src_id, tgt_id) or not l1 or not l2:
            continue
        if bool(l1.get("is_disrupted", 0)) or bool(l2.get("is_disrupted", 0)):
            continue
        candidates.append(_two_hop_candidate(src_c, mid_fac["code"], tgt_c, l1, l2, reason))
    if candidates:
        return min(candidates, key=lambda c: c["transit_hours"])
    return {
        "viable": False,
        "rerouted": False,
        "path_codes": [src_c, tgt_c],
        "distance_km": float(direct["distance_km"]),
        "transit_hours": float(direct["transit_hours"]),
        "transit_days": float(direct["transit_days"]),
        "cold_chain_capable": False,
        "insulated_box_holdover_hours": 0.0,
        "disruption_reason": reason,
        "route_notes": f"Blocked: {reason}",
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
    if not direct or not bool(direct.get("is_disrupted", 0)):
        return _direct_route_dict(direct, src_c, tgt_c)
    return _find_two_hop_route(routes_map, src_id, tgt_id, facilities, direct, src_c, tgt_c)
