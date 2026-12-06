"""Facade re-exporting supply intelligence functions across specialized service modules."""

from __future__ import annotations

from backend.services.fefo_coldchain import (
    compute_spoilage_alerts,
    compute_stockout_and_expiry,
    evaluate_transfer_guardrails,
)
from backend.services.forecasting import (
    compute_procurement_plan,
    compute_substitution_recommendations,
)
from backend.services.redistribution import (
    compute_milk_run_bundles,
    compute_transfer_recommendations,
)
from backend.services.risk_audit import (
    compute_ai_insights,
    compute_counterfactual_sandbox,
    compute_diversion_anomalies,
)

__all__ = [
    "compute_ai_insights",
    "compute_counterfactual_sandbox",
    "compute_diversion_anomalies",
    "compute_milk_run_bundles",
    "compute_procurement_plan",
    "compute_spoilage_alerts",
    "compute_stockout_and_expiry",
    "compute_substitution_recommendations",
    "compute_transfer_recommendations",
    "evaluate_transfer_guardrails",
]
