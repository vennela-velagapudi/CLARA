"""Centralized Role-Based Access Control (RBAC) dependencies for CLARA Phase 6B.

Roles (authoritatively loaded from `users.role` via active database session):
- `doctor`: Clinical review, handoff summaries, clinical Q&A, and patient chatbot
  (patient-assignment scoping will be enforced in Phase 6C).
- `admin`: Full clinician account administration, security/account overview, and clinical access.
- `auditor`: Read-only clinical record review and read-only security/account metadata;
  cannot generate clinical summaries/Q&A, use patient chat, or perform admin writes.

Security guarantees:
- Reuses Phase 6A `get_current_user` and `require_clinical_access` without duplicating auth logic.
- Always reads the authoritative database role on every request so role changes take
  effect immediately, even for existing un-expired JWT access tokens.
- Returns HTTP 401 for unauthenticated callers and HTTP 403 for authenticated callers
  lacking required permissions (before any resource lookup, preventing account enumeration).
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from fastapi import Depends, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.config import AppSettings, get_app_settings
from backend.core.security import AuthContext, get_current_user, require_clinical_access
from backend.db.models import DoctorPatientAssignment
from backend.services.audit_service import AuditService


class Role(StrEnum):
    """Supported CLARA clinician and staff roles."""

    DOCTOR = "doctor"
    ADMIN = "admin"
    AUDITOR = "auditor"


VALID_ROLES: frozenset[str] = frozenset(role.value for role in Role)

INSUFFICIENT_PERMISSION_DETAIL = "You do not have permission to perform this action."


def require_authenticated_user(
    auth_ctx: AuthContext = Depends(get_current_user),
) -> AuthContext:
    """Strictly require a verified clinician JWT backed by an active session and user."""
    return auth_ctx


def require_roles(*allowed_roles: Role | str) -> Callable[..., AuthContext]:
    """Dependency factory enforcing authoritative DB role membership on strict JWT endpoints."""
    normalized = frozenset(
        r.value if isinstance(r, Role) else str(r).strip().lower() for r in allowed_roles
    )
    if not normalized or not normalized.issubset(VALID_ROLES):
        raise ValueError(f"Invalid RBAC role configuration: {sorted(normalized)}")

    def _checker(
        auth_ctx: AuthContext = Depends(require_authenticated_user),
        db: Session = Depends(get_db_session_dep),
        settings: AppSettings = Depends(get_app_settings),
    ) -> AuthContext:
        if auth_ctx.role not in normalized:
            AuditService(db=db, settings=settings).record_event(
                action="authz.rbac.denied",
                resource_type="endpoint",
                outcome="denied",
                actor_user_id=auth_ctx.user_id,
                actor_role=auth_ctx.role,
                http_status=status.HTTP_403_FORBIDDEN,
                details={"required_roles": sorted(normalized)},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=INSUFFICIENT_PERMISSION_DETAIL,
            )
        return auth_ctx

    return _checker


def require_clinical_roles(*allowed_roles: Role | str) -> Callable[..., AuthContext]:
    """Dependency factory enforcing RBAC on clinical routes while preserving dev/test compatibility.

    - For real JWT principals (`auth_mode == "jwt"`), enforces `auth_ctx.role in allowed_roles`
      against the live database `users.role` loaded by `require_clinical_access`.
    - For local development bypass (`auth_mode == "local_dev_bypass"`, allowed only when
      `API_AUTH_ENABLED=false` in dev/test) or explicit legacy static service tokens
      (`auth_mode == "token"`), permits clinical endpoints so existing local dev and
      regression suites continue working without weakening production security.
    """
    normalized = frozenset(
        r.value if isinstance(r, Role) else str(r).strip().lower() for r in allowed_roles
    )
    if not normalized or not normalized.issubset(VALID_ROLES):
        raise ValueError(f"Invalid clinical RBAC role configuration: {sorted(normalized)}")

    def _checker(
        auth_ctx: AuthContext = Depends(require_clinical_access),
        db: Session = Depends(get_db_session_dep),
        settings: AppSettings = Depends(get_app_settings),
    ) -> AuthContext:
        if auth_ctx.auth_mode in {"local_dev_bypass", "token"}:
            return auth_ctx
        if auth_ctx.role not in normalized:
            AuditService(db=db, settings=settings).record_event(
                action="authz.rbac.denied",
                resource_type="clinical_endpoint",
                outcome="denied",
                actor_user_id=auth_ctx.user_id,
                actor_role=auth_ctx.role,
                http_status=status.HTTP_403_FORBIDDEN,
                details={"required_roles": sorted(normalized)},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=INSUFFICIENT_PERMISSION_DETAIL,
            )
        return auth_ctx

    return _checker


# Reusable strict JWT RBAC dependencies (never bypassed even in local dev)
require_admin = require_roles(Role.ADMIN)
require_auditor_or_admin = require_roles(Role.ADMIN, Role.AUDITOR)

# Reusable clinical RBAC dependencies (enforced for all JWT clinicians)
require_clinical_read = require_clinical_roles(Role.DOCTOR, Role.ADMIN, Role.AUDITOR)
require_clinical_generation = require_clinical_roles(Role.DOCTOR, Role.ADMIN)
require_clinical_chat = require_clinical_roles(Role.DOCTOR, Role.ADMIN)

PATIENT_ACCESS_DENIED_DETAIL = "You are not authorized to access this patient."


def _verify_patient_assignment(
    *,
    subject_id: int,
    auth_ctx: AuthContext,
    db: Session,
    settings: AppSettings | None = None,
) -> AuthContext:
    """Enforce active clinician-to-patient assignment authorization for non-admin JWT users.

    - Local dev bypass (`local_dev_bypass`, dev/test only) and legacy service token (`token`)
      are permitted for backward compatibility with local development and regression tests.
    - `admin` accounts are authorized for all demo patients.
    - `doctor` and `auditor` accounts require an active `doctor_patient_assignments` row for
      `(auth_ctx.user_id, subject_id)`. Checked before any patient lookup to avoid leaking
      whether an inaccessible `subject_id` exists.
    """
    if auth_ctx.auth_mode in {"local_dev_bypass", "token"}:
        return auth_ctx

    if auth_ctx.role == Role.ADMIN.value:
        return auth_ctx

    if auth_ctx.user_id is None:
        AuditService(db=db, settings=settings).record_event(
            action="authz.patient_access.denied",
            resource_type="patient",
            resource_id=str(subject_id),
            subject_id=subject_id,
            outcome="denied",
            actor_user_id=None,
            actor_role=auth_ctx.role,
            http_status=status.HTTP_403_FORBIDDEN,
            details={"reason": "missing_user_identity"},
            critical=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=PATIENT_ACCESS_DENIED_DETAIL,
        )

    assignment_id = db.execute(
        select(DoctorPatientAssignment.assignment_id).where(
            DoctorPatientAssignment.doctor_user_id == auth_ctx.user_id,
            DoctorPatientAssignment.subject_id == subject_id,
            DoctorPatientAssignment.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if assignment_id is None:
        AuditService(db=db, settings=settings).record_event(
            action="authz.patient_access.denied",
            resource_type="patient",
            resource_id=str(subject_id),
            subject_id=subject_id,
            outcome="denied",
            actor_user_id=auth_ctx.user_id,
            actor_role=auth_ctx.role,
            http_status=status.HTTP_403_FORBIDDEN,
            details={"reason": "no_active_assignment"},
            critical=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=PATIENT_ACCESS_DENIED_DETAIL,
        )

    return auth_ctx


def require_patient_access(
    subject_id: int = Path(..., gt=0, description="MIMIC-IV patient subject_id"),
    auth_ctx: AuthContext = Depends(require_clinical_read),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AuthContext:
    """Authorize read access to a specific patient (`doctor`/`auditor` assigned, or `admin`)."""
    return _verify_patient_assignment(
        subject_id=subject_id,
        auth_ctx=auth_ctx,
        db=db,
        settings=settings,
    )


def require_patient_generation_access(
    subject_id: int = Path(..., gt=0, description="MIMIC-IV patient subject_id"),
    auth_ctx: AuthContext = Depends(require_clinical_generation),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AuthContext:
    """Authorize summary/Q&A generation for a specific patient (`doctor` assigned, or `admin`)."""
    return _verify_patient_assignment(
        subject_id=subject_id,
        auth_ctx=auth_ctx,
        db=db,
        settings=settings,
    )


def require_patient_chat_access(
    subject_id: int = Path(..., gt=0, description="MIMIC-IV patient subject_id"),
    auth_ctx: AuthContext = Depends(require_clinical_chat),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AuthContext:
    """Authorize patient chatbot access for a specific patient (`doctor` assigned, or `admin`)."""
    return _verify_patient_assignment(
        subject_id=subject_id,
        auth_ctx=auth_ctx,
        db=db,
        settings=settings,
    )
