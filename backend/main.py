"""Thin FastAPI application entrypoint for MedPulse AI."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.config import FRONTEND_DIR, get_allowed_origins
from backend.database import get_db
from backend.middleware import (
    http_exception_handler,
    security_and_cache_headers,
    unhandled_exception_handler,
    validation_exception_handler,
)
from backend.routers import audit, auth, intelligence, inventory, simulation, transfers
from backend.seed import seed_database


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite schema and idempotently seed Bengaluru supply data."""
    seed_database()
    yield


app = FastAPI(
    title="MedPulse AI",
    description="AI-Powered Last-Mile Medicine Supply Intelligence Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.middleware("http")(security_and_cache_headers)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

for router in (
    auth.router,
    inventory.router,
    intelligence.router,
    transfers.router,
    simulation.router,
    audit.router,
):
    app.include_router(router)


@app.get("/health", tags=["Health"])
@app.get("/api/health", tags=["Health"])
def health_check() -> dict[str, object]:
    """Verify FastAPI and SQLite database connectivity."""
    with get_db() as conn:
        conn.execute("SELECT 1").fetchone()
        fac_cnt = conn.execute("SELECT COUNT(*) AS c FROM facilities").fetchone()["c"]
        med_cnt = conn.execute("SELECT COUNT(*) AS c FROM medicines").fetchone()["c"]
    return {
        "status": "healthy",
        "database": "connected",
        "facilities": fac_cnt,
        "medicines": med_cnt,
    }


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_spa() -> FileResponse:
        """Serve the MedPulse AI single-page dashboard."""
        return FileResponse(str(FRONTEND_DIR / "index.html"))
