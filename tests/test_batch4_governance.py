"""Tests for Features 16-20: Crash-cart lock, quarantine, delay/anomalies, challan, counterfactual."""


def test_feature16_crash_cart_emergency_reserve_lock(client, demo_headers):
    # Epinephrine (V) has crash_cart_reserve_units = 4.0.
    # At FAC-A: 42 units (1.5/day -> 28d). Even if 14d buffer = 21 units, test reserve lock explicitly
    # by checking that a small-stock Vital medicine cannot be drained below crash_cart_reserve_units = 4.0.
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    fac_b = next(f for f in facs if f["code"] == "FAC-B")
    mx_vic = next(b for b in batches if b["batch_code"] == "MX-VIC-01")  # 5 units at FAC-A

    # Requesting 2 units leaves 3 < 4.0 crash-cart reserve -> blocked
    res = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": mx_vic["facility_id"],
            "target_facility_id": fac_b["id"],
            "medicine_id": mx_vic["medicine_id"],
            "source_batch_id": mx_vic["batch_id"],
            "quantity": 2,
            "rationale": "Test crash-cart lock",
        },
    )
    assert res.status_code == 400
    assert "Crash-cart" in res.json()["detail"] or "Donor Safety Shield" in res.json()["detail"]


def test_feature17_bad_batch_quarantine_blocks_transfer(client, demo_headers):
    batches = client.get("/api/batches", headers=demo_headers).json()["batches"]
    mx_kcg = next(b for b in batches if b["batch_code"] == "MX-KCG-01")

    q_res = client.patch(
        f"/api/batches/{mx_kcg['batch_id']}/quarantine",
        headers=demo_headers,
        json={"is_quarantined": True, "quarantine_reason": "Cold-chain excursion"},
    )
    assert q_res.status_code == 200
    assert q_res.json()["is_quarantined"] is True

    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    fac_a = next(f for f in facs if f["code"] == "FAC-A")
    bad = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": mx_kcg["facility_id"],
            "target_facility_id": fac_a["id"],
            "medicine_id": mx_kcg["medicine_id"],
            "source_batch_id": mx_kcg["batch_id"],
            "quantity": 10,
        },
    )
    assert bad.status_code == 400
    assert "quarantined" in bad.json()["detail"].lower()


def test_feature18_supplier_delay_and_diversion_anomaly(client, demo_headers):
    meds = client.get("/api/medicines", headers=demo_headers).json()["medicines"]
    cef = next(m for m in meds if m["name"] == "Ceftriaxone IV")

    before_rop = next(
        p["reorder_point"]
        for p in client.get("/api/procurement", headers=demo_headers).json()["procurement_plan"]
        if p["facility_code"] == "FAC-B" and p["medicine_name"] == "Ceftriaxone IV"
    )
    d_res = client.patch(
        f"/api/medicines/{cef['id']}/delay",
        headers=demo_headers,
        json={"supplier_delay_days": 4},
    )
    assert d_res.status_code == 200

    after_rop = next(
        p["reorder_point"]
        for p in client.get("/api/procurement", headers=demo_headers).json()["procurement_plan"]
        if p["facility_code"] == "FAC-B" and p["medicine_name"] == "Ceftriaxone IV"
    )
    assert after_rop == round(before_rop + 4.5 * 4, 2)

    # Trigger diversion anomaly by spiking FAC-C Medicine X burn rate to 5.0/day
    facs = client.get("/api/facilities", headers=demo_headers).json()["facilities"]
    fac_c = next(f for f in facs if f["code"] == "FAC-C")
    mx = next(m for m in meds if m["name"] == "Medicine X")
    client.patch(
        "/api/inventory/consumption-rate",
        headers=demo_headers,
        json={"facility_id": fac_c["id"], "medicine_id": mx["id"], "daily_consumption_rate": 5.0},
    )
    anomalies = client.get("/api/dashboard", headers=demo_headers).json()["diversion_anomalies"]
    assert any(
        a["facility_code"] == "FAC-C" and a["medicine_name"] == "Medicine X" for a in anomalies
    )


def test_feature19_and_20_challan_signoff_and_counterfactual(client, demo_headers):
    recs = client.get("/api/transfers/recommendations", headers=demo_headers).json()[
        "recommendations"
    ]
    mx_rec = next(
        r
        for r in recs
        if r["medicine_name"] == "Medicine X" and r["target_facility_code"] == "FAC-A"
    )

    app_res = client.post(
        "/api/transfers/approve",
        headers=demo_headers,
        json={
            "source_facility_id": mx_rec["source_facility_id"],
            "target_facility_id": mx_rec["target_facility_id"],
            "medicine_id": mx_rec["medicine_id"],
            "source_batch_id": mx_rec["source_batch_id"],
            "quantity": mx_rec["recommended_quantity"],
        },
    )
    assert app_res.status_code == 201
    tid = app_res.json()["transfer_id"]

    sign = client.post(f"/api/transfers/{tid}/coordinator-signoff", headers=demo_headers)
    assert sign.status_code == 200
    assert sign.json()["challan_number"].startswith("CHLN-")

    challan = client.get(f"/api/transfers/{tid}/challan", headers=demo_headers)
    assert challan.status_code == 200
    assert challan.json()["challan"]["coordinator_name"] == "Dr. Ananya Deshmukh"

    cf = client.get("/api/sandbox/counterfactual", headers=demo_headers).json()
    assert cf["with_medpulse"]["expiry_units_salvaged"] >= 22.0
    assert cf["with_medpulse"]["total_value_protected_inr"] > 0
