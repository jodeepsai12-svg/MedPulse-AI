"""Shared pytest fixtures providing isolated SQLite test databases."""

import os
from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.seed import seed_database


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Provide a FastAPI TestClient backed by a fresh seeded temporary SQLite DB."""
    db_file = tmp_path / "test_medpulse.db"
    monkeypatch.setenv("MEDPULSE_DB_PATH", str(db_file))
    seed_database(str(db_file))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def demo_headers(client):
    """Authenticate via 1-Click Demo Login and return Authorization headers."""
    res = client.post("/api/auth/demo-login", json={})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
