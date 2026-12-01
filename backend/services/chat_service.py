"""Clinician-owned, patient-specific persistent chatbot orchestration service (Phase 3D + 6C).

Reuses ClinicianQAService, ClinicalRepository, LabTrendRepository, and local OllamaClient
while enforcing strict `(owner_user_id, subject_id)` ownership isolation and legacy protection.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.logging import get_logger
from backend.db.models import PatientChatMessage
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.chat_repository import PatientChatRepository
from backend.retrieval.clinical_formatters import build_dataset_limitations
from backend.retrieval.embeddings import EmbeddingProvider
from backend.schemas.chat import (
    PatientChatClearResponse,
    PatientChatHistoryResponse,
    PatientChatMessageItem,
    PatientChatMessageRequest,
    PatientChatTurnResponse,
)
from backend.schemas.intelligence import ClinicianQuestionRequest, EvidenceItem
from backend.services.qa_service import ClinicianQAService

logger = get_logger("services.chat")


def _to_message_item(row: PatientChatMessage) -> PatientChatMessageItem:
    evidence_items = [EvidenceItem.model_validate(ev) for ev in (row.evidence_json or [])]
    return PatientChatMessageItem(
        message_id=row.message_id,
        session_id=row.session_id,
        subject_id=row.subject_id,
        role=row.role,  # type: ignore[arg-type]
        content=row.content,
        answer_status=row.answer_status,  # type: ignore[arg-type]
        generation_mode=row.generation_mode,  # type: ignore[arg-type]
        model_used=row.model_used,
        fallback_reason=row.fallback_reason,
        routed_domains=list(row.routed_domains_json or []),
        direct_database_facts=list(row.direct_facts_json or []),
        derived_observations=list(row.derived_observations_json or []),
        missing_or_unavailable_information=list(row.missing_info_json or []),
        cited_references=list(row.cited_references_json or []),
        evidence=evidence_items,
        created_at=row.created_at,
    )


class PatientChatService:
    """Strictly clinician-owned, patient-isolated conversational assistant."""

    def __init__(
        self,
        session: Session,
        *,
        settings: AppSettings | None = None,
        ollama_client: OllamaClient | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.settings = settings or get_app_settings()
        self.chat_repo = PatientChatRepository(session)
        self.qa_service = ClinicianQAService(
            session,
            settings=self.settings,
            ollama_client=ollama_client,
            embedding_provider=embedding_provider,
        )

    def get_history(
        self,
        subject_id: int,
        *,
        owner_user_id: int | None = None,
    ) -> PatientChatHistoryResponse:
        """Fetch or initialize the caller's isolated persistent chat history for `subject_id`."""
        chat_session = self.chat_repo.get_or_create_session(
            subject_id,
            owner_user_id=owner_user_id,
        )
        rows = self.chat_repo.list_messages(
            subject_id,
            chat_session.session_id,
            owner_user_id=owner_user_id,
        )
        items = [_to_message_item(r) for r in rows]
        logger.info(
            "Loaded patient chat history (session_id=%s, owner_user_id=%s, message_count=%s).",
            chat_session.session_id,
            owner_user_id,
            len(items),
        )
        return PatientChatHistoryResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            owner_user_id=chat_session.owner_user_id,
            created_at=chat_session.created_at,
            updated_at=chat_session.updated_at,
            message_count=len(items),
            messages=items,
            dataset_limitations=build_dataset_limitations(retrieval_mode="hybrid"),
        )

    def get_session_history_by_id(
        self,
        subject_id: int,
        session_id: int,
        *,
        owner_user_id: int | None = None,
    ) -> PatientChatHistoryResponse:
        """Return chat history by explicit `session_id` ONLY when owned by `(owner_user_id, subject_id)`."""
        chat_session = self.chat_repo.get_owned_session_by_id(
            session_id,
            subject_id=subject_id,
            owner_user_id=owner_user_id,
        )
        if chat_session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found.",
            )
        rows = self.chat_repo.list_messages(
            subject_id,
            chat_session.session_id,
            owner_user_id=owner_user_id,
        )
        items = [_to_message_item(r) for r in rows]
        return PatientChatHistoryResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            owner_user_id=chat_session.owner_user_id,
            created_at=chat_session.created_at,
            updated_at=chat_session.updated_at,
            message_count=len(items),
            messages=items,
            dataset_limitations=build_dataset_limitations(retrieval_mode="hybrid"),
        )

    def send_message(
        self,
        subject_id: int,
        request: PatientChatMessageRequest,
        *,
        owner_user_id: int | None = None,
    ) -> PatientChatTurnResponse:
        """Process a clinician chat message strictly under `(owner_user_id, subject_id)`."""
        chat_session = self.chat_repo.get_or_create_session(
            subject_id,
            owner_user_id=owner_user_id,
        )

        # Load recent context strictly from THIS clinician's session for THIS patient.
        recent_rows = self.chat_repo.get_recent_messages(
            subject_id,
            chat_session.session_id,
            owner_user_id=owner_user_id,
            max_messages=6,
        )
        conversation_history: list[dict[str, Any]] = [
            {
                "role": row.role,
                "content": row.content[:350],
                "routed_domains": list(row.routed_domains_json or []),
            }
            for row in recent_rows
        ]

        qa_req = ClinicianQuestionRequest(
            question=request.message,
            hadm_id=request.hadm_id,
            use_llm=request.use_llm,
        )
        answer = self.qa_service.answer_question(
            subject_id,
            qa_req,
            conversation_history=conversation_history or None,
        )

        user_row, assistant_row = self.chat_repo.append_turn(
            subject_id,
            chat_session,
            owner_user_id=owner_user_id,
            user_content=request.message,
            answer=answer,
        )
        logger.info(
            "Persisted patient chat turn (session_id=%s, owner_user_id=%s, answer_status=%s, mode=%s, evidence_count=%s).",
            chat_session.session_id,
            owner_user_id,
            answer.answer_status,
            answer.generation_mode,
            len(answer.evidence),
        )
        return PatientChatTurnResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            owner_user_id=chat_session.owner_user_id,
            user_message=_to_message_item(user_row),
            assistant_message=_to_message_item(assistant_row),
            dataset_limitations=answer.dataset_limitations,
        )

    def clear_history(
        self,
        subject_id: int,
        *,
        owner_user_id: int | None = None,
    ) -> PatientChatClearResponse:
        """Clear ONLY this clinician's chat history for `subject_id` without touching any other session."""
        chat_session = self.chat_repo.get_or_create_session(
            subject_id,
            owner_user_id=owner_user_id,
        )
        cleared = self.chat_repo.clear_messages(
            subject_id,
            chat_session,
            owner_user_id=owner_user_id,
        )
        logger.info(
            "Cleared patient chat history (session_id=%s, owner_user_id=%s, cleared_count=%s).",
            chat_session.session_id,
            owner_user_id,
            cleared,
        )
        return PatientChatClearResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            owner_user_id=chat_session.owner_user_id,
            cleared_messages_count=cleared,
            status="cleared",
        )
