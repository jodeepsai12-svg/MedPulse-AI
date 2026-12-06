# MedPulse AI — Last-Mile Medicine Supply Intelligence Platform

**MedPulse AI** is an AI-powered, SQLite-backed Last-Mile Medicine Supply Intelligence Platform built with **FastAPI**, **SQLite (WAL)**, and a modular zero-build **HTML5/CSS/ES-Module** dashboard for Bengaluru's public hospital network.

---

## 1. Problem Alignment & Core Pillars
1. **Predictive Stockout Prevention**: Live `Days to Stockout` telemetry across 4 Bengaluru hospitals and 13 essential clinical medicines.
2. **FEFO Expiry Elimination**: Sequential First-Expired-First-Out batch simulation calculating exact `at_risk_expiry_units` and financial waste exposure.
3. **Smart Inter-Hospital Redistribution**: Atomic SQLite transfers with shelf-life viability, 14-day donor safety shields, `2°C–8°C` cold-chain thermal guardrails, and 1-van milk-run bundling.
4. **Transfer-Aware Procurement Planning**: Dynamic Reorder Points (ROP) adjusted for supplier lead times, delays, and incoming/outgoing transfers.
5. **Causal AI Decision Intelligence**: Plain-English **WHY / WHICH / HOW** explainers grounded 100% in live SQLite metrics.

---

## 2. Complete 20-Feature Architecture & Formulas

### Batch 1 — Core Intelligence & Auth (Features 1–5)
1. **Predictive Stockout Intelligence**: `Days to Stockout = Usable Batch Stock / Effective Daily Consumption Rate` (`CRITICAL <= 7d`, `WARNING <= 14d`).
2. **FEFO Expiry Intelligence**: Sorts active batches by `expiry_date ASC` and simulates sequential local consumption (`days_until_expiry * daily_rate`) to compute `at_risk_expiry_units`.
3. **Smart Resource Redistribution**: Matches near-expiry/surplus batches to deficit hospitals with atomic `POST /api/transfers/approve` execution and immutable `audit_logs`.
4. **Intelligent Procurement Planning**: `ROP = (Daily Rate × (Lead Time + Supplier Delay)) + Safety Stock`; deducts net incoming transfers and open POs to prevent over-ordering.
5. **AI Decision Intelligence**: Plain-English **WHY / WHICH / HOW** causal cards with 1-click execution.

### Batch 2 — Clinical & Logistics Guardrails (Features 6–10)
6. **Shelf-Life vs. Travel-Time Viability**: `usable_units = min(transfer_qty, (days_to_expiry - transit_days) * receiver_daily_rate)`; blocks in-transit expiry and warns on partial waste.
7. **Donor Safety Shield**: Enforces a minimum **14-day** local safety buffer at every donor hospital.
8. **Safe Medicine Swap (Therapeutic Substitution)**: Recommends INN/dose-split substitutes (e.g., `Two 250 mg tablets = one 500 mg tablet`) when `< 5d` stockouts have no valid transfer, with pharmacist sign-off persistence.
9. **VEN Clinical Priority Ranking**: Ranks alerts, transfers, procurement, and AI insights by **Vital (`V`) → Essential (`E`) → Non-Essential (`N`)** first.
10. **Fridge-Safe Delivery & Thermal Guardrail**: Verifies `2°C–8°C` cold-chain transport capability and `transit_hours <= insulated_box_holdover_hours` for `Insulin Glargine` and `Oxytocin`.

### Batch 3 — Dynamic Forecasting & Routing (Features 11–15)
11. **Broken-Fridge & Heatwave Spoilage Early Warning**: Tracks facility fridge temperature/status and ambient heatwaves to flag at-risk `2°C–8°C` stock.
12. **One-Van Multi-Stop Delivery (Milk-Run Optimizer)**: Bundles `>= 2` outbound transfers from one donor into a single tour, computing distance & `₹28/km` cost savings.
13. **Disease Outbreak & Seasonal Surge Forecaster**: Dynamic multipliers (`Dengue Spike`, `Respiratory Surge`, `Monsoon Sepsis`) scaling daily burn rates.
14. **Flood & Roadblock Rerouter**: Automatically reroutes disrupted corridors via 2-hop alternate hospitals.
15. **Upcoming Surgery & Ward Admission Planner**: Factors scheduled surgeries, maternity admissions, and chronic cycles into short-term demand.

### Batch 4 — Governance & Crisis Sandbox (Features 16–20)
16. **Crash-Cart & Emergency Reserve Lock**: Protects vital emergency reserves from outbound transfers.
17. **Bad-Batch Quarantine & Recall Block**: Excludes quarantined batches from stockout runway and blocks dispatch.
18. **Supplier Delay Shift & Diversion Anomaly Detection**: Shifts ROP lead times and flags abnormal burn-rate spikes (`>= 1.8x` peer average).
19. **Dual-Tier Coordinator Sign-Off & Digital Transfer Challan**: Generates `CHLN-YYYY-XXXX` challans with Regional Coordinator sign-off.
20. **Counterfactual "What-If" Crisis Sandbox**: Compares **With MedPulse AI** vs **Without MedPulse AI** (stockout days protected, expiry & transport savings in ₹).

---

## 3. Modular System Architecture
```text
Heath-Care/
├── pyproject.toml                  # Ruff lint rules (line-length=100) & pytest config
├── requirements.txt                # Pinned runtime & test dependencies
├── backend/
│   ├── main.py                     # Thin FastAPI entrypoint (<80 lines)
│   ├── middleware.py               # Security headers, cache headers, structured JSON errors
│   ├── config.py                   # Env config, CORS origins, named domain constants
│   ├── db_schema.py                # SQLite DDL, 15 indexes & idempotent migrations
│   ├── database.py                 # WAL connection manager & audit helper
│   ├── seed_data.py                # Seed constants (4 hospitals, 13 medicines, routes)
│   ├── seed.py                     # Idempotent database seeding functions
│   ├── schemas.py                  # Strict Pydantic v2 validation schemas
│   ├── security.py                 # Salted scrypt hashing & HS256 JWT tokens
│   ├── routers/
│   │   ├── auth.py                 # /api/auth/* (register, login, demo-login, me, preferences)
│   │   ├── inventory.py            # /api/facilities, /api/medicines, /api/batches, consume
│   │   ├── intelligence.py         # /api/dashboard, /api/stockouts, /api/expiry, /api/procurement, /api/sandbox
│   │   ├── transfers.py            # /api/transfers/*, /api/routes, /api/substitutions/*
│   │   ├── simulation.py           # Thermal, route disruptions, surges, admissions, quarantine, delay
│   │   └── audit.py                # /api/procurement/* and /api/audit-logs
│   └── services/
│       ├── auth_service.py         # User persistence & JWT auth dependency
│       ├── stockout_fefo.py        # Stockout runway, demand adjustments & FEFO simulation
│       ├── fefo_coldchain.py       # Route resolution, transfer guardrails & spoilage alerts
│       ├── forecasting.py          # Transfer-aware ROP & therapeutic substitution engine
│       ├── redistribution.py       # Matching engine & atomic Approve & Dispatch
│       ├── swap_milkrun.py         # 1-van milk-run tour optimizer & swap approvals
│       ├── inventory_ops.py        # PO lifecycle, FEFO dispensing & batch receipts
│       ├── risk_audit.py           # Causal AI insights, anomalies & counterfactual sandbox
│       └── intelligence.py         # Public service re-export facade
├── frontend/
│   ├── index.html                  # Semantic WCAG 2.1 AA SPA shell
│   ├── css/styles.css              # WCAG AA contrast, :focus-visible & reduced-motion styles
│   └── js/
│       ├── api.js                  # Authenticated fetch & session token store
│       ├── a11y.js                 # Focus trap, Escape/Enter/Space keyboard & DocumentFragment helpers
│       ├── auth.js                 # One-Click Demo Login, Sign In & Sign Up handlers
│       ├── charts.js               # Dynamic SVG stock runway visualization
│       ├── render.js               # Single-purpose DOM view renderers
│       └── app.js                  # State orchestration, debounced search & modal forms
└── tests/                          # 36 automated tests (Auth, Features 1–20, A11y, Security, AST Quality)
```

---

## 4. Accessibility, Security & Performance Engineering
- **WCAG 2.1 AA Accessibility**: Skip-to-content link, semantic `<header>`, `<nav role="tablist">`, `<main id="main-content">`, `<footer>`, strict `<h1> -> <h2> -> <h3>` hierarchy, paired `<label for="...">` + `aria-describedby` hints, `<caption>` + `<th scope="col">` on all 9 tables, `aria-hidden="true"` on decorative icons/SVGs, modal focus trapping (`Tab`/`Shift+Tab`, `Escape` close, focus restoration), `>= 4.5:1` contrast, `:focus-visible`, and `@media (prefers-reduced-motion: reduce)`.
- **Security Controls**: Salted `scrypt` password hashing, HS256 JWT tokens signed with `SECRET_KEY`, explicit `ALLOWED_ORIGINS` CORS (`allow_credentials=False`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, strict Pydantic v2 bounds, parameterized SQLite queries, and structured JSON error handlers (`VALIDATION_ERROR`, `HTTP_<status>`, `INTERNAL_SERVER_ERROR`) that never expose stack traces.
- **Performance Optimizations**: SQLite `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, 15 indexes across foreign/filter keys, single-pass batch pre-fetching (zero N+1 queries), `GZipMiddleware(minimum_size=500)`, `Cache-Control` (`no-store` for `/api/`, `public, max-age=3600` for `/static/`), 150ms debounced search/validation, and `DocumentFragment` batched DOM updates.

---

## 5. Live Deployment, Quickstart & Tests
- **Live Deployment**: https://medpulse-ai-psg4.onrender.com/
- **API Docs**: https://medpulse-ai-psg4.onrender.com/docs

```powershell
pip install -r requirements.txt
uvicorn backend.main:app --reload
```
Open **http://127.0.0.1:8000** and click **⚡ One-Click Demo Login** (logs in immediately as **Dr. Ananya Deshmukh**, Regional Coordinator), or sign in with password `MedPulse@2026`:
- `ananya.deshmukh@medpulse.in` — Bowring & Lady Curzon Hospital (Regional Coordinator)
- `ramesh.kulkarni@medpulse.in` — Victoria Hospital, Bengaluru (Pharmacist)
- `kavitha.nair@medpulse.in` — K.C. General Hospital, Malleswaram (Pharmacist)
- `karthik.s@medpulse.in` — Jayanagar General Hospital (Supply Officer)

Run the full 36-test suite (Auth, Features 1–20, E2E lifecycle, AST Code Quality, WCAG A11y & Security):
```powershell
pytest -v
```
