"""Demo-cohort patient assignment provisioning for CLARA doctor accounts.

ACADEMIC DEMONSTRATION POLICY NOTICE:
- Automatic assignment of all MIMIC-IV Clinical Database Demo 2.2 patients (`100` rows)
  to newly registered and existing `doctor` accounts is a TEMPORARY local academic
  demonstration configuration.
- Patient access authorization (`require_patient_access` + `doctor_patient_assignments`)
  remains fully enforced on every route; this helper populates legitimate assignment rows
  using real `subject_id`s from the `patients` table rather than bypassing authorization.
- Before any real clinical deployment, disable `AUTO_ASSIGN_DEMO_PATIENTS_ON_SIGNUP` and
  enforce restricted, per-clinician patient assignment workflows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.rbac import Role
from backend.db.models import DoctorPatientAssignment, Patient, User


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def assign_all_demo_patients_to_doctor(
    db: Session,
    *,
    doctor_user_id: int,
    assigned_by_user_id: int | None = None,
    now: datetime | None = None,
) -> int:
    """Assign all existing real patients in `patients` to a doctor without creating duplicates.

    - Queries actual `patients.subject_id` rows from PostgreSQL (never fabricates IDs).
    - Skips any `subject_id` that already has an active `doctor_patient_assignments` row
      for `doctor_user_id`, respecting `uq_doctor_patient_assignments_active`.
    - Does NOT commit the session so callers can include assignments inside an atomic
      registration or backfill transaction.
    """
    timestamp = now or _utc_now()

    all_subject_ids = list(
        db.execute(select(Patient.subject_id).order_by(Patient.subject_id.asc())).scalars().all()
    )
    if not all_subject_ids:
        return 0

    existing_active = set(
        db.execute(
            select(DoctorPatientAssignment.subject_id).where(
                DoctorPatientAssignment.doctor_user_id == doctor_user_id,
                DoctorPatientAssignment.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    missing_subject_ids = [sid for sid in all_subject_ids if sid not in existing_active]
    if not missing_subject_ids:
        return 0

    new_rows = [
        DoctorPatientAssignment(
            doctor_user_id=doctor_user_id,
            subject_id=sid,
            assigned_by_user_id=assigned_by_user_id,
            assigned_at=timestamp,
            revoked_at=None,
            is_active=True,
        )
        for sid in missing_subject_ids
    ]
    db.add_all(new_rows)
    return len(new_rows)


def backfill_all_doctor_assignments(
    db: Session,
    *,
    assigned_by_user_id: int | None = None,
) -> dict[str, Any]:
    """Backfill active assignments for all existing `doctor` accounts across all demo patients.

    - Touches ONLY accounts with `role == 'doctor'` (preserves `admin` and `auditor` rules).
    - Idempotent: re-running creates zero duplicate rows.
    """
    now = _utc_now()
    total_patients = len(
        db.execute(select(Patient.subject_id)).scalars().all()
    )
    doctors = list(
        db.execute(
            select(User)
            .where(User.role == Role.DOCTOR.value)
            .order_by(User.user_id.asc())
        )
        .scalars()
        .all()
    )

    per_doctor: list[dict[str, Any]] = []
    total_created = 0
    for doc in doctors:
        created = assign_all_demo_patients_to_doctor(
            db,
            doctor_user_id=doc.user_id,
            assigned_by_user_id=assigned_by_user_id,
            now=now,
        )
        total_created += created
        per_doctor.append(
            {
                "user_id": doc.user_id,
                "email": doc.email,
                "is_active": doc.is_active,
                "assignments_created": created,
            }
        )

    db.commit()
    return {
        "total_patients_in_db": total_patients,
        "doctors_processed": len(doctors),
        "total_assignments_created": total_created,
        "doctors": per_doctor,
    }
