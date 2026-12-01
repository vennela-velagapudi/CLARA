"""Patient-scoped clinical retrieval and longitudinal summary foundation routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep, get_ollama_client
from backend.core.config import AppSettings, get_app_settings
from backend.core.rate_limit import rate_limit_clinical_ai
from backend.core.rbac import (
    Role,
    require_clinical_read,
    require_patient_access,
    require_patient_generation_access,
)
from backend.core.security import AuthContext
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.services.audit_service import AuditService
from backend.services.recent_patient_service import RecentPatientService
from backend.schemas.clinical import (
    AdmissionItem,
    DiagnosisItem,
    IcuStayItem,
    LabEventItem,
    MedicationItem,
    MicrobiologyItem,
    PatientDetailResponse,
    PatientSummaryItem,
    ProcedureItem,
    RecentPatientItem,
    RecentPatientsResponse,
    ServiceItem,
    TimelineEventItem,
    TransferItem,
)
from backend.schemas.common import PaginatedResponse
from backend.schemas.summary import LongitudinalSummaryResponse
from backend.services.summary_service import LongitudinalSummaryService

router = APIRouter(
    prefix="/patients",
    tags=["Patients"],
    dependencies=[Depends(require_clinical_read)],
)

SubjectIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV patient subject_id")]
LimitParam = Annotated[int, Query(ge=1, le=200, description="Maximum items per page")]
OffsetParam = Annotated[int, Query(ge=0, description="Zero-based pagination offset")]
HadmFilterParam = Annotated[int | None, Query(gt=0, description="Optional hospital admission hadm_id filter")]


@router.get(
    "",
    response_model=PaginatedResponse[PatientSummaryItem],
    summary="List patients in MIMIC-IV Demo 2.2 with encounter counts",
)
def list_patients(
    limit: LimitParam = 20,
    offset: OffsetParam = 0,
    gender: Annotated[str | None, Query(pattern="^[MFmf]$")] = None,
    session: Session = Depends(get_db_session_dep),
    auth: AuthContext = Depends(require_clinical_read),
) -> PaginatedResponse[PatientSummaryItem]:
    repo = ClinicalRepository(session)
    assigned_to_user_id: int | None = None
    if auth.auth_mode == "jwt" and auth.role in {Role.DOCTOR.value, Role.AUDITOR.value}:
        assigned_to_user_id = auth.user_id if auth.user_id is not None else -1
    return repo.list_patients(
        limit=limit,
        offset=offset,
        gender=gender,
        assigned_to_user_id=assigned_to_user_id,
    )


@router.get(
    "/recent",
    response_model=RecentPatientsResponse,
    summary="Retrieve the authenticated clinician's most recently opened unique patients",
)
def list_recent_patients(
    limit: Annotated[int, Query(ge=1, le=12, description="Maximum recent unique patients")] = 6,
    session: Session = Depends(get_db_session_dep),
    auth: AuthContext = Depends(require_clinical_read),
) -> RecentPatientsResponse:
    if auth.user_id is None:
        return RecentPatientsResponse(items=[], total=0)
    enforce_assignment = auth.auth_mode == "jwt" and auth.role in {
        Role.DOCTOR.value,
        Role.AUDITOR.value,
    }
    return RecentPatientService(session).list_recent_patients(
        doctor_user_id=auth.user_id,
        limit=limit,
        enforce_active_assignment=enforce_assignment,
    )


@router.post(
    "/{subject_id}/open",
    response_model=RecentPatientItem,
    summary="Record or update the authenticated clinician's recent-patient activity for this patient",
)
def record_patient_opened(
    subject_id: SubjectIdParam,
    auth: AuthContext = Depends(require_patient_access),
    session: Session = Depends(get_db_session_dep),
) -> RecentPatientItem:
    if auth.user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated clinician session is required to record recent patient activity.",
        )
    return RecentPatientService(session).record_patient_open(
        doctor_user_id=auth.user_id,
        subject_id=subject_id,
    )


@router.get(
    "/{subject_id}",
    response_model=PatientDetailResponse,
    summary="Retrieve patient demographics and structured domain counts",
)
def get_patient(
    subject_id: SubjectIdParam,
    auth: AuthContext = Depends(require_patient_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> PatientDetailResponse:
    result = ClinicalRepository(session).get_patient_detail(subject_id)
    if auth.user_id is not None:
        RecentPatientService(session).record_patient_open(
            doctor_user_id=auth.user_id,
            subject_id=subject_id,
        )
    AuditService(db=session, settings=settings).record_event(
        action="clinical.patient.viewed",
        resource_type="patient",
        resource_id=str(subject_id),
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth.user_id,
        actor_role=auth.role,
        http_status=200,
        critical=False,
    )
    return result


@router.get(
    "/{subject_id}/admissions",
    response_model=PaginatedResponse[AdmissionItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped hospital admissions",
)
def get_patient_admissions(
    subject_id: SubjectIdParam,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[AdmissionItem]:
    return ClinicalRepository(session).get_admissions(subject_id, limit=limit, offset=offset)


@router.get(
    "/{subject_id}/diagnoses",
    response_model=PaginatedResponse[DiagnosisItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped ICD diagnoses joined with descriptions",
)
def get_patient_diagnoses(
    subject_id: SubjectIdParam,
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[DiagnosisItem]:
    return ClinicalRepository(session).get_diagnoses(
        subject_id, hadm_id=hadm_id, limit=limit, offset=offset
    )


@router.get(
    "/{subject_id}/labs",
    response_model=PaginatedResponse[LabEventItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped laboratory results (preserving nullable hadm_id and valuenum)",
)
def get_patient_labs(
    subject_id: SubjectIdParam,
    hadm_id: HadmFilterParam = None,
    abnormal_only: bool = False,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[LabEventItem]:
    return ClinicalRepository(session).get_labs(
        subject_id,
        hadm_id=hadm_id,
        abnormal_only=abnormal_only,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{subject_id}/medications",
    response_model=PaginatedResponse[MedicationItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped prescriptions preserving text NDC/GSN codes",
)
def get_patient_medications(
    subject_id: SubjectIdParam,
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[MedicationItem]:
    return ClinicalRepository(session).get_medications(
        subject_id, hadm_id=hadm_id, limit=limit, offset=offset
    )


@router.get(
    "/{subject_id}/procedures",
    response_model=PaginatedResponse[ProcedureItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped ICD and ICU bedside procedures",
)
def get_patient_procedures(
    subject_id: SubjectIdParam,
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[ProcedureItem]:
    return ClinicalRepository(session).get_procedures(
        subject_id, hadm_id=hadm_id, limit=limit, offset=offset
    )


@router.get(
    "/{subject_id}/timeline",
    response_model=PaginatedResponse[TimelineEventItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve unified chronological patient-scoped clinical timeline",
)
def get_patient_timeline(
    subject_id: SubjectIdParam,
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[TimelineEventItem]:
    return ClinicalRepository(session).get_timeline(
        subject_id, hadm_id=hadm_id, limit=limit, offset=offset
    )


@router.get(
    "/{subject_id}/icu-stays",
    response_model=PaginatedResponse[IcuStayItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped ICU stays",
)
def get_patient_icu_stays(
    subject_id: SubjectIdParam,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[IcuStayItem]:
    return ClinicalRepository(session).get_icu_stays(subject_id, limit=limit, offset=offset)


@router.get(
    "/{subject_id}/transfers",
    response_model=PaginatedResponse[TransferItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped hospital and care-unit transfers",
)
def get_patient_transfers(
    subject_id: SubjectIdParam,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[TransferItem]:
    return ClinicalRepository(session).get_transfers(subject_id, limit=limit, offset=offset)


@router.get(
    "/{subject_id}/services",
    response_model=PaginatedResponse[ServiceItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped hospital service handoffs",
)
def get_patient_services(
    subject_id: SubjectIdParam,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[ServiceItem]:
    return ClinicalRepository(session).get_services(subject_id, limit=limit, offset=offset)


@router.get(
    "/{subject_id}/microbiology",
    response_model=PaginatedResponse[MicrobiologyItem],
    dependencies=[Depends(require_patient_access)],
    summary="Retrieve patient-scoped microbiology culture and susceptibility records",
)
def get_patient_microbiology(
    subject_id: SubjectIdParam,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[MicrobiologyItem]:
    return ClinicalRepository(session).get_microbiology(subject_id, limit=limit, offset=offset)


@router.get(
    "/{subject_id}/summary-preview",
    response_model=LongitudinalSummaryResponse,
    dependencies=[Depends(rate_limit_clinical_ai)],
    summary="Phase 3A longitudinal summary foundation (local Ollama with deterministic fallback)",
)
def get_patient_summary_preview(
    subject_id: SubjectIdParam,
    use_llm: bool = Query(
        default=True,
        description="Set false to force deterministic structured fallback without calling Ollama.",
    ),
    auth: AuthContext = Depends(require_patient_generation_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> LongitudinalSummaryResponse:
    service = LongitudinalSummaryService(session, settings=settings, ollama_client=ollama)
    result = service.generate_summary(subject_id, use_llm=use_llm)
    AuditService(db=session, settings=settings).record_event(
        action="clinical.summary.generated",
        resource_type="patient",
        resource_id=str(subject_id),
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth.user_id,
        actor_role=auth.role,
        http_status=200,
        details={"endpoint": "summary_preview", "generation_mode": result.generation_mode},
        critical=False,
    )
    return result
