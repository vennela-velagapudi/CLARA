"""Phase 4C Hybrid SQL + pgvector Retrieval endpoint under `/api/v1/patients/{subject_id}/retrieve`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep, get_embedding_provider
from backend.core.config import AppSettings, get_app_settings
from backend.core.security import require_clinical_access
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.hybrid_retrieval import HybridRetrievalService
from backend.schemas.retrieval import HybridRetrievalRequest, HybridRetrievalResponse

router = APIRouter(
    prefix="/patients",
    tags=["Hybrid Retrieval"],
    dependencies=[Depends(require_clinical_access)],
)

SubjectIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV patient subject_id")]


@router.post(
    "/{subject_id}/retrieve",
    response_model=HybridRetrievalResponse,
    summary="Execute patient-scoped SQL, pgvector semantic, or fused hybrid clinical retrieval",
)
def retrieve_patient_evidence(
    subject_id: SubjectIdParam,
    payload: HybridRetrievalRequest,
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
    return service.retrieve(subject_id, payload)
