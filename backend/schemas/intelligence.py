"""Pydantic schemas for Phase 3B Clinical Intelligence Layer.

Covers:
- Traceable provenance (`EvidenceItem`) clearly separating database facts,
  LLM summaries, missing information, and derived observations.
- Longitudinal Clinical Handoff Summary (`HandoffSummaryResponse`).
- Laboratory Trend Analysis (`LabTestTrendSummary`, `LabCatalogItem`, `LabRecentItem`).
- Clinician Question Answering (`ClinicianQuestionRequest`, `ClinicianAnswerResponse`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import PaginationMeta


class EvidenceItem(BaseModel):
    """Verifiable record-level provenance pointer back to PostgreSQL."""

    source_table: str
    source_record_id: str
    source_reference: str
    subject_id: int
    hadm_id: int | None = None
    stay_id: int | None = None
    event_time: str | None = None
    description: str
    value: str | None = None
    unit: str | None = None
    evidence_kind: Literal["database_fact"] = "database_fact"


# ==============================================================================
# 1. Clinical Handoff Summary Schemas
# ==============================================================================


class HandoffSummaryContent(BaseModel):
    """Structured longitudinal handoff summary validated via Pydantic."""

    patient_overview: str = Field(min_length=1)
    admission_history: list[str] = Field(default_factory=list)
    diagnoses_and_codes: list[str] = Field(default_factory=list)
    medication_history: list[str] = Field(default_factory=list)
    laboratory_history_and_changes: list[str] = Field(default_factory=list)
    procedures: list[str] = Field(default_factory=list)
    icu_stays: list[str] = Field(default_factory=list)
    transfers_and_services: list[str] = Field(default_factory=list)
    missing_or_unavailable_information: list[str] = Field(default_factory=list)
    derived_observations: list[str] = Field(default_factory=list)
    cited_references: list[str] = Field(default_factory=list)


class HandoffSummaryResponse(BaseModel):
    """Complete doctor-facing handoff response distinguishing facts, summaries, and gaps."""

    subject_id: int
    generation_mode: Literal["ollama_local", "deterministic_fallback"]
    model_used: str | None = None
    fallback_reason: str | None = None
    notes_module_available: bool = False
    historical_medication_disclaimer: str
    dataset_limitations: list[str] = Field(default_factory=list)
    summary: HandoffSummaryContent
    database_facts_summary: dict[str, int] = Field(default_factory=dict)
    evidence: list[EvidenceItem] = Field(default_factory=list)


# ==============================================================================
# 2. Laboratory Trend Analysis Schemas
# ==============================================================================


class LabTrendPoint(BaseModel):
    """Single chronological laboratory measurement preserving missingness and source flags."""

    labevent_id: int
    subject_id: int
    hadm_id: int | None = None
    charttime: datetime
    storetime: datetime | None = None
    value: str | None = None
    valuenum: float | None = None
    valueuom: str | None = None
    ref_range_lower: float | None = None
    ref_range_upper: float | None = None
    source_abnormal_flag: str | None = None
    derived_range_status: Literal[
        "within_source_ref_range",
        "below_source_ref_range",
        "above_source_ref_range",
        "unavailable_missing_ref_range_or_numeric",
    ]
    is_missing_numeric: bool
    has_duplicate_charttime: bool
    source_reference: str


class LabTestTrendResponse(BaseModel):
    """Aggregated chronological laboratory trend for a single itemid & patient."""

    subject_id: int
    itemid: int
    label: str | None = None
    fluid: str
    category: str
    total_measurements: int
    numeric_measurements: int
    missing_numeric_count: int
    duplicate_timestamp_count: int
    source_abnormal_count: int
    units_observed: list[str] = Field(default_factory=list)
    unit_consistency: Literal["consistent", "mixed_units", "missing_units", "no_measurements"]
    earliest_charttime: datetime | None = None
    latest_charttime: datetime | None = None
    earliest_valuenum: float | None = None
    latest_valuenum: float | None = None
    derived_absolute_delta: float | None = None
    derived_trend_direction: Literal[
        "increased",
        "decreased",
        "unchanged",
        "not_computed_insufficient_or_mixed_units",
    ]
    missing_data_notes: list[str] = Field(default_factory=list)
    pagination: PaginationMeta
    points: list[LabTrendPoint] = Field(default_factory=list)


class LabCatalogItem(BaseModel):
    """Patient-specific summary of an available laboratory test for trend selection."""

    itemid: int
    label: str | None = None
    fluid: str
    category: str
    measurement_count: int
    numeric_count: int
    source_abnormal_count: int
    earliest_charttime: datetime
    latest_charttime: datetime
    latest_value: str | None = None
    latest_valuenum: float | None = None
    latest_unit: str | None = None


class LabRecentItem(BaseModel):
    """Most recent recorded result per laboratory itemid for rapid clinical review."""

    labevent_id: int
    subject_id: int
    hadm_id: int | None = None
    itemid: int
    label: str | None = None
    fluid: str
    category: str
    charttime: datetime
    value: str | None = None
    valuenum: float | None = None
    valueuom: str | None = None
    ref_range_lower: float | None = None
    ref_range_upper: float | None = None
    source_abnormal_flag: str | None = None
    derived_range_status: str
    source_reference: str


# ==============================================================================
# 3. Clinician Q&A Schemas
# ==============================================================================


class ClinicianQuestionRequest(BaseModel):
    """Validated clinician question payload scoped to a patient."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        min_length=3,
        max_length=500,
        description="Clinician question about this patient's structured longitudinal history.",
    )
    hadm_id: int | None = Field(
        default=None,
        gt=0,
        description="Optional hospital admission scope within the patient's record.",
    )
    use_llm: bool = Field(
        default=True,
        description="Use local Ollama synthesis when available (falls back deterministically on error).",
    )
    retrieval_mode: Literal["auto", "sql", "vector", "hybrid"] = Field(
        default="auto",
        description="Retrieval strategy: 'auto' (query-routed SQL vs hybrid), 'sql', 'vector', or 'hybrid'.",
    )

    @field_validator("question")
    @classmethod
    def strip_and_validate_question(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 3:
            raise ValueError("Question must contain at least 3 non-whitespace characters.")
        return cleaned


class LLMQuestionAnswerPayload(BaseModel):
    """Strict Pydantic schema enforced on local Ollama JSON output for clinician Q&A."""

    answer: str = Field(min_length=1)
    answer_status: Literal["supported", "partially_supported", "insufficient_evidence"]
    direct_database_facts: list[str] = Field(default_factory=list)
    derived_observations: list[str] = Field(default_factory=list)
    missing_or_unavailable_information: list[str] = Field(default_factory=list)
    cited_references: list[str] = Field(default_factory=list)


class ClinicianAnswerResponse(BaseModel):
    """Grounded clinician Q&A response with provenance and explicit evidence boundaries."""

    subject_id: int
    hadm_id_filter: int | None = None
    routed_domains: list[str] = Field(default_factory=list)
    answer_status: Literal["supported", "partially_supported", "insufficient_evidence"]
    generation_mode: Literal["ollama_local", "deterministic_fallback", "insufficient_evidence_guard"]
    model_used: str | None = None
    fallback_reason: str | None = None
    answer: str
    direct_database_facts: list[str] = Field(default_factory=list)
    derived_observations: list[str] = Field(default_factory=list)
    missing_or_unavailable_information: list[str] = Field(default_factory=list)
    cited_references: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    dataset_limitations: list[str] = Field(default_factory=list)
    retrieval_metadata: dict[str, Any] | None = Field(
        default=None,
        description="Optional Phase 4C hybrid retrieval diagnostics (mode, intent, counts, timings, fallback).",
    )
