"""Phase 3D + Phase 6C Clinician-Owned Patient-Specific Chatbot endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep, get_embedding_provider, get_ollama_client
from backend.core.config import AppSettings, get_app_settings
from backend.core.rate_limit import rate_limit_clinical_chat
from backend.core.rbac import require_patient_chat_access
from backend.core.security import AuthContext
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embeddings import EmbeddingProvider
from backend.schemas.chat import (
    PatientChatClearResponse,
    PatientChatHistoryResponse,
    PatientChatMessageRequest,
    PatientChatTurnResponse,
)
from backend.services.audit_service import AuditService
from backend.services.chat_service import PatientChatService

router = APIRouter(
    prefix="/patients",
    tags=["Patient Chatbot"],
    dependencies=[Depends(require_patient_chat_access)],
)

SubjectIdParam = Annotated[int, Path(gt=0, description="MIMIC-IV patient subject_id")]
SessionIdParam = Annotated[int, Path(gt=0, description="Clinician-owned chat session_id")]


def _resolve_owner_user_id(auth_ctx: AuthContext) -> int | None:
    if auth_ctx.auth_mode == "jwt":
        if auth_ctx.user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated clinician identity is required for chat sessions.",
            )
        return auth_ctx.user_id
    return None


@router.get(
    "/{subject_id}/chat/history",
    response_model=PatientChatHistoryResponse,
    summary="Retrieve or initialize the caller's isolated persistent chat history for a single patient",
)
def get_patient_chat_history(
    subject_id: SubjectIdParam,
    auth_ctx: AuthContext = Depends(require_patient_chat_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> PatientChatHistoryResponse:
    service = PatientChatService(session, settings=settings, ollama_client=ollama)
    result = service.get_history(subject_id, owner_user_id=_resolve_owner_user_id(auth_ctx))
    AuditService(db=session, settings=settings).record_event(
        action="clinical.chat.accessed",
        resource_type="chat_session",
        resource_id=result.session_id,
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        http_status=200,
        details={"message_count": len(result.messages)},
        critical=False,
    )
    return result


@router.get(
    "/{subject_id}/chat/sessions/{session_id}",
    response_model=PatientChatHistoryResponse,
    summary="Retrieve a specific chat session by ID strictly if owned by the authenticated clinician",
)
def get_owned_patient_chat_session(
    subject_id: SubjectIdParam,
    session_id: SessionIdParam,
    auth_ctx: AuthContext = Depends(require_patient_chat_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> PatientChatHistoryResponse:
    service = PatientChatService(session, settings=settings, ollama_client=ollama)
    result = service.get_session_history_by_id(
        subject_id,
        session_id,
        owner_user_id=_resolve_owner_user_id(auth_ctx),
    )
    AuditService(db=session, settings=settings).record_event(
        action="clinical.chat.accessed",
        resource_type="chat_session",
        resource_id=result.session_id,
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        http_status=200,
        details={"message_count": len(result.messages)},
        critical=False,
    )
    return result


@router.post(
    "/{subject_id}/chat",
    response_model=PatientChatTurnResponse,
    dependencies=[Depends(rate_limit_clinical_chat)],
    summary="Send a patient-scoped chat message and persist the grounded CLARA response under the caller's session",
)
def post_patient_chat_message(
    subject_id: SubjectIdParam,
    payload: PatientChatMessageRequest,
    auth_ctx: AuthContext = Depends(require_patient_chat_access),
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
    result = service.send_message(
        subject_id,
        payload,
        owner_user_id=_resolve_owner_user_id(auth_ctx),
    )
    AuditService(db=session, settings=settings).record_event(
        action="clinical.chat.message_sent",
        resource_type="chat_session",
        resource_id=result.session_id,
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        http_status=200,
        details={
            "answer_status": result.assistant_message.answer_status,
            "generation_mode": result.assistant_message.generation_mode,
        },
        critical=False,
    )
    return result


@router.delete(
    "/{subject_id}/chat/history",
    response_model=PatientChatClearResponse,
    summary="Clear only the authenticated clinician's persistent chat history for this patient",
)
def delete_patient_chat_history(
    subject_id: SubjectIdParam,
    auth_ctx: AuthContext = Depends(require_patient_chat_access),
    session: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> PatientChatClearResponse:
    service = PatientChatService(session, settings=settings, ollama_client=ollama)
    result = service.clear_history(subject_id, owner_user_id=_resolve_owner_user_id(auth_ctx))
    AuditService(db=session, settings=settings).record_event(
        action="clinical.chat.cleared",
        resource_type="chat_session",
        resource_id=result.session_id,
        subject_id=subject_id,
        outcome="success",
        actor_user_id=auth_ctx.user_id,
        actor_role=auth_ctx.role,
        http_status=200,
        details={"cleared_messages_count": result.cleared_messages_count},
        critical=False,
    )
    return result
