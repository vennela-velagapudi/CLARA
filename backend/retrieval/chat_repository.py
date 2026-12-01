"""Strictly clinician-owned, patient-scoped repository for persistent chatbot sessions.

Isolation & ownership guarantees (Phase 3D + Phase 6C):
- Validates `subject_id` exists in `patients` before reading or writing.
- Every clinician-owned session is uniquely scoped to `(owner_user_id, subject_id)` and
  `is_legacy == False`.
- Pre-Phase-6C legacy sessions (`is_legacy == True, owner_user_id IS NULL`) are strictly
  preserved and NEVER returned, modified, deleted, or claimed by normal chat endpoints.
- Every message read/write/clear filters explicitly by `subject_id`, `session_id`, AND
  `owner_user_id`, reinforced by PostgreSQL & SQLite composite foreign keys
  `(session_id, subject_id)` and `(session_id, subject_id, owner_user_id)`.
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
    """Parameterized, strictly owner- and patient-isolated persistence for chatbot sessions."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _require_patient(self, subject_id: int) -> Patient:
        patient = self.session.execute(
            select(Patient).where(Patient.subject_id == subject_id)
        ).scalar_one_or_none()
        if patient is None:
            raise PatientNotFoundError(subject_id)
        return patient

    @staticmethod
    def _owner_filter_session(owner_user_id: int | None):
        if owner_user_id is None:
            return PatientChatSession.owner_user_id.is_(None)
        return PatientChatSession.owner_user_id == owner_user_id

    @staticmethod
    def _owner_filter_message(owner_user_id: int | None):
        if owner_user_id is None:
            return PatientChatMessage.owner_user_id.is_(None)
        return PatientChatMessage.owner_user_id == owner_user_id

    def get_or_create_session(
        self,
        subject_id: int,
        *,
        owner_user_id: int | None = None,
    ) -> PatientChatSession:
        """Return the dedicated non-legacy chat session for `(owner_user_id, subject_id)`."""
        self._require_patient(subject_id)
        existing = self.session.execute(
            select(PatientChatSession).where(
                PatientChatSession.subject_id == subject_id,
                self._owner_filter_session(owner_user_id),
                PatientChatSession.is_legacy.is_(False),
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        now = datetime.now(timezone.utc)
        chat_session = PatientChatSession(
            subject_id=subject_id,
            owner_user_id=owner_user_id,
            is_legacy=False,
            created_at=now,
            updated_at=now,
        )
        self.session.add(chat_session)
        try:
            self.session.commit()
            self.session.refresh(chat_session)
        except Exception:
            self.session.rollback()
            # Handle race condition if another concurrent request created the same owned session.
            existing = self.session.execute(
                select(PatientChatSession).where(
                    PatientChatSession.subject_id == subject_id,
                    self._owner_filter_session(owner_user_id),
                    PatientChatSession.is_legacy.is_(False),
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing
            raise
        return chat_session

    def get_owned_session_by_id(
        self,
        session_id: int,
        *,
        subject_id: int,
        owner_user_id: int | None,
    ) -> PatientChatSession | None:
        """Fetch a session ONLY if it matches `(session_id, subject_id, owner_user_id)` and is not legacy."""
        return self.session.execute(
            select(PatientChatSession).where(
                PatientChatSession.session_id == session_id,
                PatientChatSession.subject_id == subject_id,
                self._owner_filter_session(owner_user_id),
                PatientChatSession.is_legacy.is_(False),
            )
        ).scalar_one_or_none()

    def list_messages(
        self,
        subject_id: int,
        session_id: int,
        *,
        owner_user_id: int | None = None,
        limit: int = 200,
    ) -> list[PatientChatMessage]:
        """List chronological messages strictly belonging to `(session_id, subject_id, owner_user_id)`."""
        stmt = (
            select(PatientChatMessage)
            .where(
                PatientChatMessage.subject_id == subject_id,
                PatientChatMessage.session_id == session_id,
                self._owner_filter_message(owner_user_id),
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
        owner_user_id: int | None = None,
        max_messages: int = 6,
    ) -> list[PatientChatMessage]:
        """Return the most recent `max_messages` strictly for `(session_id, subject_id, owner_user_id)`."""
        stmt = (
            select(PatientChatMessage)
            .where(
                PatientChatMessage.subject_id == subject_id,
                PatientChatMessage.session_id == session_id,
                self._owner_filter_message(owner_user_id),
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
        owner_user_id: int | None = None,
        user_content: str,
        answer: ClinicianAnswerResponse,
    ) -> tuple[PatientChatMessage, PatientChatMessage]:
        """Persist a user message and grounded assistant response under `(session_id, subject_id, owner_user_id)`."""
        if chat_session.is_legacy:
            raise PermissionError("Refused chat write: legacy chat sessions are read-protected.")
        if chat_session.subject_id != subject_id:
            raise ValueError("Refused cross-patient chat write: session subject_id mismatch.")
        if chat_session.owner_user_id != owner_user_id:
            raise PermissionError("Refused cross-clinician chat write: session owner mismatch.")
        if answer.subject_id != subject_id:
            raise ValueError("Refused cross-patient chat write: answer subject_id mismatch.")
        for ev in answer.evidence:
            if ev.subject_id != subject_id:
                raise ValueError("Refused cross-patient chat write: evidence subject_id mismatch.")

        now = datetime.now(timezone.utc)
        user_msg = PatientChatMessage(
            session_id=chat_session.session_id,
            subject_id=subject_id,
            owner_user_id=owner_user_id,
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
            owner_user_id=owner_user_id,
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

    def clear_messages(
        self,
        subject_id: int,
        chat_session: PatientChatSession,
        *,
        owner_user_id: int | None = None,
    ) -> int:
        """Delete ONLY messages belonging to `(chat_session.session_id, subject_id, owner_user_id)`."""
        if chat_session.is_legacy:
            raise PermissionError("Refused chat clear: legacy chat sessions cannot be cleared.")
        if chat_session.subject_id != subject_id:
            raise ValueError("Refused cross-patient chat clear: session subject_id mismatch.")
        if chat_session.owner_user_id != owner_user_id:
            raise PermissionError("Refused cross-clinician chat clear: session owner mismatch.")

        stmt = delete(PatientChatMessage).where(
            PatientChatMessage.subject_id == subject_id,
            PatientChatMessage.session_id == chat_session.session_id,
            self._owner_filter_message(owner_user_id),
        )
        try:
            result = self.session.execute(stmt)
            chat_session.updated_at = datetime.now(timezone.utc)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return int(result.rowcount or 0)
