"""Security headers, cache control, and structured JSON exception handlers."""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("medpulse.api")

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self' https://medpulse-ai-psg4.onrender.com"
)


async def security_and_cache_headers(request: Request, call_next: object) -> Response:
    """Attach security headers and Cache-Control directives to every HTTP response."""
    response: Response = await call_next(request)  # type: ignore[operator]
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = CSP_POLICY
    path = request.url.path
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif path.startswith("/static/") and path.endswith((".js", ".css")):
        response.headers["Cache-Control"] = "public, max-age=3600"
    return response


async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return structured JSON 422 validation errors without exposing internal paths."""
    errors = [
        {
            "loc": list(err.get("loc", [])),
            "msg": err.get("msg", "Invalid value"),
            "type": err.get("type", "value_error"),
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422, content={"detail": errors, "error_code": "VALIDATION_ERROR"}
    )


async def http_exception_handler(
    _: Request, exc: StarletteHTTPException | HTTPException
) -> JSONResponse:
    """Return consistent JSON error payload for HTTPException responses."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "error_code": f"HTTP_{exc.status_code}"},
    )


async def unhandled_exception_handler(request: Request, _: Exception) -> JSONResponse:
    """Log unhandled errors internally and return a safe 500 JSON payload."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "An unexpected internal server error occurred.",
            "error_code": "INTERNAL_SERVER_ERROR",
        },
    )
