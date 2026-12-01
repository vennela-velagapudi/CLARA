"""Administrator account management (`/api/v1/admin/*`) and read-only security metadata routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.config import AppSettings, get_app_settings
from backend.core.rate_limit import rate_limit_admin_write
from backend.core.rbac import require_admin, require_auditor_or_admin
from backend.core.security import AuthContext
from backend.schemas.admin import (
    AdminAssignmentActionResponse,
    AdminCreateAssignmentRequest,
    AdminCreateUserRequest,
    AdminRevokeSessionsResponse,
    AdminUpdateUserRequest,
    AdminUserActionResponse,
    AdminUserResponse,
    DoctorPatientAssignmentResponse,
    RoleLiteral,
    SecurityAccountOverviewResponse,
)
from backend.schemas.common import PaginatedResponse
from backend.services.admin_service import AdminAccountService
from backend.services.audit_service import AuditService

router = APIRouter(
    prefix="/admin",
    tags=["Administration"],
    dependencies=[Depends(require_admin)],
)

security_router = APIRouter(
    prefix="/security",
    tags=["Security Metadata"],
    dependencies=[Depends(require_auditor_or_admin)],
)

UserIdParam = Annotated[int, Path(gt=0, description="Target clinician user_id")]
AssignmentIdParam = Annotated[int, Path(gt=0, description="Target assignment_id")]
AdminLimitParam = Annotated[int, Query(ge=1, le=100, description="Maximum accounts per page (max 100)")]
AdminOffsetParam = Annotated[int, Query(ge=0, description="Zero-based pagination offset")]


def _apply_no_store_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


@router.post(
    "/users",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Create a new clinician account (Admin only)",
)
def create_clinician_account(
    payload: AdminCreateUserRequest,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminUserResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).create_user(
        payload=payload,
        actor=actor,
    )


@router.get(
    "/users",
    response_model=PaginatedResponse[AdminUserResponse],
    summary="List clinician accounts with pagination and optional filters (Admin only)",
)
def list_clinician_accounts(
    response: Response,
    limit: AdminLimitParam = 20,
    offset: AdminOffsetParam = 0,
    role: RoleLiteral | None = Query(default=None, description="Filter by role (doctor, admin, auditor)"),
    is_active: bool | None = Query(default=None, description="Filter by active status"),
    department: str | None = Query(default=None, max_length=120, description="Filter by department substring"),
    search: str | None = Query(default=None, max_length=160, description="Search email or full name"),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> PaginatedResponse[AdminUserResponse]:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).list_users(
        limit=limit,
        offset=offset,
        role=role,
        is_active=is_active,
        department=department,
        search=search,
    )


@router.get(
    "/users/{user_id}",
    response_model=AdminUserResponse,
    summary="Retrieve safe account details for a single clinician (Admin only)",
)
def get_clinician_account(
    user_id: UserIdParam,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminUserResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).get_user(user_id=user_id)


@router.patch(
    "/users/{user_id}",
    response_model=AdminUserResponse,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Update permitted profile fields or role for a clinician account (Admin only)",
)
def update_clinician_account(
    user_id: UserIdParam,
    payload: AdminUpdateUserRequest,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminUserResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).update_user(
        user_id=user_id,
        payload=payload,
        actor=actor,
    )


@router.post(
    "/users/{user_id}/activate",
    response_model=AdminUserActionResponse,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Activate a clinician account and clear lockout state (Admin only)",
)
def activate_clinician_account(
    user_id: UserIdParam,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminUserActionResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).activate_user(
        user_id=user_id,
        actor=actor,
    )


@router.post(
    "/users/{user_id}/deactivate",
    response_model=AdminUserActionResponse,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Deactivate a clinician account and revoke all active sessions immediately (Admin only)",
)
def deactivate_clinician_account(
    user_id: UserIdParam,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminUserActionResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).deactivate_user(
        user_id=user_id,
        actor=actor,
    )


@router.post(
    "/users/{user_id}/revoke-sessions",
    response_model=AdminRevokeSessionsResponse,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Revoke all active sessions for a clinician account immediately (Admin only)",
)
def revoke_clinician_sessions(
    user_id: UserIdParam,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminRevokeSessionsResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).revoke_sessions(
        user_id=user_id,
        actor=actor,
    )


@router.get(
    "/overview",
    response_model=SecurityAccountOverviewResponse,
    summary="Return safe aggregate account statistics without clinical patient data (Admin only)",
)
def get_admin_overview(
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> SecurityAccountOverviewResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).get_overview()


@router.post(
    "/assignments",
    response_model=DoctorPatientAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Assign a patient to an active doctor or auditor account (Admin only)",
)
def create_patient_assignment(
    payload: AdminCreateAssignmentRequest,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> DoctorPatientAssignmentResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).create_assignment(
        payload=payload,
        actor=actor,
    )


@router.get(
    "/assignments",
    response_model=PaginatedResponse[DoctorPatientAssignmentResponse],
    summary="List clinician-to-patient assignments with pagination and filters (Admin only)",
)
def list_patient_assignments(
    response: Response,
    limit: AdminLimitParam = 20,
    offset: AdminOffsetParam = 0,
    doctor_user_id: Annotated[int | None, Query(gt=0)] = None,
    subject_id: Annotated[int | None, Query(gt=0)] = None,
    is_active: bool | None = Query(default=None, description="Filter by active/revoked status"),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> PaginatedResponse[DoctorPatientAssignmentResponse]:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).list_assignments(
        limit=limit,
        offset=offset,
        doctor_user_id=doctor_user_id,
        subject_id=subject_id,
        is_active=is_active,
    )


@router.get(
    "/users/{user_id}/assignments",
    response_model=PaginatedResponse[DoctorPatientAssignmentResponse],
    summary="List patient assignments for a specific clinician (Admin only)",
)
def list_clinician_assignments(
    user_id: UserIdParam,
    response: Response,
    limit: AdminLimitParam = 50,
    offset: AdminOffsetParam = 0,
    is_active: bool | None = Query(default=None, description="Filter by active/revoked status"),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> PaginatedResponse[DoctorPatientAssignmentResponse]:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).list_user_assignments(
        user_id=user_id,
        limit=limit,
        offset=offset,
        is_active=is_active,
    )


@router.delete(
    "/assignments/{assignment_id}",
    response_model=AdminAssignmentActionResponse,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Revoke a clinician-to-patient assignment while preserving history (Admin only)",
)
def revoke_patient_assignment(
    assignment_id: AssignmentIdParam,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminAssignmentActionResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).revoke_assignment(
        assignment_id=assignment_id,
        actor=actor,
    )


@router.post(
    "/assignments/{assignment_id}/restore",
    response_model=AdminAssignmentActionResponse,
    dependencies=[Depends(rate_limit_admin_write)],
    summary="Restore a previously revoked patient assignment if valid and non-conflicting (Admin only)",
)
def restore_patient_assignment(
    assignment_id: AssignmentIdParam,
    response: Response,
    actor: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AdminAssignmentActionResponse:
    _apply_no_store_headers(response)
    return AdminAccountService(db=db, settings=settings).restore_assignment(
        assignment_id=assignment_id,
        actor=actor,
    )


@security_router.get(
    "/overview",
    response_model=SecurityAccountOverviewResponse,
    summary="Read-only aggregate account and security posture metadata (Admin or Auditor)",
)
def get_security_overview(
    response: Response,
    actor: AuthContext = Depends(require_auditor_or_admin),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> SecurityAccountOverviewResponse:
    _apply_no_store_headers(response)
    overview = AdminAccountService(db=db, settings=settings).get_overview()
    AuditService(db=db, settings=settings).record_event(
        action="security.overview.viewed",
        resource_type="security_overview",
        outcome="success",
        actor_user_id=actor.user_id,
        actor_role=actor.role,
        http_status=status.HTTP_200_OK,
        critical=False,
    )
    return overview
