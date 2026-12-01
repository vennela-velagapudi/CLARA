"""Tamper-evident security audit service with strict payload sanitization (Phase 6E).

Security guarantees:
- Strips/blocks sensitive keys (passwords, tokens, headers, cookies, prompts, answers,
  clinical notes, diagnoses, lab values, raw bodies) before persistence.
- Redacts bearer tokens / JWT-shaped substrings if inadvertently supplied in string values.
- Correlates every event with the active `X-Request-ID`, sanitized IP, and User-Agent.
- Enforces configurable fail-closed behavior (`AUDIT_FAIL_CLOSED_CRITICAL=true`) for
  critical security operations (auth, authorization denials, admin account/assignment writes).
- Provides full SHA-256 hash-chain integrity verification with exact first-invalid reporting.
"""

from __future__ import annotations

import hmac
import re
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import AuditWriteError
from backend.core.logging import get_logger
from backend.core.request_context import get_request_context, sanitize_ip_address, sanitize_user_agent
from backend.db.models import AuditLog
from backend.retrieval.audit_repository import (
    GENESIS_HASH,
    AuditRepository,
    as_utc,
    compute_event_hash,
    utc_now,
)
from backend.schemas.audit import AuditChainVerificationResponse, AuditLogItemResponse
from backend.schemas.common import PaginatedResponse, PaginationMeta

logger = get_logger("audit")

CHAIN_LIMITATION_NOTE = (
    "SHA-256 hash chaining and PostgreSQL append-only triggers detect post-hoc row "
    "modification, reordering, or deletion inside the local database. Protection against "
    "a privileged database superuser rewriting the entire table requires external WORM "
    "log shipping or off-host cryptographic hash anchoring in production deployments."
)

# Forbidden key fragments: any metadata key containing one of these tokens is dropped.
_FORBIDDEN_KEY_SUBSTRINGS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "jwt",
    "cookie",
    "authorization",
    "auth_header",
    "api_key",
    "apikey",
    "credential",
    "hash",
    "salt",
    "prompt",
    "question",
    "answer",
    "message",
    "content",
    "clinical",
    "note",
    "diagnosis",
    "medication",
    "prescription",
    "lab_value",
    "vital",
    "evidence",
    "payload",
    "body",
    "raw",
    "header",
    "sql",
    "query_text",
)

_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+\S+")
_MAX_DETAIL_KEYS = 20
_MAX_DETAIL_STR_LEN = 160
_MAX_LIST_ITEMS = 12


def _is_forbidden_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(marker in lowered for marker in _FORBIDDEN_KEY_SUBSTRINGS)


def _sanitize_scalar(value: Any) -> str | int | float | bool | None:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text_val = str(value).strip()
    if _JWT_RE.search(text_val) or _BEARER_RE.search(text_val):
        return "[REDACTED]"
    return text_val[:_MAX_DETAIL_STR_LEN]


def sanitize_audit_details(details: dict[str, Any] | None, *, _depth: int = 0) -> dict[str, Any]:
    """Strictly sanitize event metadata so zero secrets or clinical text are ever stored."""
    if not details or not isinstance(details, dict) or _depth > 2:
        return {}

    cleaned: dict[str, Any] = {}
    for raw_key, raw_val in details.items():
        if len(cleaned) >= _MAX_DETAIL_KEYS:
            break
        key = str(raw_key).strip()[:64]
        if not key or _is_forbidden_key(key):
            continue

        if isinstance(raw_val, dict):
            nested = sanitize_audit_details(raw_val, _depth=_depth + 1)
            if nested:
                cleaned[key] = nested
        elif isinstance(raw_val, (list, tuple, set)):
            items = [_sanitize_scalar(item) for item in list(raw_val)[:_MAX_LIST_ITEMS]]
            cleaned[key] = items
        else:
            cleaned[key] = _sanitize_scalar(raw_val)

    return cleaned


def _to_item_response(row: AuditLog) -> AuditLogItemResponse:
    return AuditLogItemResponse(
        id=row.id,
        event_id=row.event_id,
        occurred_at=as_utc(row.occurred_at),
        actor_user_id=row.actor_user_id,
        actor_role=row.actor_role,
        action=row.action,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        subject_id=row.subject_id,
        outcome=row.outcome,
        http_status=row.http_status,
        request_id=row.request_id,
        ip_address=row.ip_address,
        user_agent=row.user_agent,
        details=dict(row.details or {}),
        previous_hash=row.previous_hash,
        event_hash=row.event_hash,
    )


class AuditService:
    """Service coordinating tamper-evident audit persistence, querying, and chain verification."""

    def __init__(self, db: Session, settings: AppSettings | None = None) -> None:
        self.db = db
        self.settings = settings or get_app_settings()
        self.repo = AuditRepository(db)

    def record_event(
        self,
        *,
        action: str,
        resource_type: str,
        outcome: str,
        actor_user_id: int | None = None,
        actor_role: str | None = None,
        resource_id: str | int | None = None,
        subject_id: int | None = None,
        http_status: int | None = None,
        request_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        details: dict[str, Any] | None = None,
        critical: bool = False,
    ) -> AuditLog | None:
        """Persist a sanitized, hash-chained audit event.

        When `critical=True` and `settings.audit_fail_closed_critical=True`, persistence
        failure raises `AuditWriteError` (HTTP 503) so critical security operations do not
        silently proceed without an audit record.
        """
        req_ctx = get_request_context()
        effective_request_id = (request_id or req_ctx.request_id or None)
        if effective_request_id:
            effective_request_id = effective_request_id[:64]

        effective_ip = sanitize_ip_address(ip_address or req_ctx.ip_address)
        effective_ua = sanitize_user_agent(user_agent or req_ctx.user_agent)
        clean_resource_id = str(resource_id)[:128] if resource_id is not None else None
        clean_details = sanitize_audit_details(details)
        clean_action = action.strip()[:80]
        clean_resource_type = resource_type.strip().lower()[:64]
        clean_outcome = outcome.strip().lower()[:24]
        clean_role = actor_role.strip().lower()[:32] if actor_role else None

        try:
            return self.repo.append_event(
                action=clean_action,
                resource_type=clean_resource_type,
                outcome=clean_outcome,
                actor_user_id=actor_user_id,
                actor_role=clean_role,
                resource_id=clean_resource_id,
                subject_id=subject_id,
                http_status=http_status,
                request_id=effective_request_id,
                ip_address=effective_ip,
                user_agent=effective_ua,
                details=clean_details,
            )
        except Exception as exc:
            logger.error(
                "Audit log persistence failed (action=%s, critical=%s, error=%s).",
                clean_action,
                critical,
                type(exc).__name__,
            )
            if critical and self.settings.audit_fail_closed_critical:
                raise AuditWriteError() from exc
            return None

    def list_events(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        actor_user_id: int | None = None,
        action: str | None = None,
        outcome: str | None = None,
        resource_type: str | None = None,
        subject_id: int | None = None,
        request_id: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> PaginatedResponse[AuditLogItemResponse]:
        """Return paginated, filtered audit events (newest first)."""
        rows, total = self.repo.list_events(
            limit=limit,
            offset=offset,
            actor_user_id=actor_user_id,
            action=action,
            outcome=outcome,
            resource_type=resource_type,
            subject_id=subject_id,
            request_id=request_id,
            start_time=start_time,
            end_time=end_time,
        )
        items = [_to_item_response(row) for row in rows]
        return PaginatedResponse[AuditLogItemResponse](
            items=items,
            pagination=PaginationMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < total,
            ),
        )

    def verify_chain(self) -> AuditChainVerificationResponse:
        """Verify the entire `audit_logs` SHA-256 hash chain from genesis to latest row."""
        rows = self.repo.iter_all_ordered()
        verified_at = utc_now()
        expected_prev = GENESIS_HASH
        latest_event_id: str | None = None
        latest_event_hash: str | None = None

        for idx, row in enumerate(rows):
            if not hmac.compare_digest(str(row.previous_hash or ""), expected_prev):
                return AuditChainVerificationResponse(
                    valid=False,
                    checked_count=idx + 1,
                    latest_event_id=latest_event_id,
                    latest_event_hash=latest_event_hash,
                    first_invalid_id=row.id,
                    first_invalid_event_id=row.event_id,
                    failure_reason="previous_hash_mismatch",
                    verified_at=verified_at,
                    chain_limitation_note=CHAIN_LIMITATION_NOTE,
                )

            recomputed = compute_event_hash(
                event_id=row.event_id,
                occurred_at=as_utc(row.occurred_at),
                actor_user_id=row.actor_user_id,
                actor_role=row.actor_role,
                action=row.action,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                subject_id=row.subject_id,
                outcome=row.outcome,
                http_status=row.http_status,
                request_id=row.request_id,
                ip_address=row.ip_address,
                user_agent=row.user_agent,
                details=dict(row.details or {}),
                previous_hash=row.previous_hash,
            )
            if not hmac.compare_digest(str(row.event_hash or ""), recomputed):
                return AuditChainVerificationResponse(
                    valid=False,
                    checked_count=idx + 1,
                    latest_event_id=latest_event_id,
                    latest_event_hash=latest_event_hash,
                    first_invalid_id=row.id,
                    first_invalid_event_id=row.event_id,
                    failure_reason="event_hash_mismatch",
                    verified_at=verified_at,
                    chain_limitation_note=CHAIN_LIMITATION_NOTE,
                )

            expected_prev = row.event_hash
            latest_event_id = row.event_id
            latest_event_hash = row.event_hash

        return AuditChainVerificationResponse(
            valid=True,
            checked_count=len(rows),
            latest_event_id=latest_event_id,
            latest_event_hash=latest_event_hash,
            first_invalid_id=None,
            first_invalid_event_id=None,
            failure_reason=None,
            verified_at=verified_at,
            chain_limitation_note=CHAIN_LIMITATION_NOTE,
        )
