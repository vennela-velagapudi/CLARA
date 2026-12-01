"""Pydantic schemas for tamper-evident security audit logs and chain verification (Phase 6E)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AuditLogItemResponse(BaseModel):
    """Safe, read-only representation of a single hash-chained audit log event."""

    id: int
    event_id: str
    occurred_at: datetime
    actor_user_id: int | None = None
    actor_role: str | None = None
    action: str
    resource_type: str
    resource_id: str | None = None
    subject_id: int | None = None
    outcome: str
    http_status: int | None = None
    request_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str
    event_hash: str


class AuditChainVerificationResponse(BaseModel):
    """Result of full SHA-256 hash-chain integrity verification across `audit_logs`."""

    valid: bool
    checked_count: int = Field(ge=0)
    latest_event_id: str | None = None
    latest_event_hash: str | None = None
    first_invalid_id: int | None = None
    first_invalid_event_id: str | None = None
    failure_reason: str | None = None
    verified_at: datetime
    chain_limitation_note: str
