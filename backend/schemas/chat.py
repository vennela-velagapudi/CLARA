"""Pydantic v2 request/response schemas for Phase 3D Patient-Specific Chatbot."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.intelligence import EvidenceItem


class PatientChatMessageRequest(BaseModel):
    """Clinician chat message strictly scoped to the route's subject_id."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=3, max_length=500)
    hadm_id: int | None = Field(default=None, gt=0)
    use_llm: bool = Field(
        default=True,
        description="Use local Ollama synthesis when available (falls back deterministically).",
    )

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Chat message must be at least 3 non-whitespace characters.")
        return cleaned


class PatientChatMessageItem(BaseModel):
    """Single persisted message belonging strictly to one patient's chat session."""

    message_id: int
    session_id: int
    subject_id: int
    role: Literal["user", "assistant"]
    content: str
    answer_status: Literal["supported", "partially_supported", "insufficient_evidence"] | None = None
    generation_mode: Literal[
        "ollama_local", "deterministic_fallback", "insufficient_evidence_guard"
    ] | None = None
    model_used: str | None = None
    fallback_reason: str | None = None
    routed_domains: list[str] = Field(default_factory=list)
    direct_database_facts: list[str] = Field(default_factory=list)
    derived_observations: list[str] = Field(default_factory=list)
    missing_or_unavailable_information: list[str] = Field(default_factory=list)
    cited_references: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    created_at: datetime


class PatientChatHistoryResponse(BaseModel):
    """Persistent conversation history strictly scoped to a single clinician and patient."""

    session_id: int
    subject_id: int
    owner_user_id: int | None = None
    created_at: datetime
    updated_at: datetime
    message_count: int
    messages: list[PatientChatMessageItem]
    dataset_limitations: list[str]


class PatientChatTurnResponse(BaseModel):
    """Persisted user prompt and grounded CLARA response for a single patient chat turn."""

    session_id: int
    subject_id: int
    owner_user_id: int | None = None
    user_message: PatientChatMessageItem
    assistant_message: PatientChatMessageItem
    dataset_limitations: list[str]


class PatientChatClearResponse(BaseModel):
    """Confirmation that only the caller's target patient chat messages were cleared."""

    session_id: int
    subject_id: int
    owner_user_id: int | None = None
    cleared_messages_count: int
    status: Literal["cleared"] = "cleared"
