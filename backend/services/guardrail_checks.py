"""Transfer guardrail check helpers for viability, donor shield, and cold-chain."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.config import DONOR_SAFETY_MIN_DAYS


def blocked_route_result(route: dict[str, Any]) -> dict[str, Any]:
    """Build blocked guardrail response when no viable corridor exists."""
    return {
        "found": True,
        "can_dispatch": False,
        "block_reasons": [
            f"Route disrupted ({route['disruption_reason']}) with no alternate corridor available."
        ],
        "viability_status": "BLOCKED",
        "viability_reason": route["route_notes"],
        "donor_shield_ok": True,
        "donor_shield_reason": "Not evaluated due to route disruption.",
        "cold_chain_ok": False,
        "cold_chain_status": "BLOCKED",
        "cold_chain_reason": route["route_notes"],
        "transit_hours": route["transit_hours"],
        "transit_days": route["transit_days"],
        "usable_units": 0.0,
        "donor_days_before": None,
        "donor_days_after": None,
    }


def fetch_transfer_entities(
    conn: sqlite3.Connection, src_id: int, tgt_id: int, med_id: int, batch_id: int
) -> tuple[sqlite3.Row | None, sqlite3.Row | None, sqlite3.Row | None, sqlite3.Row | None]:
    """Fetch source facility, target facility, medicine, and batch rows."""
    return (
        conn.execute("SELECT * FROM facilities WHERE id = ?", (src_id,)).fetchone(),
        conn.execute("SELECT * FROM facilities WHERE id = ?", (tgt_id,)).fetchone(),
        conn.execute("SELECT * FROM medicines WHERE id = ?", (med_id,)).fetchone(),
        conn.execute(
            "SELECT * FROM batches WHERE id = ? AND facility_id = ? AND medicine_id = ?",
            (batch_id, src_id, med_id),
        ).fetchone(),
    )


def load_pair_metrics(
    conn: sqlite3.Connection, src_id: int, tgt_id: int, med_id: int, ref_today: date
) -> tuple[float, float, float]:
    """Fetch donor usable stock and donor/receiver daily consumption rates."""
    donor_stock = float(
        conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS s FROM batches WHERE facility_id = ? AND medicine_id = ? AND quantity > 0 AND is_quarantined = 0 AND expiry_date >= ?",
            (src_id, med_id, ref_today.isoformat()),
        ).fetchone()["s"]
    )
    dr = conn.execute(
        "SELECT daily_consumption_rate FROM facility_consumption WHERE facility_id = ? AND medicine_id = ?",
        (src_id, med_id),
    ).fetchone()
    rr = conn.execute(
        "SELECT daily_consumption_rate FROM facility_consumption WHERE facility_id = ? AND medicine_id = ?",
        (tgt_id, med_id),
    ).fetchone()
    return (
        donor_stock,
        (float(dr["daily_consumption_rate"]) if dr else 0.0),
        (float(rr["daily_consumption_rate"]) if rr else 0.0),
    )


def check_viability(
    batch: sqlite3.Row,
    med: sqlite3.Row,
    tgt_fac: sqlite3.Row,
    route: dict[str, Any],
    qty: float,
    recv_rate: float,
    ref_today: date,
) -> dict[str, Any]:
    """Compute Feature 6 shelf-life vs travel-time usable units and status."""
    days_exp = (date.fromisoformat(batch["expiry_date"]) - ref_today).days
    eff_days = max(0.0, round(days_exp - route["transit_days"], 3))
    usable = (
        0.0
        if days_exp <= route["transit_days"]
        else round(min(qty, eff_days * recv_rate) if recv_rate > 0 else qty, 2)
    )
    wasted = round(max(0.0, qty - usable), 2)
    if days_exp <= route["transit_days"] or usable <= 0:
        st, msg = (
            "BLOCKED",
            f"Shelf-life check blocked: batch {batch['batch_code']} expires in {days_exp}d against {route['transit_days']}d transit; usable units = 0.",
        )
    elif usable < qty:
        st, msg = (
            "WARNING",
            f"Partial expiry warning: {usable:g} of {qty:g} {med['unit']} consumable at {tgt_fac['name']} before expiry ({wasted:g} at risk).",
        )
    else:
        st, msg = (
            "VIABLE",
            f"Viable: all {usable:g} {med['unit']} consumable before expiry ({days_exp}d shelf life vs {route['transit_hours']:g}h transit).",
        )
    return {
        "days_to_expiry": days_exp,
        "usable_units": usable,
        "wasted_units": wasted,
        "viability_status": st,
        "viability_reason": msg,
    }


def check_donor_shield(
    src_fac: sqlite3.Row, med: sqlite3.Row, donor_stock: float, donor_rate: float, qty: float
) -> dict[str, Any]:
    """Enforce Feature 7 minimum 14-day local safety stock buffer at donor."""
    min_buf, after_stock = round(donor_rate * DONOR_SAFETY_MIN_DAYS, 2), round(donor_stock - qty, 2)
    d_before = round(donor_stock / donor_rate, 2) if donor_rate > 0 else None
    d_after = round(after_stock / donor_rate, 2) if donor_rate > 0 else None
    ok = (donor_rate == 0.0) or (after_stock >= min_buf - 1e-6)
    reason = (
        f"Donor Safety Shield passed: {src_fac['name']} keeps {d_after}d ({after_stock:g} {med['unit']}) >= {int(DONOR_SAFETY_MIN_DAYS)}d buffer."
        if ok
        else f"Donor Safety Shield blocked: transfer drains {src_fac['name']} from {d_before}d to {d_after}d (< {int(DONOR_SAFETY_MIN_DAYS)}d / {min_buf:g} {med['unit']} buffer)."
    )
    return {
        "donor_stock_before": round(donor_stock, 2),
        "donor_stock_after": after_stock,
        "donor_days_before": d_before,
        "donor_days_after": d_after,
        "donor_min_buffer_days": DONOR_SAFETY_MIN_DAYS,
        "donor_min_buffer_units": min_buf,
        "donor_shield_ok": ok,
        "donor_shield_reason": reason,
    }


def check_cold_chain(
    src_fac: sqlite3.Row, tgt_fac: sqlite3.Row, med: sqlite3.Row, route: dict[str, Any]
) -> dict[str, Any]:
    """Enforce Feature 10 fridge-safe 2C-8C capability and holdover window."""
    req, temp = bool(med["requires_cold_chain"]), med["storage_temp_range"]
    hold, hrs = route["insulated_box_holdover_hours"], route["transit_hours"]
    margin = round(hold - hrs, 2)
    base = {"requires_cold_chain": req, "storage_temp_range": temp, "thermal_margin_hours": margin}
    if not req:
        return {
            **base,
            "cold_chain_status": "NOT_REQUIRED",
            "cold_chain_ok": True,
            "cold_chain_reason": f"Ambient product ({temp}); standard courier permitted.",
        }
    if not route["cold_chain_capable"]:
        return {
            **base,
            "cold_chain_status": "BLOCKED",
            "cold_chain_ok": False,
            "cold_chain_reason": f"Thermal guardrail blocked: {src_fac['code']} -> {tgt_fac['code']} lacks cold-chain transport for {temp} biologic {med['name']}.",
        }
    if hrs > hold:
        return {
            **base,
            "cold_chain_status": "BLOCKED",
            "cold_chain_ok": False,
            "cold_chain_reason": f"Thermal window exceeded: transit {hrs:g}h > insulated box holdover {hold:g}h for {temp} biologic {med['name']}.",
        }
    return {
        **base,
        "cold_chain_status": "VERIFIED",
        "cold_chain_ok": True,
        "cold_chain_reason": f"Fridge-safe {temp} verified: {hrs:g}h transit <= {hold:g}h box holdover (+{margin:g}h margin).",
    }


def collect_block_reasons(
    batch: sqlite3.Row,
    med: sqlite3.Row,
    src_fac: sqlite3.Row,
    donor_stock: float,
    qty: float,
    v: dict[str, Any],
    d: dict[str, Any],
    c: dict[str, Any],
) -> list[str]:
    """Aggregate all blocking guardrail violations."""
    reserve = float(med["crash_cart_reserve_units"] or 0.0)
    checks: tuple[tuple[bool, str], ...] = (
        (
            bool(batch["is_quarantined"]),
            f"Batch {batch['batch_code']} is quarantined ({batch['quarantine_reason'] or 'Quality Hold'}).",
        ),
        (
            float(batch["quantity"]) < qty,
            f"Insufficient stock in batch {batch['batch_code']}: {float(batch['quantity']):g} available, {qty:g} requested.",
        ),
        (
            (donor_stock - qty) < (reserve - 1e-6),
            f"Crash-cart emergency reserve lock: {src_fac['name']} must retain >= {reserve:g} {med['unit']} of {med['name']}.",
        ),
        (v["viability_status"] == "BLOCKED", str(v["viability_reason"])),
        (not d["donor_shield_ok"], str(d["donor_shield_reason"])),
        (not c["cold_chain_ok"], str(c["cold_chain_reason"])),
    )
    return [msg for failed, msg in checks if failed]
