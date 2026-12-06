"""Feature 11: Cold-chain fridge failure and heatwave spoilage early warning."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.config import THERMAL_THRESHOLDS


def _classify_spoilage_risk(fs: str, ft: float) -> tuple[str, str]:
    """Classify fridge/heatwave spoilage severity and recommended action."""
    if fs == "BROKEN" or ft > THERMAL_THRESHOLDS.critical_fridge_c:
        return "CRITICAL", "Immediate cold-chain evacuation required within 2 hours."
    if fs == "DEGRADED" or ft > THERMAL_THRESHOLDS.max_fridge_c:
        return (
            "HIGH",
            "Dispatch mobile reefer technician and shift 2C-8C stock to insulated carriers.",
        )
    return (
        "WARNING",
        f"Monitor fridge compressor load during heatwave (>{int(THERMAL_THRESHOLDS.heatwave_ambient_c)}C).",
    )


def _build_spoilage_alert(
    fid: int,
    fac: dict[str, Any],
    f_batches: list[dict[str, Any]],
    fs: str,
    ft: float,
    hw: bool,
) -> dict[str, Any]:
    """Assemble one spoilage alert dictionary for a facility."""
    risk, action = _classify_spoilage_risk(fs, ft)
    return {
        "facility_id": fid,
        "facility_code": fac["code"],
        "facility_name": fac["name"],
        "staff_name": fac["lead_staff_name"],
        "staff_role": fac["lead_staff_role"],
        "fridge_status": fs,
        "fridge_temp_c": ft,
        "ambient_temp_c": float(fac.get("ambient_temp_c", THERMAL_THRESHOLDS.default_ambient_c)),
        "heatwave_alert": hw,
        "risk_level": risk,
        "affected_batch_count": len(f_batches),
        "at_risk_spoilage_units": round(sum(float(b["quantity"]) for b in f_batches), 2),
        "at_risk_spoilage_value_inr": round(
            sum(float(b["quantity"]) * float(b["unit_cost_inr"]) for b in f_batches), 2
        ),
        "medicines_affected": sorted({b["medicine_name"] for b in f_batches}),
        "recommended_action": action,
    }


def compute_spoilage_alerts(
    conn: sqlite3.Connection, today: date | None = None
) -> list[dict[str, Any]]:
    """Feature 11: Flag 2C-8C cold-chain stock at risk from broken/degraded fridges or heatwaves."""
    ref_today = today or date.today()
    facilities = {
        int(r["id"]): dict(r)
        for r in conn.execute("SELECT * FROM facilities ORDER BY code").fetchall()
    }
    batches = [
        dict(r)
        for r in conn.execute(
            "SELECT b.*, m.name AS medicine_name, m.unit_cost_inr FROM batches b JOIN medicines m ON b.medicine_id = m.id WHERE b.quantity > 0 AND b.is_quarantined = 0 AND m.requires_cold_chain = 1 AND b.expiry_date >= ?",
            (ref_today.isoformat(),),
        ).fetchall()
    ]
    alerts: list[dict[str, Any]] = []
    for fid, fac in facilities.items():
        fs = fac.get("fridge_status", "HEALTHY")
        ft = float(fac.get("fridge_temp_c", THERMAL_THRESHOLDS.default_fridge_c))
        hw = bool(fac.get("heatwave_alert", 0))
        if fs == "HEALTHY" and not hw and ft <= THERMAL_THRESHOLDS.max_fridge_c:
            continue
        f_batches = [b for b in batches if int(b["facility_id"]) == fid]
        if f_batches:
            alerts.append(_build_spoilage_alert(fid, fac, f_batches, fs, ft, hw))
    alerts.sort(
        key=lambda a: (
            {"CRITICAL": 0, "HIGH": 1, "WARNING": 2}.get(a["risk_level"], 3),
            -a["at_risk_spoilage_value_inr"],
        )
    )
    return alerts
