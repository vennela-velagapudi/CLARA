"""Reusable patient-isolated Hybrid SQL + pgvector Retrieval Service (Phase 4C).

Combines:
A. Exact parameterized SQL retrieval across ClinicalRepository & LabTrendRepository.
B. Patient-scoped local pgvector cosine search (`WHERE subject_id == subject_id`) using
   local Ollama `nomic-embed-text:latest` embeddings (768 dims).
C. Configurable, documented weighted rank fusion with exact-SQL preservation and
   canonical `(source_table, source_record_id)` deduplication.

Documented Fusion Formula:
- `sql_score` = `1.0 / (1.0 + 0.15 * domain_rank)` in `(0, 1]`
- `vector_score` = `clamp(1.0 - cosine_distance, 0.0, 1.0)` filtered by `similarity_threshold`
- `fused_score` = `min(1.0, w_sql * sql_score + w_vec * vector_score + overlap_bonus * I[both])`
Default weights (`w_sql=0.65`, `w_vec=0.35`, `overlap_bonus=0.10`) ensure verified SQL facts
always retain primary authority while semantic matches surface clinically relevant records
across terminology gaps and dual-corroborated items rise to the top.
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.retrieval.embedding_pipeline import (
    EmbeddingValidationError,
    search_patient_embeddings,
)
from backend.retrieval.embeddings import EmbeddingProvider, OllamaEmbeddingProvider
from backend.retrieval.lab_repository import LabTrendRepository
from backend.retrieval.query_router import QueryRouteDecision, route_clinical_query
from backend.schemas.retrieval import (
    ExecutedRetrievalMode,
    HybridRetrievalRequest,
    HybridRetrievalResponse,
    RankedEvidenceItem,
    RetrievalMetadata,
    RetrievalTiming,
)
from backend.services.handoff_service import (
    DATASET_LIMITATIONS,
    HISTORICAL_MEDICATION_DISCLAIMER,
)

logger = get_logger("retrieval.hybrid")


def _normalize_sql_rank_score(rank_idx: int) -> float:
    """Monotonic reciprocal-rank score in (0, 1] preserving exact SQL order."""
    return round(1.0 / (1.0 + 0.15 * max(0, rank_idx)), 6)


def fuse_sql_and_vector_results(
    *,
    subject_id: int,
    sql_results: list[RankedEvidenceItem],
    vector_results: list[RankedEvidenceItem],
    sql_weight: float = 0.65,
    vector_weight: float = 0.35,
    overlap_bonus: float = 0.10,
) -> tuple[list[RankedEvidenceItem], int]:
    """Deduplicate, merge, and rank SQL + vector candidates strictly for `subject_id`.

    When both SQL and vector retrieve the same `(source_table, source_record_id)`, exact
    SQL structured fields are preserved and the item is upgraded to `retrieval_method='hybrid'`.
    """
    merged: dict[tuple[str, str], RankedEvidenceItem] = {}
    overlap_count = 0

    for item in sql_results:
        if item.subject_id != subject_id:
            raise ValueError("Refused cross-patient SQL evidence during fusion.")
        key = (item.source_table, item.source_record_id)
        if key not in merged:
            fused = min(1.0, round(sql_weight * item.sql_score, 6))
            merged[key] = item.model_copy(update={"fused_score": fused})

    for vec_item in vector_results:
        if vec_item.subject_id != subject_id:
            raise ValueError("Refused cross-patient vector evidence during fusion.")
        key = (vec_item.source_table, vec_item.source_record_id)
        if key in merged:
            overlap_count += 1
            existing = merged[key]
            # Preserve exact SQL structured fields while combining ranking signals
            combined = min(
                1.0,
                round(
                    sql_weight * existing.sql_score
                    + vector_weight * vec_item.vector_score
                    + overlap_bonus,
                    6,
                ),
            )
            merged[key] = existing.model_copy(
                update={
                    "retrieval_method": "hybrid",
                    "vector_score": vec_item.vector_score,
                    "cosine_similarity": vec_item.cosine_similarity,
                    "fused_score": combined,
                    "content_text": existing.content_text or vec_item.content_text,
                }
            )
        else:
            fused = min(1.0, round(vector_weight * vec_item.vector_score, 6))
            merged[key] = vec_item.model_copy(update={"fused_score": fused})

    ranked = sorted(
        merged.values(),
        key=lambda x: (
            x.fused_score,
            1 if x.retrieval_method == "hybrid" else (0.5 if x.retrieval_method == "sql" else 0.0),
            x.event_time or "",
        ),
        reverse=True,
    )
    return ranked, overlap_count


class HybridRetrievalService:
    """Patient-isolated SQL + pgvector retrieval and evidence fusion service."""

    def __init__(
        self,
        session: Session,
        *,
        settings: AppSettings | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_app_settings()
        self.repo = ClinicalRepository(session)
        self.lab_repo = LabTrendRepository(session)
        self.embedding_provider = embedding_provider or OllamaEmbeddingProvider(settings=self.settings)

    def _run_sql_retrieval(
        self,
        *,
        subject_id: int,
        domains: list[str],
        hadm_id: int | None,
        limit_per_domain: int,
    ) -> tuple[list[RankedEvidenceItem], list[str], list[str], list[str], dict[str, Any]]:
        """Execute parameterized, strictly patient-scoped SQL retrieval across routed domains."""
        detail = self.repo.get_patient_detail(subject_id)
        items: list[RankedEvidenceItem] = []
        direct_facts: list[str] = []
        derived_obs: list[str] = []
        missing_notes: list[str] = []
        sections: dict[str, Any] = {}

        if "demographics" in domains:
            ref = f"patients:{detail.subject_id}"
            items.append(
                RankedEvidenceItem(
                    source_table="patients",
                    source_record_id=str(detail.subject_id),
                    source_reference=ref,
                    subject_id=detail.subject_id,
                    description=f"gender={detail.gender}, anchor_age={detail.anchor_age}, anchor_year_group={detail.anchor_year_group}",
                    value=detail.dod.isoformat() if detail.dod else None,
                    retrieval_method="sql",
                    sql_score=_normalize_sql_rank_score(0),
                )
            )
            sections["demographics"] = {
                "gender": detail.gender,
                "anchor_age": detail.anchor_age,
                "anchor_year_group": detail.anchor_year_group,
                "dod": detail.dod.isoformat() if detail.dod else None,
                "source_reference": ref,
            }
            direct_facts.append(
                f"Demographics: gender={detail.gender}, anchor_age={detail.anchor_age}, "
                f"anchor_year_group={detail.anchor_year_group}, dod={detail.dod.isoformat() if detail.dod else 'NULL'} [{ref}]"
            )

        if "missing_data" in domains:
            ref = f"patients:{detail.subject_id}"
            counts_dict = detail.domain_counts.model_dump()
            zero_domains = [k for k, v in counts_dict.items() if v == 0]
            present_domains = {k: v for k, v in counts_dict.items() if v > 0}
            items.append(
                RankedEvidenceItem(
                    source_table="patients",
                    source_record_id=f"{detail.subject_id}:coverage",
                    source_reference=ref,
                    subject_id=detail.subject_id,
                    description=(
                        f"Record coverage audit: {len(present_domains)} populated domains, "
                        f"{len(zero_domains)} empty domains ({', '.join(zero_domains) if zero_domains else 'none'}), "
                        "notes_module_available=False"
                    ),
                    retrieval_method="sql",
                    sql_score=_normalize_sql_rank_score(0),
                )
            )
            sections["record_coverage_and_missing_data"] = {
                "subject_id": detail.subject_id,
                "notes_module_available": False,
                "dod_recorded": detail.dod is not None,
                "zero_record_domains": zero_domains,
                "populated_domains": present_domains,
                "missing_data_notices": detail.missing_data_notices,
                "source_reference": ref,
            }
            direct_facts.append(
                f"Dataset scope: MIMIC-IV Demo 2.2 has no clinical note/ module (no discharge summaries, radiology reports, or progress notes) [{ref}]"
            )
            if zero_domains:
                direct_facts.append(
                    f"Empty structured tables for patient {detail.subject_id}: {', '.join(zero_domains)} (0 rows) [{ref}]"
                )
            else:
                direct_facts.append(
                    f"All 14 tracked structured clinical tables contain at least one row for patient {detail.subject_id} [{ref}]"
                )
            for notice in detail.missing_data_notices:
                if notice not in missing_notes:
                    missing_notes.append(notice)

        if "admissions" in domains:
            adms = self.repo.get_admissions(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                adms = [a for a in adms if a.hadm_id == hadm_id]
            if not adms:
                missing_notes.append("No hospital admissions recorded for this patient/filter.")
            for idx, a in enumerate(adms):
                items.append(
                    RankedEvidenceItem(
                        source_table="admissions",
                        source_record_id=str(a.hadm_id),
                        source_reference=a.source_reference,
                        subject_id=a.subject_id,
                        hadm_id=a.hadm_id,
                        event_time=a.admittime.isoformat(),
                        description=f"Admission ({a.admission_type}) until {a.dischtime.isoformat()}, discharge={a.discharge_location or 'NULL'}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Admission hadm_id={a.hadm_id} ({a.admission_type}): {a.admittime.isoformat()} to {a.dischtime.isoformat()}, discharge={a.discharge_location or 'NULL'} [{a.source_reference}]"
                )

        if "diagnoses" in domains:
            dxs = self.repo.get_diagnoses(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
            if not dxs:
                missing_notes.append("No coded diagnoses recorded for this patient/filter.")
            for idx, d in enumerate(dxs):
                rec_id = f"{d.hadm_id}:{d.seq_num}"
                items.append(
                    RankedEvidenceItem(
                        source_table="diagnoses_icd",
                        source_record_id=rec_id,
                        source_reference=d.source_reference,
                        subject_id=d.subject_id,
                        hadm_id=d.hadm_id,
                        event_time=d.admittime.isoformat() if d.admittime else None,
                        description=f"ICD-{d.icd_version} {d.icd_code}: {d.long_title}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Diagnosis ICD-{d.icd_version} {d.icd_code}: {d.long_title} (hadm_id={d.hadm_id}) [{d.source_reference}]"
                )

        if "medications" in domains:
            meds = self.repo.get_medications(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
            missing_notes.append(HISTORICAL_MEDICATION_DISCLAIMER)
            if not meds:
                missing_notes.append("No prescription records found for this patient/filter.")
            for idx, m in enumerate(meds):
                items.append(
                    RankedEvidenceItem(
                        source_table="prescriptions",
                        source_record_id=str(m.prescription_id),
                        source_reference=m.source_reference,
                        subject_id=m.subject_id,
                        hadm_id=m.hadm_id,
                        event_time=m.starttime.isoformat(),
                        description=f"Historical prescription: {m.drug} (route={m.route or 'NULL'}, ndc={m.ndc or 'NULL'})",
                        value=m.dose_val_rx,
                        unit=m.dose_unit_rx,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Historical prescription: {m.drug} ({m.dose_val_rx or 'NULL'} {m.dose_unit_rx or ''}, route={m.route or 'NULL'}, start={m.starttime.isoformat()}) [{m.source_reference}]".strip()
                )

        if "labs" in domains:
            recent_labs = self.lab_repo.get_recent_labs(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
            lab_catalog = self.lab_repo.list_patient_lab_tests(
                subject_id, hadm_id=hadm_id, limit=4, offset=0
            ).items
            if not recent_labs:
                missing_notes.append("No laboratory records found for this patient/filter.")
            for idx, lb in enumerate(recent_labs):
                items.append(
                    RankedEvidenceItem(
                        source_table="labevents",
                        source_record_id=str(lb.labevent_id),
                        source_reference=lb.source_reference,
                        subject_id=lb.subject_id,
                        hadm_id=lb.hadm_id,
                        event_time=lb.charttime.isoformat(),
                        description=f"Lab {lb.label or f'itemid={lb.itemid}'} (flag={lb.source_abnormal_flag or 'none'})",
                        value=lb.value,
                        unit=lb.valueuom,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Lab {lb.label or f'itemid={lb.itemid}'}: {lb.value or 'NULL'} {lb.valueuom or ''} (flag={lb.source_abnormal_flag or 'none'}, time={lb.charttime.isoformat()}) [{lb.source_reference}]".strip()
                )
            for cat in lab_catalog[:3]:
                if cat.numeric_count >= 2:
                    tr = self.lab_repo.get_lab_trend(
                        subject_id, cat.itemid, hadm_id=hadm_id, limit=2, offset=0
                    )
                    if tr and tr.derived_absolute_delta is not None:
                        u = f" {tr.units_observed[0]}" if tr.units_observed else ""
                        derived_obs.append(
                            f"Derived trend for {tr.label or f'itemid={tr.itemid}'}: {tr.derived_trend_direction} "
                            f"from {tr.earliest_valuenum}{u} to {tr.latest_valuenum}{u} (delta={tr.derived_absolute_delta:+g}{u}, n={tr.numeric_measurements})."
                        )
            sections["derived_lab_trends"] = derived_obs

        if "procedures" in domains:
            procs = self.repo.get_procedures(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
            if not procs:
                missing_notes.append("No hospital or ICU procedures recorded for this patient/filter.")
            for idx, pr in enumerate(procs):
                rec_id = pr.source_reference.split(":", 1)[1] if ":" in pr.source_reference else pr.source_reference
                items.append(
                    RankedEvidenceItem(
                        source_table=pr.procedure_source,
                        source_record_id=rec_id,
                        source_reference=pr.source_reference,
                        subject_id=pr.subject_id,
                        hadm_id=pr.hadm_id,
                        stay_id=pr.stay_id,
                        event_time=pr.event_date_or_time.isoformat(),
                        description=f"Procedure ({pr.code_system} {pr.code_or_itemid}): {pr.description}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Procedure: {pr.description} ({pr.code_system} {pr.code_or_itemid}, {pr.event_date_or_time.isoformat()}) [{pr.source_reference}]"
                )

        if "icu_stays" in domains:
            icus = self.repo.get_icu_stays(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                icus = [s for s in icus if s.hadm_id == hadm_id]
            if not icus:
                missing_notes.append("No ICU stays are recorded for this patient/filter.")
            for idx, s in enumerate(icus):
                items.append(
                    RankedEvidenceItem(
                        source_table="icustays",
                        source_record_id=str(s.stay_id),
                        source_reference=s.source_reference,
                        subject_id=s.subject_id,
                        hadm_id=s.hadm_id,
                        stay_id=s.stay_id,
                        event_time=s.intime.isoformat(),
                        description=f"ICU stay ({s.first_careunit} -> {s.last_careunit}), LOS={s.los:.2f} days",
                        value=f"{s.los:.2f}",
                        unit="days",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"ICU stay stay_id={s.stay_id} ({s.first_careunit} -> {s.last_careunit}, {s.intime.isoformat()} to {s.outtime.isoformat()}, LOS={s.los:.2f}d) [{s.source_reference}]"
                )

        if "transfers_services" in domains:
            svcs = self.repo.get_services(subject_id, limit=limit_per_domain, offset=0).items
            tfs = self.repo.get_transfers(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                svcs = [s for s in svcs if s.hadm_id == hadm_id]
                tfs = [t for t in tfs if t.hadm_id == hadm_id]
            if not svcs and not tfs:
                missing_notes.append("No transfer or service handoff records found for this patient/filter.")
            for idx, s in enumerate(svcs):
                rec_id = f"{s.hadm_id}:{s.transfertime.isoformat()}:{s.curr_service}"
                items.append(
                    RankedEvidenceItem(
                        source_table="services",
                        source_record_id=rec_id,
                        source_reference=s.source_reference,
                        subject_id=s.subject_id,
                        hadm_id=s.hadm_id,
                        event_time=s.transfertime.isoformat(),
                        description=f"Service handoff: {s.prev_service or 'initial'} -> {s.curr_service}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Service handoff: {s.prev_service or 'initial'} -> {s.curr_service} at {s.transfertime.isoformat()} [{s.source_reference}]"
                )
            for idx, t in enumerate(tfs):
                items.append(
                    RankedEvidenceItem(
                        source_table="transfers",
                        source_record_id=str(t.transfer_id),
                        source_reference=t.source_reference,
                        subject_id=t.subject_id,
                        hadm_id=t.hadm_id,
                        event_time=t.intime.isoformat(),
                        description=f"Transfer {t.eventtype} ({t.careunit or 'NULL'})",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx + len(svcs)),
                    )
                )
                direct_facts.append(
                    f"Transfer {t.eventtype} ({t.careunit or 'NULL'}) at {t.intime.isoformat()} [{t.source_reference}]"
                )

        if "microbiology" in domains:
            micros = self.repo.get_microbiology(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                micros = [m for m in micros if m.hadm_id == hadm_id]
            if not micros:
                missing_notes.append("No microbiology culture records found for this patient/filter.")
            for idx, m in enumerate(micros):
                items.append(
                    RankedEvidenceItem(
                        source_table="microbiologyevents",
                        source_record_id=str(m.microevent_id),
                        source_reference=m.source_reference,
                        subject_id=m.subject_id,
                        hadm_id=m.hadm_id,
                        event_time=(m.charttime.isoformat() if m.charttime else m.chartdate.isoformat()),
                        description=f"{m.spec_type_desc} {m.test_name} (org={m.org_name or 'none/NULL'})",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Microbiology ({m.chartdate.isoformat()}): {m.spec_type_desc} / {m.test_name}, organism={m.org_name or 'none recorded'} [{m.source_reference}]"
                )

        if "timeline" in domains:
            tl = self.repo.get_timeline(subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0).items
            for idx, ev in enumerate(tl):
                src_table = ev.source_reference.split(":", 1)[0] if ":" in ev.source_reference else "timeline"
                src_rec = ev.source_reference.split(":", 1)[1] if ":" in ev.source_reference else str(idx)
                items.append(
                    RankedEvidenceItem(
                        source_table=src_table,
                        source_record_id=src_rec,
                        source_reference=ev.source_reference,
                        subject_id=ev.subject_id,
                        hadm_id=ev.hadm_id,
                        stay_id=ev.stay_id,
                        event_time=ev.event_time.isoformat(),
                        description=f"Timeline ({ev.event_type}): {ev.title}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )

        return items, direct_facts, derived_obs, missing_notes, sections

    def _run_vector_retrieval(
        self,
        *,
        subject_id: int,
        question: str,
        top_k: int,
        similarity_threshold: float,
        hadm_id: int | None,
        source_tables: list[str] | None,
    ) -> tuple[list[RankedEvidenceItem], float, float, str | None]:
        """Generate local query embedding and execute patient-scoped pgvector cosine search."""
        t_emb0 = time.perf_counter()
        try:
            vectors = self.embedding_provider.embed_texts([question])
            if not vectors:
                raise EmbeddingValidationError("Embedding provider returned empty list.")
            query_vec = vectors[0]
        except (LLMServiceError, EmbeddingValidationError, Exception) as exc:
            emb_ms = round((time.perf_counter() - t_emb0) * 1000.0, 2)
            logger.warning("Local query embedding failed (%s).", type(exc).__name__)
            return [], emb_ms, 0.0, f"Query embedding unavailable ({type(exc).__name__})."
        emb_ms = round((time.perf_counter() - t_emb0) * 1000.0, 2)

        # SQLite in-memory tests cannot execute pgvector `<=>` SQL operators; degrade cleanly.
        dialect_name = self.session.get_bind().dialect.name
        if dialect_name != "postgresql":
            return [], emb_ms, 0.0, f"pgvector cosine operator requires PostgreSQL (active dialect={dialect_name})."

        t_srch0 = time.perf_counter()
        try:
            # Fetch slightly extra when hadm_id filter is active so top_k post-filter stays populated
            fetch_k = min(50, top_k * 2 if hadm_id is not None else top_k)
            hits = search_patient_embeddings(
                self.session,
                subject_id=subject_id,
                query_embedding=query_vec,
                top_k=fetch_k,
                source_tables=source_tables,
                embedding_model=self.embedding_provider.model_name,
                expected_dimension=self.settings.embedding_dimension,
            )
        except (SQLAlchemyError, EmbeddingValidationError, Exception) as exc:
            srch_ms = round((time.perf_counter() - t_srch0) * 1000.0, 2)
            logger.warning("pgvector search failed (%s).", type(exc).__name__)
            return [], emb_ms, srch_ms, f"pgvector search failed ({type(exc).__name__})."
        srch_ms = round((time.perf_counter() - t_srch0) * 1000.0, 2)

        items: list[RankedEvidenceItem] = []
        for emb_row, cos_dist in hits:
            if emb_row.subject_id != subject_id:
                raise ValueError("Refused cross-patient vector hit from database.")
            if hadm_id is not None and emb_row.hadm_id is not None and emb_row.hadm_id != hadm_id:
                continue
            sim = max(0.0, min(1.0, 1.0 - float(cos_dist)))
            if sim < similarity_threshold:
                continue
            meta = emb_row.metadata_json or {}
            event_time = meta.get("event_time") or meta.get("latest_charttime")
            desc = (emb_row.content_text or emb_row.content_reference)[:280]
            items.append(
                RankedEvidenceItem(
                    source_table=emb_row.source_table,
                    source_record_id=emb_row.source_record_id,
                    source_reference=emb_row.content_reference,
                    subject_id=int(emb_row.subject_id),
                    hadm_id=emb_row.hadm_id,
                    stay_id=emb_row.stay_id,
                    event_time=str(event_time) if event_time else None,
                    description=desc,
                    content_text=emb_row.content_text,
                    retrieval_method="vector",
                    sql_score=0.0,
                    vector_score=round(sim, 6),
                    cosine_similarity=round(sim, 6),
                )
            )
            if len(items) >= top_k:
                break

        return items, emb_ms, srch_ms, None

    def retrieve(
        self,
        subject_id: int,
        request: HybridRetrievalRequest,
        *,
        conversation_history: list[dict[str, Any]] | None = None,
    ) -> HybridRetrievalResponse:
        """Execute patient-scoped SQL, vector, or hybrid retrieval with fusion and timing."""
        t_total0 = time.perf_counter()
        # 1. Validate patient exists first (404 PatientNotFoundError if absent)
        patient_detail = self.repo.get_patient_detail(subject_id)

        # 2. Deterministic query routing
        decision: QueryRouteDecision = route_clinical_query(
            request.question,
            conversation_history=conversation_history,
        )

        # Determine executed mode
        if request.retrieval_mode == "auto":
            executed_mode: ExecutedRetrievalMode = decision.recommended_mode
        else:
            executed_mode = request.retrieval_mode

        # Never retrieve clinical notes for strictly unsupported questions in auto mode
        if decision.query_intent == "unsupported_clinical_notes" and request.retrieval_mode == "auto":
            executed_mode = "none"

        sim_threshold = (
            request.similarity_threshold
            if request.similarity_threshold is not None
            else self.settings.hybrid_vector_similarity_threshold
        )

        sql_results: list[RankedEvidenceItem] = []
        vector_results: list[RankedEvidenceItem] = []
        direct_facts: list[str] = []
        derived_obs: list[str] = []
        missing_notes: list[str] = []
        sections: dict[str, Any] = {
            "patient_domain_counts": patient_detail.domain_counts.model_dump(),
        }

        if decision.asks_unsupported_notes:
            missing_notes.append(
                "Portions of the question referencing clinical notes, discharge summaries, radiology reports, "
                "or allergy/social narratives cannot be answered because MIMIC-IV Demo 2.2 lacks a note/ module."
            )

        sql_ms = 0.0
        vec_embed_ms = 0.0
        vec_search_ms = 0.0
        vector_fallback_reason: str | None = None

        # 3. SQL retrieval leg (skip DB queries when semantic-only hybrid has no explicit SQL domains)
        if executed_mode in ("sql", "hybrid"):
            sql_domains = list(decision.routed_domains)
            if not sql_domains and executed_mode == "sql":
                sql_domains = ["demographics", "admissions", "diagnoses"]
            if sql_domains:
                t_sql0 = time.perf_counter()
                (
                    sql_results,
                    direct_facts,
                    derived_obs,
                    sql_missing,
                    sql_sections,
                ) = self._run_sql_retrieval(
                    subject_id=subject_id,
                    domains=sql_domains,
                    hadm_id=request.hadm_id,
                    limit_per_domain=request.sql_limit_per_domain,
                )
                sections.update(sql_sections)
                for note in sql_missing:
                    if note not in missing_notes:
                        missing_notes.append(note)
                sql_ms = round((time.perf_counter() - t_sql0) * 1000.0, 2)

        # 4. Vector retrieval leg
        if executed_mode in ("vector", "hybrid"):
            vec_tables = (
                decision.vector_source_tables
                if executed_mode == "hybrid" and decision.query_intent != "semantic_clinical_context"
                else None
            )
            vector_results, vec_embed_ms, vec_search_ms, vector_fallback_reason = (
                self._run_vector_retrieval(
                    subject_id=subject_id,
                    question=request.question,
                    top_k=request.top_k,
                    similarity_threshold=sim_threshold,
                    hadm_id=request.hadm_id,
                    source_tables=vec_tables,
                )
            )
            # In semantic_clinical_context or vector-only mode, expose vector hits as direct DB facts too
            for vr in vector_results[:8]:
                fact_line = f"{vr.description} [{vr.source_reference}]"
                if fact_line not in direct_facts:
                    direct_facts.append(fact_line)

        # 5. Fusion & deduplication
        t_fus0 = time.perf_counter()
        fused_evidence, overlap_count = fuse_sql_and_vector_results(
            subject_id=subject_id,
            sql_results=sql_results,
            vector_results=vector_results,
            sql_weight=self.settings.hybrid_sql_weight,
            vector_weight=self.settings.hybrid_vector_weight,
            overlap_bonus=self.settings.hybrid_overlap_bonus,
        )
        fusion_ms = round((time.perf_counter() - t_fus0) * 1000.0, 2)
        total_ms = round((time.perf_counter() - t_total0) * 1000.0, 2)

        source_refs = [ev.source_reference for ev in fused_evidence]
        logger.info(
            "Hybrid retrieval completed (mode=%s, intent=%s, sql=%s, vector=%s, fused=%s, overlap=%s, total_ms=%.1f).",
            executed_mode,
            decision.query_intent,
            len(sql_results),
            len(vector_results),
            len(fused_evidence),
            overlap_count,
            total_ms,
        )

        return HybridRetrievalResponse(
            subject_id=subject_id,
            hadm_id_filter=request.hadm_id,
            retrieval_mode=executed_mode,
            sql_results=sql_results,
            vector_results=vector_results,
            fused_evidence=fused_evidence,
            source_references=source_refs,
            direct_database_facts=direct_facts,
            derived_observations=derived_obs,
            missing_or_unavailable_information=missing_notes,
            retrieval_metadata=RetrievalMetadata(
                requested_mode=request.retrieval_mode,
                executed_mode=executed_mode,
                query_intent=decision.query_intent,
                routed_domains=decision.routed_domains,
                asks_unsupported_notes=decision.asks_unsupported_notes,
                followup_context_used=decision.followup_context_used,
                sql_weight=self.settings.hybrid_sql_weight,
                vector_weight=self.settings.hybrid_vector_weight,
                overlap_bonus=self.settings.hybrid_overlap_bonus,
                similarity_threshold=sim_threshold,
                sql_result_count=len(sql_results),
                vector_result_count=len(vector_results),
                fused_result_count=len(fused_evidence),
                deduplicated_overlap_count=overlap_count,
                vector_fallback_reason=vector_fallback_reason,
                notes_module_available=False,
                context_truncated=False,
            ),
            timing=RetrievalTiming(
                sql_ms=sql_ms,
                vector_embed_ms=vec_embed_ms,
                vector_search_ms=vec_search_ms,
                vector_total_ms=round(vec_embed_ms + vec_search_ms, 2),
                fusion_ms=fusion_ms,
                total_ms=total_ms,
            ),
            dataset_limitations=list(DATASET_LIMITATIONS),
            structured_context=sections,
        )
