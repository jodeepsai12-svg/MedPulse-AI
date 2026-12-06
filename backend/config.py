"""Application configuration and named domain constants for MedPulse AI."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
FRONTEND_DIR = BASE_DIR / "frontend"

DEFAULT_DB_PATH = str(DATA_DIR / "medpulse.db")
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRY_HOURS = 24
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

DONOR_SAFETY_MIN_DAYS = 14.0
SURPLUS_FLOOR_DAYS = 21.0
CRITICAL_SWAP_DAYS = 5.0
DIVERSION_SPIKE_RATIO = 1.8
DIVERSION_CRITICAL_RATIO = 2.5
MILK_RUN_COST_PER_KM_INR = 28.0
DEFAULT_TRANSIT_HOURS = 4.0
DEFAULT_HOLDOVER_HOURS = 8.0
DEFAULT_DISTANCE_KM = 6.0
MIN_VIABLE_EXPIRY_DAYS = 7
PO_DEFAULT_EXPIRY_DAYS = 365


@dataclass(frozen=True)
class ThermalThresholds:
    """Immutable 2C-8C cold-chain and heatwave threshold constants."""

    min_fridge_c: float = 2.0
    max_fridge_c: float = 8.0
    critical_fridge_c: float = 10.0
    heatwave_ambient_c: float = 35.0
    default_fridge_c: float = 4.5
    default_ambient_c: float = 29.0


THERMAL_THRESHOLDS = ThermalThresholds()

VEN_RANK: dict[str, int] = {"V": 0, "E": 1, "N": 2}
VEN_LABELS: dict[str, str] = {"V": "Vital", "E": "Essential", "N": "Non-Essential"}

_RUNTIME_SECRET_KEY = (
    os.getenv("SECRET_KEY") or os.getenv("MEDPULSE_JWT_SECRET") or secrets.token_hex(32)
)

DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "https://medpulse-ai-psg4.onrender.com",
]

DEFAULT_USER_PREFERENCES = {
    "critical_days": 7,
    "warning_days": 14,
    "expiry_window_days": 30,
    "default_facility_id": None,
    "compact_view": False,
}


def get_db_path() -> str:
    """Return active SQLite database path, respecting MEDPULSE_DB_PATH overrides."""
    return os.environ.get("MEDPULSE_DB_PATH") or DEFAULT_DB_PATH


def get_jwt_secret() -> str:
    """Return signing secret for session JWT tokens."""
    return os.getenv("SECRET_KEY") or os.getenv("MEDPULSE_JWT_SECRET") or _RUNTIME_SECRET_KEY


def get_allowed_origins() -> list[str]:
    """Return CORS allowed origins from ALLOWED_ORIGINS env var or safe defaults."""
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if raw:
        return [origin.strip() for origin in raw.split(",") if origin.strip()]
    return list(DEFAULT_ALLOWED_ORIGINS)
