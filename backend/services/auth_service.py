"""Clinician authentication and refresh-session lifecycle service (Phase 6A).

Implements:
- Email/password login with Argon2id verification, constant-time unknown-account defense,
  failed-login tracking, and temporary account lockout.
- Short-lived JWT access tokens bound to server-side `auth_sessions`.
- Cryptographically random single-use refresh tokens stored only as SHA-256 hashes.
- Refresh-token rotation with immediate whole-family revocation on replay/reuse detection.
- Single-session logout, logout-all, profile retrieval, and secure password rotation.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.core.auth_crypto import (
    PasswordPolicyError,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_dummy_password,
    verify_password,
)
from backend.core.config import AppSettings
from backend.core.logging import get_logger
from backend.core.security import AuthContext
from backend.db.models import AuthSession, User
from backend.schemas.auth import (
    AuthenticatedUserResponse,
    LogoutResponse,
    PasswordChangeResponse,
    TokenPairResponse,
)
from backend.services.assignment_provisioning import assign_all_demo_patients_to_doctor
from backend.services.audit_service import AuditService

logger = get_logger("auth")

GENERIC_LOGIN_ERROR = "Invalid email or password."
LOCKED_ACCOUNT_ERROR = (
    "Account is temporarily locked due to repeated failed sign-in attempts. "
    "Please try again later."
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _truncate(value: str | None, max_len: int) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return cleaned[:max_len] if cleaned else None


def _to_user_response(user: User) -> AuthenticatedUserResponse:
    return AuthenticatedUserResponse(
        user_id=user.user_id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        department=user.department,
        is_active=user.is_active,
        last_login_at=_as_utc(user.last_login_at),
        password_changed_at=_as_utc(user.password_changed_at),
        created_at=_as_utc(user.created_at) or _utc_now(),
    )


@dataclass(frozen=True)
class IssuedAuthSession:
    """Internal result pairing the safe JSON response with the HttpOnly refresh cookie secret."""

    response: TokenPairResponse
    refresh_token: str
    csrf_token: str


class AuthService:
    """Stateless service executing transactional authentication workflows."""

    def __init__(self, db: Session, settings: AppSettings) -> None:
        self.db = db
        self.settings = settings
        self.audit = AuditService(db=db, settings=settings)

    def _require_jwt_configured(self) -> None:
        if not self.settings.has_valid_jwt_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="JWT authentication is not configured on this server.",
            )

    def _issue_session_tokens(
        self,
        *,
        user: User,
        token_family_id: str,
        ip_address: str | None,
        user_agent: str | None,
        now: datetime,
    ) -> tuple[AuthSession, IssuedAuthSession]:
        session_id = str(uuid.uuid4())
        refresh_token = generate_refresh_token()
        refresh_hash = hash_refresh_token(refresh_token)
        csrf_token = secrets.token_urlsafe(32)
        refresh_ttl = timedelta(days=self.settings.refresh_token_expire_days)
        refresh_expires_at = now + refresh_ttl

        auth_session = AuthSession(
            session_id=session_id,
            user_id=user.user_id,
            token_family_id=token_family_id,
            refresh_token_hash=refresh_hash,
            expires_at=refresh_expires_at,
            ip_address=_truncate(ip_address, 64),
            user_agent=_truncate(user_agent, 256),
            last_used_at=now,
        )
        self.db.add(auth_session)

        access_token, _access_expires_at = create_access_token(
            user_id=user.user_id,
            session_id=session_id,
            role=user.role,
            settings=self.settings,
            now=now,
        )

        token_response = TokenPairResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=self.settings.access_token_expire_minutes * 60,
            refresh_expires_in=int(refresh_ttl.total_seconds()),
            session_id=session_id,
            csrf_token=csrf_token,
            user=_to_user_response(user),
        )
        return auth_session, IssuedAuthSession(
            response=token_response,
            refresh_token=refresh_token,
            csrf_token=csrf_token,
        )

    def register_doctor(
        self,
        *,
        full_name: str,
        email: str,
        password: str,
        department: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> IssuedAuthSession:
        """Self-register an active `doctor` account, assign demo patients, and open a session.

        Security guarantees:
        - Role is strictly hardcoded to `doctor` (never `admin` or `auditor`).
        - Enforces strong password policy and stores only an Argon2id hash.
        - Rejects duplicate emails with HTTP 409 Conflict.
        - Assigns all real patients in `patients` via `doctor_patient_assignments` when
          `AUTO_ASSIGN_DEMO_PATIENTS_ON_SIGNUP=true` (temporary academic demo policy).
        """
        self._require_jwt_configured()
        now = _utc_now()
        cleaned_name = full_name.strip()
        if not cleaned_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Full name must not be empty.",
            )

        normalized_email = _normalize_email(email)
        cleaned_department = department.strip() if department else None
        cleaned_department = cleaned_department or None

        existing = self.db.execute(
            select(User.user_id).where(User.email == normalized_email)
        ).scalar_one_or_none()
        if existing is not None:
            self.audit.record_event(
                action="auth.register.failure",
                resource_type="user",
                outcome="failure",
                http_status=status.HTTP_409_CONFLICT,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "duplicate_email"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email address already exists.",
            )

        try:
            password_hash = hash_password(password)
        except PasswordPolicyError as exc:
            self.audit.record_event(
                action="auth.register.failure",
                resource_type="user",
                outcome="failure",
                http_status=status.HTTP_422_UNPROCESSABLE_CONTENT,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "password_policy_violation"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        user = User(
            email=normalized_email,
            full_name=cleaned_name,
            password_hash=password_hash,
            role="doctor",
            department=cleaned_department,
            is_active=True,
            last_login_at=now,
        )
        self.db.add(user)
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email address already exists.",
            ) from exc

        assigned_count = 0
        if self.settings.auto_assign_demo_patients_on_signup:
            assigned_count = assign_all_demo_patients_to_doctor(
                self.db,
                doctor_user_id=user.user_id,
                assigned_by_user_id=None,
                now=now,
            )

        token_family_id = str(uuid.uuid4())
        created_session, issued = self._issue_session_tokens(
            user=user,
            token_family_id=token_family_id,
            ip_address=ip_address,
            user_agent=user_agent,
            now=now,
        )
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email address already exists.",
            ) from exc

        logger.info(
            "Doctor self-registration succeeded (user_id=%s, assigned_patients=%s).",
            user.user_id,
            assigned_count,
        )
        self.audit.record_event(
            action="auth.register.success",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=user.user_id,
            actor_role=user.role,
            http_status=status.HTTP_201_CREATED,
            ip_address=ip_address,
            user_agent=user_agent,
            details={
                "session_id": created_session.session_id,
                "assigned_patients": assigned_count,
            },
            critical=True,
        )
        return issued

    def login(
        self,
        *,
        email: str,
        password: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> IssuedAuthSession:
        """Authenticate clinician credentials, enforce lockout, and create a new session family."""
        self._require_jwt_configured()
        now = _utc_now()
        normalized_email = _normalize_email(email)

        user = self.db.execute(
            select(User).where(User.email == normalized_email)
        ).scalar_one_or_none()

        if user is None:
            verify_dummy_password(password)
            logger.info("Auth login rejected (reason=unknown_account).")
            self.audit.record_event(
                action="auth.login.failure",
                resource_type="auth_session",
                outcome="failure",
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "unknown_account"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=GENERIC_LOGIN_ERROR,
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not user.is_active:
            verify_dummy_password(password)
            logger.info("Auth login rejected (user_id=%s, reason=inactive_account).", user.user_id)
            self.audit.record_event(
                action="auth.login.failure",
                resource_type="auth_session",
                outcome="failure",
                actor_user_id=user.user_id,
                actor_role=user.role,
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "inactive_account"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=GENERIC_LOGIN_ERROR,
                headers={"WWW-Authenticate": "Bearer"},
            )

        locked_until = _as_utc(user.locked_until)
        if locked_until is not None and locked_until > now:
            logger.warning("Auth login blocked (user_id=%s, reason=account_locked).", user.user_id)
            self.audit.record_event(
                action="auth.login.locked",
                resource_type="auth_session",
                outcome="denied",
                actor_user_id=user.user_id,
                actor_role=user.role,
                http_status=status.HTTP_423_LOCKED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "account_locked"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=LOCKED_ACCOUNT_ERROR,
            )

        if not verify_password(password, user.password_hash):
            # If an earlier lockout window expired, start counting fresh from 1
            if locked_until is not None and locked_until <= now:
                user.failed_login_attempts = 1
                user.locked_until = None
            else:
                user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1

            if user.failed_login_attempts >= self.settings.auth_max_failed_logins:
                user.locked_until = now + timedelta(minutes=self.settings.auth_lockout_minutes)
                self.db.commit()
                logger.warning(
                    "Auth account locked after %s failed attempts (user_id=%s).",
                    user.failed_login_attempts,
                    user.user_id,
                )
                self.audit.record_event(
                    action="auth.login.locked",
                    resource_type="auth_session",
                    outcome="denied",
                    actor_user_id=user.user_id,
                    actor_role=user.role,
                    http_status=status.HTTP_423_LOCKED,
                    ip_address=ip_address,
                    user_agent=user_agent,
                    details={
                        "reason": "threshold_exceeded",
                        "failed_attempts": user.failed_login_attempts,
                    },
                    critical=True,
                )
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail=LOCKED_ACCOUNT_ERROR,
                )

            self.db.commit()
            logger.info(
                "Auth login rejected (user_id=%s, reason=invalid_credentials, attempts=%s).",
                user.user_id,
                user.failed_login_attempts,
            )
            self.audit.record_event(
                action="auth.login.failure",
                resource_type="auth_session",
                outcome="failure",
                actor_user_id=user.user_id,
                actor_role=user.role,
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={
                    "reason": "invalid_credentials",
                    "failed_attempts": user.failed_login_attempts,
                },
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=GENERIC_LOGIN_ERROR,
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Successful verification: reset lockout state and issue new session family
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now

        token_family_id = str(uuid.uuid4())
        created_session, response = self._issue_session_tokens(
            user=user,
            token_family_id=token_family_id,
            ip_address=ip_address,
            user_agent=user_agent,
            now=now,
        )
        self.db.commit()
        logger.info("Auth login succeeded (user_id=%s, role=%s).", user.user_id, user.role)
        self.audit.record_event(
            action="auth.login.success",
            resource_type="auth_session",
            resource_id=created_session.session_id,
            outcome="success",
            actor_user_id=user.user_id,
            actor_role=user.role,
            http_status=status.HTTP_200_OK,
            ip_address=ip_address,
            user_agent=user_agent,
            critical=True,
        )
        return response

    def refresh(
        self,
        *,
        refresh_token: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> IssuedAuthSession:
        """Rotate a single-use refresh token and revoke the entire family if replay is detected."""
        self._require_jwt_configured()
        now = _utc_now()
        token_hash = hash_refresh_token(refresh_token.strip())

        existing = self.db.execute(
            select(AuthSession).where(AuthSession.refresh_token_hash == token_hash)
        ).scalar_one_or_none()

        if existing is None:
            logger.info("Auth refresh rejected (reason=unknown_token).")
            self.audit.record_event(
                action="auth.refresh.failure",
                resource_type="auth_session",
                outcome="failure",
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "unknown_token"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Replay / reuse detection: a previously rotated or revoked refresh token was presented
        if existing.revoked_at is not None:
            family_sessions = self.db.execute(
                select(AuthSession).where(
                    AuthSession.token_family_id == existing.token_family_id,
                    AuthSession.revoked_at.is_(None),
                )
            ).scalars().all()
            for sess in family_sessions:
                sess.revoked_at = now
                sess.revocation_reason = "refresh_token_reuse_detected"
            self.db.commit()
            logger.warning(
                "Refresh token replay detected; revoked token family (user_id=%s, family_id=%s, revoked=%s).",
                existing.user_id,
                existing.token_family_id,
                len(family_sessions),
            )
            self.audit.record_event(
                action="auth.refresh.replay_detected",
                resource_type="auth_session",
                resource_id=existing.session_id,
                outcome="denied",
                actor_user_id=existing.user_id,
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"revoked_family_sessions": len(family_sessions)},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token reuse detected. Session family revoked; please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        expires_at = _as_utc(existing.expires_at)
        if expires_at is None or expires_at <= now:
            existing.revoked_at = now
            existing.revocation_reason = "expired"
            self.db.commit()
            self.audit.record_event(
                action="auth.refresh.failure",
                resource_type="auth_session",
                resource_id=existing.session_id,
                outcome="failure",
                actor_user_id=existing.user_id,
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "expired"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        user = self.db.get(User, existing.user_id)
        if user is None or not user.is_active:
            active_sessions = self.db.execute(
                select(AuthSession).where(
                    AuthSession.user_id == existing.user_id,
                    AuthSession.revoked_at.is_(None),
                )
            ).scalars().all()
            for sess in active_sessions:
                sess.revoked_at = now
                sess.revocation_reason = "account_inactive"
            self.db.commit()
            self.audit.record_event(
                action="auth.refresh.failure",
                resource_type="auth_session",
                resource_id=existing.session_id,
                outcome="failure",
                actor_user_id=existing.user_id,
                actor_role=user.role if user is not None else None,
                http_status=status.HTTP_401_UNAUTHORIZED,
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "account_inactive"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive or unavailable.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        new_session, response = self._issue_session_tokens(
            user=user,
            token_family_id=existing.token_family_id,
            ip_address=ip_address,
            user_agent=user_agent,
            now=now,
        )
        existing.revoked_at = now
        existing.revocation_reason = "rotated"
        existing.replaced_by_session_id = new_session.session_id
        existing.last_used_at = now
        self.db.commit()

        logger.info("Auth refresh rotated session (user_id=%s).", user.user_id)
        self.audit.record_event(
            action="auth.refresh.success",
            resource_type="auth_session",
            resource_id=new_session.session_id,
            outcome="success",
            actor_user_id=user.user_id,
            actor_role=user.role,
            http_status=status.HTTP_200_OK,
            ip_address=ip_address,
            user_agent=user_agent,
            critical=True,
        )
        return response

    def logout(
        self,
        *,
        auth_ctx: AuthContext | None = None,
        refresh_token: str | None = None,
    ) -> LogoutResponse:
        """Revoke the caller's current session (via JWT session_id or refresh cookie)."""
        now = _utc_now()
        revoked = 0
        actor_user_id = auth_ctx.user_id if auth_ctx else None

        if auth_ctx and auth_ctx.session_id:
            session = self.db.get(AuthSession, auth_ctx.session_id)
            if session is not None and session.revoked_at is None:
                session.revoked_at = now
                session.revocation_reason = "user_logout"
                revoked = 1
                self.db.commit()
        elif refresh_token and refresh_token.strip():
            token_hash = hash_refresh_token(refresh_token.strip())
            session = self.db.execute(
                select(AuthSession).where(AuthSession.refresh_token_hash == token_hash)
            ).scalar_one_or_none()
            if session is not None and session.revoked_at is None:
                session.revoked_at = now
                session.revocation_reason = "user_logout"
                actor_user_id = session.user_id
                revoked = 1
                self.db.commit()

        logger.info("Auth logout completed (user_id=%s, revoked=%s).", actor_user_id, revoked)
        self.audit.record_event(
            action="auth.logout.success",
            resource_type="auth_session",
            resource_id=auth_ctx.session_id if auth_ctx else None,
            outcome="success",
            actor_user_id=actor_user_id,
            actor_role=auth_ctx.role if auth_ctx else None,
            http_status=status.HTTP_200_OK,
            details={"revoked_sessions": revoked},
            critical=True,
        )
        return LogoutResponse(
            revoked_sessions=revoked,
            detail="Current session has been revoked.",
        )

    def logout_all(self, *, auth_ctx: AuthContext) -> LogoutResponse:
        """Revoke all active sessions for the authenticated clinician."""
        now = _utc_now()
        active_sessions = self.db.execute(
            select(AuthSession).where(
                AuthSession.user_id == auth_ctx.user_id,
                AuthSession.revoked_at.is_(None),
            )
        ).scalars().all()

        for sess in active_sessions:
            sess.revoked_at = now
            sess.revocation_reason = "user_logout_all"
        self.db.commit()

        logger.info(
            "Auth logout-all completed (user_id=%s, revoked=%s).",
            auth_ctx.user_id,
            len(active_sessions),
        )
        self.audit.record_event(
            action="auth.logout_all.success",
            resource_type="auth_session",
            outcome="success",
            actor_user_id=auth_ctx.user_id,
            actor_role=auth_ctx.role,
            http_status=status.HTTP_200_OK,
            details={"revoked_sessions": len(active_sessions)},
            critical=True,
        )
        return LogoutResponse(
            revoked_sessions=len(active_sessions),
            detail="All active sessions for this account have been revoked.",
        )

    def get_profile(self, *, auth_ctx: AuthContext) -> AuthenticatedUserResponse:
        """Return the authenticated clinician's non-sensitive account profile."""
        if auth_ctx.user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated clinician account not found.",
            )
        user = self.db.get(User, auth_ctx.user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive or unavailable.",
            )
        return _to_user_response(user)

    def change_password(
        self,
        *,
        auth_ctx: AuthContext,
        current_password: str,
        new_password: str,
    ) -> PasswordChangeResponse:
        """Verify current password, enforce policy on new password, re-hash, and revoke other sessions."""
        if auth_ctx.user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated clinician account not found.",
            )
        user = self.db.get(User, auth_ctx.user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive or unavailable.",
            )

        if not verify_password(current_password, user.password_hash):
            self.audit.record_event(
                action="auth.password.change.failure",
                resource_type="user",
                resource_id=user.user_id,
                outcome="failure",
                actor_user_id=user.user_id,
                actor_role=user.role,
                http_status=status.HTTP_401_UNAUTHORIZED,
                details={"reason": "incorrect_current_password"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect.",
            )

        if current_password == new_password:
            self.audit.record_event(
                action="auth.password.change.failure",
                resource_type="user",
                resource_id=user.user_id,
                outcome="failure",
                actor_user_id=user.user_id,
                actor_role=user.role,
                http_status=status.HTTP_400_BAD_REQUEST,
                details={"reason": "same_as_current"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New password must be different from the current password.",
            )

        try:
            new_hash = hash_password(new_password)
        except PasswordPolicyError as exc:
            self.audit.record_event(
                action="auth.password.change.failure",
                resource_type="user",
                resource_id=user.user_id,
                outcome="failure",
                actor_user_id=user.user_id,
                actor_role=user.role,
                http_status=status.HTTP_422_UNPROCESSABLE_CONTENT,
                details={"reason": "policy_violation"},
                critical=True,
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        now = _utc_now()
        user.password_hash = new_hash
        user.password_changed_at = now
        user.failed_login_attempts = 0
        user.locked_until = None

        other_sessions = self.db.execute(
            select(AuthSession).where(
                AuthSession.user_id == user.user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.session_id != auth_ctx.session_id,
            )
        ).scalars().all()
        for sess in other_sessions:
            sess.revoked_at = now
            sess.revocation_reason = "password_changed"

        self.db.commit()
        logger.info(
            "Password changed (user_id=%s, revoked_other_sessions=%s).",
            user.user_id,
            len(other_sessions),
        )
        self.audit.record_event(
            action="auth.password.change.success",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=user.user_id,
            actor_role=user.role,
            http_status=status.HTTP_200_OK,
            details={"revoked_other_sessions": len(other_sessions)},
            critical=True,
        )
        return PasswordChangeResponse(
            revoked_other_sessions=len(other_sessions),
            detail="Password updated successfully and other active sessions were revoked.",
        )
