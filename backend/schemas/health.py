"""Health-check response schemas for application, database, and local Ollama LLM."""

from __future__ import annotations

from pydantic import BaseModel, Field


class AppHealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    dataset: str
    notes_module_available: bool
    local_only_inference: bool
    external_llm_enabled: bool


class PgVectorStatusSchema(BaseModel):
    available_on_server: bool
    available_version: str | None = None
    enabled_in_database: bool
    enabled_version: str | None = None
    clinical_embeddings_vector_column_type: str | None = None
    vector_search_ready: bool
    status_note: str


class DatabaseHealthResponse(BaseModel):
    status: str
    connected: bool
    database: str | None = None
    server_version: str | None = None
    clinical_tables_expected: int = 22
    clinical_tables_accessible: int = 0
    pgvector: PgVectorStatusSchema | None = None
    detail: str | None = None


class LLMHealthResponse(BaseModel):
    status: str
    provider: str
    base_url: str
    reachable: bool
    configured_model: str
    configured_model_available: bool
    configured_embedding_model: str
    configured_embedding_model_available: bool
    available_models: list[str] = Field(default_factory=list)
    deterministic_fallback_enabled: bool
    external_llm_enabled: bool
    detail: str | None = None


class EmbeddingTableCoverageSchema(BaseModel):
    source_table: str
    eligible_count: int
    embedded_count: int
    distinct_patients: int
    coverage_pct: float


class EmbeddingCoverageResponse(BaseModel):
    embedding_model: str
    embedding_dimension: int = 768
    total_eligible: int
    total_embedded: int
    total_coverage_pct: float
    distinct_patients_covered: int
    notes_module_available: bool = False
    by_table: list[EmbeddingTableCoverageSchema] = Field(default_factory=list)
