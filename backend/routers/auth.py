"""Authentication, registration, demo-login, and user preference routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, status

from backend.schemas import (
    AuthResponse,
    DemoLoginRequest,
    LoginRequest,
    RegisterRequest,
    UpdatePreferencesRequest,
    UserResponse,
)
from backend.services.audit_service import list_demo_accounts, list_registration_facilities
from backend.services.auth_service import (
    CurrentUser,
    authenticate_user,
    demo_login,
    register_user,
    update_user_preferences,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
DemoPayload = Annotated[DemoLoginRequest | None, Body()]


@router.get("/facilities")
def get_registration_facilities() -> dict[str, list[dict[str, Any]]]:
    """Return public list of healthcare facilities for sign-up assignment."""
    return list_registration_facilities()


@router.get("/demo-accounts")
def get_demo_accounts() -> dict[str, Any]:
    """Return pre-seeded demo account hints so evaluators are never blocked."""
    return list_demo_accounts()


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> AuthResponse:
    """Register a new user account persisted in SQLite with hashed password."""
    return register_user(payload)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest) -> AuthResponse:
    """Authenticate an existing user using email and password."""
    return authenticate_user(payload)


@router.post("/demo-login", response_model=AuthResponse)
def one_click_demo_login(payload: DemoPayload = None) -> AuthResponse:
    """Issue a real JWT for the pre-seeded demo user without typing credentials."""
    return demo_login(email=payload.email if payload else None)


@router.get("/me", response_model=UserResponse)
def current_user_profile(current_user: CurrentUser) -> UserResponse:
    """Return the authenticated user's profile, facility, and saved preferences."""
    return current_user


@router.patch("/preferences", response_model=UserResponse)
def patch_preferences(
    updates: UpdatePreferencesRequest,
    current_user: CurrentUser,
) -> UserResponse:
    """Update and persist the authenticated user's preferences in SQLite."""
    return update_user_preferences(current_user.id, updates)
