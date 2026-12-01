"""Longitudinal clinical summary service foundation (Phase 3A).

Retrieves strictly patient-scoped records from PostgreSQL, organizes compact
chronological context, invokes local Ollama for structured synthesis, validates
references against the retrieved evidence set, and provides a deterministic
evidence-backed fallback whenever Ollama is unavailable or fails validation.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.llm.ollama_client import OllamaClient
from backend.llm.summary_prompt import SUMMARY_SYSTEM_PROMPT, build_summary_user_prompt
from backend.retrieval.clinical_formatters import (
    filter_user_facing_notes,
    format_admission_type,
    format_clinical_datetime,
    format_discharge_location,
    format_gender,
    format_lab_value,
    format_medication_window,
)
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.schemas.common import SourceReference
from backend.schemas.summary import LongitudinalSummaryResponse, StructuredClinicalSummary

logger = get_logger("services.summary")


class LongitudinalSummaryService:
    """Foundation service for evidence-grounded longitudinal patient summaries."""

    def __init__(
        self,
        session: Session,
        *,
        settings: AppSettings | None = None,
        ollama_client: OllamaClient | None = None,
    ) -> None:
        self.repo = ClinicalRepository(session)
        self.settings = settings or get_app_settings()
        self.ollama = ollama_client or OllamaClient(settings=self.settings)

    def _build_evidence_bundle(
        self,
        subject_id: int,
    ) -> tuple[dict[str, Any], list[SourceReference], StructuredClinicalSummary]:
        """Collect bounded, chronological patient-scoped context and build deterministic summary."""
        detail = self.repo.get_patient_detail(subject_id)
        admissions = self.repo.get_admissions(subject_id, limit=5, offset=0).items
        diagnoses = self.repo.get_diagnoses(subject_id, limit=10, offset=0).items
        medications = self.repo.get_medications(subject_id, limit=10, offset=0).items
        labs = self.repo.get_labs(subject_id, abnormal_only=True, limit=10, offset=0).items
        if not labs:
            labs = self.repo.get_labs(subject_id, abnormal_only=False, limit=10, offset=0).items
        procedures = self.repo.get_procedures(subject_id, limit=10, offset=0).items
        icu_stays = self.repo.get_icu_stays(subject_id, limit=5, offset=0).items

        refs: list[SourceReference] = []
        refs.append(SourceReference(table="patients", record_id=str(detail.subject_id)))

        for adm in admissions:
            refs.append(
                SourceReference(
                    table="admissions",
                    record_id=str(adm.hadm_id),
                    hadm_id=adm.hadm_id,
                    timestamp=adm.admittime.isoformat(),
                )
            )
        for dx in diagnoses:
            refs.append(
                SourceReference(
                    table="diagnoses_icd",
                    record_id=dx.source_reference.split(":", 1)[1],
                    hadm_id=dx.hadm_id,
                    timestamp=dx.admittime.isoformat() if dx.admittime else None,
                )
            )
        for med in medications:
            refs.append(
                SourceReference(
                    table="prescriptions",
                    record_id=str(med.prescription_id),
                    hadm_id=med.hadm_id,
                    timestamp=med.starttime.isoformat(),
                )
            )
        for lab in labs:
            refs.append(
                SourceReference(
                    table="labevents",
                    record_id=str(lab.labevent_id),
                    hadm_id=lab.hadm_id,
                    timestamp=lab.charttime.isoformat(),
                )
            )
        for proc in procedures:
            refs.append(
                SourceReference(
                    table=proc.procedure_source,
                    record_id=proc.source_reference.split(":", 1)[1],
                    hadm_id=proc.hadm_id,
                    stay_id=proc.stay_id,
                    timestamp=proc.event_date_or_time.isoformat(),
                )
            )
        for icu in icu_stays:
            refs.append(
                SourceReference(
                    table="icustays",
                    record_id=str(icu.stay_id),
                    hadm_id=icu.hadm_id,
                    stay_id=icu.stay_id,
                    timestamp=icu.intime.isoformat(),
                )
            )

        evidence_bundle: dict[str, Any] = {
            "patient": {
                "subject_id": detail.subject_id,
                "gender": detail.gender,
                "anchor_age": detail.anchor_age,
                "anchor_year_group": detail.anchor_year_group,
                "dod": detail.dod.isoformat() if detail.dod else None,
                "total_admissions": detail.domain_counts.admissions,
                "total_icu_stays": detail.domain_counts.icustays,
                "notes_module_available": False,
                "source_reference": f"patients:{detail.subject_id}",
            },
            "recent_admissions": [
                {
                    "hadm_id": a.hadm_id,
                    "admittime": a.admittime.isoformat(),
                    "dischtime": a.dischtime.isoformat(),
                    "admission_type": a.admission_type,
                    "discharge_location": a.discharge_location,
                    "hospital_expire_flag": a.hospital_expire_flag,
                    "source_reference": a.source_reference,
                }
                for a in admissions
            ],
            "top_diagnoses": [
                {
                    "hadm_id": d.hadm_id,
                    "seq_num": d.seq_num,
                    "icd_code": d.icd_code,
                    "icd_version": d.icd_version,
                    "long_title": d.long_title,
                    "source_reference": d.source_reference,
                }
                for d in diagnoses
            ],
            "recent_medications": [
                {
                    "hadm_id": m.hadm_id,
                    "drug": m.drug,
                    "route": m.route,
                    "dose_val_rx": m.dose_val_rx,
                    "dose_unit_rx": m.dose_unit_rx,
                    "starttime": m.starttime.isoformat(),
                    "stoptime": m.stoptime.isoformat() if m.stoptime else None,
                    "source_reference": m.source_reference,
                }
                for m in medications
            ],
            "notable_labs": [
                {
                    "hadm_id": lb.hadm_id,
                    "charttime": lb.charttime.isoformat(),
                    "label": lb.label,
                    "value": lb.value,
                    "valuenum": lb.valuenum,
                    "valueuom": lb.valueuom,
                    "flag": lb.flag,
                    "source_reference": lb.source_reference,
                }
                for lb in labs
            ],
            "procedures": [
                {
                    "hadm_id": pr.hadm_id,
                    "stay_id": pr.stay_id,
                    "date_or_time": pr.event_date_or_time.isoformat(),
                    "description": pr.description,
                    "code": pr.code_or_itemid,
                    "source_reference": pr.source_reference,
                }
                for pr in procedures
            ],
            "icu_stays": [
                {
                    "stay_id": s.stay_id,
                    "hadm_id": s.hadm_id,
                    "first_careunit": s.first_careunit,
                    "intime": s.intime.isoformat(),
                    "outtime": s.outtime.isoformat(),
                    "los_days": s.los,
                    "source_reference": s.source_reference,
                }
                for s in icu_stays
            ],
            "missing_data_notices": detail.missing_data_notices,
        }

        all_ref_strings = [f"{r.table}:{r.record_id}" for r in refs]
        gender_label = format_gender(detail.gender)
        deterministic = StructuredClinicalSummary(
            overview=(
                f"Patient #{detail.subject_id} ({gender_label}, age {detail.anchor_age}) has "
                f"{detail.domain_counts.admissions} recorded hospital stay(s) and "
                f"{detail.domain_counts.icustays} ICU stay(s)."
            ),
            key_admissions=[
                (
                    f"{format_admission_type(a.admission_type)} hospital stay from "
                    f"{format_clinical_datetime(a.admittime)} to {format_clinical_datetime(a.dischtime)}"
                    + (
                        f", discharged to {format_discharge_location(a.discharge_location)}"
                        if format_discharge_location(a.discharge_location)
                        else ""
                    )
                    + f" [{a.source_reference}]"
                )
                for a in admissions
            ],
            key_diagnoses=[
                f"{d.long_title} (ICD-{d.icd_version} {d.icd_code}) [{d.source_reference}]"
                for d in diagnoses
            ],
            key_medications=[
                (
                    f"Past medication order: {m.drug}"
                    + (f" ({m.dose_val_rx} {m.dose_unit_rx or ''})".strip() if m.dose_val_rx else "")
                    + (f", {m.route}" if m.route else "")
                    + f" — {format_medication_window(m.starttime, m.stoptime, is_stoptime_before_starttime=m.is_stoptime_before_starttime)} "
                    f"[{m.source_reference}]"
                ).strip()
                for m in medications
            ],
            key_laboratory_findings=[
                (
                    f"{lb.label or 'Lab test'}: "
                    f"{format_lab_value(value=lb.value, valuenum=lb.valuenum, valueuom=lb.valueuom)[0]}"
                    + (f" (flagged {lb.flag})" if lb.flag else "")
                    + f" on {format_clinical_datetime(lb.charttime)} [{lb.source_reference}]"
                ).strip()
                for lb in labs
            ],
            key_procedures_and_icu=[
                *[
                    f"ICU stay in {s.first_careunit} ({s.los:.1f} days, {format_clinical_datetime(s.intime)}) [{s.source_reference}]"
                    for s in icu_stays
                ],
                *[
                    f"Procedure: {pr.description} ({format_clinical_datetime(pr.event_date_or_time)}) [{pr.source_reference}]"
                    for pr in procedures
                ],
            ],
            documented_missing_information=[],
            source_references=all_ref_strings,
        )

        return evidence_bundle, refs, deterministic

    def generate_summary(
        self,
        subject_id: int,
        *,
        use_llm: bool = True,
    ) -> LongitudinalSummaryResponse:
        """Generate a patient-scoped longitudinal summary via local Ollama or deterministic fallback."""
        evidence_bundle, refs, deterministic = self._build_evidence_bundle(subject_id)
        allowed_ref_set = {f"{r.table}:{r.record_id}" for r in refs}

        if not use_llm:
            return LongitudinalSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason="Deterministic summary requested explicitly.",
                notes_module_available=False,
                summary=deterministic,
                verified_references=refs,
            )

        user_prompt = build_summary_user_prompt(evidence_bundle)
        try:
            llm_summary = self.ollama.generate_structured(
                system_prompt=SUMMARY_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_model=StructuredClinicalSummary,
            )
            # Filter any hallucinated references to strictly verified database references.
            grounded_refs = [ref for ref in llm_summary.source_references if ref in allowed_ref_set]
            if not grounded_refs:
                grounded_refs = sorted(allowed_ref_set)
            llm_summary.source_references = grounded_refs

            llm_summary.documented_missing_information = filter_user_facing_notes(
                llm_summary.documented_missing_information
            )

            return LongitudinalSummaryResponse(
                subject_id=subject_id,
                generation_mode="ollama_local",
                model_used=self.settings.ollama_model,
                fallback_reason=None,
                notes_module_available=False,
                summary=llm_summary,
                verified_references=refs,
            )
        except LLMServiceError as exc:
            if not self.settings.enable_deterministic_fallback:
                raise
            logger.warning(
                "Falling back to deterministic longitudinal summary (%s).",
                exc.code,
            )
            return LongitudinalSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason=str(exc),
                notes_module_available=False,
                summary=deterministic,
                verified_references=refs,
            )
