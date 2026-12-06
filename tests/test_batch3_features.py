"""Tests for Batch 3 (Features 11-15): Spoilage, Milk-Run, Surges, Rerouter, and Admissions."""


def test_feature11_broken_fridge_and_heatwave_spoilage(client, demo_headers):
    dash = client.get("/api/dashboard", headers=demo_headers).json()
    spoilage = dash["spoilage_alerts"]
    # Bowring & Lady Curzon (FAC-D) is seeded DEGRADED (9.4C) with heatwave_alert=1 and holds Insulin Glargine & Oxytocin
    bow_alert = next(a for a in spoilage if a["facility_code"] == "FAC-D")
    assert bow_alert["fridge_status"] == "DEGRADED"
    assert bow_alert["heatwave_alert"] is True
    assert bow_alert["risk_level"] == "HIGH"
    assert bow_alert["at_risk_spoilage_units"] > 0
    assert "Insulin Glargine" in bow_alert["medicines_affected"]

    # Simulate BROKEN fridge at FAC-B (K.C. General) -> escalates to CRITICAL
    fac_b = next(f for f in dash["facilities"] if f["code"] == "FAC-B")
    upd = client.patch(
        f"/api/facilities/{fac_b['id']}/thermal",
        headers=demo_headers,
        json={
            "fridge_status": "BROKEN",
            "fridge_temp_c": 14.0,
            "ambient_temp_c": 39.5,
            "heatwave_alert": True,
        },
    )
    assert upd.status_code == 200
    spoilage_after = client.get("/api/dashboard", headers=demo_headers).json()["spoilage_alerts"]
    kcg_alert = next(a for a in spoilage_after if a["facility_code"] == "FAC-B")
    assert kcg_alert["risk_level"] == "CRITICAL"


def test_feature12_one_van_milk_run_optimizer(client, demo_headers):
    dash = client.get("/api/dashboard", headers=demo_headers).json()
    bundles = dash["milk_run_bundles"]
    # FAC-A (Victoria -> B, C for Medicine Y) and FAC-C (Jayanagar -> A, B for Medicine Z) have >=2 stops
    assert len(bundles) >= 1
    for b in bundles:
        assert b["stop_count"] >= 2
        assert b["milk_run_distance_km"] <= b["separate_trips_distance_km"]
        assert b["distance_saved_km"] >= 0
        assert b["transport_cost_saved_inr"] == round(b["distance_saved_km"] * 28.0, 2)


def test_feature13_disease_outbreak_and_seasonal_surge_forecaster(client, demo_headers):
    # Baseline Salbutamol at FAC-B: 12 units, 2.5/day -> 4.8 days
    before = next(
        s
        for s in client.get("/api/stockouts", headers=demo_headers).json()["stockouts"]
        if s["facility_code"] == "FAC-B" and s["medicine_name"] == "Salbutamol"
    )
    assert before["surge_multiplier"] == 1.0
    assert before["daily_consumption_rate"] == 2.5

    surges = client.get("/api/surges", headers=demo_headers).json()["surges"]
    resp_surge = next(sg for sg in surges if sg["code"] == "RESPIRATORY_SURGE")
    act = client.patch(
        f"/api/surges/{resp_surge['id']}",
        headers=demo_headers,
        json={"is_active": True},
    )
    assert act.status_code == 200

    after = next(
        s
        for s in client.get("/api/stockouts", headers=demo_headers).json()["stockouts"]
        if s["facility_code"] == "FAC-B" and s["medicine_name"] == "Salbutamol"
    )
    assert after["surge_multiplier"] == 1.75
    assert after["daily_consumption_rate"] == round(2.5 * 1.75, 2)
    assert after["days_to_stockout"] < before["days_to_stockout"]


def test_feature14_flood_and_roadblock_rerouter(client, demo_headers):
    routes = client.get("/api/routes", headers=demo_headers).json()["routes"]
    # Disrupt direct FAC-B -> FAC-A corridor (Medicine X transfer)
    b_to_a = next(r for r in routes if r["source_code"] == "FAC-B" and r["target_code"] == "FAC-A")
    dis = client.patch(
        f"/api/routes/{b_to_a['id']}/disruption",
        headers=demo_headers,
        json={"is_disrupted": True, "disruption_reason": "Monsoon Highway Flooding"},
    )
    assert dis.status_code == 200

    recs = client.get("/api/transfers/recommendations", headers=demo_headers).json()[
        "recommendations"
    ]
    med_x_rec = next(
        r
        for r in recs
        if r["medicine_name"] == "Medicine X"
        and r["source_facility_code"] == "FAC-B"
        and r["target_facility_code"] == "FAC-A"
    )
    assert med_x_rec["rerouted"] is True
    assert med_x_rec["route_path"] == "FAC-B -> FAC-D -> FAC-A"
    assert med_x_rec["transit_hours"] == 5.5


def test_feature15_upcoming_surgery_and_ward_admission_planner(client, demo_headers):
    # Seeded Victoria Hospital Paracetamol IV has SURGERY (18 pts * 2.0 / 4 days = +9.0/day)
    stockouts = client.get("/api/stockouts", headers=demo_headers).json()["stockouts"]
    vic_pcm = next(
        s
        for s in stockouts
        if s["facility_code"] == "FAC-A" and s["medicine_name"] == "Paracetamol IV"
    )
    assert vic_pcm["base_daily_rate"] == 3.0
    assert vic_pcm["scheduled_extra_daily"] == 9.0
    assert vic_pcm["daily_consumption_rate"] == 12.0

    # Schedule an additional admission and verify rate increases further
    meds = client.get("/api/medicines", headers=demo_headers).json()["medicines"]
    pcm_id = next(m["id"] for m in meds if m["name"] == "Paracetamol IV")
    add_res = client.post(
        "/api/admissions",
        headers=demo_headers,
        json={
            "facility_id": vic_pcm["facility_id"],
            "medicine_id": pcm_id,
            "event_type": "MATERNITY",
            "patient_count": 10,
            "extra_units_per_patient": 2.0,
            "scheduled_days_ahead": 5,
            "notes": "Maternity ward surge",
        },
    )
    assert add_res.status_code == 201
    assert add_res.json()["extra_daily_rate"] == 4.0

    after = next(
        s
        for s in client.get("/api/stockouts", headers=demo_headers).json()["stockouts"]
        if s["facility_code"] == "FAC-A" and s["medicine_name"] == "Paracetamol IV"
    )
    assert after["scheduled_extra_daily"] == 13.0
    assert after["daily_consumption_rate"] == 16.0
