"""Simulation & operational control routes: thermal, disruptions, surges, admissions, quarantine."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.database import get_db, record_audit_log, utc_now_iso
from backend.schemas import (
    BatchQuarantineRequest,
    CreateAdmissionRequest,
    FacilityThermalUpdateRequest,
    RouteDisruptionUpdateRequest,
    SupplierDelayRequest,
    ToggleSurgeRequest,
    UserResponse,
)
from backend.services.auth_service import get_current_user

router = APIRouter(prefix="/api", tags=["Simulation & Operations"])


@router.patch("/facilities/{facility_id}/thermal")
def update_facility_thermal(
    facility_id: int,
    payload: FacilityThermalUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, dict[str, Any]]:
    """Feature 11: Update facility fridge reliability and heatwave alert status."""
    with get_db() as conn:
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()
        if not fac:
            raise HTTPException(status_code=404, detail="Facility not found.")
        conn.execute(
            "UPDATE facilities SET fridge_status = ?, fridge_temp_c = ?, ambient_temp_c = ?, heatwave_alert = ? WHERE id = ?",
            (payload.fridge_status, payload.fridge_temp_c, payload.ambient_temp_c, 1 if payload.heatwave_alert else 0, facility_id),
        )
        record_audit_log(
            conn, event_type="THERMAL_STATUS_UPDATED", entity_type="facility", entity_id=facility_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=facility_id,
            summary=f"Updated {fac['name']} fridge={payload.fridge_status} ({payload.fridge_temp_c}°C), ambient={payload.ambient_temp_c}°C",
        )
        updated = conn.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()
        return {"facility": dict(updated)}


@router.patch("/routes/{route_id}/disruption")
def update_route_disruption(
    route_id: int,
    payload: RouteDisruptionUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Feature 14: Toggle flood/roadblock disruption on a Bengaluru courier route."""
    with get_db() as conn:
        route = conn.execute(
            "SELECT r.*, sf.code AS src_code, tf.code AS tgt_code FROM facility_routes r JOIN facilities sf ON r.source_facility_id = sf.id JOIN facilities tf ON r.target_facility_id = tf.id WHERE r.id = ?",
            (route_id,),
        ).fetchone()
        if not route:
            raise HTTPException(status_code=404, detail="Route not found.")
        reason = payload.disruption_reason.strip() if payload.is_disrupted else ""
        conn.execute("UPDATE facility_routes SET is_disrupted = ?, disruption_reason = ? WHERE id = ?", (1 if payload.is_disrupted else 0, reason, route_id))
        record_audit_log(
            conn, event_type="ROUTE_DISRUPTION_UPDATED", entity_type="facility_route", entity_id=route_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role,
            facility_id=int(route["source_facility_id"]),
            summary=f"{'Disrupted' if payload.is_disrupted else 'Restored'} corridor {route['src_code']} -> {route['tgt_code']}" + (f" ({reason})" if reason else ""),
        )
        return {"route_id": route_id, "is_disrupted": payload.is_disrupted, "disruption_reason": reason}


@router.get("/surges")
def list_surges(_: UserResponse = Depends(get_current_user)) -> dict[str, list[dict[str, Any]]]:
    """Feature 13: List outbreak/seasonal demand surge scenarios."""
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM outbreak_surges ORDER BY id").fetchall()
    return {"surges": [dict(r) for r in rows]}


@router.patch("/surges/{surge_id}")
def toggle_surge(
    surge_id: int,
    payload: ToggleSurgeRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, dict[str, Any]]:
    """Feature 13: Activate or deactivate an outbreak/seasonal surge multiplier."""
    with get_db() as conn:
        surge = conn.execute("SELECT * FROM outbreak_surges WHERE id = ?", (surge_id,)).fetchone()
        if not surge:
            raise HTTPException(status_code=404, detail="Surge scenario not found.")
        mult = payload.demand_multiplier if payload.demand_multiplier is not None else float(surge["demand_multiplier"])
        conn.execute("UPDATE outbreak_surges SET is_active = ?, demand_multiplier = ?, updated_at = ? WHERE id = ?", (1 if payload.is_active else 0, mult, utc_now_iso(), surge_id))
        record_audit_log(
            conn, event_type="SURGE_FORECAST_UPDATED", entity_type="outbreak_surge", entity_id=surge_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=None,
            summary=f"{'Activated' if payload.is_active else 'Deactivated'} {surge['name']} ({mult}x demand)",
        )
        return {"surge": dict(conn.execute("SELECT * FROM outbreak_surges WHERE id = ?", (surge_id,)).fetchone())}


@router.get("/admissions")
def list_admissions(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: UserResponse = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    """Feature 15: List scheduled surgeries, maternity admissions, and chronic cycles."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT sa.*, f.code AS facility_code, f.name AS facility_name, m.name AS medicine_name, m.unit FROM scheduled_admissions sa JOIN facilities f ON sa.facility_id = f.id JOIN medicines m ON sa.medicine_id = m.id WHERE sa.is_active = 1 ORDER BY sa.scheduled_days_ahead ASC, sa.id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return {"admissions": [dict(r) for r in rows]}


@router.post("/admissions", status_code=201)
def create_admission(
    payload: CreateAdmissionRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Feature 15: Schedule a surgery, maternity admission, or chronic cycle."""
    with get_db() as conn:
        fac = conn.execute("SELECT * FROM facilities WHERE id = ?", (payload.facility_id,)).fetchone()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (payload.medicine_id,)).fetchone()
        if not fac or not med:
            raise HTTPException(status_code=404, detail="Facility or medicine not found.")
        cur = conn.execute(
            "INSERT INTO scheduled_admissions (facility_id, medicine_id, event_type, patient_count, extra_units_per_patient, scheduled_days_ahead, notes, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
            (payload.facility_id, payload.medicine_id, payload.event_type, payload.patient_count, payload.extra_units_per_patient, payload.scheduled_days_ahead, payload.notes.strip()),
        )
        adm_id = int(cur.lastrowid)
        extra_daily = round((payload.patient_count * payload.extra_units_per_patient) / payload.scheduled_days_ahead, 2)
        record_audit_log(
            conn, event_type="ADMISSION_SCHEDULED", entity_type="scheduled_admission", entity_id=adm_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=payload.facility_id,
            summary=f"Scheduled {payload.event_type} ({payload.patient_count} patients) at {fac['name']}: +{extra_daily} {med['unit']}/day of {med['name']}",
        )
        return {"admission_id": adm_id, "extra_daily_rate": extra_daily}


@router.patch("/batches/{batch_id}/quarantine")
def toggle_batch_quarantine(
    batch_id: int,
    payload: BatchQuarantineRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Feature 17: Quarantine or release a medicine batch."""
    with get_db() as conn:
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found.")
        reason = payload.quarantine_reason.strip() if payload.is_quarantined else ""
        conn.execute("UPDATE batches SET is_quarantined = ?, quarantine_reason = ? WHERE id = ?", (1 if payload.is_quarantined else 0, reason, batch_id))
        record_audit_log(
            conn, event_type="BATCH_QUARANTINED" if payload.is_quarantined else "BATCH_RELEASED",
            entity_type="batch", entity_id=batch_id, user_id=current_user.id,
            user_name=current_user.full_name, user_role=current_user.role, facility_id=int(batch["facility_id"]),
            summary=f"{'Quarantined' if payload.is_quarantined else 'Released'} batch {batch['batch_code']} ({reason or 'Cleared'})",
        )
        return {"batch_id": batch_id, "is_quarantined": payload.is_quarantined, "quarantine_reason": reason}


@router.patch("/medicines/{medicine_id}/delay")
def update_supplier_delay(
    medicine_id: int,
    payload: SupplierDelayRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    """Feature 18: Shift supplier lead time by delay days and recalculate ROP."""
    with get_db() as conn:
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (medicine_id,)).fetchone()
        if not med:
            raise HTTPException(status_code=404, detail="Medicine not found.")
        conn.execute("UPDATE medicines SET supplier_delay_days = ? WHERE id = ?", (payload.supplier_delay_days, medicine_id))
        record_audit_log(
            conn, event_type="SUPPLIER_DELAY_UPDATED", entity_type="medicine", entity_id=medicine_id,
            user_id=current_user.id, user_name=current_user.full_name, user_role=current_user.role, facility_id=None,
            summary=f"Set supplier delay for {med['name']} to +{payload.supplier_delay_days} days",
        )
        return {"medicine_id": medicine_id, "supplier_delay_days": payload.supplier_delay_days}
