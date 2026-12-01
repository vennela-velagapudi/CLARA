"""Complete longitudinal clinical handoff summary service.

Retrieves strictly patient-scoped evidence across clinical domains from PostgreSQL,
constructs verifiable `EvidenceItem` provenance, synthesizes a plain-English physician
handoff brief via local Ollama, validates every cited reference against retrieved records,
and falls back to a clean, human-readable deterministic summary when Ollama is unavailable.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.llm.intelligence_prompts import HANDOFF_SYSTEM_PROMPT, build_handoff_user_prompt
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.clinical_formatters import (
    build_dataset_limitations,
    filter_user_facing_notes,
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
from backend.retrieval.lab_repository import LabTrendRepository
from backend.schemas.intelligence import (
    EvidenceItem,
    HandoffSummaryContent,
    HandoffSummaryResponse,
)

logger = get_logger("services.handoff")

HISTORICAL_MEDICATION_DISCLAIMER = (
    "These are past hospital medication orders from prior visits and may not reflect "
    "what the patient is currently taking."
)

DATASET_LIMITATIONS: list[str] = build_dataset_limitations(retrieval_mode="sql_only")


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {word}"


class ClinicalHandoffService:
    """Builds complete, evidence-grounded longitudinal handoff summaries in plain English."""

    def __init__(
        self,
        session: Session,
        *,
        settings: AppSettings | None = None,
        ollama_client: OllamaClient | None = None,
    ) -> None:
        self.repo = ClinicalRepository(session)
        self.lab_repo = LabTrendRepository(session)
        self.settings = settings or get_app_settings()
        self.ollama = ollama_client or OllamaClient(settings=self.settings)

    def _collect_handoff_context(
        self,
        subject_id: int,
    ) -> tuple[dict[str, Any], list[EvidenceItem], HandoffSummaryContent, dict[str, int]]:
        detail = self.repo.get_patient_detail(subject_id)
        admissions = self.repo.get_admissions(subject_id, limit=5, offset=0).items
        diagnoses = self.repo.get_diagnoses(subject_id, limit=8, offset=0).items
        medications = self.repo.get_medications(subject_id, limit=8, offset=0).items

        # Prioritize abnormal labs first, then recency
        recent_lab_pool = self.lab_repo.get_recent_labs(subject_id, limit=16, offset=0).items
        abnormal_recent = [lb for lb in recent_lab_pool if lb.source_abnormal_flag]
        other_recent = [lb for lb in recent_lab_pool if not lb.source_abnormal_flag]
        recent_labs = (abnormal_recent + other_recent)[:8]

        lab_catalog = self.lab_repo.list_patient_lab_tests(subject_id, limit=5, offset=0).items
        procedures = self.repo.get_procedures(subject_id, limit=8, offset=0).items
        icu_stays = self.repo.get_icu_stays(subject_id, limit=5, offset=0).items
        transfers = self.repo.get_transfers(subject_id, limit=8, offset=0).items
        services = self.repo.get_services(subject_id, limit=8, offset=0).items

        gender_label = format_gender(detail.gender)

        # Compute notable lab changes (derived observations) in plain English
        lab_change_observations: list[str] = []
        for cat in lab_catalog[:3]:
            if cat.numeric_count < 2:
                continue
            trend = self.lab_repo.get_lab_trend(subject_id, cat.itemid, limit=2, offset=0)
            if trend and trend.derived_absolute_delta is not None:
                unit_txt = f" {trend.units_observed[0]}" if trend.units_observed else ""
                earliest_dt = format_clinical_datetime(trend.earliest_charttime)
                latest_dt = format_clinical_datetime(trend.latest_charttime)
                direction_word = (
                    "increased"
                    if trend.derived_trend_direction == "increased"
                    else (
                        "decreased"
                        if trend.derived_trend_direction == "decreased"
                        else "remained unchanged"
                    )
                )
                lab_change_observations.append(
                    f"{trend.label or 'Lab test'} {direction_word} from "
                    f"{trend.earliest_valuenum:g}{unit_txt} ({earliest_dt}) to "
                    f"{trend.latest_valuenum:g}{unit_txt} ({latest_dt}), a change of "
                    f"{trend.derived_absolute_delta:+g}{unit_txt} across "
                    f"{_plural(trend.numeric_measurements, 'result')}."
                )

        # Build traceable EvidenceItem list strictly from retrieved rows
        death_status = format_historical_death_status(detail.dod)
        demo_desc = f"{gender_label}, age {detail.anchor_age}"
        if death_status:
            demo_desc = f"{demo_desc}. {death_status}"

        evidence: list[EvidenceItem] = [
            EvidenceItem(
                source_table="patients",
                source_record_id=str(detail.subject_id),
                source_reference=f"patients:{detail.subject_id}",
                subject_id=detail.subject_id,
                description=demo_desc,
                value=detail.dod.isoformat() if detail.dod else None,
            )
        ]

        for a in admissions:
            adm_label = format_admission_type(a.admission_type)
            disch_label = format_discharge_location(a.discharge_location)
            parts = [
                f"{adm_label} hospital stay from {format_clinical_datetime(a.admittime)} "
                f"to {format_clinical_datetime(a.dischtime)}"
            ]
            if disch_label:
                parts.append(f"discharged to {disch_label}")
            if a.hospital_expire_flag == 1:
                parts.append("in-hospital death recorded")
            evidence.append(
                EvidenceItem(
                    source_table="admissions",
                    source_record_id=str(a.hadm_id),
                    source_reference=a.source_reference,
                    subject_id=a.subject_id,
                    hadm_id=a.hadm_id,
                    event_time=a.admittime.isoformat(),
                    description=", ".join(parts),
                )
            )
        for d in diagnoses:
            evidence.append(
                EvidenceItem(
                    source_table="diagnoses_icd",
                    source_record_id=d.source_reference.split(":", 1)[1],
                    source_reference=d.source_reference,
                    subject_id=d.subject_id,
                    hadm_id=d.hadm_id,
                    event_time=d.admittime.isoformat() if d.admittime else None,
                    description=f"{d.long_title} (ICD-{d.icd_version} {d.icd_code})",
                )
            )
        for m in medications:
            window_txt = format_medication_window(
                m.starttime,
                m.stoptime,
                is_stoptime_before_starttime=m.is_stoptime_before_starttime,
            )
            route_part = f", {m.route}" if m.route else ""
            evidence.append(
                EvidenceItem(
                    source_table="prescriptions",
                    source_record_id=str(m.prescription_id),
                    source_reference=m.source_reference,
                    subject_id=m.subject_id,
                    hadm_id=m.hadm_id,
                    event_time=m.starttime.isoformat(),
                    description=f"Past medication order: {m.drug}{route_part} ({window_txt})",
                    value=m.dose_val_rx,
                    unit=m.dose_unit_rx,
                )
            )
        for lb in recent_labs:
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
            evidence.append(
                EvidenceItem(
                    source_table="labevents",
                    source_record_id=str(lb.labevent_id),
                    source_reference=lb.source_reference,
                    subject_id=lb.subject_id,
                    hadm_id=lb.hadm_id,
                    event_time=lb.charttime.isoformat(),
                    description=f"{lb.label or 'Lab test'}: {lab_display}{flag_suffix}",
                    value=format_lab_evidence_value(value=lb.value, valuenum=lb.valuenum),
                    unit=lb.valueuom,
                )
            )
        for pr in procedures:
            evidence.append(
                EvidenceItem(
                    source_table=pr.procedure_source,
                    source_record_id=pr.source_reference.split(":", 1)[1],
                    source_reference=pr.source_reference,
                    subject_id=pr.subject_id,
                    hadm_id=pr.hadm_id,
                    stay_id=pr.stay_id,
                    event_time=pr.event_date_or_time.isoformat(),
                    description=f"Procedure: {pr.description}",
                )
            )
        for icu in icu_stays:
            unit_label = (
                icu.first_careunit
                if icu.first_careunit == icu.last_careunit or not icu.last_careunit
                else f"{icu.first_careunit} to {icu.last_careunit}"
            )
            evidence.append(
                EvidenceItem(
                    source_table="icustays",
                    source_record_id=str(icu.stay_id),
                    source_reference=icu.source_reference,
                    subject_id=icu.subject_id,
                    hadm_id=icu.hadm_id,
                    stay_id=icu.stay_id,
                    event_time=icu.intime.isoformat(),
                    description=(
                        f"ICU stay in {unit_label} from "
                        f"{format_clinical_datetime(icu.intime)} to {format_clinical_datetime(icu.outtime)}"
                    ),
                    value=f"{icu.los:.1f}",
                    unit="days",
                )
            )
        for tr in transfers:
            verb = format_transfer_event(tr.eventtype)
            unit_txt = f" — {tr.careunit}" if tr.careunit else ""
            evidence.append(
                EvidenceItem(
                    source_table="transfers",
                    source_record_id=str(tr.transfer_id),
                    source_reference=tr.source_reference,
                    subject_id=tr.subject_id,
                    hadm_id=tr.hadm_id,
                    event_time=tr.intime.isoformat(),
                    description=f"{verb}{unit_txt} on {format_clinical_datetime(tr.intime)}",
                )
            )
        for sv in services:
            svc_desc = (
                f"Care team changed from {sv.prev_service} to {sv.curr_service}"
                if sv.prev_service
                else f"Admitting care team: {sv.curr_service}"
            )
            evidence.append(
                EvidenceItem(
                    source_table="services",
                    source_record_id=sv.source_reference.split(":", 1)[1],
                    source_reference=sv.source_reference,
                    subject_id=sv.subject_id,
                    hadm_id=sv.hadm_id,
                    event_time=sv.transfertime.isoformat(),
                    description=f"{svc_desc} on {format_clinical_datetime(sv.transfertime)}",
                )
            )

        domain_counts_dict = detail.domain_counts.model_dump()
        all_refs = [ev.source_reference for ev in evidence]

        def _format_admission_line(a: Any) -> str:
            adm_label = format_admission_type(a.admission_type)
            disch_label = format_discharge_location(a.discharge_location)
            line = (
                f"{adm_label} hospital stay from {format_clinical_datetime(a.admittime)} "
                f"to {format_clinical_datetime(a.dischtime)}"
            )
            if disch_label and a.hospital_expire_flag != 1:
                line += f", discharged to {disch_label}"
            if a.hospital_expire_flag == 1:
                line += "; in-hospital death was recorded during this stay"
            return f"{line}."

        def _format_medication_line(m: Any) -> str:
            dose_parts = [p for p in (m.dose_val_rx, m.dose_unit_rx) if p]
            details: list[str] = []
            if dose_parts:
                details.append(" ".join(dose_parts))
            if m.route:
                details.append(m.route)
            detail_str = f" ({', '.join(details)})" if details else ""
            window_str = format_medication_window(
                m.starttime,
                m.stoptime,
                is_stoptime_before_starttime=m.is_stoptime_before_starttime,
            )
            return f"{m.drug}{detail_str} — {window_str}."

        def _format_lab_line(lb: Any) -> str:
            val_text, is_missing_lab = format_lab_value(
                value=lb.value,
                valuenum=lb.valuenum,
                valueuom=lb.valueuom,
            )
            if lb.source_abnormal_flag:
                flag_part = f" (flagged {lb.source_abnormal_flag})"
            elif is_missing_lab:
                flag_part = " (no numeric result recorded)"
            else:
                flag_part = ""
            return (
                f"{lb.label or 'Lab test'}: {val_text}{flag_part} "
                f"on {format_clinical_datetime(lb.charttime)}."
            )

        # Build concise, plain-English Patient Overview omitting zero-count categories
        history_parts: list[str] = []
        if detail.domain_counts.admissions:
            history_parts.append(_plural(detail.domain_counts.admissions, "hospital stay"))
        if detail.domain_counts.icustays:
            history_parts.append(_plural(detail.domain_counts.icustays, "ICU stay"))
        if detail.domain_counts.diagnoses_icd:
            history_parts.append(_plural(detail.domain_counts.diagnoses_icd, "recorded diagnosis", "recorded diagnoses"))
        if detail.domain_counts.prescriptions:
            history_parts.append(_plural(detail.domain_counts.prescriptions, "past medication order"))
        if detail.domain_counts.labevents:
            history_parts.append(_plural(detail.domain_counts.labevents, "lab result"))

        overview_sentences = [f"Patient #{detail.subject_id} ({gender_label}, age {detail.anchor_age})."]
        if death_status:
            overview_sentences.append(f"{death_status}.")
        if history_parts:
            if len(history_parts) == 1:
                summary_list = history_parts[0]
            else:
                summary_list = ", ".join(history_parts[:-1]) + f", and {history_parts[-1]}"
            overview_sentences.append(f"Recorded history includes {summary_list}.")

        deterministic = HandoffSummaryContent(
            patient_overview=" ".join(overview_sentences),
            admission_history=[_format_admission_line(a) for a in admissions],
            diagnoses_and_codes=[
                f"{d.long_title} (ICD-{d.icd_version} {d.icd_code})."
                for d in diagnoses
            ],
            medication_history=[_format_medication_line(m) for m in medications],
            laboratory_history_and_changes=[_format_lab_line(lb) for lb in recent_labs],
            procedures=[
                f"{pr.description} on {format_clinical_datetime(pr.event_date_or_time)}."
                for pr in procedures
            ],
            icu_stays=[
                (
                    f"{s.first_careunit}"
                    + (f" to {s.last_careunit}" if s.last_careunit and s.last_careunit != s.first_careunit else "")
                    + f" from {format_clinical_datetime(s.intime)} to {format_clinical_datetime(s.outtime)} "
                    f"({s.los:.1f} days)."
                )
                for s in icu_stays
            ],
            transfers_and_services=[
                *[
                    (
                        f"Care team changed from {sv.prev_service} to {sv.curr_service} on {format_clinical_datetime(sv.transfertime)}."
                        if sv.prev_service
                        else f"Admitting care team: {sv.curr_service} on {format_clinical_datetime(sv.transfertime)}."
                    )
                    for sv in services[:4]
                ],
                *[
                    (
                        f"{format_transfer_event(tr.eventtype)} — {tr.careunit} on {format_clinical_datetime(tr.intime)}."
                        if tr.careunit
                        else f"{format_transfer_event(tr.eventtype)} on {format_clinical_datetime(tr.intime)}."
                    )
                    for tr in transfers[:4]
                ],
            ],
            missing_or_unavailable_information=[],
            derived_observations=lab_change_observations,
            cited_references=all_refs,
        )

        evidence_bundle: dict[str, Any] = {
            "patient": {
                "subject_id": detail.subject_id,
                "gender": detail.gender,
                "gender_label": gender_label,
                "anchor_age": detail.anchor_age,
                "dod": format_clinical_datetime(detail.dod) if detail.dod else None,
                "domain_counts": domain_counts_dict,
                "source_reference": f"patients:{detail.subject_id}",
            },
            "admissions": [
                {
                    "hadm_id": a.hadm_id,
                    "admittime": format_clinical_datetime(a.admittime),
                    "dischtime": format_clinical_datetime(a.dischtime),
                    "admission_type": format_admission_type(a.admission_type),
                    "discharge_location": format_discharge_location(a.discharge_location),
                    "hospital_expire_flag": a.hospital_expire_flag,
                    "source_reference": a.source_reference,
                }
                for a in admissions
            ],
            "diagnoses": [
                {
                    "hadm_id": d.hadm_id,
                    "icd_code": d.icd_code,
                    "icd_version": d.icd_version,
                    "long_title": d.long_title,
                    "source_reference": d.source_reference,
                }
                for d in diagnoses
            ],
            "historical_prescriptions": [
                {
                    "hadm_id": m.hadm_id,
                    "drug": m.drug,
                    "dose": m.dose_val_rx,
                    "unit": m.dose_unit_rx,
                    "route": m.route,
                    "starttime": format_clinical_datetime(m.starttime),
                    "stoptime": format_clinical_datetime(m.stoptime) if m.stoptime else None,
                    "is_stoptime_before_starttime": m.is_stoptime_before_starttime,
                    "window": format_medication_window(
                        m.starttime,
                        m.stoptime,
                        is_stoptime_before_starttime=m.is_stoptime_before_starttime,
                    ),
                    "source_reference": m.source_reference,
                }
                for m in medications
            ],
            "recent_labs": [
                {
                    "itemid": lb.itemid,
                    "label": lb.label,
                    "value": lb.value,
                    "valuenum": lb.valuenum,
                    "unit": lb.valueuom,
                    "display_value": format_lab_value(
                        value=lb.value,
                        valuenum=lb.valuenum,
                        valueuom=lb.valueuom,
                    )[0],
                    "source_flag": lb.source_abnormal_flag,
                    "charttime": format_clinical_datetime(lb.charttime),
                    "hadm_id": lb.hadm_id,
                    "source_reference": lb.source_reference,
                }
                for lb in recent_labs
            ],
            "derived_lab_deltas": lab_change_observations,
            "procedures": [
                {
                    "description": pr.description,
                    "code": pr.code_or_itemid,
                    "system": pr.code_system,
                    "date_or_time": format_clinical_datetime(pr.event_date_or_time),
                    "source_reference": pr.source_reference,
                }
                for pr in procedures
            ],
            "icu_stays": [
                {
                    "stay_id": s.stay_id,
                    "first_careunit": s.first_careunit,
                    "intime": format_clinical_datetime(s.intime),
                    "outtime": format_clinical_datetime(s.outtime),
                    "los_days": s.los,
                    "source_reference": s.source_reference,
                }
                for s in icu_stays
            ],
            "transfers_and_services": [
                {
                    "type": "service",
                    "prev": sv.prev_service,
                    "curr": sv.curr_service,
                    "time": format_clinical_datetime(sv.transfertime),
                    "source_reference": sv.source_reference,
                }
                for sv in services[:4]
            ]
            + [
                {
                    "type": "transfer",
                    "eventtype": format_transfer_event(tr.eventtype),
                    "careunit": tr.careunit,
                    "time": format_clinical_datetime(tr.intime),
                    "source_reference": tr.source_reference,
                }
                for tr in transfers[:4]
            ],
            "missing_or_unavailable_information": [],
        }

        return evidence_bundle, evidence, deterministic, domain_counts_dict

    def generate_handoff_summary(
        self,
        subject_id: int,
        *,
        use_llm: bool = True,
    ) -> HandoffSummaryResponse:
        """Generate a complete longitudinal clinical handoff summary with fallback."""
        evidence_bundle, evidence, deterministic, domain_counts = self._collect_handoff_context(
            subject_id
        )
        allowed_refs = {ev.source_reference for ev in evidence}
        handoff_limitations = build_dataset_limitations(retrieval_mode="sql_only")

        if not use_llm:
            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason="Structured summary requested.",
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=handoff_limitations,
                summary=deterministic,
                database_facts_summary=domain_counts,
                evidence=evidence,
            )

        # If patient has zero clinical events beyond demographics, return deterministic honestly without risking LLM fabrication
        clinical_event_total = sum(v for _, v in domain_counts.items())
        if clinical_event_total == 0:
            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason="Only basic patient demographics are recorded for this patient.",
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=handoff_limitations,
                summary=deterministic,
                database_facts_summary=domain_counts,
                evidence=evidence,
            )

        prompt = build_handoff_user_prompt(evidence_bundle)
        try:
            llm_out = self.ollama.generate_structured(
                system_prompt=HANDOFF_SYSTEM_PROMPT,
                user_prompt=prompt,
                response_model=HandoffSummaryContent,
                num_predict=self.settings.ollama_handoff_num_predict,
                operation_key=f"handoff:{subject_id}",
            )
            valid_refs = [r for r in llm_out.cited_references if r in allowed_refs]
            if not valid_refs:
                valid_refs = sorted(allowed_refs)[:12]
            llm_out.cited_references = valid_refs

            # Omit dataset-limitation or unavailable-section noise from handoff summaries
            llm_out.missing_or_unavailable_information = filter_user_facing_notes(
                llm_out.missing_or_unavailable_information
            )

            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="ollama_local",
                model_used=self.settings.ollama_model,
                fallback_reason=None,
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=handoff_limitations,
                summary=llm_out,
                database_facts_summary=domain_counts,
                evidence=evidence,
            )
        except LLMServiceError as exc:
            if not self.settings.enable_deterministic_fallback:
                raise
            logger.warning("Handoff summary falling back deterministically (%s).", exc.code)
            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason=str(exc),
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=handoff_limitations,
                summary=deterministic,
                database_facts_summary=domain_counts,
                evidence=evidence,
            )
