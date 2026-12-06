"""Tests for Features 1, 2, 4, and 5 calculations against seeded Indian hospital data."""


def test_feature1_predictive_stockout_exact_seeded_values(client, demo_headers):
    res = client.get("/api/stockouts", headers=demo_headers)
    assert res.status_code == 200
    rows = res.json()["stockouts"]

    vic_med_x = next(
        r for r in rows
        if r["facility_code"] == "FAC-A" and r["medicine_name"] == "Medicine X"
    )
    assert vic_med_x["facility_name"] == "Victoria Hospital, Bengaluru"
    assert vic_med_x["staff_name"] == "Ramesh Kulkarni"
    assert vic_med_x["current_stock"] == 5.0
    assert vic_med_x["daily_consumption_rate"] == 1.25
    assert vic_med_x["days_to_stockout"] == 4.0
    assert vic_med_x["severity"] == "CRITICAL"

    vic_med_y = next(
        r for r in rows
        if r["facility_code"] == "FAC-A" and r["medicine_name"] == "Medicine Y"
    )
    assert vic_med_y["current_stock"] == 80.0

    kcg_med_x = next(
        r for r in rows
        if r["facility_code"] == "FAC-B" and r["medicine_name"] == "Medicine X"
    )
    assert kcg_med_x["current_stock"] == 100.0
    assert kcg_med_x["staff_name"] == "Kavitha Nair"

    jay_med_z = next(
        r for r in rows
        if r["facility_code"] == "FAC-C" and r["medicine_name"] == "Medicine Z"
    )
    assert jay_med_z["current_stock"] == 120.0
    assert jay_med_z["staff_name"] == "Karthik Subramanian"


def test_feature2_fefo_expiry_at_risk_units(client, demo_headers):
    res = client.get("/api/expiry", headers=demo_headers)
    assert res.status_code == 200
    batches = res.json()["expiry_batches"]

    # Facility B Medicine X: 55 units expiring in 22d at 1.5/day => 33 consumed, 22 at-risk
    kcg_mx_near = next(b for b in batches if b["batch_code"] == "MX-KCG-01")
    assert kcg_mx_near["facility_name"] == "K.C. General Hospital, Malleswaram"
    assert kcg_mx_near["expected_consumed_before_expiry"] == 33.0
    assert kcg_mx_near["at_risk_expiry_units"] == 22.0
    assert kcg_mx_near["status"] == "AT_RISK_HIGH"

    # Essential clinical medicines seeded with batch IDs
    med_names = {b["medicine_name"] for b in batches}
    for required in [
        "Insulin Glargine",
        "Ceftriaxone IV",
        "Epinephrine",
        "Oxytocin",
        "Paracetamol IV",
        "Salbutamol",
    ]:
        assert required in med_names


def test_feature4_procurement_accounts_for_transfers(client, demo_headers):
    res = client.get("/api/procurement", headers=demo_headers)
    assert res.status_code == 200
    plan = res.json()["procurement_plan"]

    # Victoria Medicine X is covered by FEFO transfer from K.C. General (no external PO needed)
    vic_mx = next(
        p for p in plan
        if p["facility_code"] == "FAC-A" and p["medicine_name"] == "Medicine X"
    )
    assert vic_mx["reorder_point"] == 15.0  # 1.25 * (5 + 7)
    assert vic_mx["pending_transfer_in"] >= 20.0
    assert vic_mx["status"] == "COVERED_BY_TRANSFER"
    assert vic_mx["recommended_order_qty"] == 0

    # Ceftriaxone IV at K.C. General has no network surplus => requires supplier PO
    kcg_cef = next(
        p for p in plan
        if p["facility_code"] == "FAC-B" and p["medicine_name"] == "Ceftriaxone IV"
    )
    assert kcg_cef["status"] == "ORDER_REQUIRED"
    assert kcg_cef["recommended_order_qty"] > 0


def test_feature5_ai_decision_intelligence_causal_triad(client, demo_headers):
    res = client.get("/api/ai-insights", headers=demo_headers)
    assert res.status_code == 200
    insights = res.json()["ai_insights"]
    assert len(insights) >= 3

    med_x_insight = next(
        i for i in insights
        if "Medicine X" in i["title"] and "Victoria Hospital" in i["title"]
    )
    assert "4.0 days" in med_x_insight["why"] or "4 days" in med_x_insight["why"]
    assert "Ramesh Kulkarni" in med_x_insight["which"]
    assert "Kavitha Nair" in med_x_insight["which"]
    assert "preventing" in med_x_insight["how"].lower()
