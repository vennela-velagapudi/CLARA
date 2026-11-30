"""Schemas for the Phase 3A longitudinal clinical summary service foundation."""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.schemas.common import SourceReference


class StructuredClinicalSummary(BaseModel):
    """Strict validated schema for grounded longitudinal summaries."""

    overview: str = Field(min_length=1)
    key_admissions: list[str] = Field(default_factory=list)
    key_diagnoses: list[str] = Field(default_factory=list)
    key_medications: list[str] = Field(default_factory=list)
    key_laboratory_findings: list[str] = Field(default_factory=list)
    key_procedures_and_icu: list[str] = Field(default_factory=list)
    documented_missing_information: list[str] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)


class LongitudinalSummaryResponse(BaseModel):
    """Full summary response with generation mode, model info, and verified references."""

    subject_id: int
    generation_mode: str  # "ollama_local" or "deterministic_fallback"
    model_used: str | None = None
    fallback_reason: str | None = None
    notes_module_available: bool = False
    summary: StructuredClinicalSummary
    verified_references: list[SourceReference] = Field(default_factory=list)
