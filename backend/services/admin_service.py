"""Administrator clinician account management and security overview service (Phase 6B).

Safeguards enforced:
- Reuses Phase 6A Argon2id password hashing and strength validation (`hash_password`).
- Parameterized SQLAlchemy 2.0 queries throughout (zero string-interpolated SQL).
- Prevents duplicate emails (`409 Conflict`).
- Prevents an administrator from deactivating or demoting their own account (`400 Bad Request`).
- Prevents deactivating or demoting the last active administrator (`409 Conflict`).
- Immediately revokes all active sessions when an account is deactivated or revoked.
- Never returns password hashes, JWTs, refresh tokens, or clinical patient data.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.core.auth_crypto import PasswordPolicyError, hash_password
from backend.core.config import AppSettings
from backend.core.logging import get_logger
from backend.core.rbac import Role, VALID_ROLES
from backend.core.security import AuthContext
from backend.db.models import AuthSession, DoctorPatientAssignment, Patient, User
from backend.schemas.admin import (
    AdminAssignmentActionResponse,
    AdminCreateAssignmentRequest,
    AdminCreateUserRequest,
    AdminRevokeSessionsResponse,
    AdminUpdateUserRequest,
    AdminUserActionResponse,
    AdminUserResponse,
    DoctorPatientAssignmentResponse,
    SecurityAccountOverviewResponse,
)
from backend.schemas.common import PaginatedResponse, PaginationMeta
from backend.services.assignment_provisioning import assign_all_demo_patients_to_doctor
from backend.services.audit_service import AuditService

logger = get_logger("admin")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AdminAccountService:
    """Transactional service for clinician account administration and aggregate security metrics."""

    def __init__(self, db: Session, settings: AppSettings) -> None:
        self.db = db
        self.settings = settings
        self.audit = AuditService(db=db, settings=settings)

    def _active_session_counts(self, user_ids: list[int], now: datetime) -> dict[int, int]:
        if not user_ids:
            return {}
        rows = self.db.execute(
            select(AuthSession.user_id, func.count(AuthSession.session_id))
            .where(
                AuthSession.user_id.in_(user_ids),
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
            .group_by(AuthSession.user_id)
        ).all()
        return {int(uid): int(cnt) for uid, cnt in rows}

    def _to_admin_user_response(
        self,
        user: User,
        *,
        active_sessions: int,
        now: datetime,
    ) -> AdminUserResponse:
        locked_until = _as_utc(user.locked_until)
        is_locked = bool(locked_until is not None and locked_until > now)
        return AdminUserResponse(
            user_id=user.user_id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            department=user.department,
            is_active=user.is_active,
            failed_login_attempts=int(user.failed_login_attempts or 0),
            is_locked=is_locked,
            locked_until=locked_until,
            last_login_at=_as_utc(user.last_login_at),
            password_changed_at=_as_utc(user.password_changed_at),
            created_at=_as_utc(user.created_at) or now,
            updated_at=_as_utc(user.updated_at) or now,
            active_sessions=active_sessions,
        )

    def _count_active_admins(self) -> int:
        count = self.db.execute(
            select(func.count(User.user_id)).where(
                User.role == Role.ADMIN.value,
                User.is_active.is_(True),
            )
        ).scalar_one()
        return int(count or 0)

    def _get_user_or_404(self, user_id: int) -> User:
        user = self.db.get(User, user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User account not found.",
            )
        return user

    def _revoke_user_sessions(
        self,
        *,
        user_id: int,
        reason: str,
        now: datetime,
    ) -> int:
        active_sessions = self.db.execute(
            select(AuthSession).where(
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
            )
        ).scalars().all()
        for sess in active_sessions:
            sess.revoked_at = now
            sess.revocation_reason = reason
        return len(active_sessions)

    def create_user(
        self,
        *,
        payload: AdminCreateUserRequest,
        actor: AuthContext,
    ) -> AdminUserResponse:
        normalized_email = str(payload.email).strip().lower()
        full_name = payload.full_name.strip()
        if not full_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Full name must not be empty.",
            )

        role = payload.role.strip().lower()
        if role not in VALID_ROLES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid role '{role}'.",
            )

        existing = self.db.execute(
            select(User.user_id).where(User.email == normalized_email)
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email address already exists.",
            )

        try:
            password_hash = hash_password(payload.password)
        except PasswordPolicyError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        department = payload.department.strip() if payload.department else None
        department = department or None

        user = User(
            email=normalized_email,
            full_name=full_name,
            password_hash=password_hash,
            role=role,
            department=department,
            is_active=payload.is_active,
        )
        self.db.add(user)
        self.db.flush()
        now = _utc_now()
        assigned_demo_patients = 0
        if role == Role.DOCTOR.value and self.settings.auto_assign_demo_patients_on_signup:
            assigned_demo_patients = assign_all_demo_patients_to_doctor(
                self.db,
                doctor_user_id=user.user_id,
                assigned_by_user_id=actor.user_id,
                now=now,
            )
        self.db.commit()
        self.db.refresh(user)

        logger.info(
            "Admin created account (actor_user_id=%s, target_user_id=%s, role=%s, is_active=%s, auto_assigned=%s).",
            actor.user_id,
            user.user_id,
            user.role,
            user.is_active,
            assigned_demo_patients,
        )
        self.audit.record_event(
            action="admin.user.created",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_201_CREATED,
            details={"target_role": user.role, "is_active": user.is_active},
            critical=True,
        )
        return self._to_admin_user_response(user, active_sessions=0, now=now)

    def list_users(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        role: str | None = None,
        is_active: bool | None = None,
        department: str | None = None,
        search: str | None = None,
    ) -> PaginatedResponse[AdminUserResponse]:
        stmt = select(User)
        count_stmt = select(func.count(User.user_id))

        if role is not None:
            normalized_role = role.strip().lower()
            if normalized_role not in VALID_ROLES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Invalid role filter '{role}'.",
                )
            stmt = stmt.where(User.role == normalized_role)
            count_stmt = count_stmt.where(User.role == normalized_role)

        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
            count_stmt = count_stmt.where(User.is_active.is_(is_active))

        if department is not None and department.strip():
            pattern = f"%{_escape_like(department.strip())}%"
            stmt = stmt.where(User.department.ilike(pattern, escape="\\"))
            count_stmt = count_stmt.where(User.department.ilike(pattern, escape="\\"))

        if search is not None and search.strip():
            pattern = f"%{_escape_like(search.strip())}%"
            search_clause = or_(
                User.email.ilike(pattern, escape="\\"),
                User.full_name.ilike(pattern, escape="\\"),
            )
            stmt = stmt.where(search_clause)
            count_stmt = count_stmt.where(search_clause)

        total = int(self.db.execute(count_stmt).scalar_one() or 0)
        users = (
            self.db.execute(
                stmt.order_by(User.user_id.asc()).offset(offset).limit(limit)
            )
            .scalars()
            .all()
        )

        now = _utc_now()
        session_counts = self._active_session_counts([u.user_id for u in users], now)
        items = [
            self._to_admin_user_response(
                u,
                active_sessions=session_counts.get(u.user_id, 0),
                now=now,
            )
            for u in users
        ]
        return PaginatedResponse[AdminUserResponse](
            items=items,
            pagination=PaginationMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < total,
            ),
        )

    def get_user(self, *, user_id: int) -> AdminUserResponse:
        user = self._get_user_or_404(user_id)
        now = _utc_now()
        counts = self._active_session_counts([user.user_id], now)
        return self._to_admin_user_response(
            user,
            active_sessions=counts.get(user.user_id, 0),
            now=now,
        )

    def update_user(
        self,
        *,
        user_id: int,
        payload: AdminUpdateUserRequest,
        actor: AuthContext,
    ) -> AdminUserResponse:
        user = self._get_user_or_404(user_id)
        previous_role = user.role
        fields_set = payload.model_fields_set

        if "full_name" in fields_set:
            if payload.full_name is None or not payload.full_name.strip():
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Full name must not be empty.",
                )
            user.full_name = payload.full_name.strip()

        if "department" in fields_set:
            cleaned_dept = payload.department.strip() if payload.department else None
            user.department = cleaned_dept or None

        if "role" in fields_set and payload.role is not None:
            new_role = payload.role.strip().lower()
            if new_role not in VALID_ROLES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Invalid role '{new_role}'.",
                )
            if user.role == Role.ADMIN.value and new_role != Role.ADMIN.value:
                if actor.user_id == user.user_id:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Administrators cannot demote their own account.",
                    )
                if user.is_active and self._count_active_admins() <= 1:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Cannot demote the last active administrator.",
                    )
            user.role = new_role

        if payload.unlock_account is True:
            user.failed_login_attempts = 0
            user.locked_until = None

        self.db.commit()
        self.db.refresh(user)

        now = _utc_now()
        counts = self._active_session_counts([user.user_id], now)
        logger.info(
            "Admin updated account (actor_user_id=%s, target_user_id=%s, role=%s).",
            actor.user_id,
            user.user_id,
            user.role,
        )
        role_changed = previous_role != user.role
        self.audit.record_event(
            action="admin.user.role_changed" if role_changed else "admin.user.updated",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_200_OK,
            details={
                "fields_updated": sorted(fields_set),
                "previous_role": previous_role,
                "new_role": user.role,
                "unlocked": bool(payload.unlock_account),
            },
            critical=True,
        )
        return self._to_admin_user_response(
            user,
            active_sessions=counts.get(user.user_id, 0),
            now=now,
        )

    def activate_user(
        self,
        *,
        user_id: int,
        actor: AuthContext,
    ) -> AdminUserActionResponse:
        user = self._get_user_or_404(user_id)
        user.is_active = True
        user.failed_login_attempts = 0
        user.locked_until = None
        self.db.commit()
        self.db.refresh(user)

        now = _utc_now()
        counts = self._active_session_counts([user.user_id], now)
        logger.info(
            "Admin activated account (actor_user_id=%s, target_user_id=%s).",
            actor.user_id,
            user.user_id,
        )
        self.audit.record_event(
            action="admin.user.activated",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_200_OK,
            critical=True,
        )
        return AdminUserActionResponse(
            detail="Account activated successfully.",
            revoked_sessions=0,
            user=self._to_admin_user_response(
                user,
                active_sessions=counts.get(user.user_id, 0),
                now=now,
            ),
        )

    def deactivate_user(
        self,
        *,
        user_id: int,
        actor: AuthContext,
    ) -> AdminUserActionResponse:
        user = self._get_user_or_404(user_id)

        if actor.user_id == user.user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot deactivate their own account.",
            )

        if user.role == Role.ADMIN.value and user.is_active and self._count_active_admins() <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot deactivate the last active administrator.",
            )

        now = _utc_now()
        user.is_active = False
        revoked_count = self._revoke_user_sessions(
            user_id=user.user_id,
            reason="admin_deactivated",
            now=now,
        )
        self.db.commit()
        self.db.refresh(user)

        logger.info(
            "Admin deactivated account (actor_user_id=%s, target_user_id=%s, revoked_sessions=%s).",
            actor.user_id,
            user.user_id,
            revoked_count,
        )
        self.audit.record_event(
            action="admin.user.deactivated",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_200_OK,
            details={"revoked_sessions": revoked_count},
            critical=True,
        )
        return AdminUserActionResponse(
            detail="Account deactivated and active sessions revoked.",
            revoked_sessions=revoked_count,
            user=self._to_admin_user_response(user, active_sessions=0, now=now),
        )

    def revoke_sessions(
        self,
        *,
        user_id: int,
        actor: AuthContext,
    ) -> AdminRevokeSessionsResponse:
        user = self._get_user_or_404(user_id)
        now = _utc_now()
        revoked_count = self._revoke_user_sessions(
            user_id=user.user_id,
            reason="admin_revoked",
            now=now,
        )
        self.db.commit()

        logger.info(
            "Admin revoked user sessions (actor_user_id=%s, target_user_id=%s, revoked_sessions=%s).",
            actor.user_id,
            user.user_id,
            revoked_count,
        )
        self.audit.record_event(
            action="admin.user.sessions_revoked",
            resource_type="user",
            resource_id=user.user_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_200_OK,
            details={"revoked_sessions": revoked_count},
            critical=True,
        )
        return AdminRevokeSessionsResponse(
            user_id=user.user_id,
            revoked_sessions=revoked_count,
            detail="All active sessions for this account have been revoked.",
        )

    def get_overview(self) -> SecurityAccountOverviewResponse:
        now = _utc_now()
        total_accounts = int(self.db.execute(select(func.count(User.user_id))).scalar_one() or 0)
        active_accounts = int(
            self.db.execute(
                select(func.count(User.user_id)).where(User.is_active.is_(True))
            ).scalar_one()
            or 0
        )
        inactive_accounts = total_accounts - active_accounts
        locked_accounts = int(
            self.db.execute(
                select(func.count(User.user_id)).where(
                    User.locked_until.is_not(None),
                    User.locked_until > now,
                )
            ).scalar_one()
            or 0
        )

        role_rows = self.db.execute(
            select(User.role, func.count(User.user_id)).group_by(User.role)
        ).all()
        accounts_by_role = {role.value: 0 for role in Role}
        for role_name, cnt in role_rows:
            accounts_by_role[str(role_name)] = int(cnt or 0)

        active_sessions = int(
            self.db.execute(
                select(func.count(AuthSession.session_id)).where(
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                )
            ).scalar_one()
            or 0
        )

        return SecurityAccountOverviewResponse(
            total_accounts=total_accounts,
            active_accounts=active_accounts,
            inactive_accounts=inactive_accounts,
            locked_accounts=locked_accounts,
            accounts_by_role=accounts_by_role,
            active_sessions=active_sessions,
            auth_enabled=self.settings.api_auth_enabled,
            jwt_configured=self.settings.has_valid_jwt_secret,
            rbac_enforced=True,
            patient_assignment_enforced=True,
        )

    # ------------------------------------------------------------------
    # Phase 6C — Clinician-to-Patient Assignment Management
    # ------------------------------------------------------------------

    _ASSIGNABLE_ROLES: frozenset[str] = frozenset({Role.DOCTOR.value, Role.AUDITOR.value})

    def _to_assignment_response(
        self,
        assignment: DoctorPatientAssignment,
        clinician: User,
        *,
        now: datetime,
    ) -> DoctorPatientAssignmentResponse:
        return DoctorPatientAssignmentResponse(
            assignment_id=assignment.assignment_id,
            doctor_user_id=assignment.doctor_user_id,
            doctor_email=clinician.email,
            doctor_full_name=clinician.full_name,
            doctor_role=clinician.role,
            subject_id=assignment.subject_id,
            assigned_by_user_id=assignment.assigned_by_user_id,
            assigned_at=_as_utc(assignment.assigned_at) or now,
            revoked_at=_as_utc(assignment.revoked_at),
            is_active=assignment.is_active,
            created_at=_as_utc(assignment.created_at) or now,
            updated_at=_as_utc(assignment.updated_at) or now,
        )

    def create_assignment(
        self,
        *,
        payload: AdminCreateAssignmentRequest,
        actor: AuthContext,
    ) -> DoctorPatientAssignmentResponse:
        clinician = self.db.get(User, payload.doctor_user_id)
        if clinician is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Clinician account not found.",
            )
        if not clinician.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot assign patients to an inactive account.",
            )
        if clinician.role not in self._ASSIGNABLE_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only doctor or auditor accounts can receive patient assignments.",
            )

        patient = self.db.get(Patient, payload.subject_id)
        if patient is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Patient {payload.subject_id} not found.",
            )

        existing_active = self.db.execute(
            select(DoctorPatientAssignment.assignment_id).where(
                DoctorPatientAssignment.doctor_user_id == payload.doctor_user_id,
                DoctorPatientAssignment.subject_id == payload.subject_id,
                DoctorPatientAssignment.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if existing_active is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An active assignment already exists for this clinician and patient.",
            )

        now = _utc_now()
        assignment = DoctorPatientAssignment(
            doctor_user_id=payload.doctor_user_id,
            subject_id=payload.subject_id,
            assigned_by_user_id=actor.user_id,
            assigned_at=now,
            revoked_at=None,
            is_active=True,
        )
        self.db.add(assignment)
        try:
            self.db.commit()
            self.db.refresh(assignment)
        except IntegrityError as exc:
            self.db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An active assignment already exists for this clinician and patient.",
            ) from exc

        logger.info(
            "Admin created patient assignment (actor_user_id=%s, assignment_id=%s, clinician_user_id=%s, subject_id=%s).",
            actor.user_id,
            assignment.assignment_id,
            assignment.doctor_user_id,
            assignment.subject_id,
        )
        self.audit.record_event(
            action="admin.assignment.created",
            resource_type="doctor_patient_assignment",
            resource_id=assignment.assignment_id,
            subject_id=assignment.subject_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_201_CREATED,
            details={
                "clinician_user_id": assignment.doctor_user_id,
                "clinician_role": clinician.role,
            },
            critical=True,
        )
        return self._to_assignment_response(assignment, clinician, now=now)

    def list_assignments(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        doctor_user_id: int | None = None,
        subject_id: int | None = None,
        is_active: bool | None = None,
    ) -> PaginatedResponse[DoctorPatientAssignmentResponse]:
        filters = []
        if doctor_user_id is not None:
            filters.append(DoctorPatientAssignment.doctor_user_id == doctor_user_id)
        if subject_id is not None:
            filters.append(DoctorPatientAssignment.subject_id == subject_id)
        if is_active is not None:
            filters.append(DoctorPatientAssignment.is_active.is_(is_active))

        total = int(
            self.db.execute(
                select(func.count(DoctorPatientAssignment.assignment_id)).where(*filters)
            ).scalar_one()
            or 0
        )

        rows = self.db.execute(
            select(DoctorPatientAssignment, User)
            .join(User, DoctorPatientAssignment.doctor_user_id == User.user_id)
            .where(*filters)
            .order_by(DoctorPatientAssignment.assignment_id.desc())
            .offset(offset)
            .limit(limit)
        ).all()

        now = _utc_now()
        items = [
            self._to_assignment_response(assign, clinician, now=now)
            for assign, clinician in rows
        ]
        return PaginatedResponse[DoctorPatientAssignmentResponse](
            items=items,
            pagination=PaginationMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < total,
            ),
        )

    def list_user_assignments(
        self,
        *,
        user_id: int,
        limit: int = 50,
        offset: int = 0,
        is_active: bool | None = None,
    ) -> PaginatedResponse[DoctorPatientAssignmentResponse]:
        self._get_user_or_404(user_id)
        return self.list_assignments(
            limit=limit,
            offset=offset,
            doctor_user_id=user_id,
            is_active=is_active,
        )

    def revoke_assignment(
        self,
        *,
        assignment_id: int,
        actor: AuthContext,
    ) -> AdminAssignmentActionResponse:
        assignment = self.db.get(DoctorPatientAssignment, assignment_id)
        if assignment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Patient assignment not found.",
            )
        if not assignment.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Patient assignment is already revoked.",
            )

        now = _utc_now()
        assignment.is_active = False
        assignment.revoked_at = now
        self.db.commit()
        self.db.refresh(assignment)

        clinician = self._get_user_or_404(assignment.doctor_user_id)
        logger.info(
            "Admin revoked patient assignment (actor_user_id=%s, assignment_id=%s, clinician_user_id=%s, subject_id=%s).",
            actor.user_id,
            assignment.assignment_id,
            assignment.doctor_user_id,
            assignment.subject_id,
        )
        self.audit.record_event(
            action="admin.assignment.revoked",
            resource_type="doctor_patient_assignment",
            resource_id=assignment.assignment_id,
            subject_id=assignment.subject_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_200_OK,
            details={"clinician_user_id": assignment.doctor_user_id},
            critical=True,
        )
        return AdminAssignmentActionResponse(
            detail="Patient assignment revoked; historical record preserved.",
            assignment=self._to_assignment_response(assignment, clinician, now=now),
        )

    def restore_assignment(
        self,
        *,
        assignment_id: int,
        actor: AuthContext,
    ) -> AdminAssignmentActionResponse:
        assignment = self.db.get(DoctorPatientAssignment, assignment_id)
        if assignment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Patient assignment not found.",
            )
        if assignment.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Patient assignment is already active.",
            )

        clinician = self.db.get(User, assignment.doctor_user_id)
        if clinician is None or not clinician.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot restore assignment for an inactive or missing account.",
            )
        if clinician.role not in self._ASSIGNABLE_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot restore assignment because clinician role is not eligible.",
            )

        conflict = self.db.execute(
            select(DoctorPatientAssignment.assignment_id).where(
                DoctorPatientAssignment.doctor_user_id == assignment.doctor_user_id,
                DoctorPatientAssignment.subject_id == assignment.subject_id,
                DoctorPatientAssignment.is_active.is_(True),
                DoctorPatientAssignment.assignment_id != assignment.assignment_id,
            )
        ).scalar_one_or_none()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another active assignment already exists for this clinician and patient.",
            )

        now = _utc_now()
        assignment.is_active = True
        assignment.revoked_at = None
        assignment.assigned_by_user_id = actor.user_id
        assignment.assigned_at = now
        try:
            self.db.commit()
            self.db.refresh(assignment)
        except IntegrityError as exc:
            self.db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another active assignment already exists for this clinician and patient.",
            ) from exc

        logger.info(
            "Admin restored patient assignment (actor_user_id=%s, assignment_id=%s, clinician_user_id=%s, subject_id=%s).",
            actor.user_id,
            assignment.assignment_id,
            assignment.doctor_user_id,
            assignment.subject_id,
        )
        self.audit.record_event(
            action="admin.assignment.restored",
            resource_type="doctor_patient_assignment",
            resource_id=assignment.assignment_id,
            subject_id=assignment.subject_id,
            outcome="success",
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            http_status=status.HTTP_200_OK,
            details={"clinician_user_id": assignment.doctor_user_id},
            critical=True,
        )
        return AdminAssignmentActionResponse(
            detail="Patient assignment restored successfully.",
            assignment=self._to_assignment_response(assignment, clinician, now=now),
        )
