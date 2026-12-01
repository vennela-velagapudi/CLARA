"""Persistent per-clinician recently opened patient activity service."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.core.exceptions import PatientNotFoundError
from backend.db.models import (
    Admission,
    DoctorPatientAssignment,
    DoctorRecentPatient,
    IcuStay,
    Patient,
)
from backend.schemas.clinical import RecentPatientItem, RecentPatientsResponse


class RecentPatientService:
    """Manage per-doctor recently opened patient history in PostgreSQL.

    Security invariants:
    - Always derives ownership exclusively from the server-verified `doctor_user_id`.
    - Enforces uniqueness on `(doctor_user_id, subject_id)` so repeated opens update
      `last_opened_at` in place without creating duplicates.
    - When `enforce_active_assignment=True`, excludes any patient whose assignment
      is no longer active for that clinician.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def _build_enriched_item(
        self,
        activity: DoctorRecentPatient,
        patient: Patient,
        admission_count: int,
        icu_stay_count: int,
    ) -> RecentPatientItem:
        opened = activity.last_opened_at
        if opened.tzinfo is None:
            opened = opened.replace(tzinfo=timezone.utc)
        return RecentPatientItem(
            activity_id=activity.activity_id,
            subject_id=patient.subject_id,
            gender=patient.gender,
            anchor_age=patient.anchor_age,
            anchor_year=patient.anchor_year,
            anchor_year_group=patient.anchor_year_group,
            dod=patient.dod,
            admission_count=int(admission_count),
            icu_stay_count=int(icu_stay_count),
            last_opened_at=opened,
        )

    def record_patient_open(
        self,
        *,
        doctor_user_id: int,
        subject_id: int,
        opened_at: datetime | None = None,
    ) -> RecentPatientItem:
        patient = self.session.execute(
            select(Patient).where(Patient.subject_id == subject_id)
        ).scalar_one_or_none()
        if patient is None:
            raise PatientNotFoundError(subject_id)

        timestamp = opened_at or datetime.now(timezone.utc)
        dialect_name = self.session.bind.dialect.name if self.session.bind is not None else ""

        if dialect_name == "postgresql":
            stmt = (
                pg_insert(DoctorRecentPatient)
                .values(
                    doctor_user_id=doctor_user_id,
                    subject_id=subject_id,
                    last_opened_at=timestamp,
                )
                .on_conflict_do_update(
                    constraint="uq_doctor_recent_patients_doctor_subject",
                    set_={"last_opened_at": timestamp},
                )
            )
            self.session.execute(stmt)
            self.session.commit()
            activity = self.session.execute(
                select(DoctorRecentPatient).where(
                    DoctorRecentPatient.doctor_user_id == doctor_user_id,
                    DoctorRecentPatient.subject_id == subject_id,
                )
            ).scalar_one()
        else:
            activity = self.session.execute(
                select(DoctorRecentPatient).where(
                    DoctorRecentPatient.doctor_user_id == doctor_user_id,
                    DoctorRecentPatient.subject_id == subject_id,
                )
            ).scalar_one_or_none()
            if activity is None:
                activity = DoctorRecentPatient(
                    doctor_user_id=doctor_user_id,
                    subject_id=subject_id,
                    last_opened_at=timestamp,
                )
                self.session.add(activity)
            else:
                activity.last_opened_at = timestamp
            self.session.commit()
            self.session.refresh(activity)

        adm_count = int(
            self.session.execute(
                select(func.count(Admission.hadm_id)).where(Admission.subject_id == subject_id)
            ).scalar_one()
        )
        icu_count = int(
            self.session.execute(
                select(func.count(IcuStay.stay_id)).where(IcuStay.subject_id == subject_id)
            ).scalar_one()
        )
        return self._build_enriched_item(activity, patient, adm_count, icu_count)

    def list_recent_patients(
        self,
        *,
        doctor_user_id: int,
        limit: int = 6,
        enforce_active_assignment: bool = False,
    ) -> RecentPatientsResponse:
        adm_counts = (
            select(
                Admission.subject_id.label("subject_id"),
                func.count(Admission.hadm_id).label("admission_count"),
            )
            .group_by(Admission.subject_id)
            .subquery()
        )
        icu_counts = (
            select(
                IcuStay.subject_id.label("subject_id"),
                func.count(IcuStay.stay_id).label("icu_stay_count"),
            )
            .group_by(IcuStay.subject_id)
            .subquery()
        )

        stmt = (
            select(
                DoctorRecentPatient,
                Patient,
                func.coalesce(adm_counts.c.admission_count, 0).label("admission_count"),
                func.coalesce(icu_counts.c.icu_stay_count, 0).label("icu_stay_count"),
            )
            .join(Patient, Patient.subject_id == DoctorRecentPatient.subject_id)
            .outerjoin(adm_counts, Patient.subject_id == adm_counts.c.subject_id)
            .outerjoin(icu_counts, Patient.subject_id == icu_counts.c.subject_id)
            .where(DoctorRecentPatient.doctor_user_id == doctor_user_id)
        )

        if enforce_active_assignment:
            stmt = stmt.join(
                DoctorPatientAssignment,
                (DoctorPatientAssignment.subject_id == DoctorRecentPatient.subject_id)
                & (DoctorPatientAssignment.doctor_user_id == doctor_user_id)
                & (DoctorPatientAssignment.is_active.is_(True)),
            )

        stmt = stmt.order_by(
            DoctorRecentPatient.last_opened_at.desc(),
            DoctorRecentPatient.activity_id.desc(),
        ).limit(limit)

        rows = self.session.execute(stmt).all()
        items = [
            self._build_enriched_item(activity, patient, int(adm_c), int(icu_c))
            for activity, patient, adm_c, icu_c in rows
        ]
        return RecentPatientsResponse(items=items, total=len(items))
