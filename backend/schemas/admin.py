"""Pydantic v2 request and response schemas for Phase 6B admin account management."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

RoleLiteral = Literal["doctor", "admin", "auditor"]


class AdminCreateUserRequest(BaseModel):
    """Explicitly permitted fields for creating a clinician account (mass-assignment safe)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="Unique clinician email address.")
    full_name: str = Field(..., min_length=1, max_length=160, description="Clinician display name.")
    role: RoleLiteral = Field(default="doctor", description="Assigned RBAC role.")
    department: str | None = Field(default=None, max_length=120, description="Optional clinical department.")
    password: str = Field(
        ...,
        min_length=12,
        max_length=128,
        description="Initial strong password (validated and Argon2id hashed; never returned).",
    )
    is_active: bool = Field(default=True, description="Whether the created account is active.")


class AdminUpdateUserRequest(BaseModel):
    """Explicitly permitted mutable profile fields (prevents mass assignment)."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    role: RoleLiteral | None = Field(default=None)
    department: str | None = Field(default=None, max_length=120)
    unlock_account: bool | None = Field(
        default=None,
        description="Set true to clear failed-login counter and temporary lockout.",
    )


class AdminUserResponse(BaseModel):
    """Safe clinician account representation (never returns password hashes or tokens)."""

    user_id: int
    email: str
    full_name: str
    role: str
    department: str | None = None
    is_active: bool
    failed_login_attempts: int
    is_locked: bool
    locked_until: datetime | None = None
    last_login_at: datetime | None = None
    password_changed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    active_sessions: int = 0


class AdminUserActionResponse(BaseModel):
    """Response for activate/deactivate account lifecycle operations."""

    status: str = "ok"
    detail: str
    revoked_sessions: int = 0
    user: AdminUserResponse


class AdminRevokeSessionsResponse(BaseModel):
    """Response for administrative session revocation."""

    status: str = "ok"
    user_id: int
    revoked_sessions: int
    detail: str


class SecurityAccountOverviewResponse(BaseModel):
    """Safe aggregate account and security metadata (zero clinical data, zero PII/secrets)."""

    total_accounts: int = Field(ge=0)
    active_accounts: int = Field(ge=0)
    inactive_accounts: int = Field(ge=0)
    locked_accounts: int = Field(ge=0)
    accounts_by_role: dict[str, int]
    active_sessions: int = Field(ge=0)
    auth_enabled: bool
    jwt_configured: bool
    rbac_enforced: bool = True
    patient_assignment_enforced: bool = True


# ==============================================================================
# Phase 6C — Clinician-to-Patient Assignment Schemas
# ==============================================================================


class AdminCreateAssignmentRequest(BaseModel):
    """Explicitly permitted fields for creating a clinician-to-patient assignment."""

    model_config = ConfigDict(extra="forbid")

    doctor_user_id: int = Field(..., gt=0, description="Target active clinician user_id (`doctor` or `auditor`).")
    subject_id: int = Field(..., gt=0, description="Target MIMIC-IV patient subject_id.")


class DoctorPatientAssignmentResponse(BaseModel):
    """Safe representation of a clinician-to-patient assignment record."""

    assignment_id: int
    doctor_user_id: int
    doctor_email: str
    doctor_full_name: str
    doctor_role: str
    subject_id: int
    assigned_by_user_id: int | None = None
    assigned_at: datetime
    revoked_at: datetime | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AdminAssignmentActionResponse(BaseModel):
    """Response for revoking or restoring a clinician-to-patient assignment."""

    status: str = "ok"
    detail: str
    assignment: DoctorPatientAssignmentResponse
