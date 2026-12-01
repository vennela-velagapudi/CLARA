"""Phase 3D Patient-Specific Chatbot endpoints under `/api/v1/patients/{subject_id}/chat`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep, get_embedding_provider, get_ollama_client
from backend.core.config import AppSettings, get_app_settings
from backend.core.security import require_clinical_access
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embeddings import EmbeddingProvider
from backend.schemas.chat import (
    PatientChatClearResponse,
    PatientChatHistoryResponse,
    PatientChatMessageRequest,
    PatientChatTurnResponse,
)
from backend.services.chat_service import PatientChatService

router = APIRouter(
    prefix="/patients",
    tags=["Patient Chatbot"],
    dependencies=[Depends(require_clinical_access)],
)

SubjectIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV patient subject_id")]


@router.get(
    "/{subject_id}/chat/history",
    response_model=PatientChatHistoryResponse,
    summary="Retrieve or initialize the isolated persistent chat history for a single patient",
)
def get_patient_chat_history(
    subject_id: SubjectIdParam,
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> PatientChatHistoryResponse:
    service = PatientChatService(session, settings=settings, ollama_client=ollama)
    return service.get_history(subject_id)


@router.post(
    "/{subject_id}/chat",
    response_model=PatientChatTurnResponse,
    summary="Send a patient-scoped chat message and persist the grounded CLARA response",
)
def post_patient_chat_message(
    subject_id: SubjectIdParam,
    payload: PatientChatMessageRequest,
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
) -> PatientChatTurnResponse:
    service = PatientChatService(
        session,
        settings=settings,
        ollama_client=ollama,
        embedding_provider=embedding_provider,
    )
    return service.send_message(subject_id, payload)


@router.delete(
    "/{subject_id}/chat/history",
    response_model=PatientChatClearResponse,
    summary="Clear only the selected patient's persistent chat history",
)
def delete_patient_chat_history(
    subject_id: SubjectIdParam,
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> PatientChatClearResponse:
    service = PatientChatService(session, settings=settings, ollama_client=ollama)
    return service.clear_history(subject_id)
