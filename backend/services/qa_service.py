"""Patient-scoped clinician Q&A service powered by Phase 4C Hybrid SQL + pgvector Retrieval.

Workflow:
  Clinician question -> patient identity validation -> deterministic query routing
  -> HybridRetrievalService (SQL + patient-scoped pgvector + weighted rank fusion & dedup)
  -> EvidenceContextBuilder (single-patient verification + size/item budgets + disclaimers)
  -> local Ollama structured synthesis (or deterministic fallback / insufficient-evidence guard)
  -> Pydantic validation & strict evidence-reference verification.

Privacy & safety rules:
- The LLM NEVER writes or executes SQL.
- Never logs raw clinician question text, clinical records, or generated answers.
- Returns explicit `insufficient_evidence` when records or clinical modules (such as
  discharge summaries, radiology notes, or allergies) are absent.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.llm.intelligence_prompts import QA_SYSTEM_PROMPT, build_qa_user_prompt
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.evidence_context import build_evidence_context
from backend.retrieval.hybrid_retrieval import HybridRetrievalService
from backend.retrieval.query_router import route_clinical_query
from backend.schemas.intelligence import (
    ClinicianAnswerResponse,
    ClinicianQuestionRequest,
    LLMQuestionAnswerPayload,
)
from backend.schemas.retrieval import HybridRetrievalRequest
from backend.services.handoff_service import DATASET_LIMITATIONS

logger = get_logger("services.qa")


def route_question(question: str) -> tuple[list[str], bool]:
    """Backward-compatible wrapper around Phase 4C `route_clinical_query`."""
    decision = route_clinical_query(question)
    return list(decision.routed_domains), decision.asks_unsupported_notes


class ClinicianQAService:
    """Patient-scoped hybrid SQL + vector Q&A workflow with local Ollama and deterministic fallback."""

    def __init__(
        self,
        session: Session,
        *,
        settings: AppSettings | None = None,
        ollama_client: OllamaClient | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.settings = settings or get_app_settings()
        self.ollama = ollama_client or OllamaClient(settings=self.settings)
        self.hybrid_retriever = HybridRetrievalService(
            session,
            settings=self.settings,
            embedding_provider=embedding_provider,
        )

    def answer_question(
        self,
        subject_id: int,
        request: ClinicianQuestionRequest,
        *,
        conversation_history: list[dict[str, Any]] | None = None,
    ) -> ClinicianAnswerResponse:
        """Execute end-to-end grounded hybrid Q&A for a single validated patient."""
        # 1. Execute patient-isolated routing + SQL/vector/hybrid retrieval + fusion.
        retrieval = self.hybrid_retriever.retrieve(
            subject_id,
            HybridRetrievalRequest(
                question=request.question,
                hadm_id=request.hadm_id,
                retrieval_mode=request.retrieval_mode,
                top_k=self.settings.hybrid_default_vector_top_k,
                sql_limit_per_domain=self.settings.hybrid_default_sql_limit,
            ),
            conversation_history=conversation_history,
        )

        meta = retrieval.retrieval_metadata
        domains = list(meta.routed_domains)
        asks_unsupported = meta.asks_unsupported_notes

        retrieval_meta_dict: dict[str, Any] = {
            **meta.model_dump(),
            "timing": retrieval.timing.model_dump(),
        }

        logger.info(
            "Routed clinician Q&A request (mode=%s, intent=%s, domains=%s, unsupported=%s, followup=%s).",
            retrieval.retrieval_mode,
            meta.query_intent,
            ",".join(domains) if domains else "none",
            asks_unsupported,
            meta.followup_context_used,
        )

        # 2. Guard strictly unsupported clinical note / radiology / allergy questions.
        if retrieval.retrieval_mode == "none" and asks_unsupported:
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=[],
                answer_status="insufficient_evidence",
                generation_mode="insufficient_evidence_guard",
                model_used=None,
                fallback_reason=None,
                answer=(
                    "Insufficient evidence in MIMIC-IV Clinical Database Demo 2.2 to answer this question. "
                    "This dataset contains structured hospital and ICU tables only and does not include "
                    "a note/ module (discharge summaries, radiology reports, progress notes) or structured allergy/social-history tables."
                ),
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=[
                    "No note/ module (discharge summaries, progress notes, radiology reports) exists in MIMIC-IV Demo 2.2.",
                    "Structured allergy, family history, and social history narratives are not present in this dataset.",
                ],
                cited_references=[],
                evidence=[],
                dataset_limitations=list(DATASET_LIMITATIONS),
                retrieval_metadata=retrieval_meta_dict,
            )

        # 3. Guard out-of-scope / non-clinical questions.
        if retrieval.retrieval_mode == "none":
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=[],
                answer_status="insufficient_evidence",
                generation_mode="insufficient_evidence_guard",
                model_used=None,
                fallback_reason=None,
                answer=(
                    "Insufficient evidence: the question did not map to an available structured "
                    "clinical domain in MIMIC-IV Demo 2.2 (admissions, diagnoses, medications, "
                    "laboratory results, procedures, ICU stays, transfers, services, microbiology, or demographics)."
                ),
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=[
                    "Only structured clinical tables in MIMIC-IV Demo 2.2 are queryable.",
                ],
                cited_references=[],
                evidence=[],
                dataset_limitations=list(DATASET_LIMITATIONS),
                retrieval_metadata=retrieval_meta_dict,
            )

        # 4. Guard zero retrieved evidence across both SQL and vector retrieval.
        if not retrieval.fused_evidence:
            scope_desc = ", ".join(domains) if domains else f"{retrieval.retrieval_mode} search"
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status="insufficient_evidence",
                generation_mode="insufficient_evidence_guard",
                model_used=None,
                fallback_reason=meta.vector_fallback_reason,
                answer=(
                    f"Insufficient evidence: no matching clinical records were found for patient {subject_id} "
                    f"in the queried scope ({scope_desc})."
                ),
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=retrieval.missing_or_unavailable_information
                or [f"No records found in {scope_desc}."],
                cited_references=[],
                evidence=[],
                dataset_limitations=list(DATASET_LIMITATIONS),
                retrieval_metadata=retrieval_meta_dict,
            )

        # 5. Build bounded, single-patient-verified evidence context for synthesis.
        ctx = build_evidence_context(
            subject_id=subject_id,
            hadm_id_filter=request.hadm_id,
            fused_evidence=retrieval.fused_evidence,
            direct_database_facts=retrieval.direct_database_facts,
            derived_observations=retrieval.derived_observations,
            missing_or_unavailable_information=retrieval.missing_or_unavailable_information,
            structured_sections=retrieval.structured_context,
            max_items=self.settings.hybrid_max_fused_items,
            max_context_chars=self.settings.hybrid_max_context_chars,
        )
        retrieval_meta_dict["context_truncated"] = ctx.context_truncated
        retrieval_meta_dict["context_chars"] = ctx.serialized_chars

        evidence_items = [ev.to_evidence_item() for ev in ctx.selected_evidence]
        allowed_refs = {ev.source_reference for ev in evidence_items}
        all_ref_list = [ev.source_reference for ev in evidence_items]
        fallback_status = "partially_supported" if asks_unsupported else "supported"
        scope_label = ", ".join(domains) if domains else f"{retrieval.retrieval_mode} retrieval"

        summary_facts = ctx.direct_database_facts[:5] or [
            f"{ev.description} [{ev.source_reference}]" for ev in evidence_items[:5]
        ]
        deterministic_answer = (
            f"Based on {len(evidence_items)} retrieved PostgreSQL record(s) for patient {subject_id} "
            f"across {scope_label}: " + "; ".join(summary_facts) + "."
        )

        if not request.use_llm:
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status=fallback_status,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason="Deterministic answer requested explicitly.",
                answer=deterministic_answer,
                direct_database_facts=ctx.direct_database_facts[:8],
                derived_observations=ctx.derived_observations,
                missing_or_unavailable_information=ctx.missing_or_unavailable_information,
                cited_references=all_ref_list[:12],
                evidence=evidence_items,
                dataset_limitations=list(DATASET_LIMITATIONS),
                retrieval_metadata=retrieval_meta_dict,
            )

        # 6. Local Ollama synthesis with strict Pydantic schema + reference validation.
        user_prompt = build_qa_user_prompt(
            request.question,
            ctx.evidence_bundle,
            conversation_history=conversation_history,
        )
        try:
            llm_payload = self.ollama.generate_structured(
                system_prompt=QA_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_model=LLMQuestionAnswerPayload,
            )
            valid_refs = [r for r in llm_payload.cited_references if r in allowed_refs]
            if not valid_refs:
                valid_refs = all_ref_list[:12]

            merged_missing = list(llm_payload.missing_or_unavailable_information)
            for note in ctx.missing_or_unavailable_information:
                if note not in merged_missing:
                    merged_missing.append(note)

            final_status = llm_payload.answer_status
            if asks_unsupported and final_status == "supported":
                final_status = "partially_supported"

            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status=final_status,
                generation_mode="ollama_local",
                model_used=self.settings.ollama_model,
                fallback_reason=None,
                answer=llm_payload.answer,
                direct_database_facts=llm_payload.direct_database_facts or ctx.direct_database_facts[:6],
                derived_observations=llm_payload.derived_observations or ctx.derived_observations,
                missing_or_unavailable_information=merged_missing,
                cited_references=valid_refs,
                evidence=evidence_items,
                dataset_limitations=list(DATASET_LIMITATIONS),
                retrieval_metadata=retrieval_meta_dict,
            )
        except LLMServiceError as exc:
            if not self.settings.enable_deterministic_fallback:
                raise
            logger.warning("Clinician Q&A falling back deterministically (%s).", exc.code)
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status=fallback_status,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason=str(exc),
                answer=deterministic_answer,
                direct_database_facts=ctx.direct_database_facts[:8],
                derived_observations=ctx.derived_observations,
                missing_or_unavailable_information=ctx.missing_or_unavailable_information,
                cited_references=all_ref_list[:12],
                evidence=evidence_items,
                dataset_limitations=list(DATASET_LIMITATIONS),
                retrieval_metadata=retrieval_meta_dict,
            )
