"""Targeted unit tests for cold-chain boundaries, donor safety shield, and error paths."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.database import fetch_or_404, get_db


def test_fetch_or_404_rejects_unallowlisted_table(client: TestClient) -> None:
    """Verify fetch_or_404 raises ValueError on non-allowlisted table names."""
    with get_db() as conn, pytest.raises(ValueError, match="Unsupported lookup table"):
        fetch_or_404(conn, "sqlite_master", 1, "System")


def test_cold_chain_boundary_failures_block_transfer(
    client: TestClient, demo_headers: dict[str, str]
) -> None:
    """Verify cold-chain non-capable route and holdover-exceeded boundaries block dispatch."""
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    insulin_batch = next(b for b in batches if b["requires_cold_chain"] and b["quantity"] >= 10)
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    tgt_fac = next(f for f in facs if f["id"] != insulin_batch["facility_id"])

    with get_db() as conn:
        conn.execute(
            "UPDATE facility_routes SET cold_chain_capable = 0 WHERE source_facility_id = ? AND target_facility_id = ?",
            (insulin_batch["facility_id"], tgt_fac["id"]),
        )
    res = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": insulin_batch["facility_id"],
            "target_facility_id": tgt_fac["id"],
            "medicine_id": insulin_batch["medicine_id"],
            "source_batch_id": insulin_batch["batch_id"],
            "quantity": 1,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["can_dispatch"] is False
    assert body["cold_chain_status"] == "BLOCKED"

    with get_db() as conn:
        conn.execute(
            "UPDATE facility_routes SET cold_chain_capable = 1, transit_hours = 12.0, insulated_box_holdover_hours = 4.0 WHERE source_facility_id = ? AND target_facility_id = ?",
            (insulin_batch["facility_id"], tgt_fac["id"]),
        )
    hold_res = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": insulin_batch["facility_id"],
            "target_facility_id": tgt_fac["id"],
            "medicine_id": insulin_batch["medicine_id"],
            "source_batch_id": insulin_batch["batch_id"],
            "quantity": 1,
        },
    )
    assert hold_res.status_code == 200
    assert hold_res.json()["can_dispatch"] is False
    assert "holdover" in hold_res.json()["cold_chain_reason"].lower()


def test_donor_safety_shield_exact_14_day_boundary(
    client: TestClient, demo_headers: dict[str, str]
) -> None:
    """Verify Donor Safety Shield blocks transfers that breach the 14-day buffer."""
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    sb_kcg = next(b for b in batches if b["batch_code"] == "SB-KCG-01")
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    vic_id = next(f["id"] for f in facs if f["code"] == "FAC-A")

    res = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": sb_kcg["facility_id"],
            "target_facility_id": vic_id,
            "medicine_id": sb_kcg["medicine_id"],
            "source_batch_id": sb_kcg["batch_id"],
            "quantity": 1,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["donor_shield_ok"] is False
    assert data["can_dispatch"] is False


def test_invalid_payloads_and_missing_resources(
    client: TestClient, demo_headers: dict[str, str]
) -> None:
    """Verify 422 validation errors and 404 resource errors return structured JSON."""
    bad_register = client.post(
        "/api/auth/register",
        json={"email": "not-an-email", "password": "123", "full_name": ""},
    )
    assert bad_register.status_code == 422
    assert bad_register.json()["error_code"] == "VALIDATION_ERROR"

    missing_challan = client.get("/api/transfers/999999/challan", headers=demo_headers)
    assert missing_challan.status_code == 404
    assert missing_challan.json()["error_code"] == "HTTP_404"

    same_fac = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": 1,
            "target_facility_id": 1,
            "medicine_id": 1,
            "source_batch_id": 1,
            "quantity": 1,
            "rationale": "Invalid self-transfer",
        },
    )
    assert same_fac.status_code == 400
    assert same_fac.json()["error_code"] == "HTTP_400"
