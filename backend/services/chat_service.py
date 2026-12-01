"""Patient-specific persistent chatbot orchestration service (Phase 3D).

Reuses ClinicianQAService, ClinicalRepository, LabTrendRepository, and local OllamaClient
while enforcing strict patient isolation and per-patient persistent conversation history.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.logging import get_logger
from backend.db.models import PatientChatMessage
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.chat_repository import PatientChatRepository
from backend.retrieval.embeddings import EmbeddingProvider
from backend.schemas.chat import (
    PatientChatClearResponse,
    PatientChatHistoryResponse,
    PatientChatMessageItem,
    PatientChatMessageRequest,
    PatientChatTurnResponse,
)
from backend.schemas.intelligence import ClinicianQuestionRequest, EvidenceItem
from backend.services.handoff_service import DATASET_LIMITATIONS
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
    """Strictly patient-isolated conversational assistant backed by PostgreSQL + local Ollama."""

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

    def get_history(self, subject_id: int) -> PatientChatHistoryResponse:
        """Fetch or initialize the isolated persistent chat history for `subject_id`."""
        chat_session = self.chat_repo.get_or_create_session(subject_id)
        rows = self.chat_repo.list_messages(subject_id, chat_session.session_id)
        items = [_to_message_item(r) for r in rows]
        logger.info(
            "Loaded patient chat history (session_id=%s, message_count=%s).",
            chat_session.session_id,
            len(items),
        )
        return PatientChatHistoryResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            created_at=chat_session.created_at,
            updated_at=chat_session.updated_at,
            message_count=len(items),
            messages=items,
            dataset_limitations=list(DATASET_LIMITATIONS),
        )

    def send_message(
        self,
        subject_id: int,
        request: PatientChatMessageRequest,
    ) -> PatientChatTurnResponse:
        """Process a clinician chat message strictly for `subject_id` and persist the turn."""
        chat_session = self.chat_repo.get_or_create_session(subject_id)

        # Load recent context strictly from THIS patient's session (zero cross-patient context).
        recent_rows = self.chat_repo.get_recent_messages(
            subject_id,
            chat_session.session_id,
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
            user_content=request.message,
            answer=answer,
        )
        logger.info(
            "Persisted patient chat turn (session_id=%s, answer_status=%s, mode=%s, evidence_count=%s).",
            chat_session.session_id,
            answer.answer_status,
            answer.generation_mode,
            len(answer.evidence),
        )
        return PatientChatTurnResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            user_message=_to_message_item(user_row),
            assistant_message=_to_message_item(assistant_row),
            dataset_limitations=list(DATASET_LIMITATIONS),
        )

    def clear_history(self, subject_id: int) -> PatientChatClearResponse:
        """Clear ONLY this patient's chat history without touching any other patient."""
        chat_session = self.chat_repo.get_or_create_session(subject_id)
        cleared = self.chat_repo.clear_messages(subject_id, chat_session)
        logger.info(
            "Cleared patient chat history (session_id=%s, cleared_count=%s).",
            chat_session.session_id,
            cleared,
        )
        return PatientChatClearResponse(
            session_id=chat_session.session_id,
            subject_id=chat_session.subject_id,
            cleared_messages_count=cleared,
            status="cleared",
        )
