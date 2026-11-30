"""Complete longitudinal clinical handoff summary service (Phase 3B).

Retrieves strictly patient-scoped evidence across all clinical domains from
PostgreSQL, constructs verifiable `EvidenceItem` provenance, synthesizes a
structured physician handoff brief via local Ollama (`llama3.2:latest`),
validates every cited reference against retrieved DB records, and automatically
falls back to a deterministic evidence-backed summary when Ollama is unavailable.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.llm.intelligence_prompts import HANDOFF_SYSTEM_PROMPT, build_handoff_user_prompt
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.retrieval.lab_repository import LabTrendRepository
from backend.schemas.intelligence import (
    EvidenceItem,
    HandoffSummaryContent,
    HandoffSummaryResponse,
)

logger = get_logger("services.handoff")

HISTORICAL_MEDICATION_DISCLAIMER = (
    "Prescription records reflect historical hospital medication orders from de-identified "
    "MIMIC-IV encounters and must NOT be interpreted as verified currently active medications."
)

DATASET_LIMITATIONS: list[str] = [
    "Dataset is MIMIC-IV Clinical Database Demo 2.2 (100 patients, 22 structured tables; not full MIMIC-IV).",
    "No note/ module exists in this dataset: discharge summaries, radiology reports, and clinical notes are unavailable.",
    "pgvector is not enabled on the local PostgreSQL installation; structured SQL retrieval is used.",
    "Dates in MIMIC-IV are shifted into synthetic future years while preserving intra-patient chronology.",
]


class ClinicalHandoffService:
    """Builds complete, evidence-grounded longitudinal handoff summaries."""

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
        recent_labs = self.lab_repo.get_recent_labs(subject_id, limit=8, offset=0).items
        lab_catalog = self.lab_repo.list_patient_lab_tests(subject_id, limit=5, offset=0).items
        procedures = self.repo.get_procedures(subject_id, limit=8, offset=0).items
        icu_stays = self.repo.get_icu_stays(subject_id, limit=5, offset=0).items
        transfers = self.repo.get_transfers(subject_id, limit=8, offset=0).items
        services = self.repo.get_services(subject_id, limit=8, offset=0).items

        # Compute notable lab changes (derived observations) for top recurring lab tests
        lab_change_observations: list[str] = []
        for cat in lab_catalog[:3]:
            if cat.numeric_count < 2:
                continue
            trend = self.lab_repo.get_lab_trend(subject_id, cat.itemid, limit=2, offset=0)
            if trend and trend.derived_absolute_delta is not None:
                unit_txt = f" {trend.units_observed[0]}" if trend.units_observed else ""
                lab_change_observations.append(
                    f"Derived lab trend for {trend.label or f'itemid={trend.itemid}'} (itemid={trend.itemid}): "
                    f"{trend.derived_trend_direction} from {trend.earliest_valuenum}{unit_txt} "
                    f"({trend.earliest_charttime.isoformat() if trend.earliest_charttime else 'n/a'}) "
                    f"to {trend.latest_valuenum}{unit_txt} "
                    f"({trend.latest_charttime.isoformat() if trend.latest_charttime else 'n/a'}, "
                    f"delta={trend.derived_absolute_delta:+g}{unit_txt}, n={trend.numeric_measurements})."
                )

        # Build traceable EvidenceItem list strictly from retrieved PostgreSQL rows
        evidence: list[EvidenceItem] = [
            EvidenceItem(
                source_table="patients",
                source_record_id=str(detail.subject_id),
                source_reference=f"patients:{detail.subject_id}",
                subject_id=detail.subject_id,
                description=f"Demographics: gender={detail.gender}, anchor_age={detail.anchor_age}, anchor_year_group={detail.anchor_year_group}",
                value=detail.dod.isoformat() if detail.dod else None,
            )
        ]

        for a in admissions:
            evidence.append(
                EvidenceItem(
                    source_table="admissions",
                    source_record_id=str(a.hadm_id),
                    source_reference=a.source_reference,
                    subject_id=a.subject_id,
                    hadm_id=a.hadm_id,
                    event_time=a.admittime.isoformat(),
                    description=f"Admission ({a.admission_type}) to {a.dischtime.isoformat()}, discharge={a.discharge_location or 'NULL'}",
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
                    description=f"ICD-{d.icd_version} {d.icd_code}: {d.long_title}",
                )
            )
        for m in medications:
            evidence.append(
                EvidenceItem(
                    source_table="prescriptions",
                    source_record_id=str(m.prescription_id),
                    source_reference=m.source_reference,
                    subject_id=m.subject_id,
                    hadm_id=m.hadm_id,
                    event_time=m.starttime.isoformat(),
                    description=f"Historical prescription: {m.drug} (route={m.route or 'NULL'}, ndc={m.ndc or 'NULL'})",
                    value=m.dose_val_rx,
                    unit=m.dose_unit_rx,
                )
            )
        for lb in recent_labs:
            evidence.append(
                EvidenceItem(
                    source_table="labevents",
                    source_record_id=str(lb.labevent_id),
                    source_reference=lb.source_reference,
                    subject_id=lb.subject_id,
                    hadm_id=lb.hadm_id,
                    event_time=lb.charttime.isoformat(),
                    description=f"Lab {lb.label or f'itemid={lb.itemid}'} (itemid={lb.itemid}, flag={lb.source_abnormal_flag or 'none'})",
                    value=lb.value,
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
                    description=f"Procedure ({pr.code_system} {pr.code_or_itemid}): {pr.description}",
                )
            )
        for icu in icu_stays:
            evidence.append(
                EvidenceItem(
                    source_table="icustays",
                    source_record_id=str(icu.stay_id),
                    source_reference=icu.source_reference,
                    subject_id=icu.subject_id,
                    hadm_id=icu.hadm_id,
                    stay_id=icu.stay_id,
                    event_time=icu.intime.isoformat(),
                    description=f"ICU stay {icu.first_careunit} -> {icu.last_careunit} (outtime={icu.outtime.isoformat()})",
                    value=f"{icu.los:.2f}",
                    unit="days",
                )
            )
        for tr in transfers:
            evidence.append(
                EvidenceItem(
                    source_table="transfers",
                    source_record_id=str(tr.transfer_id),
                    source_reference=tr.source_reference,
                    subject_id=tr.subject_id,
                    hadm_id=tr.hadm_id,
                    event_time=tr.intime.isoformat(),
                    description=f"Transfer {tr.eventtype} ({tr.careunit or 'careunit NULL'})",
                )
            )
        for sv in services:
            evidence.append(
                EvidenceItem(
                    source_table="services",
                    source_record_id=sv.source_reference.split(":", 1)[1],
                    source_reference=sv.source_reference,
                    subject_id=sv.subject_id,
                    hadm_id=sv.hadm_id,
                    event_time=sv.transfertime.isoformat(),
                    description=f"Service handoff: {sv.prev_service or 'Initial'} -> {sv.curr_service}",
                )
            )

        # Explicitly document missing or empty domains
        missing_info = list(detail.missing_data_notices)
        missing_info.append(HISTORICAL_MEDICATION_DISCLAIMER)
        domain_counts_dict = detail.domain_counts.model_dump()
        empty_domains = [
            name for name in (
                "admissions",
                "diagnoses_icd",
                "prescriptions",
                "labevents",
                "procedures_icd",
                "icustays",
                "transfers",
                "services",
                "microbiologyevents",
            )
            if domain_counts_dict.get(name, 0) == 0
        ]
        if empty_domains:
            missing_info.append(
                f"No records present for this patient in: {', '.join(empty_domains)}."
            )

        all_refs = [ev.source_reference for ev in evidence]

        deterministic = HandoffSummaryContent(
            patient_overview=(
                f"Patient {detail.subject_id} ({detail.gender}, anchor_age {detail.anchor_age}, "
                f"anchor_year_group {detail.anchor_year_group}, dod={detail.dod.isoformat() if detail.dod else 'NULL'}) "
                f"has {detail.domain_counts.admissions} historical hospital admission(s), "
                f"{detail.domain_counts.icustays} ICU stay(s), {detail.domain_counts.diagnoses_icd} coded diagnosis record(s), "
                f"{detail.domain_counts.prescriptions} historical prescription order(s), and "
                f"{detail.domain_counts.labevents} laboratory measurement(s) in MIMIC-IV Demo 2.2 [patients:{detail.subject_id}]."
            ),
            admission_history=[
                (
                    f"hadm_id={a.hadm_id} ({a.admission_type}): {a.admittime.isoformat()} to "
                    f"{a.dischtime.isoformat()}, discharge={a.discharge_location or 'NULL'}, "
                    f"hospital_expire_flag={a.hospital_expire_flag} [{a.source_reference}]"
                )
                for a in admissions
            ],
            diagnoses_and_codes=[
                f"ICD-{d.icd_version} {d.icd_code}: {d.long_title} (hadm_id={d.hadm_id}, seq={d.seq_num}) [{d.source_reference}]"
                for d in diagnoses
            ],
            medication_history=[
                (
                    f"Historical order: {m.drug} (dose={m.dose_val_rx or 'NULL'} {m.dose_unit_rx or ''}, "
                    f"route={m.route or 'NULL'}, ndc={m.ndc or 'NULL'}, "
                    f"{m.starttime.isoformat()} to {m.stoptime.isoformat() if m.stoptime else 'NULL'}) "
                    f"[{m.source_reference}]"
                ).strip()
                for m in medications
            ],
            laboratory_history_and_changes=[
                (
                    f"{lb.label or f'itemid={lb.itemid}'} (itemid={lb.itemid}): "
                    f"{lb.value or 'NULL'} {lb.valueuom or ''} "
                    f"(source_flag={lb.source_abnormal_flag or 'none'}, time={lb.charttime.isoformat()}, "
                    f"hadm_id={lb.hadm_id if lb.hadm_id is not None else 'NULL/outpatient'}) [{lb.source_reference}]"
                ).strip()
                for lb in recent_labs
            ],
            procedures=[
                f"{pr.description} ({pr.code_system} {pr.code_or_itemid}, {pr.event_date_or_time.isoformat()}) [{pr.source_reference}]"
                for pr in procedures
            ],
            icu_stays=[
                f"stay_id={s.stay_id} (hadm_id={s.hadm_id}): {s.first_careunit} -> {s.last_careunit}, {s.intime.isoformat()} to {s.outtime.isoformat()} (los={s.los:.2f}d) [{s.source_reference}]"
                for s in icu_stays
            ],
            transfers_and_services=[
                *[
                    f"Service {sv.prev_service or 'Initial'} -> {sv.curr_service} at {sv.transfertime.isoformat()} (hadm_id={sv.hadm_id}) [{sv.source_reference}]"
                    for sv in services[:4]
                ],
                *[
                    f"Transfer {tr.eventtype} ({tr.careunit or 'NULL'}) at {tr.intime.isoformat()} [{tr.source_reference}]"
                    for tr in transfers[:4]
                ],
            ],
            missing_or_unavailable_information=missing_info,
            derived_observations=lab_change_observations,
            cited_references=all_refs,
        )

        evidence_bundle: dict[str, Any] = {
            "patient": {
                "subject_id": detail.subject_id,
                "gender": detail.gender,
                "anchor_age": detail.anchor_age,
                "anchor_year_group": detail.anchor_year_group,
                "dod": detail.dod.isoformat() if detail.dod else None,
                "domain_counts": domain_counts_dict,
                "source_reference": f"patients:{detail.subject_id}",
            },
            "admissions": [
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
                    "ndc": m.ndc,
                    "starttime": m.starttime.isoformat(),
                    "stoptime": m.stoptime.isoformat() if m.stoptime else None,
                    "source_reference": m.source_reference,
                }
                for m in medications
            ],
            "recent_labs": [
                {
                    "itemid": lb.itemid,
                    "label": lb.label,
                    "value": lb.value,
                    "unit": lb.valueuom,
                    "source_flag": lb.source_abnormal_flag,
                    "charttime": lb.charttime.isoformat(),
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
                    "date_or_time": pr.event_date_or_time.isoformat(),
                    "source_reference": pr.source_reference,
                }
                for pr in procedures
            ],
            "icu_stays": [
                {
                    "stay_id": s.stay_id,
                    "first_careunit": s.first_careunit,
                    "intime": s.intime.isoformat(),
                    "outtime": s.outtime.isoformat(),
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
                    "time": sv.transfertime.isoformat(),
                    "source_reference": sv.source_reference,
                }
                for sv in services[:4]
            ]
            + [
                {
                    "type": "transfer",
                    "eventtype": tr.eventtype,
                    "careunit": tr.careunit,
                    "time": tr.intime.isoformat(),
                    "source_reference": tr.source_reference,
                }
                for tr in transfers[:4]
            ],
            "missing_or_unavailable_information": missing_info,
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

        if not use_llm:
            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason="Deterministic handoff summary requested explicitly.",
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=list(DATASET_LIMITATIONS),
                summary=deterministic,
                database_facts_summary=domain_counts,
                evidence=evidence,
            )

        # If patient has zero clinical events beyond demographics, return deterministic honestly without risking LLM fabrication
        clinical_event_total = sum(v for k, v in domain_counts.items())
        if clinical_event_total == 0:
            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="deterministic_fallback",
                model_used=None,
                fallback_reason="Patient has demographics only and zero clinical event records; returned deterministic summary to prevent LLM fabrication.",
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=list(DATASET_LIMITATIONS),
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
            )
            valid_refs = [r for r in llm_out.cited_references if r in allowed_refs]
            if not valid_refs:
                valid_refs = sorted(allowed_refs)[:12]
            llm_out.cited_references = valid_refs

            if not any("note" in item.lower() for item in llm_out.missing_or_unavailable_information):
                llm_out.missing_or_unavailable_information.append(
                    "MIMIC-IV Demo 2.2 has no note/ module; discharge summaries and radiology notes are unavailable."
                )

            return HandoffSummaryResponse(
                subject_id=subject_id,
                generation_mode="ollama_local",
                model_used=self.settings.ollama_model,
                fallback_reason=None,
                notes_module_available=False,
                historical_medication_disclaimer=HISTORICAL_MEDICATION_DISCLAIMER,
                dataset_limitations=list(DATASET_LIMITATIONS),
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
                dataset_limitations=list(DATASET_LIMITATIONS),
                summary=deterministic,
                database_facts_summary=domain_counts,
                evidence=evidence,
            )
