"""Strictly patient-scoped SQLAlchemy 2.0 clinical retrieval repository.

Rules enforced on every method:
- Parameterized SQLAlchemy queries only (never raw string-interpolated SQL).
- Every patient-specific query requires `subject_id` and filters strictly on
  `table.subject_id == subject_id` at the database predicate level.
- Verifies patient existence first and raises `PatientNotFoundError` (404) if
  `subject_id` is absent from `patients`.
- Preserves nullable identifiers (`hadm_id`, `valuenum`, `dod`, `deathtime`) and
  original string clinical codes (`icd_code`, `drg_code`, `ndc`, `gsn`).
- Never fabricates missing clinical values or clinical notes.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from backend.core.exceptions import PatientNotFoundError
from backend.db.models import (
    Admission,
    DIcdDiagnosis,
    DIcdProcedure,
    DItem,
    DLabItem,
    DiagnosisIcd,
    DoctorPatientAssignment,
    DrgCode,
    Emar,
    IcuProcedureEvent,
    IcuStay,
    LabEvent,
    MicrobiologyEvent,
    Omr,
    Patient,
    Pharmacy,
    Prescription,
    ProcedureIcd,
    Service,
    Transfer,
)
from backend.retrieval.clinical_formatters import (
    format_admission_type,
    format_transfer_event,
)
from backend.schemas.clinical import (
    AdmissionItem,
    DiagnosisItem,
    IcuStayItem,
    LabEventItem,
    MedicationItem,
    MicrobiologyItem,
    PatientDetailResponse,
    PatientDomainCounts,
    PatientSummaryItem,
    ProcedureItem,
    ServiceItem,
    TimelineEventItem,
    TransferItem,
)
from backend.schemas.common import PaginatedResponse, PaginationMeta


def _make_pagination(total: int, limit: int, offset: int) -> PaginationMeta:
    return PaginationMeta(
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


class ClinicalRepository:
    """Patient-scoped structured clinical retrieval over PostgreSQL."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _require_patient(self, subject_id: int) -> Patient:
        patient = self.session.execute(
            select(Patient).where(Patient.subject_id == subject_id)
        ).scalar_one_or_none()
        if patient is None:
            raise PatientNotFoundError(subject_id)
        return patient

    def _count_for_subject(self, model: Any, subject_id: int) -> int:
        stmt = select(func.count()).select_from(model).where(model.subject_id == subject_id)
        return int(self.session.execute(stmt).scalar_one())

    # ------------------------------------------------------------------
    # 1. Patients directory & demographics
    # ------------------------------------------------------------------

    def list_patients(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        gender: str | None = None,
        assigned_to_user_id: int | None = None,
    ) -> PaginatedResponse[PatientSummaryItem]:
        base_filter: list[Any] = []
        if gender is not None:
            base_filter.append(Patient.gender == gender.upper())

        total_stmt = select(func.count(Patient.subject_id)).select_from(Patient)
        if assigned_to_user_id is not None:
            total_stmt = total_stmt.join(
                DoctorPatientAssignment,
                (DoctorPatientAssignment.subject_id == Patient.subject_id)
                & (DoctorPatientAssignment.doctor_user_id == assigned_to_user_id)
                & (DoctorPatientAssignment.is_active.is_(True)),
            )
        total = int(self.session.execute(total_stmt.where(*base_filter)).scalar_one())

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

        stmt = select(
            Patient,
            func.coalesce(adm_counts.c.admission_count, 0).label("admission_count"),
            func.coalesce(icu_counts.c.icu_stay_count, 0).label("icu_stay_count"),
        )
        if assigned_to_user_id is not None:
            stmt = stmt.join(
                DoctorPatientAssignment,
                (DoctorPatientAssignment.subject_id == Patient.subject_id)
                & (DoctorPatientAssignment.doctor_user_id == assigned_to_user_id)
                & (DoctorPatientAssignment.is_active.is_(True)),
            )
        stmt = (
            stmt.outerjoin(adm_counts, Patient.subject_id == adm_counts.c.subject_id)
            .outerjoin(icu_counts, Patient.subject_id == icu_counts.c.subject_id)
            .where(*base_filter)
            .order_by(Patient.subject_id.asc())
            .limit(limit)
            .offset(offset)
        )

        rows = self.session.execute(stmt).all()
        items = [
            PatientSummaryItem(
                subject_id=p.subject_id,
                gender=p.gender,
                anchor_age=p.anchor_age,
                anchor_year=p.anchor_year,
                anchor_year_group=p.anchor_year_group,
                dod=p.dod,
                admission_count=int(adm_c),
                icu_stay_count=int(icu_c),
            )
            for p, adm_c, icu_c in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    def get_patient_detail(self, subject_id: int) -> PatientDetailResponse:
        patient = self._require_patient(subject_id)
        counts = PatientDomainCounts(
            admissions=self._count_for_subject(Admission, subject_id),
            icustays=self._count_for_subject(IcuStay, subject_id),
            diagnoses_icd=self._count_for_subject(DiagnosisIcd, subject_id),
            drgcodes=self._count_for_subject(DrgCode, subject_id),
            labevents=self._count_for_subject(LabEvent, subject_id),
            prescriptions=self._count_for_subject(Prescription, subject_id),
            emar=self._count_for_subject(Emar, subject_id),
            pharmacy=self._count_for_subject(Pharmacy, subject_id),
            procedures_icd=self._count_for_subject(ProcedureIcd, subject_id),
            icu_procedureevents=self._count_for_subject(IcuProcedureEvent, subject_id),
            transfers=self._count_for_subject(Transfer, subject_id),
            services=self._count_for_subject(Service, subject_id),
            microbiologyevents=self._count_for_subject(MicrobiologyEvent, subject_id),
            omr=self._count_for_subject(Omr, subject_id),
        )

        return PatientDetailResponse(
            subject_id=patient.subject_id,
            gender=patient.gender,
            anchor_age=patient.anchor_age,
            anchor_year=patient.anchor_year,
            anchor_year_group=patient.anchor_year_group,
            dod=patient.dod,
            domain_counts=counts,
            notes_module_available=False,
            missing_data_notices=[],
        )

    # ------------------------------------------------------------------
    # 2. Admissions
    # ------------------------------------------------------------------

    def get_admissions(
        self,
        subject_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[AdmissionItem]:
        self._require_patient(subject_id)
        total = self._count_for_subject(Admission, subject_id)

        stmt: Select[tuple[Admission]] = (
            select(Admission)
            .where(Admission.subject_id == subject_id)
            .order_by(Admission.admittime.desc(), Admission.hadm_id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = self.session.execute(stmt).scalars().all()
        items = [
            AdmissionItem(
                hadm_id=a.hadm_id,
                subject_id=a.subject_id,
                admittime=a.admittime,
                dischtime=a.dischtime,
                deathtime=a.deathtime,
                admission_type=a.admission_type,
                admission_location=a.admission_location,
                discharge_location=a.discharge_location,
                insurance=a.insurance,
                language=a.language,
                marital_status=a.marital_status,
                race=a.race,
                edregtime=a.edregtime,
                edouttime=a.edouttime,
                hospital_expire_flag=a.hospital_expire_flag,
                is_edouttime_before_edregtime=a.is_edouttime_before_edregtime,
                source_reference=f"admissions:{a.hadm_id}",
            )
            for a in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    # ------------------------------------------------------------------
    # 3. Diagnoses (joined with d_icd_diagnoses)
    # ------------------------------------------------------------------

    def get_diagnoses(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[DiagnosisItem]:
        self._require_patient(subject_id)
        filters: list[Any] = [DiagnosisIcd.subject_id == subject_id]
        if hadm_id is not None:
            filters.append(DiagnosisIcd.hadm_id == hadm_id)

        total = int(
            self.session.execute(
                select(func.count()).select_from(DiagnosisIcd).where(*filters)
            ).scalar_one()
        )

        stmt = (
            select(DiagnosisIcd, DIcdDiagnosis.long_title, Admission.admittime)
            .join(
                DIcdDiagnosis,
                (DiagnosisIcd.icd_code == DIcdDiagnosis.icd_code)
                & (DiagnosisIcd.icd_version == DIcdDiagnosis.icd_version),
            )
            .join(Admission, DiagnosisIcd.hadm_id == Admission.hadm_id)
            .where(*filters)
            .order_by(
                Admission.admittime.desc(),
                DiagnosisIcd.hadm_id.desc(),
                DiagnosisIcd.seq_num.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        rows = self.session.execute(stmt).all()
        items = [
            DiagnosisItem(
                subject_id=d.subject_id,
                hadm_id=d.hadm_id,
                seq_num=d.seq_num,
                icd_code=d.icd_code,
                icd_version=d.icd_version,
                long_title=long_title,
                admittime=admittime,
                source_reference=f"diagnoses_icd:{d.subject_id}:{d.hadm_id}:{d.seq_num}",
            )
            for d, long_title, admittime in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    # ------------------------------------------------------------------
    # 4. Laboratory events (joined with d_labitems, nullable hadm_id preserved)
    # ------------------------------------------------------------------

    def get_labs(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        abnormal_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[LabEventItem]:
        self._require_patient(subject_id)
        filters: list[Any] = [LabEvent.subject_id == subject_id]
        if hadm_id is not None:
            filters.append(LabEvent.hadm_id == hadm_id)
        if abnormal_only:
            filters.append(LabEvent.flag.is_not(None))

        total = int(
            self.session.execute(
                select(func.count()).select_from(LabEvent).where(*filters)
            ).scalar_one()
        )

        stmt = (
            select(LabEvent, DLabItem.label, DLabItem.fluid, DLabItem.category)
            .join(DLabItem, LabEvent.itemid == DLabItem.itemid)
            .where(*filters)
            .order_by(LabEvent.charttime.desc(), LabEvent.labevent_id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = self.session.execute(stmt).all()
        items = [
            LabEventItem(
                labevent_id=lab.labevent_id,
                subject_id=lab.subject_id,
                hadm_id=lab.hadm_id,
                specimen_id=lab.specimen_id,
                itemid=lab.itemid,
                label=label,
                fluid=fluid,
                category=category,
                charttime=lab.charttime,
                storetime=lab.storetime,
                value=lab.value,
                valuenum=lab.valuenum,
                valueuom=lab.valueuom,
                ref_range_lower=lab.ref_range_lower,
                ref_range_upper=lab.ref_range_upper,
                flag=lab.flag,
                priority=lab.priority,
                comments=lab.comments,
                source_reference=f"labevents:{lab.labevent_id}",
            )
            for lab, label, fluid, category in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    # ------------------------------------------------------------------
    # 5. Medications / Prescriptions
    # ------------------------------------------------------------------

    def get_medications(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[MedicationItem]:
        self._require_patient(subject_id)
        filters: list[Any] = [Prescription.subject_id == subject_id]
        if hadm_id is not None:
            filters.append(Prescription.hadm_id == hadm_id)

        total = int(
            self.session.execute(
                select(func.count()).select_from(Prescription).where(*filters)
            ).scalar_one()
        )

        stmt = (
            select(Prescription)
            .where(*filters)
            .order_by(Prescription.starttime.desc(), Prescription.prescription_id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = self.session.execute(stmt).scalars().all()
        items = [
            MedicationItem(
                prescription_id=p.prescription_id,
                subject_id=p.subject_id,
                hadm_id=p.hadm_id,
                pharmacy_id=p.pharmacy_id,
                poe_id=p.poe_id,
                starttime=p.starttime,
                stoptime=p.stoptime,
                drug_type=p.drug_type,
                drug=p.drug,
                formulary_drug_cd=p.formulary_drug_cd,
                gsn=p.gsn,
                ndc=p.ndc,
                prod_strength=p.prod_strength,
                dose_val_rx=p.dose_val_rx,
                dose_unit_rx=p.dose_unit_rx,
                form_val_disp=p.form_val_disp,
                form_unit_disp=p.form_unit_disp,
                doses_per_24_hrs=p.doses_per_24_hrs,
                route=p.route,
                is_stoptime_before_starttime=p.is_stoptime_before_starttime,
                source_reference=f"prescriptions:{p.prescription_id}",
            )
            for p in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    # ------------------------------------------------------------------
    # 6. Procedures (ICD hospital procedures + ICU bedside procedures)
    # ------------------------------------------------------------------

    def get_procedures(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[ProcedureItem]:
        self._require_patient(subject_id)

        icd_filters: list[Any] = [ProcedureIcd.subject_id == subject_id]
        icu_filters: list[Any] = [IcuProcedureEvent.subject_id == subject_id]
        if hadm_id is not None:
            icd_filters.append(ProcedureIcd.hadm_id == hadm_id)
            icu_filters.append(IcuProcedureEvent.hadm_id == hadm_id)

        icd_rows = self.session.execute(
            select(ProcedureIcd, DIcdProcedure.long_title)
            .join(
                DIcdProcedure,
                (ProcedureIcd.icd_code == DIcdProcedure.icd_code)
                & (ProcedureIcd.icd_version == DIcdProcedure.icd_version),
            )
            .where(*icd_filters)
        ).all()

        icu_rows = self.session.execute(
            select(IcuProcedureEvent, DItem.label)
            .join(DItem, IcuProcedureEvent.itemid == DItem.itemid)
            .where(*icu_filters)
        ).all()

        combined: list[ProcedureItem] = []
        for proc, long_title in icd_rows:
            combined.append(
                ProcedureItem(
                    procedure_source="procedures_icd",
                    subject_id=proc.subject_id,
                    hadm_id=proc.hadm_id,
                    stay_id=None,
                    event_date_or_time=datetime.combine(proc.chartdate, time.min),
                    code_or_itemid=proc.icd_code,
                    code_system=f"ICD-{proc.icd_version}",
                    description=long_title,
                    seq_num=proc.seq_num,
                    source_reference=(
                        f"procedures_icd:{proc.subject_id}:{proc.hadm_id}:"
                        f"{proc.seq_num}:{proc.chartdate.isoformat()}:{proc.icd_code}"
                    ),
                )
            )

        for iproc, label in icu_rows:
            combined.append(
                ProcedureItem(
                    procedure_source="icu_procedureevents",
                    subject_id=iproc.subject_id,
                    hadm_id=iproc.hadm_id,
                    stay_id=iproc.stay_id,
                    event_date_or_time=iproc.starttime,
                    code_or_itemid=str(iproc.itemid),
                    code_system="ICU Procedure",
                    description=label,
                    value=iproc.value,
                    valueuom=iproc.valueuom,
                    location=iproc.location,
                    statusdescription=iproc.statusdescription,
                    source_reference=f"icu_procedureevents:{iproc.procedureevent_id}",
                )
            )

        combined.sort(
            key=lambda x: (x.event_date_or_time, x.source_reference),
            reverse=True,
        )
        total = len(combined)
        page_items = combined[offset : offset + limit]
        return PaginatedResponse(items=page_items, pagination=_make_pagination(total, limit, offset))

    # ------------------------------------------------------------------
    # 7, 8, 9, 10. ICU Stays, Transfers, Services & Microbiology
    # ------------------------------------------------------------------

    def get_icu_stays(
        self,
        subject_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[IcuStayItem]:
        self._require_patient(subject_id)
        total = self._count_for_subject(IcuStay, subject_id)
        rows = self.session.execute(
            select(IcuStay)
            .where(IcuStay.subject_id == subject_id)
            .order_by(IcuStay.intime.desc(), IcuStay.stay_id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars().all()
        items = [
            IcuStayItem(
                stay_id=s.stay_id,
                subject_id=s.subject_id,
                hadm_id=s.hadm_id,
                first_careunit=s.first_careunit,
                last_careunit=s.last_careunit,
                intime=s.intime,
                outtime=s.outtime,
                los=s.los,
                source_reference=f"icustays:{s.stay_id}",
            )
            for s in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    def get_transfers(
        self,
        subject_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[TransferItem]:
        self._require_patient(subject_id)
        total = self._count_for_subject(Transfer, subject_id)
        rows = self.session.execute(
            select(Transfer)
            .where(Transfer.subject_id == subject_id)
            .order_by(Transfer.intime.desc(), Transfer.transfer_id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars().all()
        items = [
            TransferItem(
                transfer_id=t.transfer_id,
                subject_id=t.subject_id,
                hadm_id=t.hadm_id,
                eventtype=t.eventtype,
                careunit=t.careunit,
                intime=t.intime,
                outtime=t.outtime,
                source_reference=f"transfers:{t.transfer_id}",
            )
            for t in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    def get_services(
        self,
        subject_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[ServiceItem]:
        self._require_patient(subject_id)
        total = self._count_for_subject(Service, subject_id)
        rows = self.session.execute(
            select(Service)
            .where(Service.subject_id == subject_id)
            .order_by(Service.transfertime.desc(), Service.hadm_id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars().all()
        items = [
            ServiceItem(
                subject_id=s.subject_id,
                hadm_id=s.hadm_id,
                transfertime=s.transfertime,
                prev_service=s.prev_service,
                curr_service=s.curr_service,
                source_reference=f"services:{s.subject_id}:{s.hadm_id}:{s.transfertime.isoformat()}:{s.curr_service}",
            )
            for s in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    def get_microbiology(
        self,
        subject_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[MicrobiologyItem]:
        self._require_patient(subject_id)
        total = self._count_for_subject(MicrobiologyEvent, subject_id)
        rows = self.session.execute(
            select(MicrobiologyEvent)
            .where(MicrobiologyEvent.subject_id == subject_id)
            .order_by(MicrobiologyEvent.chartdate.desc(), MicrobiologyEvent.microevent_id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars().all()
        items = [
            MicrobiologyItem(
                microevent_id=m.microevent_id,
                subject_id=m.subject_id,
                hadm_id=m.hadm_id,
                chartdate=m.chartdate,
                charttime=m.charttime,
                spec_type_desc=m.spec_type_desc,
                test_name=m.test_name,
                org_name=m.org_name,
                ab_name=m.ab_name,
                interpretation=m.interpretation,
                comments=m.comments,
                source_reference=f"microbiologyevents:{m.microevent_id}",
            )
            for m in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    # ------------------------------------------------------------------
    # 11. Unified Chronological Longitudinal Timeline
    # ------------------------------------------------------------------

    def get_timeline(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[TimelineEventItem]:
        """Build a chronological patient-scoped timeline across core clinical domains."""
        self._require_patient(subject_id)
        events: list[TimelineEventItem] = []

        # Admissions
        adm_q = select(Admission).where(Admission.subject_id == subject_id)
        if hadm_id is not None:
            adm_q = adm_q.where(Admission.hadm_id == hadm_id)
        for a in self.session.execute(adm_q).scalars().all():
            adm_label = format_admission_type(a.admission_type)
            events.append(
                TimelineEventItem(
                    event_type="admission",
                    event_time=a.admittime,
                    subject_id=a.subject_id,
                    hadm_id=a.hadm_id,
                    title=f"{adm_label} Hospital Admission",
                    details={
                        "admission_location": a.admission_location,
                        "discharge_location": a.discharge_location,
                        "dischtime": a.dischtime.isoformat(),
                        "hospital_expire_flag": a.hospital_expire_flag,
                    },
                    source_reference=f"admissions:{a.hadm_id}",
                )
            )

        # ICU Stays
        icu_q = select(IcuStay).where(IcuStay.subject_id == subject_id)
        if hadm_id is not None:
            icu_q = icu_q.where(IcuStay.hadm_id == hadm_id)
        for s in self.session.execute(icu_q).scalars().all():
            events.append(
                TimelineEventItem(
                    event_type="icu_stay",
                    event_time=s.intime,
                    subject_id=s.subject_id,
                    hadm_id=s.hadm_id,
                    stay_id=s.stay_id,
                    title=f"ICU Stay — {s.first_careunit}",
                    details={
                        "last_careunit": s.last_careunit,
                        "outtime": s.outtime.isoformat(),
                        "los_days": s.los,
                    },
                    source_reference=f"icustays:{s.stay_id}",
                )
            )

        # Transfers
        tr_q = select(Transfer).where(Transfer.subject_id == subject_id)
        if hadm_id is not None:
            tr_q = tr_q.where(Transfer.hadm_id == hadm_id)
        for t in self.session.execute(tr_q).scalars().all():
            verb = format_transfer_event(t.eventtype)
            title = f"{verb} — {t.careunit}" if t.careunit else verb
            events.append(
                TimelineEventItem(
                    event_type="transfer",
                    event_time=t.intime,
                    subject_id=t.subject_id,
                    hadm_id=t.hadm_id,
                    title=title,
                    details={
                        "eventtype": t.eventtype,
                        "careunit": t.careunit,
                        "outtime": t.outtime.isoformat() if t.outtime else None,
                    },
                    source_reference=f"transfers:{t.transfer_id}",
                )
            )

        # Service handoffs
        svc_q = select(Service).where(Service.subject_id == subject_id)
        if hadm_id is not None:
            svc_q = svc_q.where(Service.hadm_id == hadm_id)
        for sv in self.session.execute(svc_q).scalars().all():
            svc_title = (
                f"Care Team Change: {sv.prev_service} to {sv.curr_service}"
                if sv.prev_service
                else f"Admitting Care Team: {sv.curr_service}"
            )
            events.append(
                TimelineEventItem(
                    event_type="service_handoff",
                    event_time=sv.transfertime,
                    subject_id=sv.subject_id,
                    hadm_id=sv.hadm_id,
                    title=svc_title,
                    details={
                        "prev_service": sv.prev_service,
                        "curr_service": sv.curr_service,
                    },
                    source_reference=f"services:{sv.subject_id}:{sv.hadm_id}:{sv.transfertime.isoformat()}:{sv.curr_service}",
                )
            )

        # Procedures (ICD + ICU)
        procs = self.get_procedures(subject_id, hadm_id=hadm_id, limit=500, offset=0).items
        for pr in procs:
            events.append(
                TimelineEventItem(
                    event_type="procedure",
                    event_time=pr.event_date_or_time,
                    subject_id=pr.subject_id,
                    hadm_id=pr.hadm_id,
                    stay_id=pr.stay_id,
                    title=pr.description,
                    details={
                        "source": pr.procedure_source,
                        "code_system": pr.code_system,
                        "code": pr.code_or_itemid,
                    },
                    source_reference=pr.source_reference,
                )
            )

        # Microbiology cultures
        micro_q = select(MicrobiologyEvent).where(MicrobiologyEvent.subject_id == subject_id)
        if hadm_id is not None:
            micro_q = micro_q.where(MicrobiologyEvent.hadm_id == hadm_id)
        for m in self.session.execute(micro_q.limit(200)).scalars().all():
            ev_time = m.charttime or datetime.combine(m.chartdate, time.min)
            events.append(
                TimelineEventItem(
                    event_type="microbiology",
                    event_time=ev_time,
                    subject_id=m.subject_id,
                    hadm_id=m.hadm_id,
                    title=f"{m.spec_type_desc}: {m.test_name}",
                    details={
                        "org_name": m.org_name,
                        "ab_name": m.ab_name,
                        "interpretation": m.interpretation,
                    },
                    source_reference=f"microbiologyevents:{m.microevent_id}",
                )
            )

        # Sort chronologically (most recent first, deterministic tiebreaker)
        events.sort(key=lambda e: (e.event_time, e.source_reference), reverse=True)
        total = len(events)
        page = events[offset : offset + limit]
        return PaginatedResponse(items=page, pagination=_make_pagination(total, limit, offset))
