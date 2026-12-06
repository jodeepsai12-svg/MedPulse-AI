"""Tests for authentication, password hashing, user persistence, and preferences."""

from backend.database import get_db
from backend.seed import DEMO_PASSWORD


def test_demo_login_and_current_user(client):
    res = client.post("/api/auth/demo-login", json={})
    assert res.status_code == 200
    body = res.json()
    assert body["user"]["full_name"] == "Dr. Ananya Deshmukh"
    assert body["user"]["role"] == "Regional Coordinator"
    assert body["user"]["facility_code"] == "FAC-D"

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "ananya.deshmukh@medpulse.in"


def test_register_login_and_password_never_plaintext(client):
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "priya.sharma@medpulse.in",
            "password": "StrongPassword!99",
            "full_name": "Dr. Priya Sharma",
            "role": "Pharmacist",
            "facility_id": 1,
        },
    )
    assert reg.status_code == 201
    data = reg.json()
    assert data["user"]["email"] == "priya.sharma@medpulse.in"
    assert data["user"]["facility_code"] == "FAC-A"

    # Verify hashed password in SQLite (not plaintext)
    with get_db() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?", ("priya.sharma@medpulse.in",)
        ).fetchone()
        assert row is not None
        assert row["password_hash"].startswith("scrypt$")
        assert "StrongPassword!99" not in row["password_hash"]

    # Duplicate email fails cleanly
    dup = client.post(
        "/api/auth/register",
        json={
            "email": "priya.sharma@medpulse.in",
            "password": "StrongPassword!99",
            "full_name": "Duplicate",
            "role": "Pharmacist",
        },
    )
    assert dup.status_code == 409

    # Login with registered credentials succeeds
    login_ok = client.post(
        "/api/auth/login",
        json={"email": "priya.sharma@medpulse.in", "password": "StrongPassword!99"},
    )
    assert login_ok.status_code == 200

    # Login with wrong password fails
    login_bad = client.post(
        "/api/auth/login",
        json={"email": "priya.sharma@medpulse.in", "password": "wrong"},
    )
    assert login_bad.status_code == 401


def test_seeded_staff_login_and_preferences_persistence(client):
    login = client.post(
        "/api/auth/login",
        json={"email": "ramesh.kulkarni@medpulse.in", "password": DEMO_PASSWORD},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert login.json()["user"]["full_name"] == "Ramesh Kulkarni"

    patch = client.patch(
        "/api/auth/preferences",
        headers=headers,
        json={"critical_days": 5, "warning_days": 12, "compact_view": True},
    )
    assert patch.status_code == 200
    assert patch.json()["preferences"]["critical_days"] == 5
    assert patch.json()["preferences"]["compact_view"] is True

    me = client.get("/api/auth/me", headers=headers)
    assert me.json()["preferences"]["critical_days"] == 5
    assert me.json()["preferences"]["compact_view"] is True


def test_unauthenticated_access_rejected(client):
    res = client.get("/api/dashboard")
    assert res.status_code == 401
