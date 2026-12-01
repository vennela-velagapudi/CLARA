"""Read-only Security Audit Log query and SHA-256 hash-chain verification routes (Phase 6E).

Access control:
- Protected strictly by `require_auditor_or_admin` (HTTP 401 unauthenticated, HTTP 403 for doctors).
- Deliberately exposes ONLY read-only `GET` endpoints; zero update or delete routes exist.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.config import AppSettings, get_app_settings
from backend.core.rbac import require_auditor_or_admin
from backend.core.security import AuthContext
from backend.schemas.audit import AuditChainVerificationResponse, AuditLogItemResponse
from backend.schemas.common import PaginatedResponse
from backend.services.audit_service import AuditService

router = APIRouter(
    prefix="/security",
    tags=["Security Audit"],
    dependencies=[Depends(require_auditor_or_admin)],
)

AuditLimitParam = Annotated[int, Query(ge=1, le=100, description="Maximum audit events per page (max 100)")]
AuditOffsetParam = Annotated[int, Query(ge=0, description="Zero-based pagination offset")]


def _apply_no_store_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


@router.get(
    "/audit-logs",
    response_model=PaginatedResponse[AuditLogItemResponse],
    summary="List tamper-evident security audit log events with pagination and filters (Admin or Auditor)",
)
def list_audit_logs(
    response: Response,
    limit: AuditLimitParam = 50,
    offset: AuditOffsetParam = 0,
    actor_user_id: Annotated[int | None, Query(gt=0)] = None,
    action: str | None = Query(default=None, max_length=80),
    outcome: str | None = Query(default=None, max_length=24),
    resource_type: str | None = Query(default=None, max_length=64),
    subject_id: Annotated[int | None, Query(gt=0)] = None,
    request_id: str | None = Query(default=None, max_length=64),
    start_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 UTC start timestamp"),
    end_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 UTC end timestamp"),
    actor: AuthContext = Depends(require_auditor_or_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> PaginatedResponse[AuditLogItemResponse]:
    _apply_no_store_headers(response)
    service = AuditService(db=db, settings=settings)
    result = service.list_events(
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
    service.record_event(
        action="security.audit_logs.viewed",
        resource_type="audit_logs",
        outcome="success",
        actor_user_id=actor.user_id,
        actor_role=actor.role,
        http_status=status.HTTP_200_OK,
        details={
            "limit": limit,
            "offset": offset,
            "returned": len(result.items),
            "filtered_action": action,
            "filtered_outcome": outcome,
        },
        critical=False,
    )
    return result


@router.get(
    "/audit-logs/verify",
    response_model=AuditChainVerificationResponse,
    summary="Verify full SHA-256 hash-chain integrity across all audit_logs rows (Admin or Auditor)",
)
def verify_audit_log_chain(
    response: Response,
    actor: AuthContext = Depends(require_auditor_or_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AuditChainVerificationResponse:
    _apply_no_store_headers(response)
    service = AuditService(db=db, settings=settings)
    verification = service.verify_chain()
    service.record_event(
        action="security.audit_chain.verified",
        resource_type="audit_logs",
        outcome="success" if verification.valid else "failure",
        actor_user_id=actor.user_id,
        actor_role=actor.role,
        http_status=status.HTTP_200_OK,
        details={
            "valid": verification.valid,
            "checked_count": verification.checked_count,
            "first_invalid_id": verification.first_invalid_id,
            "failure_reason": verification.failure_reason,
        },
        critical=False,
    )
    return verification
