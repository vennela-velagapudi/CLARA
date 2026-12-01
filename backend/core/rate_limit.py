"""Shared PostgreSQL-backed fixed-window rate limiter (Phase 6E).

Why PostgreSQL instead of in-memory dicts or an unconfigured Redis service:
- Works identically across multiple FastAPI/Uvicorn worker processes sharing CLARA's
  PostgreSQL 16 database (`rate_limit_buckets`), with zero in-memory drift.
- Uses an atomic PostgreSQL `INSERT ... ON CONFLICT DO UPDATE ... RETURNING` upsert
  for race-free concurrency under load, and a thread-locked fallback for SQLite unit tests.
- Supports identity-aware keys (`user:<id>` for authenticated clinicians; hashed account
  + higher-ceiling IP burst for unauthenticated login) so shared hospital NAT IPs are
  not trivially locked out by one misbehaving client.
- Enforces configurable fail-closed behavior (`RATE_LIMIT_FAIL_CLOSED=true`) if the
  shared store becomes unavailable.
"""

from __future__ import annotations

import hashlib
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import RateLimitExceededError, RateLimitStoreError
from backend.core.logging import get_logger
from backend.core.rbac import (
    require_admin,
    require_authenticated_user,
    require_patient_access,
    require_patient_chat_access,
    require_patient_generation_access,
)
from backend.core.request_context import record_rate_limit_headers, sanitize_ip_address
from backend.core.security import AuthContext
from backend.db.models import RateLimitBucket
from backend.services.audit_service import AuditService

logger = get_logger("rate_limit")

_SQLITE_RATE_LIMIT_LOCK = threading.Lock()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def hash_identity(value: str) -> str:
    """One-way truncated SHA-256 digest so emails/tokens never appear raw in bucket keys."""
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:24]


def extract_client_ip(request: Request) -> str:
    """Return sanitized direct client IP address (does not blindly trust X-Forwarded-For)."""
    raw_ip = request.client.host if request.client else None
    return sanitize_ip_address(raw_ip) or "unknown"


@dataclass(frozen=True)
class RateLimitDecision:
    """Outcome of a single fixed-window rate-limit check."""

    allowed: bool
    limit: int
    remaining: int
    reset_epoch: int
    retry_after_seconds: int
    current_count: int


def apply_rate_limit_headers(response: Response, decision: RateLimitDecision) -> None:
    """Attach standard rate-limit telemetry headers to an allowed HTTP response."""
    rl_headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset": str(decision.reset_epoch),
    }
    for k, v in rl_headers.items():
        response.headers[k] = v
    record_rate_limit_headers(rl_headers)


class SharedRateLimiter:
    """Multi-worker rate limiter backed by the shared `rate_limit_buckets` SQL table."""

    def __init__(
        self,
        db: Session,
        settings: AppSettings,
        *,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self._bind: Engine | Connection = db.get_bind()
        self._now_fn = now_fn or _utc_now

    @property
    def _dialect_name(self) -> str:
        return self._bind.dialect.name

    def check_and_consume(
        self,
        *,
        bucket_key: str,
        limit: int,
        window_seconds: int,
        scope_label: str,
        actor_user_id: int | None = None,
        actor_role: str | None = None,
        subject_id: int | None = None,
    ) -> RateLimitDecision:
        """Atomically increment the shared window counter and enforce `limit`."""
        now = _as_utc(self._now_fn())
        if not self.settings.rate_limit_enabled:
            reset_epoch = int((now + timedelta(seconds=window_seconds)).timestamp())
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_epoch=reset_epoch,
                retry_after_seconds=0,
                current_count=0,
            )

        clean_key = bucket_key[:160]
        try:
            window_start, count = self._increment_bucket(
                bucket_key=clean_key,
                window_seconds=window_seconds,
                now=now,
            )
        except Exception as exc:
            logger.error(
                "Shared rate-limit store error (scope=%s, fail_closed=%s, error=%s).",
                scope_label,
                self.settings.rate_limit_fail_closed,
                type(exc).__name__,
            )
            if self.settings.rate_limit_fail_closed:
                raise RateLimitStoreError() from exc
            reset_epoch = int((now + timedelta(seconds=window_seconds)).timestamp())
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_epoch=reset_epoch,
                retry_after_seconds=0,
                current_count=0,
            )

        window_end = _as_utc(window_start) + timedelta(seconds=window_seconds)
        reset_epoch = int(window_end.timestamp())
        remaining_seconds = max(1, int(math.ceil((window_end - now).total_seconds())))
        remaining_quota = max(0, limit - count)

        if count > limit:
            AuditService(db=self.db, settings=self.settings).record_event(
                action="security.rate_limit.exceeded",
                resource_type="rate_limit",
                resource_id=scope_label,
                subject_id=subject_id,
                outcome="denied",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                http_status=429,
                details={
                    "scope": scope_label,
                    "limit": limit,
                    "window_seconds": window_seconds,
                    "retry_after_seconds": remaining_seconds,
                },
                critical=False,
            )
            raise RateLimitExceededError(
                detail=f"Rate limit exceeded for {scope_label}. Please retry in {remaining_seconds} seconds.",
                retry_after_seconds=remaining_seconds,
                limit=limit,
                remaining=0,
                reset_epoch=reset_epoch,
            )

        return RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=remaining_quota,
            reset_epoch=reset_epoch,
            retry_after_seconds=0,
            current_count=count,
        )

    def _increment_bucket(
        self,
        *,
        bucket_key: str,
        window_seconds: int,
        now: datetime,
    ) -> tuple[datetime, int]:
        if self._dialect_name == "postgresql":
            return self._increment_postgresql(
                bucket_key=bucket_key,
                window_seconds=window_seconds,
                now=now,
            )
        return self._increment_sqlite(
            bucket_key=bucket_key,
            window_seconds=window_seconds,
            now=now,
        )

    def _increment_postgresql(
        self,
        *,
        bucket_key: str,
        window_seconds: int,
        now: datetime,
    ) -> tuple[datetime, int]:
        upsert_sql = text(
            """
            INSERT INTO rate_limit_buckets (
                bucket_key, window_start, window_seconds, request_count, updated_at
            )
            VALUES (:bucket_key, :now, :window_seconds, 1, :now)
            ON CONFLICT (bucket_key) DO UPDATE SET
                window_start = CASE
                    WHEN rate_limit_buckets.window_start
                         + make_interval(secs => :window_seconds) <= :now
                    THEN :now
                    ELSE rate_limit_buckets.window_start
                END,
                window_seconds = :window_seconds,
                request_count = CASE
                    WHEN rate_limit_buckets.window_start
                         + make_interval(secs => :window_seconds) <= :now
                    THEN 1
                    ELSE rate_limit_buckets.request_count + 1
                END,
                updated_at = :now
            RETURNING window_start, request_count
            """
        )
        with Session(bind=self._bind) as rl_session:
            row = rl_session.execute(
                upsert_sql,
                {
                    "bucket_key": bucket_key,
                    "now": now,
                    "window_seconds": int(window_seconds),
                },
            ).one()
            rl_session.commit()
            return _as_utc(row[0]), int(row[1])

    def _increment_sqlite(
        self,
        *,
        bucket_key: str,
        window_seconds: int,
        now: datetime,
    ) -> tuple[datetime, int]:
        with _SQLITE_RATE_LIMIT_LOCK:
            with Session(bind=self._bind) as rl_session:
                bucket = rl_session.get(RateLimitBucket, bucket_key)
                if bucket is None:
                    bucket = RateLimitBucket(
                        bucket_key=bucket_key,
                        window_start=now,
                        window_seconds=window_seconds,
                        request_count=1,
                        updated_at=now,
                    )
                    rl_session.add(bucket)
                    rl_session.commit()
                    return now, 1

                existing_start = _as_utc(bucket.window_start)
                if existing_start + timedelta(seconds=window_seconds) <= now:
                    bucket.window_start = now
                    bucket.window_seconds = window_seconds
                    bucket.request_count = 1
                    bucket.updated_at = now
                    rl_session.commit()
                    return now, 1

                bucket.request_count = int(bucket.request_count or 0) + 1
                bucket.window_seconds = window_seconds
                bucket.updated_at = now
                count = bucket.request_count
                rl_session.commit()
                return existing_start, count


def _principal_bucket_suffix(request: Request, auth_ctx: AuthContext) -> str:
    if auth_ctx.user_id is not None:
        return f"user:{auth_ctx.user_id}"
    return f"ip:{extract_client_ip(request)}"


def enforce_login_rate_limits(
    *,
    request: Request,
    response: Response,
    email: str,
    db: Session,
    settings: AppSettings,
) -> None:
    """Enforce both per-account (hashed email) and higher-ceiling per-IP login rate limits."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    ip = extract_client_ip(request)
    ip_decision = limiter.check_and_consume(
        bucket_key=f"login:ip:{ip}",
        limit=settings.rate_limit_login_ip_per_minute,
        window_seconds=60,
        scope_label="auth_login_ip",
    )
    acct_decision = limiter.check_and_consume(
        bucket_key=f"login:acct:{hash_identity(email)}",
        limit=settings.rate_limit_login_per_minute,
        window_seconds=60,
        scope_label="auth_login_account",
    )
    tighter = acct_decision if acct_decision.remaining <= ip_decision.remaining else ip_decision
    apply_rate_limit_headers(response, tighter)


def rate_limit_refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit refresh-token rotation requests per client IP."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    ip = extract_client_ip(request)
    decision = limiter.check_and_consume(
        bucket_key=f"refresh:ip:{ip}",
        limit=settings.rate_limit_refresh_per_minute,
        window_seconds=60,
        scope_label="auth_refresh",
    )
    apply_rate_limit_headers(response, decision)


def rate_limit_register(
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit public doctor self-registration attempts per client IP."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    ip = extract_client_ip(request)
    decision = limiter.check_and_consume(
        bucket_key=f"register:ip:{ip}",
        limit=settings.rate_limit_register_per_hour,
        window_seconds=3600,
        scope_label="auth_register",
    )
    apply_rate_limit_headers(response, decision)


def rate_limit_password_change(
    request: Request,
    response: Response,
    auth_ctx: AuthContext = Depends(require_authenticated_user),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit authenticated password change attempts per clinician user."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    decision = limiter.check_and_consume(
        bucket_key=f"pwchange:{_principal_bucket_suffix(request, auth_ctx)}",
        limit=settings.rate_limit_password_change_per_hour,
        window_seconds=3600,
        scope_label="auth_password_change",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
    )
    apply_rate_limit_headers(response, decision)


def rate_limit_admin_write(
    request: Request,
    response: Response,
    auth_ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit administrative mutations per admin user."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    decision = limiter.check_and_consume(
        bucket_key=f"admin_write:{_principal_bucket_suffix(request, auth_ctx)}",
        limit=settings.rate_limit_admin_write_per_minute,
        window_seconds=60,
        scope_label="admin_write",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
    )
    apply_rate_limit_headers(response, decision)


def rate_limit_clinical_ai(
    subject_id: int,
    request: Request,
    response: Response,
    auth_ctx: AuthContext = Depends(require_patient_generation_access),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit LLM-backed summary and Q&A endpoints per clinician identity."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    decision = limiter.check_and_consume(
        bucket_key=f"clinical_ai:{_principal_bucket_suffix(request, auth_ctx)}",
        limit=settings.rate_limit_clinical_ai_per_minute,
        window_seconds=60,
        scope_label="clinical_ai",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        subject_id=subject_id,
    )
    apply_rate_limit_headers(response, decision)


def rate_limit_clinical_chat(
    subject_id: int,
    request: Request,
    response: Response,
    auth_ctx: AuthContext = Depends(require_patient_chat_access),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit patient chatbot message generation per clinician identity."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    decision = limiter.check_and_consume(
        bucket_key=f"clinical_ai:{_principal_bucket_suffix(request, auth_ctx)}",
        limit=settings.rate_limit_clinical_ai_per_minute,
        window_seconds=60,
        scope_label="clinical_chat",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        subject_id=subject_id,
    )
    apply_rate_limit_headers(response, decision)


def rate_limit_retrieval(
    subject_id: int,
    request: Request,
    response: Response,
    auth_ctx: AuthContext = Depends(require_patient_access),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> None:
    """Rate limit hybrid SQL + pgvector retrieval calls per clinician identity."""
    limiter = SharedRateLimiter(db=db, settings=settings)
    decision = limiter.check_and_consume(
        bucket_key=f"retrieval:{_principal_bucket_suffix(request, auth_ctx)}",
        limit=settings.rate_limit_retrieval_per_minute,
        window_seconds=60,
        scope_label="clinical_retrieval",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        subject_id=subject_id,
    )
    apply_rate_limit_headers(response, decision)
