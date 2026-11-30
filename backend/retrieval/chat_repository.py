"""Strictly patient-scoped repository for persistent patient chatbot sessions and messages.

Isolation guarantees:
- Validates `subject_id` exists in `patients` before reading or writing.
- Every query filters explicitly by BOTH `subject_id` and `session_id`.
- Rejects any attempt to save a message or evidence item under a mismatched `subject_id`
  (enforced both in application logic and via PostgreSQL composite FK `(session_id, subject_id)`).
- Never logs clinical message content or retrieved patient data.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.core.exceptions import PatientNotFoundError
from backend.db.models import Patient, PatientChatMessage, PatientChatSession
from backend.schemas.intelligence import ClinicianAnswerResponse


class PatientChatRepository:
    """Parameterized, strictly patient-isolated persistence for chatbot conversations."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _require_patient(self, subject_id: int) -> Patient:
        patient = self.session.execute(
            select(Patient).where(Patient.subject_id == subject_id)
        ).scalar_one_or_none()
        if patient is None:
            raise PatientNotFoundError(subject_id)
        return patient

    def get_or_create_session(self, subject_id: int) -> PatientChatSession:
        """Return the dedicated chat session for `subject_id`, creating it if absent."""
        self._require_patient(subject_id)
        existing = self.session.execute(
            select(PatientChatSession).where(PatientChatSession.subject_id == subject_id)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        now = datetime.now(timezone.utc)
        chat_session = PatientChatSession(
            subject_id=subject_id,
            created_at=now,
            updated_at=now,
        )
        self.session.add(chat_session)
        try:
            self.session.commit()
            self.session.refresh(chat_session)
        except Exception:
            self.session.rollback()
            # Handle race condition if another concurrent request created the session first.
            existing = self.session.execute(
                select(PatientChatSession).where(PatientChatSession.subject_id == subject_id)
            ).scalar_one_or_none()
            if existing is not None:
                return existing
            raise
        return chat_session

    def list_messages(
        self,
        subject_id: int,
        session_id: int,
        *,
        limit: int = 200,
    ) -> list[PatientChatMessage]:
        """List chronological messages strictly belonging to `(session_id, subject_id)`."""
        stmt = (
            select(PatientChatMessage)
            .where(
                PatientChatMessage.subject_id == subject_id,
                PatientChatMessage.session_id == session_id,
            )
            .order_by(PatientChatMessage.created_at.asc(), PatientChatMessage.message_id.asc())
            .limit(limit)
        )
        return list(self.session.execute(stmt).scalars().all())

    def get_recent_messages(
        self,
        subject_id: int,
        session_id: int,
        *,
        max_messages: int = 6,
    ) -> list[PatientChatMessage]:
        """Return the most recent `max_messages` strictly for `(session_id, subject_id)` in chronological order."""
        stmt = (
            select(PatientChatMessage)
            .where(
                PatientChatMessage.subject_id == subject_id,
                PatientChatMessage.session_id == session_id,
            )
            .order_by(PatientChatMessage.message_id.desc())
            .limit(max_messages)
        )
        rows = list(self.session.execute(stmt).scalars().all())
        rows.reverse()
        return rows

    def append_turn(
        self,
        subject_id: int,
        chat_session: PatientChatSession,
        *,
        user_content: str,
        answer: ClinicianAnswerResponse,
    ) -> tuple[PatientChatMessage, PatientChatMessage]:
        """Persist a user message and grounded assistant response strictly under `(session_id, subject_id)`."""
        if chat_session.subject_id != subject_id:
            raise ValueError("Refused cross-patient chat write: session subject_id mismatch.")
        if answer.subject_id != subject_id:
            raise ValueError("Refused cross-patient chat write: answer subject_id mismatch.")
        for ev in answer.evidence:
            if ev.subject_id != subject_id:
                raise ValueError("Refused cross-patient chat write: evidence subject_id mismatch.")

        now = datetime.now(timezone.utc)
        user_msg = PatientChatMessage(
            session_id=chat_session.session_id,
            subject_id=subject_id,
            role="user",
            content=user_content,
            routed_domains_json=[],
            direct_facts_json=[],
            derived_observations_json=[],
            missing_info_json=[],
            cited_references_json=[],
            evidence_json=[],
            created_at=now,
        )
        assistant_msg = PatientChatMessage(
            session_id=chat_session.session_id,
            subject_id=subject_id,
            role="assistant",
            content=answer.answer,
            answer_status=answer.answer_status,
            generation_mode=answer.generation_mode,
            model_used=answer.model_used,
            fallback_reason=answer.fallback_reason,
            routed_domains_json=list(answer.routed_domains),
            direct_facts_json=list(answer.direct_database_facts),
            derived_observations_json=list(answer.derived_observations),
            missing_info_json=list(answer.missing_or_unavailable_information),
            cited_references_json=list(answer.cited_references),
            evidence_json=[ev.model_dump(mode="json") for ev in answer.evidence],
            created_at=now,
        )
        chat_session.updated_at = now
        self.session.add(user_msg)
        self.session.add(assistant_msg)
        try:
            self.session.commit()
            self.session.refresh(user_msg)
            self.session.refresh(assistant_msg)
        except Exception:
            self.session.rollback()
            raise
        return user_msg, assistant_msg

    def clear_messages(self, subject_id: int, chat_session: PatientChatSession) -> int:
        """Delete ONLY messages belonging to `(chat_session.session_id, subject_id)`."""
        if chat_session.subject_id != subject_id:
            raise ValueError("Refused cross-patient chat clear: session subject_id mismatch.")

        stmt = delete(PatientChatMessage).where(
            PatientChatMessage.subject_id == subject_id,
            PatientChatMessage.session_id == chat_session.session_id,
        )
        try:
            result = self.session.execute(stmt)
            chat_session.updated_at = datetime.now(timezone.utc)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return int(result.rowcount or 0)
