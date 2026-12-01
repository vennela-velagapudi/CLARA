"""Pydantic schemas for CLARA Phase 5A offline retrieval and answer evaluation.

Strict privacy design:
- Full SQL-derived `EvaluationCase` instances (stored strictly locally under gitignored
  `data/evaluation/`) carry local `subject_id` and SQL-verified ground-truth keys/facts.
- Sanitized export models (`SanitizedRetrievalRow`, `EvaluationSummaryReport`) NEVER
  export patient clinical text, diagnoses, medication names, lab values, or raw answers.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EvaluationCategory = Literal[
    "admissions",
    "diagnoses_procedures",
    "medications",
    "labs_and_trends",
    "icu_stays",
    "microbiology",
    "service_transitions",
    "longitudinal_history",
    "semantic_clinical_concepts",
    "missing_unavailable_info",
    "unsupported_clinical_notes",
]

RetrievalConfigName = Literal["sql_only", "vector_only", "hybrid", "auto_routed"]


class GroundTruthRecord(BaseModel):
    """Deterministically verifiable SQL-derived source record key."""

    source_table: str
    source_record_id: str

    def canonical_key(self) -> tuple[str, str]:
        return (self.source_table, self.source_record_id)


class ExpectedAnswerFact(BaseModel):
    """SQL-derived structural fact anchor for deterministic answer-consistency verification."""

    fact_type: str
    token: str = Field(description="Exact deterministic anchor token (e.g. hadm_id, icd_code, count, table name).")
    source_table: str


class EvaluationCase(BaseModel):
    """Single reproducible offline evaluation case backed by SQL-derived ground truth."""

    case_id: str
    category: EvaluationCategory
    patient_slot: str = Field(description="Anonymized cohort slot (e.g. patient_01) for sanitized reporting.")
    subject_id: int = Field(gt=0)
    hadm_id: int | None = None
    question: str
    expected_retrieval_mode: Literal["sql", "vector", "hybrid", "none"]
    expected_source_tables: list[str] = Field(default_factory=list)
    ground_truth_records: list[GroundTruthRecord] = Field(default_factory=list)
    expected_answer_facts: list[ExpectedAnswerFact] = Field(default_factory=list)
    answerable: bool = True
    requires_historical_med_disclaimer: bool = False
    requires_missing_data_notice: bool = False
    relevance_note: str = ""


class SanitizedRetrievalRow(BaseModel):
    """Privacy-safe per-case, per-method retrieval metrics (zero clinical text)."""

    case_id: str
    category: EvaluationCategory
    patient_slot: str
    config: RetrievalConfigName
    answerable: bool
    expected_mode: str
    executed_mode: str
    mode_matched: bool
    query_intent: str
    ground_truth_count: int
    sql_result_count: int
    vector_result_count: int
    fused_result_count: int
    deduplicated_overlap_count: int
    precision_at_5: float | None = None
    recall_at_5: float | None = None
    mrr: float | None = None
    ndcg_at_5: float | None = None
    evidence_coverage: float | None = None
    duplicate_evidence_rate: float
    empty_retrieval: bool
    abstention_correct: bool | None = None
    patient_isolation_violations: int
    vector_fallback_triggered: bool
    sql_ms: float
    vector_embed_ms: float
    vector_search_ms: float
    vector_total_ms: float
    fusion_ms: float
    total_ms: float


class LatencyStats(BaseModel):
    mean_ms: float
    p50_ms: float
    p95_ms: float


class MethodAggregateMetrics(BaseModel):
    """Aggregate benchmark summary for one retrieval configuration."""

    config: RetrievalConfigName
    total_cases: int
    answerable_cases: int
    unanswerable_cases: int
    mean_precision_at_5: float
    mean_recall_at_5: float
    mean_mrr: float
    mean_ndcg_at_5: float
    mean_evidence_coverage: float
    mean_duplicate_evidence_rate: float
    empty_retrieval_rate_answerable: float
    empty_retrieval_rate_all: float
    abstention_accuracy_unanswerable: float
    total_patient_isolation_violations: int
    vector_fallback_count: int
    sql_latency: LatencyStats
    vector_embed_latency: LatencyStats
    vector_search_latency: LatencyStats
    vector_total_latency: LatencyStats
    fusion_latency: LatencyStats
    total_latency: LatencyStats


class SanitizedAnswerQualityRow(BaseModel):
    """Privacy-safe deterministic answer quality evaluation for one case (zero clinical text)."""

    case_id: str
    category: EvaluationCategory
    patient_slot: str
    answerable: bool
    use_llm: bool
    generation_mode: str
    model_used: str | None = None
    answer_status: str
    evidence_count: int
    cited_count: int
    citation_correctness_pass: bool
    factual_consistency_score: float
    factual_consistency_pass: bool
    no_unsupported_claims_pass: bool
    missing_data_handling_pass: bool
    insufficient_evidence_pass: bool
    historical_med_distinction_pass: bool
    patient_isolation_pass: bool
    overall_deterministic_pass: bool
    end_to_end_ms: float
    notes: list[str] = Field(default_factory=list)


class AnswerQualityAggregate(BaseModel):
    mode_label: str
    total_cases_evaluated: int
    answerable_cases: int
    unanswerable_cases: int
    citation_correctness_rate: float
    mean_factual_consistency_score: float
    factual_consistency_pass_rate: float
    no_unsupported_claims_rate: float
    missing_data_handling_rate: float
    insufficient_evidence_accuracy: float
    historical_med_distinction_rate: float
    patient_isolation_pass_rate: float
    overall_deterministic_pass_rate: float
    mean_end_to_end_ms: float
