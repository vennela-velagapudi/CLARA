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
from backend.retrieval.clinical_formatters import (
    build_dataset_limitations,
    format_admission_type,
    format_clinical_datetime,
    format_discharge_location,
    format_gender,
    format_historical_death_status,
    format_lab_evidence_value,
    format_lab_value,
    format_medication_window,
    format_transfer_event,
)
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
            gender_label = format_gender(detail.gender)
            death_status = format_historical_death_status(detail.dod)
            demo_summary = f"{gender_label}, age {detail.anchor_age}"
            if death_status:
                demo_summary = f"{demo_summary}. {death_status}"
            items.append(
                RankedEvidenceItem(
                    source_table="patients",
                    source_record_id=str(detail.subject_id),
                    source_reference=ref,
                    subject_id=detail.subject_id,
                    description=demo_summary,
                    value=detail.dod.isoformat() if detail.dod else None,
                    retrieval_method="sql",
                    sql_score=_normalize_sql_rank_score(0),
                )
            )
            sections["demographics"] = {
                "gender": detail.gender,
                "gender_label": gender_label,
                "anchor_age": detail.anchor_age,
                "dod": format_clinical_datetime(detail.dod) if detail.dod else None,
                "source_reference": ref,
            }
            direct_facts.append(f"Patient profile: {demo_summary} [{ref}]")

        if "missing_data" in domains:
            ref = f"patients:{detail.subject_id}"
            counts_dict = detail.domain_counts.model_dump()
            zero_domains = [k for k, v in counts_dict.items() if v == 0]
            present_domains = {k: v for k, v in counts_dict.items() if v > 0}
            domain_friendly_names = {
                "admissions": "hospital stays",
                "icustays": "ICU stays",
                "diagnoses_icd": "diagnoses",
                "drgcodes": "DRG codes",
                "labevents": "lab results",
                "prescriptions": "medication orders",
                "emar": "medication administration records",
                "pharmacy": "pharmacy orders",
                "procedures_icd": "hospital procedures",
                "icu_procedureevents": "ICU procedures",
                "transfers": "care-unit transfers",
                "services": "care team assignments",
                "microbiologyevents": "microbiology cultures",
                "omr": "outpatient measurements",
            }
            zero_friendly = [domain_friendly_names.get(z, z.replace("_", " ")) for z in zero_domains]
            items.append(
                RankedEvidenceItem(
                    source_table="patients",
                    source_record_id=f"{detail.subject_id}:coverage",
                    source_reference=ref,
                    subject_id=detail.subject_id,
                    description=(
                        f"Chart summary: {len(present_domains)} clinical categories have records on file"
                        + (f"; no records on file for {', '.join(zero_friendly)}" if zero_friendly else "")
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
                "missing_data_notices": [],
                "source_reference": ref,
            }
            direct_facts.append(
                f"There are no clinical notes, discharge summaries, or radiology reports on file for this patient [{ref}]"
            )
            if zero_friendly:
                direct_facts.append(
                    f"No records are on file for: {', '.join(zero_friendly)} [{ref}]"
                )

        if "admissions" in domains:
            adms = self.repo.get_admissions(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                adms = [a for a in adms if a.hadm_id == hadm_id]
            for idx, a in enumerate(adms):
                adm_label = format_admission_type(a.admission_type)
                disch_label = format_discharge_location(a.discharge_location)
                adm_desc = (
                    f"{adm_label} hospital stay from {format_clinical_datetime(a.admittime)} "
                    f"to {format_clinical_datetime(a.dischtime)}"
                )
                if disch_label and a.hospital_expire_flag != 1:
                    adm_desc += f", discharged to {disch_label}"
                if a.hospital_expire_flag == 1:
                    adm_desc += "; in-hospital death recorded"
                items.append(
                    RankedEvidenceItem(
                        source_table="admissions",
                        source_record_id=str(a.hadm_id),
                        source_reference=a.source_reference,
                        subject_id=a.subject_id,
                        hadm_id=a.hadm_id,
                        event_time=a.admittime.isoformat(),
                        description=adm_desc,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(f"{adm_desc} [{a.source_reference}]")

        if "diagnoses" in domains:
            dxs = self.repo.get_diagnoses(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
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
                        description=f"{d.long_title} (ICD-{d.icd_version} {d.icd_code})",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Diagnosis: {d.long_title} (ICD-{d.icd_version} {d.icd_code}) [{d.source_reference}]"
                )

        if "medications" in domains:
            meds = self.repo.get_medications(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
            if meds:
                missing_notes.append(HISTORICAL_MEDICATION_DISCLAIMER)
            for idx, m in enumerate(meds):
                window_txt = format_medication_window(
                    m.starttime,
                    m.stoptime,
                    is_stoptime_before_starttime=m.is_stoptime_before_starttime,
                )
                dose_parts = [p for p in (m.dose_val_rx, m.dose_unit_rx) if p]
                details: list[str] = []
                if dose_parts:
                    details.append(" ".join(dose_parts))
                if m.route:
                    details.append(m.route)
                detail_str = f" ({', '.join(details)})" if details else ""
                items.append(
                    RankedEvidenceItem(
                        source_table="prescriptions",
                        source_record_id=str(m.prescription_id),
                        source_reference=m.source_reference,
                        subject_id=m.subject_id,
                        hadm_id=m.hadm_id,
                        event_time=m.starttime.isoformat(),
                        description=f"Past medication order: {m.drug}{detail_str} — {window_txt}",
                        value=m.dose_val_rx,
                        unit=m.dose_unit_rx,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Past medication order: {m.drug}{detail_str} — {window_txt} [{m.source_reference}]".strip()
                )

        if "labs" in domains:
            recent_pool = self.lab_repo.get_recent_labs(
                subject_id, hadm_id=hadm_id, limit=max(limit_per_domain, 16), offset=0
            ).items
            abnormal_first = [lb for lb in recent_pool if lb.source_abnormal_flag]
            normal_rest = [lb for lb in recent_pool if not lb.source_abnormal_flag]
            recent_labs = (abnormal_first + normal_rest)[:limit_per_domain]
            lab_catalog = self.lab_repo.list_patient_lab_tests(
                subject_id, hadm_id=hadm_id, limit=4, offset=0
            ).items
            for idx, lb in enumerate(recent_labs):
                lab_display, is_missing_lab = format_lab_value(
                    value=lb.value,
                    valuenum=lb.valuenum,
                    valueuom=lb.valueuom,
                )
                flag_suffix = (
                    f" (flagged {lb.source_abnormal_flag})"
                    if lb.source_abnormal_flag
                    else (" (no numeric result)" if is_missing_lab else "")
                )
                items.append(
                    RankedEvidenceItem(
                        source_table="labevents",
                        source_record_id=str(lb.labevent_id),
                        source_reference=lb.source_reference,
                        subject_id=lb.subject_id,
                        hadm_id=lb.hadm_id,
                        event_time=lb.charttime.isoformat(),
                        description=f"{lb.label or 'Lab test'}: {lab_display}{flag_suffix}",
                        value=format_lab_evidence_value(value=lb.value, valuenum=lb.valuenum),
                        unit=lb.valueuom,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"{lb.label or 'Lab test'}: {lab_display}{flag_suffix} on {format_clinical_datetime(lb.charttime)} [{lb.source_reference}]".strip()
                )
            for cat in lab_catalog[:3]:
                if cat.numeric_count >= 2:
                    tr = self.lab_repo.get_lab_trend(
                        subject_id, cat.itemid, hadm_id=hadm_id, limit=2, offset=0
                    )
                    if tr and tr.derived_absolute_delta is not None:
                        u = f" {tr.units_observed[0]}" if tr.units_observed else ""
                        direction_word = (
                            "increased"
                            if tr.derived_trend_direction == "increased"
                            else (
                                "decreased"
                                if tr.derived_trend_direction == "decreased"
                                else "remained unchanged"
                            )
                        )
                        derived_obs.append(
                            f"{tr.label or 'Lab test'} {direction_word} from {tr.earliest_valuenum:g}{u} "
                            f"to {tr.latest_valuenum:g}{u} (change of {tr.derived_absolute_delta:+g}{u} across {tr.numeric_measurements} results)."
                        )
            sections["derived_lab_trends"] = derived_obs

        if "procedures" in domains:
            procs = self.repo.get_procedures(
                subject_id, hadm_id=hadm_id, limit=limit_per_domain, offset=0
            ).items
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
                        description=f"Procedure: {pr.description}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Procedure: {pr.description} on {format_clinical_datetime(pr.event_date_or_time)} [{pr.source_reference}]"
                )

        if "icu_stays" in domains:
            icus = self.repo.get_icu_stays(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                icus = [s for s in icus if s.hadm_id == hadm_id]
            for idx, s in enumerate(icus):
                unit_label = (
                    s.first_careunit
                    if s.first_careunit == s.last_careunit or not s.last_careunit
                    else f"{s.first_careunit} to {s.last_careunit}"
                )
                items.append(
                    RankedEvidenceItem(
                        source_table="icustays",
                        source_record_id=str(s.stay_id),
                        source_reference=s.source_reference,
                        subject_id=s.subject_id,
                        hadm_id=s.hadm_id,
                        stay_id=s.stay_id,
                        event_time=s.intime.isoformat(),
                        description=f"ICU stay in {unit_label} ({s.los:.1f} days)",
                        value=f"{s.los:.1f}",
                        unit="days",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"ICU stay in {unit_label} from {format_clinical_datetime(s.intime)} to {format_clinical_datetime(s.outtime)} ({s.los:.1f} days) [{s.source_reference}]"
                )

        if "transfers_services" in domains:
            svcs = self.repo.get_services(subject_id, limit=limit_per_domain, offset=0).items
            tfs = self.repo.get_transfers(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                svcs = [s for s in svcs if s.hadm_id == hadm_id]
                tfs = [t for t in tfs if t.hadm_id == hadm_id]
            for idx, s in enumerate(svcs):
                rec_id = f"{s.hadm_id}:{s.transfertime.isoformat()}:{s.curr_service}"
                svc_desc = (
                    f"Care team changed from {s.prev_service} to {s.curr_service}"
                    if s.prev_service
                    else f"Admitting care team: {s.curr_service}"
                )
                items.append(
                    RankedEvidenceItem(
                        source_table="services",
                        source_record_id=rec_id,
                        source_reference=s.source_reference,
                        subject_id=s.subject_id,
                        hadm_id=s.hadm_id,
                        event_time=s.transfertime.isoformat(),
                        description=svc_desc,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"{svc_desc} on {format_clinical_datetime(s.transfertime)} [{s.source_reference}]"
                )
            for idx, t in enumerate(tfs):
                verb = format_transfer_event(t.eventtype)
                tr_desc = f"{verb} — {t.careunit}" if t.careunit else verb
                items.append(
                    RankedEvidenceItem(
                        source_table="transfers",
                        source_record_id=str(t.transfer_id),
                        source_reference=t.source_reference,
                        subject_id=t.subject_id,
                        hadm_id=t.hadm_id,
                        event_time=t.intime.isoformat(),
                        description=tr_desc,
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx + len(svcs)),
                    )
                )
                direct_facts.append(
                    f"{tr_desc} on {format_clinical_datetime(t.intime)} [{t.source_reference}]"
                )

        if "microbiology" in domains:
            micros = self.repo.get_microbiology(subject_id, limit=limit_per_domain, offset=0).items
            if hadm_id is not None:
                micros = [m for m in micros if m.hadm_id == hadm_id]
            for idx, m in enumerate(micros):
                org_part = f", organism: {m.org_name}" if m.org_name else ", no organism isolated"
                items.append(
                    RankedEvidenceItem(
                        source_table="microbiologyevents",
                        source_record_id=str(m.microevent_id),
                        source_reference=m.source_reference,
                        subject_id=m.subject_id,
                        hadm_id=m.hadm_id,
                        event_time=(m.charttime.isoformat() if m.charttime else m.chartdate.isoformat()),
                        description=f"{m.spec_type_desc} {m.test_name}{org_part}",
                        retrieval_method="sql",
                        sql_score=_normalize_sql_rank_score(idx),
                    )
                )
                direct_facts.append(
                    f"Microbiology ({format_clinical_datetime(m.chartdate)}): {m.spec_type_desc} — {m.test_name}{org_part} [{m.source_reference}]"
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
                "There are no clinical notes, discharge summaries, radiology reports, or allergy records on file for this patient."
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
            dataset_limitations=build_dataset_limitations(retrieval_mode=executed_mode),
            structured_context=sections,
        )
