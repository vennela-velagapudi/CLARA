"""Authentication and authorization dependency foundation for CLARA.

Phase 3A provides a clean, non-blocking clinician principal dependency that:
- Allows local development access when `API_AUTH_ENABLED=false` (default).
- Enforces constant-time Bearer / X-API-Key token validation when
  `API_AUTH_ENABLED=true`, ready to be extended with OIDC/JWT and role-based
  access control (RBAC) in later phases.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status

from backend.core.config import AppSettings, get_app_settings


@dataclass(frozen=True)
class AuthContext:
    """Authenticated caller context attached to protected clinical routes."""

    authenticated: bool
    role: str
    auth_mode: str


def require_clinical_access(
    settings: AppSettings = Depends(get_app_settings),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> AuthContext:
    """Validate optional API credentials without ever logging tokens."""
    if not settings.api_auth_enabled:
        return AuthContext(
            authenticated=True,
            role="local_clinician_dev",
            auth_mode="local_dev_bypass",
        )

    expected = settings.api_auth_token
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is enabled, but API_AUTH_TOKEN is not configured.",
        )

    supplied: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    elif x_api_key:
        supplied = x_api_key.strip()

    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication credentials.",
        )

    return AuthContext(
        authenticated=True,
        role="clinician",
        auth_mode="token",
    )
