"""Pydantic v2 request and response contracts for Phase 6A clinician authentication."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="Clinician account email address.")
    password: str = Field(..., min_length=1, max_length=128, description="Account password.")


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(
        ...,
        min_length=20,
        max_length=256,
        description="Opaque refresh token issued during login or a prior rotation.",
    )


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=12, max_length=128)


class AuthenticatedUserResponse(BaseModel):
    """Non-sensitive authenticated clinician profile (never returns password hashes)."""

    user_id: int
    email: str
    full_name: str
    role: str
    department: str | None = None
    is_active: bool
    last_login_at: datetime | None = None
    password_changed_at: datetime | None = None
    created_at: datetime


class TokenPairResponse(BaseModel):
    """Issued short-lived Bearer JWT access token + single-use opaque refresh token."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Access token lifetime in seconds.")
    refresh_expires_in: int = Field(..., description="Refresh token lifetime in seconds.")
    session_id: str
    user: AuthenticatedUserResponse


class LogoutResponse(BaseModel):
    status: str = "ok"
    revoked_sessions: int
    detail: str


class PasswordChangeResponse(BaseModel):
    status: str = "ok"
    revoked_other_sessions: int
    detail: str
