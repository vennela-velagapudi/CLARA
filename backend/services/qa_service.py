"""Patient-scoped clinician Q&A service powered by Hybrid SQL + pgvector Retrieval (Phases 4C & 5B).

Workflow:
  Clinician question -> patient identity validation -> deterministic query routing
  -> HybridRetrievalService (SQL + patient-scoped pgvector + weighted rank fusion & dedup)
  -> EvidenceContextBuilder (single-patient verification, E# provenance IDs, truncation-safe facts)
  -> local Ollama structured synthesis (or deterministic fallback / insufficient-evidence guard)
  -> Pydantic validation & strict evidence-reference verification (resolves valid E# IDs to exact
     source_reference strings and strips any unretrieved/hallucinated references).

Privacy & safety rules:
- The LLM NEVER writes or executes SQL.
- Never logs raw clinician question text, clinical records, or generated answers.
- Returns explicit `insufficient_evidence` when records or clinical modules (such as
  discharge summaries, radiology notes, or allergies) are absent.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.llm.intelligence_prompts import QA_SYSTEM_PROMPT, build_qa_user_prompt
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.clinical_formatters import (
    build_dataset_limitations,
    filter_user_facing_notes,
)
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

logger = get_logger("services.qa")

_SHORT_EID_INLINE_RE = re.compile(r"\[(E\d+)\]", re.IGNORECASE)
_SHORT_EID_EXACT_RE = re.compile(r"^\[?(E\d+)\]?$", re.IGNORECASE)
_SOURCE_REF_INLINE_RE = re.compile(r"\s*\[[a-z_]+:[A-Za-z0-9:_\-\.T]+\]")


def _strip_inline_refs(text: str) -> str:
    """Remove raw `[table:id]` citations from clinician prose while keeping them in evidence."""
    return _SOURCE_REF_INLINE_RE.sub("", text).strip()


def _build_readable_deterministic_answer(
    *,
    subject_id: int,
    domains: list[str],
    retrieval_mode: str,
    facts: list[str],
    derived_observations: list[str],
    evidence_count: int,
) -> str:
    """Construct a simple, natural, clinician-readable fallback answer without technical jargon."""
    _ = (subject_id, domains, retrieval_mode, evidence_count)
    cleaned_points: list[str] = []
    for raw in facts[:4]:
        clean = _strip_inline_refs(raw).rstrip(".")
        if clean:
            cleaned_points.append(f"{clean}.")

    parts: list[str] = []
    if cleaned_points:
        parts.append(" ".join(cleaned_points))
    else:
        parts.append("Here are the matching details found in the patient's chart.")
    if derived_observations:
        parts.append(f"Trend summary: {derived_observations[0]}")
    return " ".join(parts)


def route_question(question: str) -> tuple[list[str], bool]:
    """Backward-compatible wrapper around Phase 4C `route_clinical_query`."""
    decision = route_clinical_query(question)
    return list(decision.routed_domains), decision.asks_unsupported_notes


def _expand_valid_short_eids(text: str, eid_to_ref: dict[str, str]) -> str:
    """Replace valid inline `[E1]` tags with exact verified `[source_reference]`.

    Invalid IDs (e.g., `[E99]`) are intentionally left untouched so strict citation
    validators still detect fabricated evidence IDs rather than silently hiding them.
    """
    if not text or not eid_to_ref:
        return text

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1).upper()
        ref = eid_to_ref.get(key)
        return f"[{ref}]" if ref is not None else match.group(0)

    return _SHORT_EID_INLINE_RE.sub(_replace, text)


def _normalize_cited_references(
    raw_refs: list[str],
    *,
    allowed_refs: set[str],
    eid_to_ref: dict[str, str],
) -> list[str]:
    """Resolve valid `E#` or exact `source_reference` entries and strictly strip any unretrieved ref."""
    verified: list[str] = []
    seen: set[str] = set()
    for raw in raw_refs:
        cleaned = str(raw).strip().strip("[]").strip()
        if not cleaned:
            continue
        resolved: str | None = None
        if cleaned in allowed_refs:
            resolved = cleaned
        else:
            m = _SHORT_EID_EXACT_RE.match(cleaned)
            if m:
                candidate = eid_to_ref.get(m.group(1).upper())
                if candidate and candidate in allowed_refs:
                    resolved = candidate
        if resolved and resolved not in seen:
            seen.add(resolved)
            verified.append(resolved)
    return verified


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
        model_override: str | None = None,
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
                    "There are no clinical notes, discharge summaries, radiology reports, "
                    "or allergy records on file for this patient."
                ),
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=[],
                cited_references=[],
                evidence=[],
                dataset_limitations=build_dataset_limitations(retrieval_mode="none"),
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
                    "This question could not be answered from the patient's available clinical records."
                ),
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=[],
                cited_references=[],
                evidence=[],
                dataset_limitations=build_dataset_limitations(retrieval_mode="none"),
                retrieval_metadata=retrieval_meta_dict,
            )

        # 4. Guard zero retrieved evidence across both SQL and vector retrieval.
        if not retrieval.fused_evidence:
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status="insufficient_evidence",
                generation_mode="insufficient_evidence_guard",
                model_used=None,
                fallback_reason=meta.vector_fallback_reason,
                answer="No matching records were found in this patient's chart for that question.",
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=[],
                cited_references=[],
                evidence=[],
                dataset_limitations=build_dataset_limitations(retrieval_mode=retrieval.retrieval_mode),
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
        retrieval_meta_dict["formatted_evidence_chars"] = len(ctx.formatted_evidence_text)

        evidence_items = [ev.to_evidence_item() for ev in ctx.selected_evidence]
        allowed_refs = {ev.source_reference for ev in evidence_items}
        all_ref_list = [ev.source_reference for ev in evidence_items]
        fallback_status = "partially_supported" if asks_unsupported else "supported"
        mode_limitations = build_dataset_limitations(retrieval_mode=retrieval.retrieval_mode)

        summary_facts = ctx.direct_database_facts[:5] or [
            f"{ev.description} [{ev.source_reference}]" for ev in evidence_items[:5]
        ]
        deterministic_answer = _build_readable_deterministic_answer(
            subject_id=subject_id,
            domains=domains,
            retrieval_mode=retrieval.retrieval_mode,
            facts=summary_facts,
            derived_observations=ctx.derived_observations,
            evidence_count=len(evidence_items),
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
                missing_or_unavailable_information=filter_user_facing_notes(
                    ctx.missing_or_unavailable_information
                ),
                cited_references=all_ref_list[:12],
                evidence=evidence_items,
                dataset_limitations=mode_limitations,
                retrieval_metadata=retrieval_meta_dict,
            )

        # 6. Local Ollama synthesis with compact structured evidence + strict Pydantic & citation validation.
        active_model = model_override or self.settings.ollama_model
        user_prompt = build_qa_user_prompt(
            request.question,
            ctx.evidence_bundle,
            conversation_history=conversation_history,
            formatted_evidence_text=ctx.formatted_evidence_text,
        )
        try:
            llm_payload = self.ollama.generate_structured(
                system_prompt=QA_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_model=LLMQuestionAnswerPayload,
                model=active_model,
                num_predict=self.settings.ollama_qa_num_predict,
                operation_key=f"qa:{subject_id}",
            )

            answer_text = _expand_valid_short_eids(llm_payload.answer, ctx.evidence_id_to_ref)
            expanded_facts = [
                _expand_valid_short_eids(f, ctx.evidence_id_to_ref)
                for f in llm_payload.direct_database_facts
            ]
            expanded_derived = [
                _expand_valid_short_eids(o, ctx.evidence_id_to_ref)
                for o in llm_payload.derived_observations
            ]

            valid_refs = _normalize_cited_references(
                llm_payload.cited_references,
                allowed_refs=allowed_refs,
                eid_to_ref=ctx.evidence_id_to_ref,
            )
            if not valid_refs and llm_payload.answer_status != "insufficient_evidence":
                valid_refs = all_ref_list[:12]

            merged_missing = filter_user_facing_notes(
                list(llm_payload.missing_or_unavailable_information)
                + list(ctx.missing_or_unavailable_information)
            )

            final_status = llm_payload.answer_status
            if asks_unsupported and final_status == "supported":
                final_status = "partially_supported"

            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status=final_status,
                generation_mode="ollama_local",
                model_used=active_model,
                fallback_reason=None,
                answer=answer_text,
                direct_database_facts=expanded_facts or ctx.direct_database_facts[:6],
                derived_observations=expanded_derived or ctx.derived_observations,
                missing_or_unavailable_information=merged_missing,
                cited_references=valid_refs,
                evidence=evidence_items,
                dataset_limitations=mode_limitations,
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
                missing_or_unavailable_information=filter_user_facing_notes(
                    ctx.missing_or_unavailable_information
                ),
                cited_references=all_ref_list[:12],
                evidence=evidence_items,
                dataset_limitations=mode_limitations,
                retrieval_metadata=retrieval_meta_dict,
            )
