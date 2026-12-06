"""Donor pool collection and transfer recommendation assembly helpers."""

from __future__ import annotations

import math
from typing import Any

from backend.config import DONOR_SAFETY_MIN_DAYS, MIN_VIABLE_EXPIRY_DAYS, SURPLUS_FLOOR_DAYS


def _batch_candidate(r: dict[str, Any], b: dict[str, Any], fid: int) -> dict[str, Any]:
    """Create a candidate donor batch entry."""
    return {
        "priority": 0 if b["at_risk_expiry_units"] > 0 else 1,
        "facility_id": fid,
        "facility_code": r["facility_code"],
        "facility_name": r["facility_name"],
        "staff_name": r["staff_name"],
        "batch_id": b["batch_id"],
        "batch_code": b["batch_code"],
        "batch_qty": b["quantity"],
        "expiry_date": b["expiry_date"],
        "days_until_expiry": b["days_until_expiry"],
        "at_risk_units": b["at_risk_expiry_units"],
    }


def collect_donor_pool(
    rows: list[dict[str, Any]],
    batches_map: dict[tuple[int, int], list[dict[str, Any]]],
    med_id: int,
    warning_days: int,
) -> tuple[list[dict[str, Any]], dict[int, float], dict[int, float], dict[int, float]]:
    """Collect eligible donor batches respecting the 14-day Donor Safety Shield."""
    cands, buf, stock, rates = [], {}, {}, {}
    for r in rows:
        fid, rate = int(r["facility_id"]), float(r["daily_consumption_rate"])
        if r["days_to_stockout"] is not None and r["days_to_stockout"] < warning_days:
            continue
        f_batches = batches_map.get((fid, med_id), [])
        floor = (
            DONOR_SAFETY_MIN_DAYS
            if any(b["at_risk_expiry_units"] > 0 for b in f_batches)
            else SURPLUS_FLOOR_DAYS
        )
        avail = min(
            max(0.0, round(r["current_stock"] - rate * DONOR_SAFETY_MIN_DAYS, 2)),
            max(0.0, round(r["current_stock"] - rate * floor, 2)),
        )
        if avail < 1.0:
            continue
        buf[fid], stock[fid], rates[fid] = avail, float(r["current_stock"]), rate
        cands.extend(
            [
                _batch_candidate(r, b, fid)
                for b in f_batches
                if b["days_until_expiry"] >= MIN_VIABLE_EXPIRY_DAYS
            ]
        )
    cands.sort(key=lambda c: (c["priority"], -c["at_risk_units"], c["days_until_expiry"]))
    return cands, buf, stock, rates


def compute_send_quantity(
    cand: dict[str, Any], need: float, avail_donor: float, max_usable: float
) -> float:
    """Calculate whole units to transfer without exceeding donor buffer or shelf-life."""
    cap = max_usable if cand["priority"] == 0 else need
    desired = min(need, avail_donor, cand["batch_qty"], max(1.0, cap))
    if cand["at_risk_units"] > 0:
        desired = min(
            max(cand["at_risk_units"], min(need, cap)), avail_donor, cand["batch_qty"], max_usable
        )
        if desired > need + 3:
            desired = min(need, avail_donor, cand["batch_qty"], max_usable)
    qty = float(int(round(desired)))
    return float(int(math.floor(min(qty, cand["batch_qty"], avail_donor, max_usable))))


def _rec_facility_fields(
    cand: dict[str, Any], target: dict[str, Any], route: dict[str, Any]
) -> dict[str, Any]:
    """Build source/target/route fields for a transfer recommendation."""
    return {
        "source_facility_id": cand["facility_id"],
        "source_facility_code": cand["facility_code"],
        "source_facility_name": cand["facility_name"],
        "source_staff_name": cand["staff_name"],
        "source_batch_id": cand["batch_id"],
        "source_batch_code": cand["batch_code"],
        "batch_expiry_date": cand["expiry_date"],
        "days_until_expiry": cand["days_until_expiry"],
        "target_facility_id": target["facility_id"],
        "target_facility_code": target["facility_code"],
        "target_facility_name": target["facility_name"],
        "target_staff_name": target["staff_name"],
        "transit_hours": route["transit_hours"],
        "transit_days": route["transit_days"],
        "rerouted": route["rerouted"],
        "route_path": " -> ".join(route["path_codes"]),
        "disruption_reason": route["disruption_reason"],
        "insulated_box_holdover_hours": route["insulated_box_holdover_hours"],
        "cold_chain_status": "VERIFIED" if target["requires_cold_chain"] else "NOT_REQUIRED",
    }


def _rec_metrics_fields(
    qty: float,
    usable: float,
    donor_before: float,
    donor_rate: float,
    proj_stock: float,
    before_d: float,
    after_d: float,
    exp_saved: float,
    unit_cost: float,
    rationale: str,
) -> dict[str, Any]:
    """Build numeric donor/target guardrail metrics for a recommendation."""
    donor_after = round(donor_before - qty, 2)
    return {
        "recommended_quantity": qty,
        "usable_units": usable,
        "viability_status": "VIABLE" if usable >= qty else "WARNING",
        "donor_stock_before": round(donor_before, 2),
        "donor_stock_after": donor_after,
        "donor_days_before": round(donor_before / donor_rate, 2) if donor_rate > 0 else None,
        "donor_days_after": round(donor_after / donor_rate, 2) if donor_rate > 0 else None,
        "donor_min_buffer_days": DONOR_SAFETY_MIN_DAYS,
        "donor_min_buffer_units": round(donor_rate * DONOR_SAFETY_MIN_DAYS, 2),
        "target_current_stock": round(proj_stock, 2),
        "target_days_before": before_d,
        "target_days_after": after_d,
        "days_gained_target": round(after_d - before_d, 2),
        "expiry_units_saved": exp_saved,
        "waste_value_saved_inr": round(exp_saved * unit_cost, 2),
        "rationale": rationale,
    }


def _rec_rationale(
    cand: dict[str, Any],
    target: dict[str, Any],
    route: dict[str, Any],
    qty: float,
    before_d: float,
    after_d: float,
    exp_saved: float,
) -> str:
    """Format plain-English rationale for a transfer recommendation."""
    tag = "FEFO Expiry Salvage" if exp_saved > 0 else "Surplus Rebalancing"
    base = (
        f"{tag} [{target['ven_class']}-{target['ven_label']}]: Move {int(qty)} {target['unit']} "
        f"of {target['medicine_name']} (batch {cand['batch_code']}, exp {cand['expiry_date']}) "
        f"from {cand['facility_name']} to {target['facility_name']} ({route['transit_hours']:g}h transit), "
        f"lifting runway from {before_d}d to {after_d}d"
    )
    return base + (
        f" and preventing {int(exp_saved)} at-risk expiry units." if exp_saved > 0 else "."
    )


def build_rec_dict(
    rec_id: int,
    med_id: int,
    cand: dict[str, Any],
    target: dict[str, Any],
    route: dict[str, Any],
    qty: float,
    donor_before: float,
    donor_rate: float,
    proj_stock: float,
) -> dict[str, Any]:
    """Assemble a transfer recommendation payload with full guardrail metrics."""
    eff_days = max(0.0, cand["days_until_expiry"] - route["transit_days"])
    usable = round(min(qty, eff_days * target["daily_consumption_rate"]), 2)
    before_d = round(proj_stock / target["daily_consumption_rate"], 2)
    after_d = round((proj_stock + qty) / target["daily_consumption_rate"], 2)
    exp_saved = round(min(qty, cand["at_risk_units"]), 2)
    rationale = _rec_rationale(cand, target, route, qty, before_d, after_d, exp_saved)
    return {
        "recommendation_id": f"REC-{rec_id:03d}",
        "priority_type": "FEFO_SALVAGE" if exp_saved > 0 else "SURPLUS_REBALANCE",
        "medicine_id": med_id,
        "medicine_code": target["medicine_code"],
        "medicine_name": target["medicine_name"],
        "ven_class": target["ven_class"],
        "ven_label": target["ven_label"],
        "requires_cold_chain": target["requires_cold_chain"],
        "storage_temp_range": target["storage_temp_range"],
        "unit": target["unit"],
        "unit_cost_inr": float(target["unit_cost_inr"]),
        **_rec_facility_fields(cand, target, route),
        **_rec_metrics_fields(
            qty,
            usable,
            donor_before,
            donor_rate,
            proj_stock,
            before_d,
            after_d,
            exp_saved,
            float(target["unit_cost_inr"]),
            rationale,
        ),
    }
