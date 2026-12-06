"""Cold-chain, viability, and donor safety shield transfer guardrails facade."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.services.guardrail_checks import (
    blocked_route_result,
    check_cold_chain,
    check_donor_shield,
    check_viability,
    collect_block_reasons,
    fetch_transfer_entities,
    load_pair_metrics,
)
from backend.services.routing import load_routes_map, resolve_effective_route
from backend.services.spoilage import compute_spoilage_alerts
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


def evaluate_transfer_guardrails(
    conn: sqlite3.Connection,
    *,
    source_facility_id: int,
    target_facility_id: int,
    medicine_id: int,
    source_batch_id: int,
    quantity: float,
    today: date | None = None,
) -> dict[str, Any]:
    """Evaluate Features 6, 7, 10, 14, 16, and 17 guardrails for a candidate transfer."""
    ref_today = today or date.today()
    src_fac, tgt_fac, med, batch = fetch_transfer_entities(
        conn, source_facility_id, target_facility_id, medicine_id, source_batch_id
    )
    if not src_fac or not tgt_fac or not med or not batch:
        return {
            "found": False,
            "can_dispatch": False,
            "block_reasons": ["Facility, medicine, or source batch not found."],
        }
    fac_map = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM facilities").fetchall()}
    route = resolve_effective_route(
        load_routes_map(conn), source_facility_id, target_facility_id, fac_map
    )
    if not route["viable"]:
        return blocked_route_result(route)
    donor_stock, donor_rate, recv_rate = load_pair_metrics(
        conn, source_facility_id, target_facility_id, medicine_id, ref_today
    )
    v_res = check_viability(batch, med, tgt_fac, route, quantity, recv_rate, ref_today)
    d_res = check_donor_shield(src_fac, med, donor_stock, donor_rate, quantity)
    c_res = check_cold_chain(src_fac, tgt_fac, med, route)
    blocks = collect_block_reasons(batch, med, src_fac, donor_stock, quantity, v_res, d_res, c_res)
    return {
        "found": True,
        "can_dispatch": len(blocks) == 0,
        "block_reasons": blocks,
        **route,
        **v_res,
        **d_res,
        **c_res,
    }
