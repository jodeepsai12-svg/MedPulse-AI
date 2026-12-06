"""Features 3, 7, 16, 17, and 19: Smart redistribution matching and dispatch facade."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.config import DEFAULT_USER_PREFERENCES, DONOR_SAFETY_MIN_DAYS
from backend.schemas import UserPreferences
from backend.services.fefo_coldchain import (
    compute_stockout_and_expiry,
    load_routes_map,
    resolve_effective_route,
    ven_rank,
)
from backend.services.redistribution_matching import (
    build_rec_dict,
    collect_donor_pool,
    compute_send_quantity,
)
from backend.services.swap_milkrun import (
    approve_substitution,
    compute_milk_run_bundles,
    validate_transfer_preflight,
)
from backend.services.transfer_dispatch import approve_and_dispatch_transfer

__all__ = [
    "approve_and_dispatch_transfer",
    "approve_substitution",
    "compute_milk_run_bundles",
    "compute_transfer_recommendations",
    "validate_transfer_preflight",
]


def _try_match_target(
    med_id: int,
    cand: dict[str, Any],
    tgt: dict[str, Any],
    routes_map: dict[tuple[int, int], dict[str, Any]],
    fac_map: dict[int, dict[str, Any]],
    d_buf: dict[int, float],
    d_stock: dict[int, float],
    d_rates: dict[int, float],
    proj: dict[int, float],
    rem_need: dict[int, float],
    next_id: int,
) -> dict[str, Any] | None:
    """Attempt to match a single donor candidate batch to one deficit facility."""
    sfid, tfid = cand["facility_id"], tgt["facility_id"]
    if d_buf.get(sfid, 0.0) < 1.0 or cand["batch_qty"] < 1.0 or rem_need[tfid] < 1.0:
        return None
    route = resolve_effective_route(routes_map, sfid, tfid, fac_map)
    cold_bad = tgt["requires_cold_chain"] and (
        not route["cold_chain_capable"]
        or route["transit_hours"] > route["insulated_box_holdover_hours"]
    )
    if not route["viable"] or cold_bad:
        return None
    max_use = round(
        max(0.0, cand["days_until_expiry"] - route["transit_days"]) * tgt["daily_consumption_rate"],
        2,
    )
    qty = compute_send_quantity(cand, rem_need[tfid], d_buf[sfid], max_use)
    if qty < 1.0 or (
        d_rates[sfid] > 0 and d_stock[sfid] - qty < d_rates[sfid] * DONOR_SAFETY_MIN_DAYS - 1e-6
    ):
        return None
    rec = build_rec_dict(
        next_id, med_id, cand, tgt, route, qty, d_stock[sfid], d_rates[sfid], proj[tfid]
    )
    cand["batch_qty"], cand["at_risk_units"] = (
        round(cand["batch_qty"] - qty, 2),
        max(0.0, round(cand["at_risk_units"] - qty, 2)),
    )
    d_buf[sfid], d_stock[sfid] = round(d_buf[sfid] - qty, 2), round(d_stock[sfid] - qty, 2)
    proj[tfid], rem_need[tfid] = (
        round(proj[tfid] + qty, 2),
        max(0.0, round(rem_need[tfid] - qty, 2)),
    )
    return rec


def _init_deficit_state(
    rows: list[dict[str, Any]], warning_days: int
) -> tuple[list[dict[str, Any]], dict[int, float], dict[int, float]]:
    """Build sorted deficit facilities, remaining need, and projected stock maps."""
    deficits = sorted(
        [
            dict(r)
            for r in rows
            if r["days_to_stockout"] is not None
            and r["days_to_stockout"] < warning_days
            and r["daily_consumption_rate"] > 0
        ],
        key=lambda x: x["days_to_stockout"],
    )
    target_days = max(warning_days + 8, 22)
    rem_need = {
        d["facility_id"]: max(
            0.0, round(target_days * d["daily_consumption_rate"] - d["current_stock"], 2)
        )
        for d in deficits
    }
    proj = {d["facility_id"]: d["current_stock"] for d in deficits}
    return deficits, rem_need, proj


def _match_medicine_transfers(
    med_id: int,
    rows: list[dict[str, Any]],
    batches_map: dict[tuple[int, int], list[dict[str, Any]]],
    routes_map: dict[tuple[int, int], dict[str, Any]],
    fac_map: dict[int, dict[str, Any]],
    warning_days: int,
    start_id: int,
) -> list[dict[str, Any]]:
    """Match all eligible donor batches to deficit facilities for a single medicine."""
    deficits, rem_need, proj = _init_deficit_state(rows, warning_days)
    if not deficits:
        return []
    cands, d_buf, d_stock, d_rates = collect_donor_pool(rows, batches_map, med_id, warning_days)
    out: list[dict[str, Any]] = []
    for cand in cands:
        for tgt in deficits:
            rec = _try_match_target(
                med_id,
                cand,
                tgt,
                routes_map,
                fac_map,
                d_buf,
                d_stock,
                d_rates,
                proj,
                rem_need,
                start_id + len(out),
            )
            if rec:
                out.append(rec)
    return out


def compute_transfer_recommendations(
    conn: sqlite3.Connection, prefs: UserPreferences | None = None, today: date | None = None
) -> list[dict[str, Any]]:
    """Match near-expiry and surplus batches to deficit hospitals enforcing all guardrails."""
    prefs = prefs or UserPreferences(**DEFAULT_USER_PREFERENCES)
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs, today=today)
    routes_map = load_routes_map(conn)
    fac_map = {
        int(r["id"]): dict(r)
        for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()
    }
    batches_map: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for b in sorted(expiry, key=lambda x: (x["days_until_expiry"], x["batch_id"])):
        if b["days_until_expiry"] > 0 and b["quantity"] > 0:
            batches_map.setdefault((b["facility_id"], b["medicine_id"]), []).append(dict(b))
    by_med: dict[int, list[dict[str, Any]]] = {}
    for r in stockouts:
        by_med.setdefault(r["medicine_id"], []).append(r)
    recs: list[dict[str, Any]] = []
    for mid, rows in by_med.items():
        recs.extend(
            _match_medicine_transfers(
                mid, rows, batches_map, routes_map, fac_map, prefs.warning_days, len(recs) + 1
            )
        )
    recs.sort(
        key=lambda r: (
            ven_rank(r["ven_class"]),
            0 if r["expiry_units_saved"] > 0 else 1,
            r["target_days_before"],
            -r["expiry_units_saved"],
        )
    )
    return recs
