"""Static Indian healthcare seed constants for MedPulse AI."""

from __future__ import annotations

from backend.seed_inventory_data import (
    ADMISSIONS_SEED,
    INVENTORY_PLAN,
    ROUTES_SEED,
    SUBSTITUTES_SEED,
    SURGES_SEED,
)
from backend.seed_medicines_data import MEDICINES_SEED

__all__ = [
    "ADMISSIONS_SEED",
    "DEMO_PASSWORD",
    "FACILITIES_SEED",
    "INVENTORY_PLAN",
    "MEDICINES_SEED",
    "ROUTES_SEED",
    "SUBSTITUTES_SEED",
    "SURGES_SEED",
    "USERS_SEED",
]

DEMO_PASSWORD = "MedPulse@2026"

FACILITIES_SEED = [
    {
        "code": "FAC-A",
        "name": "Victoria Hospital, Bengaluru",
        "location": "Fort Road, K.R. Market, Bengaluru",
        "facility_type": "Tertiary Teaching Hospital",
        "lead_staff_name": "Ramesh Kulkarni",
        "lead_staff_role": "Pharmacist",
        "latitude": 12.9634,
        "longitude": 77.5736,
    },
    {
        "code": "FAC-B",
        "name": "K.C. General Hospital, Malleswaram",
        "location": "Malleswaram, Bengaluru",
        "facility_type": "District General Hospital",
        "lead_staff_name": "Kavitha Nair",
        "lead_staff_role": "Pharmacist",
        "latitude": 12.9982,
        "longitude": 77.5688,
    },
    {
        "code": "FAC-C",
        "name": "Jayanagar General Hospital",
        "location": "4th Block, Jayanagar, Bengaluru",
        "facility_type": "Sub-District General Hospital",
        "lead_staff_name": "Karthik Subramanian",
        "lead_staff_role": "Supply Officer",
        "latitude": 12.9279,
        "longitude": 77.5833,
    },
    {
        "code": "FAC-D",
        "name": "Bowring & Lady Curzon Hospital",
        "location": "Shivajinagar, Bengaluru",
        "facility_type": "Regional Coordination Hub",
        "lead_staff_name": "Dr. Ananya Deshmukh",
        "lead_staff_role": "Regional Coordinator",
        "latitude": 12.9822,
        "longitude": 77.6046,
    },
]

USERS_SEED = [
    {
        "email": "ananya.deshmukh@medpulse.in",
        "full_name": "Dr. Ananya Deshmukh",
        "role": "Regional Coordinator",
        "facility_code": "FAC-D",
        "is_demo_user": 1,
    },
    {
        "email": "ramesh.kulkarni@medpulse.in",
        "full_name": "Ramesh Kulkarni",
        "role": "Pharmacist",
        "facility_code": "FAC-A",
        "is_demo_user": 0,
    },
    {
        "email": "kavitha.nair@medpulse.in",
        "full_name": "Kavitha Nair",
        "role": "Pharmacist",
        "facility_code": "FAC-B",
        "is_demo_user": 0,
    },
    {
        "email": "karthik.s@medpulse.in",
        "full_name": "Karthik Subramanian",
        "role": "Supply Officer",
        "facility_code": "FAC-C",
        "is_demo_user": 0,
    },
]
