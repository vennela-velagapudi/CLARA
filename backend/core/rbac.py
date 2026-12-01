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

from fastapi import Depends, HTTPException, status

from backend.core.security import AuthContext, get_current_user, require_clinical_access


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

    def _checker(auth_ctx: AuthContext = Depends(require_authenticated_user)) -> AuthContext:
        if auth_ctx.role not in normalized:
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

    def _checker(auth_ctx: AuthContext = Depends(require_clinical_access)) -> AuthContext:
        if auth_ctx.auth_mode in {"local_dev_bypass", "token"}:
            return auth_ctx
        if auth_ctx.role not in normalized:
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
