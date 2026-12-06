"""Pydantic v2 request and response schemas for MedPulse AI."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class UserPreferences(BaseModel):
    """Persisted alert threshold and layout preferences for an authenticated user."""

    critical_days: int = Field(default=7, ge=1, le=30)
    warning_days: int = Field(default=14, ge=2, le=60)
    expiry_window_days: int = Field(default=30, ge=5, le=180)
    default_facility_id: int | None = None
    compact_view: bool = False


class RegisterRequest(BaseModel):
    """Payload to register a new healthcare staff user account."""

    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=100)
    role: Literal["Pharmacist", "Supply Officer", "Regional Coordinator", "Admin"] = "Pharmacist"
    facility_id: int | None = None


class LoginRequest(BaseModel):
    """Payload for email/password authentication."""

    email: str = Field(..., min_length=3, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)


class DemoLoginRequest(BaseModel):
    """Optional target demo email for 1-Click Demo Login."""

    email: str | None = Field(default=None, max_length=120)


class UserResponse(BaseModel):
    """Public profile returned for authenticated users without password hashes."""

    id: int
    email: str
    full_name: str
    role: str
    facility_id: int | None
    facility_name: str | None
    facility_code: str | None
    preferences: UserPreferences
    is_demo_user: bool
    created_at: str


class AuthResponse(BaseModel):
    """JWT access token and authenticated user profile."""

    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class UpdatePreferencesRequest(BaseModel):
    """Partial update payload for user threshold and display preferences."""

    critical_days: int | None = Field(default=None, ge=1, le=30)
    warning_days: int | None = Field(default=None, ge=2, le=60)
    expiry_window_days: int | None = Field(default=None, ge=5, le=180)
    default_facility_id: int | None = None
    compact_view: bool | None = None


class ConsumptionRateUpdateRequest(BaseModel):
    """Payload to update daily consumption burn rate for a facility and medicine."""

    facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    daily_consumption_rate: float = Field(..., ge=0.0, le=10000.0)


class ConsumeStockRequest(BaseModel):
    """Payload to dispense stock using FEFO batch deduction."""

    facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0.0, le=100000.0)


class AddBatchRequest(BaseModel):
    """Payload to receive a new medicine batch into SQLite inventory."""

    facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    batch_code: str = Field(..., min_length=2, max_length=60)
    quantity: float = Field(..., gt=0.0, le=1000000.0)
    expiry_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    source_info: str = Field(default="Manual Receipt", max_length=120)


class ApproveTransferRequest(BaseModel):
    """Payload to approve and atomically dispatch an inter-hospital transfer."""

    source_facility_id: int = Field(..., ge=1)
    target_facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    source_batch_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0.0, le=1000000.0)
    rationale: str = Field(default="Smart FEFO redistribution approved", max_length=500)


class ValidateTransferRequest(BaseModel):
    """Pre-flight validation payload for viability, donor shield, and cold-chain checks."""

    source_facility_id: int = Field(..., ge=1)
    target_facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    source_batch_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0.0, le=1000000.0)


class ApproveSubstitutionRequest(BaseModel):
    """Payload to approve a therapeutic substitute with pharmacist sign-off notes."""

    facility_id: int = Field(..., ge=1)
    primary_medicine_id: int = Field(..., ge=1)
    substitute_medicine_id: int = Field(..., ge=1)
    primary_quantity_equivalent: float = Field(..., gt=0.0, le=100000.0)
    pharmacist_notes: str = Field(..., min_length=4, max_length=500)


class FacilityThermalUpdateRequest(BaseModel):
    """Payload to update facility cold-storage fridge status and heatwave alerts."""

    fridge_status: Literal["HEALTHY", "DEGRADED", "BROKEN"]
    fridge_temp_c: float = Field(..., ge=-20.0, le=50.0)
    ambient_temp_c: float = Field(..., ge=0.0, le=55.0)
    heatwave_alert: bool = False


class RouteDisruptionUpdateRequest(BaseModel):
    """Payload to toggle flood/roadblock disruption on a Bengaluru courier route."""

    is_disrupted: bool
    disruption_reason: str = Field(default="Monsoon Highway Flooding", max_length=200)


class ToggleSurgeRequest(BaseModel):
    """Payload to activate or deactivate an outbreak/seasonal demand surge."""

    is_active: bool
    demand_multiplier: float | None = Field(default=None, ge=1.0, le=5.0)


class CreateAdmissionRequest(BaseModel):
    """Payload to schedule upcoming surgery, maternity, or chronic clinic demand."""

    facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    event_type: Literal["SURGERY", "MATERNITY", "CHRONIC_CYCLE"] = "SURGERY"
    patient_count: int = Field(..., ge=1, le=500)
    extra_units_per_patient: float = Field(..., gt=0.0, le=100.0)
    scheduled_days_ahead: int = Field(default=5, ge=1, le=30)
    notes: str = Field(default="Scheduled clinical demand", max_length=200)


class BatchQuarantineRequest(BaseModel):
    """Payload to quarantine or release a batch."""

    is_quarantined: bool
    quarantine_reason: str = Field(default="Quality / Recall Hold", max_length=200)


class SupplierDelayRequest(BaseModel):
    """Payload to adjust supplier delay days for a medicine."""

    supplier_delay_days: int = Field(..., ge=0, le=60)


class CreateProcurementOrderRequest(BaseModel):
    """Payload to approve a supplier purchase order."""

    facility_id: int = Field(..., ge=1)
    medicine_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0.0, le=1000000.0)
    rationale: str = Field(default="Intelligent ROP procurement order", max_length=500)


class GenericMessageResponse(BaseModel):
    """Standard structured API message response."""

    message: str
    data: dict[str, Any] = Field(default_factory=dict)
