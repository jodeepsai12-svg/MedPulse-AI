"""Automated WCAG 2.1 AA accessibility, security, caching, pagination, and DB index tests."""

from __future__ import annotations

from pathlib import Path

from backend.config import get_allowed_origins
from backend.database import get_db


def test_wcag_accessibility_structure_in_frontend():
    root = Path(__file__).resolve().parent.parent
    html = (root / "frontend" / "index.html").read_text(encoding="utf-8")
    css = (root / "frontend" / "css" / "styles.css").read_text(encoding="utf-8")
    a11y_js = (root / "frontend" / "js" / "a11y.js").read_text(encoding="utf-8")
    render_js = (root / "frontend" / "js" / "render.js").read_text(encoding="utf-8")
    app_js = (root / "frontend" / "js" / "app.js").read_text(encoding="utf-8")

    assert '<html lang="en">' in html
    assert 'class="skip-link"' in html
    assert '<main id="main-content" tabindex="-1"' in html
    assert 'aria-label="Primary Navigation"' in html
    assert 'role="tablist"' in html
    assert 'role="tab"' in html
    assert 'aria-live="polite" role="status"' in html
    assert '<footer class="app-footer">' in html
    assert '<h1 id="view-title">' in html

    # Every table must have a caption and <th scope="col"> with zero bare <th>
    assert html.count("<table") == html.count("<caption")
    assert "<th>" not in html
    assert html.count('<th scope="col">') >= 67

    assert ":focus-visible" in css
    assert "@media (prefers-reduced-motion: reduce)" in css

    assert 'e.key === "Tab"' in a11y_js
    assert 'e.key === "Escape"' in a11y_js
    assert "lastFocusedElement" in a11y_js
    assert "DocumentFragment" in a11y_js or "createDocumentFragment" in a11y_js
    assert "renderHtmlFragment" in render_js
    assert "Unable to fetch live supply telemetry" in app_js


def test_health_endpoints_and_security_headers(client):
    for endpoint in ("/health", "/api/health"):
        res = client.get(endpoint)
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "healthy"
        assert body["database"] == "connected"
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "SAMEORIGIN"
        assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "camera=()" in res.headers.get("permissions-policy", "")
        assert "default-src 'self'" in res.headers.get("content-security-policy", "")

    api_res = client.get("/api/health")
    assert api_res.headers.get("cache-control") == "no-store"

    css_res = client.get("/static/css/styles.css")
    assert css_res.status_code == 200
    assert css_res.headers.get("cache-control") == "public, max-age=3600"


def test_structured_json_error_responses(client, demo_headers):
    bad_val = client.post(
        "/api/inventory/consume",
        headers=demo_headers,
        json={"facility_id": 1, "medicine_id": 1, "quantity": -5},
    )
    assert bad_val.status_code == 422
    assert bad_val.json()["error_code"] == "VALIDATION_ERROR"
    assert isinstance(bad_val.json()["detail"], list)

    not_found = client.get("/api/transfers/999999/challan", headers=demo_headers)
    assert not_found.status_code == 404
    assert not_found.json()["error_code"] == "HTTP_404"
    assert "detail" in not_found.json()


def test_pagination_limits_enforced(client, demo_headers):
    limited = client.get("/api/stockouts?limit=2&offset=0", headers=demo_headers)
    assert limited.status_code == 200
    assert len(limited.json()["stockouts"]) == 2

    over_limit = client.get("/api/stockouts?limit=999", headers=demo_headers)
    assert over_limit.status_code == 422
    assert over_limit.json()["error_code"] == "VALIDATION_ERROR"


def test_cors_origins_no_wildcard():
    origins = get_allowed_origins()
    assert "*" not in origins
    assert "https://medpulse-ai-psg4.onrender.com" in origins


def test_sqlite_indexes_exist(client):
    with get_db() as conn:
        indexes = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
    for expected in (
        "idx_batches_facility_id",
        "idx_batches_expiry_date",
        "idx_transfers_status",
        "idx_po_fac_med_status",
        "idx_audit_created_at",
    ):
        assert expected in indexes
