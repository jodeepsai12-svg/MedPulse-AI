"""Tests for Batch 2 (Features 6-10): Viability, Donor Shield, Safe Swaps, VEN, and Cold-Chain."""

from datetime import date, timedelta


def test_feature6_shelf_life_vs_travel_time_viability(client, demo_headers):
    # Add an expired-in-transit batch (0 days left) and a tight-expiry batch (2 days left) at FAC-D for Medicine Y
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    meds = client.get("/api/medicines", headers=demo_headers).json()["medicines"]
    fac_b = next(f for f in facs if f["code"] == "FAC-B")
    fac_d = next(f for f in facs if f["code"] == "FAC-D")
    med_y = next(m for m in meds if m["name"] == "Medicine Y")

    today = date.today()
    # 1. Batch expiring today (0 days <= transit_days 0.125) -> BLOCKED
    b0 = client.post(
        "/api/inventory/batches",
        headers=demo_headers,
        json={
            "facility_id": fac_d["id"],
            "medicine_id": med_y["id"],
            "batch_code": "MY-ZERO-EXP",
            "quantity": 10,
            "expiry_date": today.isoformat(),
        },
    ).json()

    val_blocked = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": fac_d["id"],
            "target_facility_id": fac_b["id"],
            "medicine_id": med_y["id"],
            "source_batch_id": b0["batch_id"],
            "quantity": 5,
        },
    )
    assert val_blocked.status_code == 200
    assert val_blocked.json()["viability_status"] == "BLOCKED"
    assert val_blocked.json()["usable_units"] == 0.0
    assert val_blocked.json()["can_dispatch"] is False

    # Approve must reject with 400
    app_blocked = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": fac_d["id"],
            "target_facility_id": fac_b["id"],
            "medicine_id": med_y["id"],
            "source_batch_id": b0["batch_id"],
            "quantity": 5,
        },
    )
    assert app_blocked.status_code == 400

    # 2. Batch expiring in 2 days (FAC-D -> FAC-B transit_days = 0.125, FAC-B rate = 2.0/day)
    # usable_units = min(10, (2 - 0.125) * 2.0) = 3.75 < 10 -> WARNING
    b2 = client.post(
        "/api/inventory/batches",
        headers=demo_headers,
        json={
            "facility_id": fac_d["id"],
            "medicine_id": med_y["id"],
            "batch_code": "MY-TIGHT-2D",
            "quantity": 10,
            "expiry_date": (today + timedelta(days=2)).isoformat(),
        },
    ).json()
    val_warn = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": fac_d["id"],
            "target_facility_id": fac_b["id"],
            "medicine_id": med_y["id"],
            "source_batch_id": b2["batch_id"],
            "quantity": 10,
        },
    ).json()
    assert val_warn["viability_status"] == "WARNING"
    assert val_warn["usable_units"] == 3.75
    assert val_warn["wasted_units"] == 6.25


def test_feature7_donor_safety_shield_enforces_14_day_buffer(client, demo_headers):
    # All recommended transfers must keep donor_days_after >= 14.0
    recs = client.get("/api/transfers/recommendations", headers=demo_headers).json()[
        "recommendations"
    ]
    assert len(recs) > 0
    for rec in recs:
        if rec["donor_days_after"] is not None:
            assert rec["donor_days_after"] >= 14.0

    # Attempting to drain FAC-B Medicine X (100 units, 1.5/day -> 14d buffer = 21 units) by transferring 45 from MX-KCG-02
    # Wait: 100 - 45 = 55 (>= 21), so test transferring 55 from MX-KCG-01 + 30, OR pick FAC-D Medicine X (36 units, 1.2/day -> 14d = 16.8)
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    mx_bow = next(b for b in batches if b["batch_code"] == "MX-BOW-01")
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    fac_a = next(f for f in facs if f["code"] == "FAC-A")

    # Request 25 units from Bowring (36 - 25 = 11 units < 16.8 min 14d buffer) -> BLOCKED
    bad = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": mx_bow["facility_id"],
            "target_facility_id": fac_a["id"],
            "medicine_id": mx_bow["medicine_id"],
            "source_batch_id": mx_bow["batch_id"],
            "quantity": 25,
            "rationale": "Test Donor Shield violation",
        },
    )
    assert bad.status_code == 400
    assert "Donor Safety Shield" in bad.json()["detail"]


def test_feature8_safe_medicine_swap_and_pharmacist_signoff(client, demo_headers):
    subs_res = client.get("/api/substitutions", headers=demo_headers)
    assert subs_res.status_code == 200
    subs = subs_res.json()["substitutions"]

    # Amoxicillin 500mg at Victoria (3.0d < 5d, no valid transfer) -> Amoxicillin 250mg (2:1 dose split)
    amox_swap = next(
        s
        for s in subs
        if s["facility_code"] == "FAC-A" and s["primary_medicine_name"] == "Amoxicillin 500mg"
    )
    assert amox_swap["primary_days_to_stockout"] == 3.0
    assert amox_swap["substitute_medicine_name"] == "Amoxicillin 250mg"
    assert amox_swap["conversion_ratio"] == 2.0
    assert "Two 250 mg tablets = one 500 mg tablet" in amox_swap["dose_rule"]

    # Approve substitution with pharmacist sign-off
    before_batches = client.get(
        f"/api/batches?facility_id={amox_swap['facility_id']}&medicine_id={amox_swap['substitute_medicine_id']}",
        headers=demo_headers,
    ).json()["batches"]
    before_250 = sum(b["quantity"] for b in before_batches)

    app_res = client.post(
        "/api/substitutions/approve",
        headers=demo_headers,
        json={
            "facility_id": amox_swap["facility_id"],
            "primary_medicine_id": amox_swap["primary_medicine_id"],
            "substitute_medicine_id": amox_swap["substitute_medicine_id"],
            "primary_quantity_equivalent": 10,
            "pharmacist_notes": "Verified 2 x 250 mg BID/TID protocol with Ramesh Kulkarni.",
        },
    )
    assert app_res.status_code == 201
    body = app_res.json()
    assert body["substitute_quantity_allocated"] == 20.0
    assert body["approved_by"] == "Dr. Ananya Deshmukh"

    after_batches = client.get(
        f"/api/batches?facility_id={amox_swap['facility_id']}&medicine_id={amox_swap['substitute_medicine_id']}",
        headers=demo_headers,
    ).json()["batches"]
    assert sum(b["quantity"] for b in after_batches) == before_250 - 20.0

    # Verify history & audit log persistence
    subs_after = client.get("/api/substitutions", headers=demo_headers).json()
    assert len(subs_after["history"]) == 1
    assert subs_after["history"][0]["substitute_quantity_allocated"] == 20.0


def test_feature9_ven_clinical_priority_ranking(client, demo_headers):
    stockouts = client.get("/api/stockouts", headers=demo_headers).json()["stockouts"]
    active_alerts = [s for s in stockouts if s["severity"] in ("CRITICAL", "WARNING")]
    ven_order = {"V": 0, "E": 1, "N": 2}
    alert_ranks = [ven_order[s["ven_class"]] for s in active_alerts]
    assert alert_ranks == sorted(alert_ranks)
    assert active_alerts[0]["ven_class"] == "V"
    assert "N" in {s["ven_class"] for s in stockouts}

    # Verify Vital Medicine X (4d) appears before Essential Amoxicillin 500mg (3d) in active alerts
    idx_mx = next(
        i
        for i, s in enumerate(active_alerts)
        if s["medicine_name"] == "Medicine X" and s["facility_code"] == "FAC-A"
    )
    idx_amox = next(
        i
        for i, s in enumerate(active_alerts)
        if s["medicine_name"] == "Amoxicillin 500mg" and s["facility_code"] == "FAC-A"
    )
    assert idx_mx < idx_amox

    recs = client.get("/api/transfers/recommendations", headers=demo_headers).json()[
        "recommendations"
    ]
    rec_ranks = [ven_order[r["ven_class"]] for r in recs]
    assert rec_ranks == sorted(rec_ranks)


def test_feature10_cold_chain_thermal_guardrail(client, demo_headers):
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    fac_a = next(f for f in facs if f["code"] == "FAC-A")
    fac_b = next(f for f in facs if f["code"] == "FAC-B")
    fac_d = next(f for f in facs if f["code"] == "FAC-D")

    # 1. Insulin Glargine (2C-8C) from FAC-C -> FAC-B (FAC-C->FAC-B has cold_chain_capable=0 & transit 5.5h > holdover 4h) -> BLOCKED
    ig_jay = next(b for b in batches if b["batch_code"] == "IG-JAY-01")
    assert ig_jay["requires_cold_chain"] is True
    assert ig_jay["storage_temp_range"] == "2°C–8°C"

    blocked_cc = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": ig_jay["facility_id"],
            "target_facility_id": fac_b["id"],
            "medicine_id": ig_jay["medicine_id"],
            "source_batch_id": ig_jay["batch_id"],
            "quantity": 5,
            "rationale": "Attempt cold-chain on ambient corridor",
        },
    )
    assert blocked_cc.status_code == 400
    assert (
        "Thermal" in blocked_cc.json()["detail"]
        or "cold-chain" in blocked_cc.json()["detail"].lower()
    )

    # 2. Insulin Glargine (2C-8C) from FAC-C -> FAC-D (cold_chain_capable=1, but transit 4.5h > holdover 4.0h) -> BLOCKED
    blocked_hold = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": ig_jay["facility_id"],
            "target_facility_id": fac_d["id"],
            "medicine_id": ig_jay["medicine_id"],
            "source_batch_id": ig_jay["batch_id"],
            "quantity": 5,
        },
    ).json()
    assert blocked_hold["cold_chain_status"] == "BLOCKED"
    assert blocked_hold["can_dispatch"] is False

    # 3. Ambient Salbutamol on FAC-C -> FAC-B is ALLOWED
    sb_jay = next(b for b in batches if b["batch_code"] == "SB-JAY-01")
    ok_ambient = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": sb_jay["facility_id"],
            "target_facility_id": fac_b["id"],
            "medicine_id": sb_jay["medicine_id"],
            "source_batch_id": sb_jay["batch_id"],
            "quantity": 10,
        },
    ).json()
    assert ok_ambient["cold_chain_status"] == "NOT_REQUIRED"
    assert ok_ambient["can_dispatch"] is True

    # 4. Cold-chain Insulin Glargine on FAC-D -> FAC-A (2.5h transit <= 12h holdover) is VERIFIED & ALLOWED
    ig_bow = next(b for b in batches if b["batch_code"] == "IG-BOW-01")
    ok_cc = client.post(
        "/api/transfers/validate",
        headers=demo_headers,
        json={
            "source_facility_id": ig_bow["facility_id"],
            "target_facility_id": fac_a["id"],
            "medicine_id": ig_bow["medicine_id"],
            "source_batch_id": ig_bow["batch_id"],
            "quantity": 15,
        },
    ).json()
    assert ok_cc["cold_chain_status"] == "VERIFIED"
    assert ok_cc["can_dispatch"] is True
