"""Pydantic schemas for Phase 4C Hybrid SQL + Vector Retrieval Fusion."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.intelligence import EvidenceItem

RetrievalMode = Literal["auto", "sql", "vector", "hybrid"]
ExecutedRetrievalMode = Literal["sql", "vector", "hybrid", "none"]
QueryIntent = Literal[
    "exact_factual",
    "historical_longitudinal",
    "lab_trend",
    "diagnosis_medication",
    "timeline",
    "broad_summary",
    "semantic_clinical_context",
    "missing_data",
    "unsupported_clinical_notes",
    "out_of_scope",
]


class HybridRetrievalRequest(BaseModel):
    """Patient-scoped hybrid retrieval request payload."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        min_length=3,
        max_length=500,
        description="Clinician question scoped strictly to the target patient.",
    )
    top_k: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of vector candidates and top fused results to prioritize.",
    )
    sql_limit_per_domain: int = Field(
        default=12,
        ge=1,
        le=50,
        description="Maximum structured SQL records retrieved per routed clinical domain.",
    )
    retrieval_mode: RetrievalMode = Field(
        default="auto",
        description="Retrieval execution strategy: auto (query-routed SQL vs hybrid), sql, vector, or hybrid.",
    )
    similarity_threshold: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional override for minimum cosine similarity threshold (default from config).",
    )
    hadm_id: int | None = Field(
        default=None,
        gt=0,
        description="Optional hospital admission hadm_id filter within this patient's records.",
    )

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 3:
            raise ValueError("Question must contain at least 3 non-whitespace characters.")
        return cleaned


class RankedEvidenceItem(BaseModel):
    """Unified SQL/vector/hybrid evidence record with full DB provenance and ranking signals."""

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
    content_text: str | None = None
    retrieval_method: Literal["sql", "vector", "hybrid"]
    sql_score: float = Field(default=0.0, ge=0.0, le=1.0)
    vector_score: float = Field(default=0.0, ge=0.0, le=1.0)
    cosine_similarity: float | None = None
    fused_score: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_kind: Literal["database_fact"] = "database_fact"

    def to_evidence_item(self) -> EvidenceItem:
        """Convert to backward-compatible Phase 3B EvidenceItem."""
        return EvidenceItem(
            source_table=self.source_table,
            source_record_id=self.source_record_id,
            source_reference=self.source_reference,
            subject_id=self.subject_id,
            hadm_id=self.hadm_id,
            stay_id=self.stay_id,
            event_time=self.event_time,
            description=self.description,
            value=self.value,
            unit=self.unit,
            evidence_kind="database_fact",
        )


class RetrievalTiming(BaseModel):
    """Measured stage-by-stage wall-clock latency in milliseconds."""

    sql_ms: float = 0.0
    vector_embed_ms: float = 0.0
    vector_search_ms: float = 0.0
    vector_total_ms: float = 0.0
    fusion_ms: float = 0.0
    total_ms: float = 0.0


class RetrievalMetadata(BaseModel):
    """Transparent audit metadata describing routing, fusion weights, counts, and degradation."""

    requested_mode: RetrievalMode
    executed_mode: ExecutedRetrievalMode
    query_intent: QueryIntent
    routed_domains: list[str] = Field(default_factory=list)
    asks_unsupported_notes: bool = False
    followup_context_used: bool = False
    sql_weight: float
    vector_weight: float
    overlap_bonus: float
    similarity_threshold: float
    sql_result_count: int = 0
    vector_result_count: int = 0
    fused_result_count: int = 0
    deduplicated_overlap_count: int = 0
    vector_fallback_reason: str | None = None
    notes_module_available: bool = False
    context_truncated: bool = False


class HybridRetrievalResponse(BaseModel):
    """Complete patient-scoped hybrid SQL + pgvector retrieval response."""

    subject_id: int
    hadm_id_filter: int | None = None
    retrieval_mode: ExecutedRetrievalMode
    sql_results: list[RankedEvidenceItem] = Field(default_factory=list)
    vector_results: list[RankedEvidenceItem] = Field(default_factory=list)
    fused_evidence: list[RankedEvidenceItem] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)
    direct_database_facts: list[str] = Field(default_factory=list)
    derived_observations: list[str] = Field(default_factory=list)
    missing_or_unavailable_information: list[str] = Field(default_factory=list)
    retrieval_metadata: RetrievalMetadata
    timing: RetrievalTiming
    dataset_limitations: list[str] = Field(default_factory=list)
    structured_context: dict[str, Any] = Field(default_factory=dict)
