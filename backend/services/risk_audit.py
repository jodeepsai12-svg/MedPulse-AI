"""Features 5, 18, and 20: Anomaly detection, counterfactual sandbox, and AI insights."""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import (
    DEFAULT_USER_PREFERENCES,
    DIVERSION_CRITICAL_RATIO,
    DIVERSION_SPIKE_RATIO,
)
from backend.schemas import UserPreferences
from backend.services.ai_insights import compute_ai_insights
from backend.services.fefo_coldchain import compute_stockout_and_expiry
from backend.services.redistribution import (
    compute_milk_run_bundles,
    compute_transfer_recommendations,
)

__all__ = [
    "compute_ai_insights",
    "compute_counterfactual_sandbox",
    "compute_diversion_anomalies",
]


def _collect_med_anomalies(med_id: int, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Evaluate burn-rate spike anomalies for a single medicine across facilities."""
    rates = [r["daily_consumption_rate"] for r in rows if r["daily_consumption_rate"] > 0]
    if len(rates) < 2:
        return []
    avg = sum(rates) / len(rates)
    if avg <= 0:
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        ratio = round(r["daily_consumption_rate"] / avg, 2)
        if ratio >= DIVERSION_SPIKE_RATIO:
            out.append(
                {
                    "facility_id": r["facility_id"],
                    "facility_code": r["facility_code"],
                    "facility_name": r["facility_name"],
                    "staff_name": r["staff_name"],
                    "medicine_id": med_id,
                    "medicine_name": r["medicine_name"],
                    "daily_rate": r["daily_consumption_rate"],
                    "network_avg_rate": round(avg, 2),
                    "spike_ratio": ratio,
                    "severity": "CRITICAL" if ratio >= DIVERSION_CRITICAL_RATIO else "HIGH",
                    "summary": f"{r['facility_name']} burn rate ({r['daily_consumption_rate']}/d) is {ratio}x the network average ({avg:.2f}/d) for {r['medicine_name']}.",
                }
            )
    return out


def compute_diversion_anomalies(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
) -> list[dict[str, Any]]:
    """Feature 18: Flag abnormal burn-rate spikes (>=1.8x peer average)."""
    stockouts, _ = compute_stockout_and_expiry(conn, prefs=prefs)
    by_med: dict[int, list[dict[str, Any]]] = {}
    for s in stockouts:
        by_med.setdefault(int(s["medicine_id"]), []).append(s)

    anomalies: list[dict[str, Any]] = []
    for med_id, rows in by_med.items():
        anomalies.extend(_collect_med_anomalies(med_id, rows))
    return anomalies


def _counterfactual_payload(
    base_so: int,
    with_so: int,
    base_waste_u: float,
    salvaged_u: float,
    base_waste_v: float,
    salvaged_v: float,
    milk_saved: float,
    recs_count: int,
) -> dict[str, Any]:
    """Assemble counterfactual sandbox comparison dictionary."""
    return {
        "without_medpulse": {
            "stockouts_14d": base_so,
            "expiry_waste_units": base_waste_u,
            "expiry_waste_inr": base_waste_v,
            "transport_overhead_inr": round(milk_saved * 2.5, 2),
        },
        "with_medpulse": {
            "stockouts_14d": with_so,
            "expiry_waste_units": round(max(0.0, base_waste_u - salvaged_u), 2),
            "expiry_waste_inr": round(max(0.0, base_waste_v - salvaged_v), 2),
            "expiry_units_salvaged": salvaged_u,
            "milk_run_savings_inr": milk_saved,
            "total_value_protected_inr": round(salvaged_v + milk_saved, 2),
        },
        "delta": {
            "stockouts_prevented": max(0, base_so - with_so),
            "expiry_units_saved": salvaged_u,
            "waste_inr_saved": salvaged_v,
            "transport_inr_saved": milk_saved,
            "total_value_protected_inr": round(salvaged_v + milk_saved, 2),
            "active_recommendations": recs_count,
        },
    }


def compute_counterfactual_sandbox(
    conn: sqlite3.Connection,
    prefs: UserPreferences | None = None,
) -> dict[str, Any]:
    """Feature 20: Compare With MedPulse AI vs Without MedPulse AI baseline outcomes."""
    stockouts, expiry = compute_stockout_and_expiry(conn, prefs=prefs)
    recs = compute_transfer_recommendations(conn, prefs=prefs)
    milk_runs = compute_milk_run_bundles(conn, recs)
    w_days = prefs.warning_days if prefs else DEFAULT_USER_PREFERENCES["warning_days"]
    base_so = sum(
        1 for s in stockouts if s["days_to_stockout"] is not None and s["days_to_stockout"] < w_days
    )
    covered = {(int(r["target_facility_id"]), int(r["medicine_id"])) for r in recs}
    with_so = sum(
        1
        for s in stockouts
        if s["days_to_stockout"] is not None
        and s["days_to_stockout"] < w_days
        and (int(s["facility_id"]), int(s["medicine_id"])) not in covered
    )
    base_waste_u = round(sum(float(b["at_risk_expiry_units"]) for b in expiry), 2)
    base_waste_v = round(sum(float(b["at_risk_value_inr"]) for b in expiry), 2)
    salvaged_u = round(sum(float(r["expiry_units_saved"]) for r in recs), 2)
    salvaged_v = round(sum(float(r["waste_value_saved_inr"]) for r in recs), 2)
    milk_saved = round(sum(float(b["transport_cost_saved_inr"]) for b in milk_runs), 2)
    return _counterfactual_payload(
        base_so, with_so, base_waste_u, salvaged_u, base_waste_v, salvaged_v, milk_saved, len(recs)
    )
