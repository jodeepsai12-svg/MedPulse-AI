"""Tests for Feature 3 atomic Approve & Dispatch redistribution and audit trail."""


def test_approve_and_dispatch_updates_sqlite_stocks_expiry_and_audit(client, demo_headers):
    recs_res = client.get("/api/transfers/recommendations", headers=demo_headers)
    assert recs_res.status_code == 200
    recs = recs_res.json()["recommendations"]

    med_x_rec = next(
        r
        for r in recs
        if r["medicine_name"] == "Medicine X"
        and r["source_facility_code"] == "FAC-B"
        and r["target_facility_code"] == "FAC-A"
    )
    assert med_x_rec["recommended_quantity"] == 22.0
    assert med_x_rec["expiry_units_saved"] == 22.0

    # Approve & Dispatch
    approve_res = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": med_x_rec["source_facility_id"],
            "target_facility_id": med_x_rec["target_facility_id"],
            "medicine_id": med_x_rec["medicine_id"],
            "source_batch_id": med_x_rec["source_batch_id"],
            "quantity": med_x_rec["recommended_quantity"],
            "rationale": med_x_rec["rationale"],
        },
    )
    assert approve_res.status_code == 201
    dispatch = approve_res.json()
    assert dispatch["target_days_before"] == 4.0
    assert dispatch["target_days_after"] == 21.6
    assert dispatch["expiry_units_saved"] == 22.0
    assert dispatch["approved_by"] == "Dr. Ananya Deshmukh"

    # Re-fetch stockouts and verify live SQLite updates
    stockouts = client.get("/api/stockouts", headers=demo_headers).json()["stockouts"]
    vic_mx = next(
        s for s in stockouts if s["facility_code"] == "FAC-A" and s["medicine_name"] == "Medicine X"
    )
    kcg_mx = next(
        s for s in stockouts if s["facility_code"] == "FAC-B" and s["medicine_name"] == "Medicine X"
    )
    assert vic_mx["current_stock"] == 27.0
    assert vic_mx["days_to_stockout"] == 21.6
    assert vic_mx["severity"] == "HEALTHY"
    assert kcg_mx["current_stock"] == 78.0
    assert kcg_mx["at_risk_expiry_units"] == 0.0

    # Verify audit log recorded user attribution
    audits = client.get("/api/audit-logs", headers=demo_headers).json()["audit_logs"]
    xfer_audit = next(a for a in audits if a["event_type"] == "TRANSFER_APPROVED")
    assert xfer_audit["user_name"] == "Dr. Ananya Deshmukh"
    assert "Victoria Hospital" in xfer_audit["summary"]


def test_approve_transfer_rejects_overdraw_atomically(client, demo_headers):
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    mx_kcg = next(b for b in batches if b["batch_code"] == "MX-KCG-01")

    bad = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": mx_kcg["facility_id"],
            "target_facility_id": 1,
            "medicine_id": mx_kcg["medicine_id"],
            "source_batch_id": mx_kcg["batch_id"],
            "quantity": 9999,
            "rationale": "Overdraw attempt",
        },
    )
    assert bad.status_code == 400

    # Verify stock unchanged
    batches_after = client.get("/api/batches", headers=demo_headers).json()["batches"]
    mx_kcg_after = next(b for b in batches_after if b["batch_code"] == "MX-KCG-01")
    assert mx_kcg_after["quantity"] == 55.0
