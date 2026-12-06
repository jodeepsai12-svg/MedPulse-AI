"""End-to-end API workflow tests: signup -> login -> procurement -> receive -> dispense -> rate edit."""


def test_full_supply_lifecycle_persistence(client):
    # 1. Register new supply officer
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "arjun.rao@medpulse.in",
            "password": "SupplyPass2026",
            "full_name": "Arjun Rao",
            "role": "Supply Officer",
            "facility_id": 2,
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 2. Fetch procurement plan and place a real PO for Ceftriaxone IV at Facility B
    plan = client.get("/api/procurement", headers=headers).json()["procurement_plan"]
    po_target = next(
        p for p in plan if p["facility_code"] == "FAC-B" and p["medicine_name"] == "Ceftriaxone IV"
    )
    qty_ordered = po_target["recommended_order_qty"]
    before_stock = po_target["current_stock"]

    po_res = client.post(
        "/api/procurement/order",
        headers=headers,
        json={
            "facility_id": po_target["facility_id"],
            "medicine_id": po_target["medicine_id"],
            "quantity": qty_ordered,
            "rationale": "E2E procurement verification",
        },
    )
    assert po_res.status_code == 201
    order_id = po_res.json()["order_id"]
    assert po_res.json()["approved_by"] == "Arjun Rao"

    # 3. Mark PO received -> adds fresh batch to SQLite
    recv_res = client.post(f"/api/procurement/{order_id}/receive", headers=headers)
    assert recv_res.status_code == 200
    assert recv_res.json()["status"] == "RECEIVED"

    stockouts = client.get("/api/stockouts", headers=headers).json()["stockouts"]
    updated_row = next(
        s
        for s in stockouts
        if s["facility_code"] == "FAC-B" and s["medicine_name"] == "Ceftriaxone IV"
    )
    assert updated_row["current_stock"] == before_stock + qty_ordered

    # 4. Dispense 5 units via FEFO
    disp = client.post(
        "/api/inventory/consume",
        headers=headers,
        json={
            "facility_id": po_target["facility_id"],
            "medicine_id": po_target["medicine_id"],
            "quantity": 5,
        },
    )
    assert disp.status_code == 200

    # 5. Update consumption rate and verify runway recalculates
    rate_res = client.patch(
        "/api/inventory/consumption-rate",
        headers=headers,
        json={
            "facility_id": po_target["facility_id"],
            "medicine_id": po_target["medicine_id"],
            "daily_consumption_rate": 5.0,
        },
    )
    assert rate_res.status_code == 200

    final_row = next(
        s
        for s in client.get("/api/stockouts", headers=headers).json()["stockouts"]
        if s["facility_code"] == "FAC-B" and s["medicine_name"] == "Ceftriaxone IV"
    )
    expected_stock = before_stock + qty_ordered - 5.0
    assert final_row["current_stock"] == expected_stock
    assert final_row["days_to_stockout"] == round(expected_stock / 5.0, 2)
