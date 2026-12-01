"""Cryptographic primitives for Phase 6A clinician authentication.

Provides:
- Argon2id password hashing and constant-time verification via `pwdlib[argon2]`
- Strong password policy validation
- Cryptographically random opaque refresh-token generation and SHA-256 hashing
- Short-lived JWT access-token minting and strict signature/claim validation via PyJWT
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from backend.core.config import AppSettings

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_PASSWORD_HASHER = PasswordHash((Argon2Hasher(),))
# Precomputed valid Argon2id hash used to equalize verification timing on unknown accounts
_DUMMY_PASSWORD_HASH: str = _PASSWORD_HASHER.hash("CLARA-Dummy-Timing-Guard!9#xQ2")

_UPPER_RE = re.compile(r"[A-Z]")
_LOWER_RE = re.compile(r"[a-z]")
_DIGIT_RE = re.compile(r"[0-9]")
_SPECIAL_RE = re.compile(r"[^A-Za-z0-9\s]")


class PasswordPolicyError(ValueError):
    """Raised when a proposed password fails CLARA password-strength requirements."""


class AccessTokenError(ValueError):
    """Raised when a JWT access token fails cryptographic or claim validation."""


@dataclass(frozen=True)
class DecodedAccessToken:
    """Validated claims extracted from a CLARA JWT access token."""

    user_id: int
    session_id: str
    role: str
    token_id: str
    issued_at: datetime
    expires_at: datetime


def validate_password_strength(password: str) -> None:
    """Enforce strong clinician password policy without logging password content."""
    if not isinstance(password, str):
        raise PasswordPolicyError("Password must be a string.")

    violations: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        violations.append(f"at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        violations.append(f"at most {MAX_PASSWORD_LENGTH} characters")
    if password != password.strip():
        violations.append("no leading or trailing whitespace")
    if not _UPPER_RE.search(password):
        violations.append("at least one uppercase letter")
    if not _LOWER_RE.search(password):
        violations.append("at least one lowercase letter")
    if not _DIGIT_RE.search(password):
        violations.append("at least one digit")
    if not _SPECIAL_RE.search(password):
        violations.append("at least one special character")

    if violations:
        raise PasswordPolicyError(
            "Password does not meet security requirements: must include "
            + ", ".join(violations)
            + "."
        )


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id (PHC format)."""
    validate_password_strength(password)
    return _PASSWORD_HASHER.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    if not plain_password or not password_hash or len(plain_password) > MAX_PASSWORD_LENGTH:
        return False
    try:
        return bool(_PASSWORD_HASHER.verify(plain_password, password_hash))
    except Exception:
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Execute a constant-cost Argon2id verify to mitigate email-enumeration timing leaks."""
    verify_password(plain_password or "invalid", _DUMMY_PASSWORD_HASH)


def generate_refresh_token() -> str:
    """Generate a high-entropy opaque refresh token (384 bits)."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(refresh_token: str) -> str:
    """Return the deterministic SHA-256 hex digest of an opaque refresh token."""
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: int,
    session_id: str,
    role: str,
    settings: AppSettings,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Mint a short-lived signed JWT access token strictly bound to an auth session."""
    if not settings.has_valid_jwt_secret:
        raise RuntimeError("JWT_SECRET_KEY is missing or weak; cannot mint access tokens.")

    issued_at = now or datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": str(user_id),
        "sid": session_id,
        "role": role,
        "type": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(issued_at.timestamp()),
        "nbf": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    encoded = jwt.encode(
        payload,
        settings.jwt_secret_key.strip(),
        algorithm=settings.jwt_algorithm,
    )
    return encoded, expires_at


def decode_access_token(
    token: str,
    *,
    settings: AppSettings,
) -> DecodedAccessToken:
    """Verify JWT signature, pinned algorithm, issuer, audience, expiry, and `type='access'`."""
    if not settings.has_valid_jwt_secret:
        raise AccessTokenError("JWT authentication is not configured.")

    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AccessTokenError("Malformed authentication token.") from exc

    alg = header.get("alg")
    if alg != settings.jwt_algorithm:
        raise AccessTokenError("Invalid authentication token algorithm.")

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.strip(),
            algorithms=[settings.jwt_algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={
                "require": ["exp", "iat", "nbf", "iss", "aud", "sub", "sid", "role", "jti", "type"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_nbf": True,
                "verify_iat": True,
                "verify_aud": True,
                "verify_iss": True,
            },
        )
    except InvalidTokenError as exc:
        raise AccessTokenError("Invalid or expired authentication token.") from exc

    if payload.get("type") != "access":
        raise AccessTokenError("Invalid token type; access token required.")

    raw_sub = payload.get("sub")
    raw_sid = payload.get("sid")
    raw_role = payload.get("role")
    raw_jti = payload.get("jti")
    if not isinstance(raw_sub, str) or not raw_sub.isdigit():
        raise AccessTokenError("Invalid token subject claim.")
    if not isinstance(raw_sid, str) or not raw_sid.strip():
        raise AccessTokenError("Invalid token session claim.")
    if not isinstance(raw_role, str) or not raw_role.strip():
        raise AccessTokenError("Invalid token role claim.")
    if not isinstance(raw_jti, str) or not raw_jti.strip():
        raise AccessTokenError("Invalid token identifier claim.")

    return DecodedAccessToken(
        user_id=int(raw_sub),
        session_id=raw_sid,
        role=raw_role,
        token_id=raw_jti,
        issued_at=datetime.fromtimestamp(int(payload["iat"]), tz=timezone.utc),
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc),
    )
