"""Pydantic v2 request and response contracts for Phase 6A + 6D clinician authentication."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="Clinician account email address.")
    password: str = Field(..., min_length=1, max_length=128, description="Account password.")


class DoctorRegisterRequest(BaseModel):
    """Public doctor-only registration payload (`extra="forbid"` blocks role injection)."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(
        ...,
        min_length=1,
        max_length=160,
        description="Doctor full display name.",
    )
    email: EmailStr = Field(..., description="Unique doctor email address.")
    password: str = Field(
        ...,
        min_length=12,
        max_length=128,
        description="Strong account password (validated and Argon2id hashed; never stored in plaintext).",
    )
    department: str | None = Field(
        default=None,
        max_length=120,
        description="Clinical department (e.g., Internal Medicine, Cardiology).",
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
    """Issued short-lived Bearer JWT access token + CSRF token.

    Phase 6D security contract:
    - The opaque refresh token is NEVER exposed in the JSON body; it is transmitted
      exclusively via an `HttpOnly` cookie scoped to `/api/v1/auth`.
    - `csrf_token` matches the double-submit CSRF cookie and must be echoed in the
      `X-CSRF-Token` header on cookie-authenticated refresh/logout calls.
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Access token lifetime in seconds.")
    refresh_expires_in: int = Field(..., description="Refresh cookie lifetime in seconds.")
    session_id: str
    csrf_token: str = Field(
        ...,
        description="Double-submit CSRF token matching the CSRF cookie for refresh/logout calls.",
    )
    user: AuthenticatedUserResponse


class LogoutResponse(BaseModel):
    status: str = "ok"
    revoked_sessions: int
    detail: str


class PasswordChangeResponse(BaseModel):
    status: str = "ok"
    revoked_other_sessions: int
    detail: str
