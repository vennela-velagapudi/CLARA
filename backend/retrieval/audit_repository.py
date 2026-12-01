"""Append-only repository for SHA-256 hash-chained `audit_logs` records (Phase 6E).

Security design:
- Exposes ONLY append (`append_event`) and read/verify operations.
- Deliberately provides NO update or delete methods.
- Uses a dedicated short-lived database session per append so security denials/failures
  are durably persisted even when the request's main transaction aborts.
- Serializes hash-chain head reads + inserts via PostgreSQL transaction advisory lock
  (`pg_advisory_xact_lock`) or an in-process lock on SQLite so concurrent requests
  always produce a strictly linear, valid hash chain.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from backend.db.models import AuditLog

GENESIS_HASH = "0" * 64
_PG_AUDIT_CHAIN_LOCK_KEY = 6142026
_SQLITE_AUDIT_CHAIN_LOCK = threading.Lock()


def utc_now() -> datetime:
    """Return current UTC timestamp with microsecond precision."""
    return datetime.now(timezone.utc)


def as_utc(dt: datetime) -> datetime:
    """Normalize naive or timezone-aware datetime to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def canonical_event_payload(
    *,
    event_id: str,
    occurred_at: datetime,
    actor_user_id: int | None,
    actor_role: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    subject_id: int | None,
    outcome: str,
    http_status: int | None,
    request_id: str | None,
    ip_address: str | None,
    user_agent: str | None,
    details: dict[str, Any],
    previous_hash: str,
) -> dict[str, Any]:
    """Build deterministic canonical dictionary covering all security-relevant fields."""
    return {
        "action": action,
        "actor_role": actor_role,
        "actor_user_id": actor_user_id,
        "details": details,
        "event_id": event_id,
        "http_status": http_status,
        "ip_address": ip_address,
        "occurred_at": as_utc(occurred_at).isoformat(timespec="microseconds"),
        "outcome": outcome,
        "previous_hash": previous_hash,
        "request_id": request_id,
        "resource_id": resource_id,
        "resource_type": resource_type,
        "subject_id": subject_id,
        "user_agent": user_agent,
    }


def compute_event_hash(
    *,
    event_id: str,
    occurred_at: datetime,
    actor_user_id: int | None,
    actor_role: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    subject_id: int | None,
    outcome: str,
    http_status: int | None,
    request_id: str | None,
    ip_address: str | None,
    user_agent: str | None,
    details: dict[str, Any],
    previous_hash: str,
) -> str:
    """Compute SHA-256 hex digest over deterministic JSON serialization of the event."""
    payload = canonical_event_payload(
        event_id=event_id,
        occurred_at=occurred_at,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        subject_id=subject_id,
        outcome=outcome,
        http_status=http_status,
        request_id=request_id,
        ip_address=ip_address,
        user_agent=user_agent,
        details=details,
        previous_hash=previous_hash,
    )
    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


class AuditRepository:
    """Append-only data access layer for `audit_logs` (zero update/delete methods)."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._bind: Engine | Connection = db.get_bind()

    @property
    def _dialect_name(self) -> str:
        return self._bind.dialect.name

    def append_event(
        self,
        *,
        action: str,
        resource_type: str,
        outcome: str,
        actor_user_id: int | None = None,
        actor_role: str | None = None,
        resource_id: str | None = None,
        subject_id: int | None = None,
        http_status: int | None = None,
        request_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        details: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
        event_id: str | None = None,
    ) -> AuditLog:
        """Append a single tamper-evident hash-chained row in a serialized transaction."""
        event_uuid = event_id or str(uuid.uuid4())
        ts = as_utc(occurred_at) if occurred_at is not None else utc_now()
        clean_details = details if details is not None else {}

        if self._dialect_name == "postgresql":
            return self._append_in_isolated_session(
                event_uuid=event_uuid,
                ts=ts,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                subject_id=subject_id,
                outcome=outcome,
                http_status=http_status,
                request_id=request_id,
                ip_address=ip_address,
                user_agent=user_agent,
                details=clean_details,
                use_pg_advisory_lock=True,
            )

        with _SQLITE_AUDIT_CHAIN_LOCK:
            return self._append_in_isolated_session(
                event_uuid=event_uuid,
                ts=ts,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                subject_id=subject_id,
                outcome=outcome,
                http_status=http_status,
                request_id=request_id,
                ip_address=ip_address,
                user_agent=user_agent,
                details=clean_details,
                use_pg_advisory_lock=False,
            )

    def _append_in_isolated_session(
        self,
        *,
        event_uuid: str,
        ts: datetime,
        actor_user_id: int | None,
        actor_role: str | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        subject_id: int | None,
        outcome: str,
        http_status: int | None,
        request_id: str | None,
        ip_address: str | None,
        user_agent: str | None,
        details: dict[str, Any],
        use_pg_advisory_lock: bool,
    ) -> AuditLog:
        with Session(bind=self._bind, expire_on_commit=False) as audit_session:
            if use_pg_advisory_lock:
                audit_session.execute(
                    text("SELECT pg_advisory_xact_lock(:lock_key)"),
                    {"lock_key": _PG_AUDIT_CHAIN_LOCK_KEY},
                )

            latest_hash = audit_session.execute(
                select(AuditLog.event_hash).order_by(AuditLog.id.desc()).limit(1)
            ).scalar_one_or_none()
            previous_hash = str(latest_hash) if latest_hash else GENESIS_HASH

            event_hash = compute_event_hash(
                event_id=event_uuid,
                occurred_at=ts,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                subject_id=subject_id,
                outcome=outcome,
                http_status=http_status,
                request_id=request_id,
                ip_address=ip_address,
                user_agent=user_agent,
                details=details,
                previous_hash=previous_hash,
            )

            row = AuditLog(
                event_id=event_uuid,
                occurred_at=ts,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                subject_id=subject_id,
                outcome=outcome,
                http_status=http_status,
                request_id=request_id,
                ip_address=ip_address,
                user_agent=user_agent,
                details=details,
                previous_hash=previous_hash,
                event_hash=event_hash,
            )
            audit_session.add(row)
            audit_session.commit()
            audit_session.refresh(row)
            return row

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
    ) -> tuple[list[AuditLog], int]:
        """Return paginated audit log events ordered newest-first alongside total count."""
        filters = []
        if actor_user_id is not None:
            filters.append(AuditLog.actor_user_id == actor_user_id)
        if action is not None and action.strip():
            filters.append(AuditLog.action == action.strip())
        if outcome is not None and outcome.strip():
            filters.append(AuditLog.outcome == outcome.strip().lower())
        if resource_type is not None and resource_type.strip():
            filters.append(AuditLog.resource_type == resource_type.strip().lower())
        if subject_id is not None:
            filters.append(AuditLog.subject_id == subject_id)
        if request_id is not None and request_id.strip():
            filters.append(AuditLog.request_id == request_id.strip())
        if start_time is not None:
            filters.append(AuditLog.occurred_at >= as_utc(start_time))
        if end_time is not None:
            filters.append(AuditLog.occurred_at <= as_utc(end_time))

        total = int(
            self.db.execute(select(func.count(AuditLog.id)).where(*filters)).scalar_one() or 0
        )
        rows = list(
            self.db.execute(
                select(AuditLog)
                .where(*filters)
                .order_by(AuditLog.id.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return rows, total

    def iter_all_ordered(self) -> list[AuditLog]:
        """Return all audit rows ordered ascending by primary key for hash-chain verification."""
        return list(
            self.db.execute(select(AuditLog).order_by(AuditLog.id.asc())).scalars().all()
        )
