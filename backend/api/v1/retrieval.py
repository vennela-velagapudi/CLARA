"""Phase 4C Hybrid SQL + pgvector Retrieval endpoint under `/api/v1/patients/{subject_id}/retrieve`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep, get_embedding_provider
from backend.core.config import AppSettings, get_app_settings
from backend.core.rate_limit import rate_limit_retrieval
from backend.core.rbac import require_patient_access
from backend.core.security import AuthContext
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.hybrid_retrieval import HybridRetrievalService
from backend.schemas.retrieval import HybridRetrievalRequest, HybridRetrievalResponse
from backend.services.audit_service import AuditService

router = APIRouter(
    prefix="/patients",
    tags=["Hybrid Retrieval"],
    dependencies=[Depends(require_patient_access)],
)

SubjectIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV patient subject_id")]


@router.post(
    "/{subject_id}/retrieve",
    response_model=HybridRetrievalResponse,
    dependencies=[Depends(rate_limit_retrieval)],
    summary="Execute patient-scoped SQL, pgvector semantic, or fused hybrid clinical retrieval",
)
def retrieve_patient_evidence(
    subject_id: SubjectIdParam,
    payload: HybridRetrievalRequest,
    auth: AuthContext = Depends(require_patient_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
) -> HybridRetrievalResponse:
    """Return strictly patient-isolated SQL results, pgvector results, fused evidence, and timings."""
    service = HybridRetrievalService(
        session,
        settings=settings,
        embedding_provider=embedding_provider,
    )
    result = service.retrieve(subject_id, payload)
    AuditService(db=session, settings=settings).record_event(
        action="clinical.retrieval.requested",
        resource_type="patient",
        resource_id=str(subject_id),
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth.user_id,
        actor_role=auth.role,
        http_status=200,
        details={
            "retrieval_mode": result.retrieval_mode,
            "fused_count": len(result.fused_evidence),
        },
        critical=False,
    )
    return result
