"""Phase 3B Clinical Intelligence endpoints under `/api/v1/patients/{subject_id}/...`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep, get_embedding_provider, get_ollama_client
from backend.core.config import AppSettings, get_app_settings
from backend.core.rate_limit import rate_limit_clinical_ai
from backend.core.rbac import require_patient_access, require_patient_generation_access
from backend.core.security import AuthContext
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embeddings import EmbeddingProvider
from backend.schemas.clinical import LabEventItem
from backend.schemas.common import PaginatedResponse
from backend.schemas.intelligence import (
    ClinicianAnswerResponse,
    ClinicianQuestionRequest,
    HandoffSummaryResponse,
    LabCatalogItem,
    LabRecentItem,
    LabTestTrendResponse,
)
from backend.services.audit_service import AuditService
from backend.services.handoff_service import ClinicalHandoffService
from backend.services.lab_trends_service import LabTrendsService
from backend.services.qa_service import ClinicianQAService

router = APIRouter(
    prefix="/patients",
    tags=["Clinical Intelligence"],
    dependencies=[Depends(require_patient_access)],
)

SubjectIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV patient subject_id")]
ItemIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV d_labitems itemid")]
LimitParam = Annotated[int, Query(ge=1, le=200, description="Maximum items per page")]
OffsetParam = Annotated[int, Query(ge=0, description="Zero-based pagination offset")]
HadmFilterParam = Annotated[int | None, Query(gt=0, description="Optional hospital admission filter")]


@router.get(
    "/{subject_id}/handoff-summary",
    response_model=HandoffSummaryResponse,
    dependencies=[Depends(rate_limit_clinical_ai)],
    summary="Generate complete patient-scoped longitudinal clinical handoff summary",
)
def get_handoff_summary(
    subject_id: SubjectIdParam,
    use_llm: bool = Query(
        default=True,
        description="Use local Ollama synthesis when available (deterministic fallback on failure).",
    ),
    auth: AuthContext = Depends(require_patient_generation_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> HandoffSummaryResponse:
    service = ClinicalHandoffService(session, settings=settings, ollama_client=ollama)
    result = service.generate_handoff_summary(subject_id, use_llm=use_llm)
    AuditService(db=session, settings=settings).record_event(
        action="clinical.summary.generated",
        resource_type="patient",
        resource_id=str(subject_id),
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth.user_id,
        actor_role=auth.role,
        http_status=200,
        details={"endpoint": "handoff_summary", "generation_mode": result.generation_mode},
        critical=False,
    )
    return result


@router.get(
    "/{subject_id}/labs/history",
    response_model=PaginatedResponse[LabEventItem],
    summary="Retrieve patient-scoped laboratory history with date-range filtering and pagination",
)
def get_lab_history(
    subject_id: SubjectIdParam,
    start_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 start timestamp"),
    end_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 end timestamp"),
    itemid: Annotated[int | None, Query(gt=0)] = None,
    hadm_id: HadmFilterParam = None,
    abnormal_only: bool = False,
    ascending: bool = True,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[LabEventItem]:
    return LabTrendsService(session).get_history(
        subject_id,
        start_time=start_time,
        end_time=end_time,
        itemid=itemid,
        hadm_id=hadm_id,
        abnormal_only=abnormal_only,
        ascending=ascending,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{subject_id}/labs/recent",
    response_model=PaginatedResponse[LabRecentItem],
    summary="Retrieve the most recent recorded result per distinct laboratory test",
)
def get_recent_labs(
    subject_id: SubjectIdParam,
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[LabRecentItem]:
    return LabTrendsService(session).get_recent(
        subject_id,
        hadm_id=hadm_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{subject_id}/labs/trends",
    response_model=PaginatedResponse[LabCatalogItem],
    summary="List available laboratory tests for this patient with counts and latest values",
)
def list_lab_trends(
    subject_id: SubjectIdParam,
    start_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 start timestamp"),
    end_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 end timestamp"),
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 50,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> PaginatedResponse[LabCatalogItem]:
    return LabTrendsService(session).list_trends_catalog(
        subject_id,
        start_time=start_time,
        end_time=end_time,
        hadm_id=hadm_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{subject_id}/labs/trends/{itemid}",
    response_model=LabTestTrendResponse,
    summary="Retrieve chronological trend series and source-grounded deltas for one laboratory itemid",
)
def get_lab_test_trend(
    subject_id: SubjectIdParam,
    itemid: ItemIdParam,
    start_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 start timestamp"),
    end_time: datetime | None = Query(default=None, description="Inclusive ISO-8601 end timestamp"),
    hadm_id: HadmFilterParam = None,
    limit: LimitParam = 100,
    offset: OffsetParam = 0,
    session: Session = Depends(get_db_session_dep),
) -> LabTestTrendResponse:
    return LabTrendsService(session).get_test_trend(
        subject_id,
        itemid,
        start_time=start_time,
        end_time=end_time,
        hadm_id=hadm_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{subject_id}/ask",
    response_model=ClinicianAnswerResponse,
    dependencies=[Depends(rate_limit_clinical_ai)],
    summary="Answer a clinician question strictly from patient-scoped hybrid SQL + pgvector evidence",
)
def ask_patient_question(
    subject_id: SubjectIdParam,
    payload: ClinicianQuestionRequest,
    auth: AuthContext = Depends(require_patient_generation_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
) -> ClinicianAnswerResponse:
    service = ClinicianQAService(
        session,
        settings=settings,
        ollama_client=ollama,
        embedding_provider=embedding_provider,
    )
    result = service.answer_question(subject_id, payload)
    AuditService(db=session, settings=settings).record_event(
        action="clinical.qa.requested",
        resource_type="patient",
        resource_id=str(subject_id),
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth.user_id,
        actor_role=auth.role,
        http_status=200,
        details={
            "answer_status": result.answer_status,
            "generation_mode": result.generation_mode,
        },
        critical=False,
    )
    return result
