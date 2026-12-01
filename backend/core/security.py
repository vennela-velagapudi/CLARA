"""Authentication and clinician principal dependencies for CLARA Phase 6A.

Provides:
- Upgraded `AuthContext` carrying clinician identity (`user_id`, `email`, `full_name`,
  `role`, `session_id`, `auth_mode`).
- Strict `get_current_user` dependency for `/api/v1/auth/*` account endpoints, verifying
  short-lived JWT access tokens AND active, non-revoked server-side `auth_sessions`
  plus active `users.is_active` status on every request.
- Upgraded `require_clinical_access` dependency shared by all clinical routes:
  - Enforces Bearer JWT authentication when `API_AUTH_ENABLED=true` (and always
    validates an explicitly supplied Bearer JWT even in local dev mode).
  - Supports legacy constant-time `API_AUTH_TOKEN` service-token fallback ONLY when
    explicitly configured.
  - Allows `local_dev_bypass` ONLY when `API_AUTH_ENABLED=false` in a local
    development/test environment (production fails closed at application startup).
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.auth_crypto import AccessTokenError, decode_access_token
from backend.core.config import AppSettings, get_app_settings
from backend.db.models import AuthSession, User


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


@dataclass(frozen=True)
class AuthContext:
    """Authenticated caller context attached to protected routes."""

    authenticated: bool
    role: str
    auth_mode: str
    user_id: int | None = None
    email: str | None = None
    full_name: str | None = None
    session_id: str | None = None


def _authenticate_jwt_bearer(
    token: str,
    *,
    db: Session,
    settings: AppSettings,
) -> AuthContext:
    """Verify JWT signature/claims and confirm active server-side session and user."""
    try:
        claims = decode_access_token(token, settings=settings)
    except AccessTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    auth_session = db.get(AuthSession, claims.session_id)
    now = datetime.now(timezone.utc)
    if (
        auth_session is None
        or auth_session.user_id != claims.user_id
        or auth_session.revoked_at is not None
        or (_as_utc(auth_session.expires_at) or now) <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication session is inactive, expired, or revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthContext(
        authenticated=True,
        role=user.role,
        auth_mode="jwt",
        user_id=user.user_id,
        email=user.email,
        full_name=user.full_name,
        session_id=auth_session.session_id,
    )


def get_current_user(
    settings: AppSettings = Depends(get_app_settings),
    db: Session = Depends(get_db_session_dep),
    authorization: str | None = Header(default=None),
) -> AuthContext:
    """Strictly require an authenticated clinician JWT + active session (never bypassed)."""
    if not settings.has_valid_jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT authentication is not configured on this server.",
        )

    bearer = _extract_bearer_token(authorization)
    if not bearer:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return _authenticate_jwt_bearer(bearer, db=db, settings=settings)


def require_clinical_access(
    settings: AppSettings = Depends(get_app_settings),
    db: Session = Depends(get_db_session_dep),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> AuthContext:
    """Validate clinician JWT credentials (or explicit local-dev bypass / legacy API token)."""
    bearer = _extract_bearer_token(authorization)

    # Always validate an explicitly supplied Bearer JWT when JWT auth is configured,
    # even in local dev mode, so authenticated clinician identity is never silently dropped.
    if not settings.api_auth_enabled:
        if not settings.is_local_dev_env:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication cannot be disabled outside local development.",
            )
        if bearer and settings.has_valid_jwt_secret:
            return _authenticate_jwt_bearer(bearer, db=db, settings=settings)
        return AuthContext(
            authenticated=True,
            role="local_clinician_dev",
            auth_mode="local_dev_bypass",
        )

    legacy_token = settings.api_auth_token.strip()
    has_legacy = bool(legacy_token)
    has_jwt = settings.has_valid_jwt_secret

    if not has_jwt and not has_legacy:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is enabled, but JWT_SECRET_KEY is not configured.",
        )

    # 1. Explicit X-API-Key header (only valid if legacy service token is explicitly configured)
    if x_api_key is not None:
        supplied_key = x_api_key.strip()
        if has_legacy and supplied_key and hmac.compare_digest(supplied_key, legacy_token):
            return AuthContext(
                authenticated=True,
                role="clinician",
                auth_mode="token",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 2. Authorization: Bearer <token>
    if bearer:
        # Check optional legacy static service token first only if it matches exactly
        if has_legacy and hmac.compare_digest(bearer, legacy_token):
            return AuthContext(
                authenticated=True,
                role="clinician",
                auth_mode="token",
            )
        if has_jwt:
            return _authenticate_jwt_bearer(bearer, db=db, settings=settings)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid authentication credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )
