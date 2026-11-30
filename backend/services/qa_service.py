"""Patient-scoped clinician Q&A service over structured PostgreSQL evidence.

Workflow:
  Clinician question -> patient identity validation -> deterministic query routing
  -> parameterized patient-scoped SQL retrieval -> bounded evidence bundle
  -> local Ollama structured synthesis (or deterministic fallback / insufficient-evidence guard)
  -> Pydantic validation & strict evidence-reference verification.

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
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.retrieval.lab_repository import LabTrendRepository
from backend.schemas.intelligence import (
    ClinicianAnswerResponse,
    ClinicianQuestionRequest,
    EvidenceItem,
    LLMQuestionAnswerPayload,
)
from backend.services.handoff_service import (
    DATASET_LIMITATIONS,
    HISTORICAL_MEDICATION_DISCLAIMER,
)

logger = get_logger("services.qa")

# Unsupported / absent data patterns in MIMIC-IV Demo 2.2 (no note/ module, no allergy/social tables)
_UNSUPPORTED_NOTE_PATTERNS = re.compile(
    r"\b("
    r"discharge summar(?:y|ies)|radiology|x[\-\s]?ray|ct scan|mri|ultrasound report|"
    r"clinical note|progress note|nursing note|physician note|consult note|"
    r"allerg(?:y|ies)|family history|social history|smoking history|alcohol history|"
    r"physical exam|chief complaint|history of present illness|hpi"
    r")\b",
    re.IGNORECASE,
)

_DOMAIN_PATTERNS: dict[str, re.Pattern[str]] = {
    "admissions": re.compile(r"\b(admission|admissions|admitted|hospitalization|hospitalizations|encounter|encounters|discharge|discharged|readmission|visit|visits)\b", re.IGNORECASE),
    "diagnoses": re.compile(r"\b(diagnos(?:is|es|ed)|icd|condition|conditions|disease|diseases|problem list|drg|comorbidit(?:y|ies))\b", re.IGNORECASE),
    "medications": re.compile(r"\b(medication|medications|meds|drug|drugs|prescription|prescriptions|prescribed|antibiotic|antibiotics|therapy|ndc|gsn|dose|dosing)\b", re.IGNORECASE),
    "labs": re.compile(r"\b(lab|labs|laboratory|laboratories|blood test|creatinine|hemoglobin|glucose|potassium|sodium|wbc|platelet|troponin|lactate|abnormal|trend|trends|changed over time|results)\b", re.IGNORECASE),
    "procedures": re.compile(r"\b(procedure|procedures|surgery|surgeries|operation|intubation|ventilation|dialysis|catheter|line)\b", re.IGNORECASE),
    "icu_stays": re.compile(r"\b(icu|intensive care|critical care|micu|sicu|ccu|cvicu|length of stay|los)\b", re.IGNORECASE),
    "transfers_services": re.compile(r"\b(transfer|transfers|ward|care unit|careunit|service|services|team|department|handoff|handled)\b", re.IGNORECASE),
    "microbiology": re.compile(r"\b(microbiology|culture|cultures|organism|bacteria|infection|susceptibility|sensitivity|blood culture|urine culture)\b", re.IGNORECASE),
    "demographics": re.compile(r"\b(age|gender|sex|demographics|overview|who is|mortality|death|dod|alive)\b", re.IGNORECASE),
    "missing_data": re.compile(r"\b(missing|unavailable|absent|gaps?|lacking|incomplete|not recorded|not available)\b", re.IGNORECASE),
    "full_handoff": re.compile(r"\b(summarize|summary|handoff|handover|new doctor|full history|medical history|longitudinal|overview of|timeline)\b", re.IGNORECASE),
}

_FOLLOWUP_PATTERNS = re.compile(
    r"\b("
    r"previous|earlier|prior|that|those|it|them|first|second|third|last|"
    r"more details?|tell me more|elaborate|what about|how about|and what|any other"
    r")\b",
    re.IGNORECASE,
)

_MAX_ITEMS_PER_DOMAIN = 12


def route_question(question: str) -> tuple[list[str], bool]:
    """Deterministically route a clinician question to structured clinical domains.

    Strips matched unsupported-note phrases (such as 'discharge summary' or
    'radiology report') before matching structured domains so words like
    'discharge' or 'summary' inside 'discharge summary' do not falsely route
    to structured admissions/handoff retrieval.
    """
    asks_unsupported = bool(_UNSUPPORTED_NOTE_PATTERNS.search(question))
    routing_text = _UNSUPPORTED_NOTE_PATTERNS.sub(" ", question) if asks_unsupported else question
    matched: list[str] = [
        domain for domain, pattern in _DOMAIN_PATTERNS.items() if pattern.search(routing_text)
    ]

    if "full_handoff" in matched:
        matched = [
            "demographics",
            "admissions",
            "diagnoses",
            "medications",
            "labs",
            "procedures",
            "icu_stays",
            "transfers_services",
        ]

    return matched, asks_unsupported


class ClinicianQAService:
    """Patient-scoped structured Q&A workflow with local Ollama and deterministic fallback."""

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

    def answer_question(
        self,
        subject_id: int,
        request: ClinicianQuestionRequest,
        *,
        conversation_history: list[dict[str, Any]] | None = None,
    ) -> ClinicianAnswerResponse:
        """Execute end-to-end grounded Q&A for a single validated patient."""
        # 1. Validate patient existence first (raises 404 PatientNotFoundError if absent).
        detail = self.repo.get_patient_detail(subject_id)

        # 2. Deterministic query routing (never lets LLM construct SQL).
        domains, asks_unsupported = route_question(request.question)

        # 2b. Same-patient follow-up context inheritance (never overrides unsupported-note guard).
        inherited_from_followup = False
        if not asks_unsupported and conversation_history:
            prior_domains: list[str] = []
            for turn in reversed(conversation_history):
                if turn.get("role") == "assistant" and turn.get("routed_domains"):
                    prior_domains = [
                        str(d)
                        for d in turn["routed_domains"]
                        if str(d) in _DOMAIN_PATTERNS and str(d) != "full_handoff"
                    ]
                    if prior_domains:
                        break
            if prior_domains and (not domains or bool(_FOLLOWUP_PATTERNS.search(request.question))):
                for d in prior_domains:
                    if d not in domains:
                        domains.append(d)
                inherited_from_followup = True

        logger.info(
            "Routed clinician Q&A request (domains=%s, unsupported_flag=%s, followup_context=%s).",
            ",".join(domains) if domains else "none",
            asks_unsupported,
            inherited_from_followup,
        )

        # 3. If question specifically asks about clinical notes / radiology / allergies and no structured domain matched:
        if asks_unsupported and not domains:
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
            )

        # If question did not match any supported structured clinical domain:
        if not domains:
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
                    "Only structured clinical tables in MIMIC-IV Demo 2.2 are queryable in Phase 3B.",
                ],
                cited_references=[],
                evidence=[],
                dataset_limitations=list(DATASET_LIMITATIONS),
            )

        # 4. Bounded, parameterized, strictly patient-scoped SQL retrieval for routed domains.
        evidence_bundle: dict[str, Any] = {
            "patient_scope": {
                "subject_id": detail.subject_id,
                "hadm_id_filter": request.hadm_id,
                "notes_module_available": False,
            }
        }
        evidence: list[EvidenceItem] = []
        direct_facts: list[str] = []
        derived_obs: list[str] = []
        missing_notes: list[str] = []

        if asks_unsupported:
            missing_notes.append(
                "Portions of the question referencing clinical notes, radiology reports, or allergy/social narratives cannot be answered because MIMIC-IV Demo 2.2 lacks a note/ module."
            )

        if "demographics" in domains:
            ref = f"patients:{detail.subject_id}"
            evidence.append(
                EvidenceItem(
                    source_table="patients",
                    source_record_id=str(detail.subject_id),
                    source_reference=ref,
                    subject_id=detail.subject_id,
                    description=f"gender={detail.gender}, anchor_age={detail.anchor_age}, anchor_year_group={detail.anchor_year_group}",
                    value=detail.dod.isoformat() if detail.dod else None,
                )
            )
            evidence_bundle["demographics"] = {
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
            evidence.append(
                EvidenceItem(
                    source_table="patients",
                    source_record_id=str(detail.subject_id),
                    source_reference=ref,
                    subject_id=detail.subject_id,
                    description=(
                        f"Record coverage audit: {len(present_domains)} populated structured domains, "
                        f"{len(zero_domains)} empty domains ({', '.join(zero_domains) if zero_domains else 'none'}), "
                        "notes_module_available=False"
                    ),
                )
            )
            evidence_bundle["record_coverage_and_missing_data"] = {
                "subject_id": detail.subject_id,
                "notes_module_available": False,
                "dod_recorded": detail.dod is not None,
                "zero_record_domains": zero_domains,
                "populated_domains": present_domains,
                "missing_data_notices": detail.missing_data_notices,
                "dataset_limitations": list(DATASET_LIMITATIONS),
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
            adms = self.repo.get_admissions(subject_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0).items
            if request.hadm_id is not None:
                adms = [a for a in adms if a.hadm_id == request.hadm_id]
            evidence_bundle["admissions"] = [
                {
                    "hadm_id": a.hadm_id,
                    "admittime": a.admittime.isoformat(),
                    "dischtime": a.dischtime.isoformat(),
                    "admission_type": a.admission_type,
                    "discharge_location": a.discharge_location,
                    "hospital_expire_flag": a.hospital_expire_flag,
                    "source_reference": a.source_reference,
                }
                for a in adms
            ]
            if not adms:
                missing_notes.append("No hospital admissions recorded for this patient/filter.")
            for a in adms:
                evidence.append(
                    EvidenceItem(
                        source_table="admissions",
                        source_record_id=str(a.hadm_id),
                        source_reference=a.source_reference,
                        subject_id=a.subject_id,
                        hadm_id=a.hadm_id,
                        event_time=a.admittime.isoformat(),
                        description=f"Admission ({a.admission_type}) until {a.dischtime.isoformat()}, discharge={a.discharge_location or 'NULL'}",
                    )
                )
                direct_facts.append(
                    f"Admission hadm_id={a.hadm_id} ({a.admission_type}): {a.admittime.isoformat()} to {a.dischtime.isoformat()}, discharge={a.discharge_location or 'NULL'} [{a.source_reference}]"
                )

        if "diagnoses" in domains:
            dxs = self.repo.get_diagnoses(
                subject_id, hadm_id=request.hadm_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0
            ).items
            evidence_bundle["diagnoses"] = [
                {
                    "hadm_id": d.hadm_id,
                    "seq_num": d.seq_num,
                    "icd_code": d.icd_code,
                    "icd_version": d.icd_version,
                    "long_title": d.long_title,
                    "source_reference": d.source_reference,
                }
                for d in dxs
            ]
            if not dxs:
                missing_notes.append("No coded diagnoses recorded for this patient/filter.")
            for d in dxs:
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
                direct_facts.append(
                    f"Diagnosis ICD-{d.icd_version} {d.icd_code}: {d.long_title} (hadm_id={d.hadm_id}) [{d.source_reference}]"
                )

        if "medications" in domains:
            meds = self.repo.get_medications(
                subject_id, hadm_id=request.hadm_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0
            ).items
            evidence_bundle["historical_prescriptions"] = [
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
                for m in meds
            ]
            missing_notes.append(HISTORICAL_MEDICATION_DISCLAIMER)
            if not meds:
                missing_notes.append("No prescription records found for this patient/filter.")
            for m in meds:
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
                direct_facts.append(
                    f"Historical prescription: {m.drug} ({m.dose_val_rx or 'NULL'} {m.dose_unit_rx or ''}, route={m.route or 'NULL'}, start={m.starttime.isoformat()}) [{m.source_reference}]".strip()
                )

        if "labs" in domains:
            recent_labs = self.lab_repo.get_recent_labs(
                subject_id, hadm_id=request.hadm_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0
            ).items
            lab_catalog = self.lab_repo.list_patient_lab_tests(
                subject_id, hadm_id=request.hadm_id, limit=4, offset=0
            ).items
            evidence_bundle["recent_labs"] = [
                {
                    "itemid": lb.itemid,
                    "label": lb.label,
                    "value": lb.value,
                    "valuenum": lb.valuenum,
                    "unit": lb.valueuom,
                    "source_flag": lb.source_abnormal_flag,
                    "charttime": lb.charttime.isoformat(),
                    "hadm_id": lb.hadm_id,
                    "source_reference": lb.source_reference,
                }
                for lb in recent_labs
            ]
            if not recent_labs:
                missing_notes.append("No laboratory records found for this patient/filter.")
            for lb in recent_labs:
                evidence.append(
                    EvidenceItem(
                        source_table="labevents",
                        source_record_id=str(lb.labevent_id),
                        source_reference=lb.source_reference,
                        subject_id=lb.subject_id,
                        hadm_id=lb.hadm_id,
                        event_time=lb.charttime.isoformat(),
                        description=f"Lab {lb.label or f'itemid={lb.itemid}'} (flag={lb.source_abnormal_flag or 'none'})",
                        value=lb.value,
                        unit=lb.valueuom,
                    )
                )
                direct_facts.append(
                    f"Lab {lb.label or f'itemid={lb.itemid}'}: {lb.value or 'NULL'} {lb.valueuom or ''} (flag={lb.source_abnormal_flag or 'none'}, time={lb.charttime.isoformat()}) [{lb.source_reference}]".strip()
                )
            for cat in lab_catalog[:3]:
                if cat.numeric_count >= 2:
                    tr = self.lab_repo.get_lab_trend(
                        subject_id, cat.itemid, hadm_id=request.hadm_id, limit=2, offset=0
                    )
                    if tr and tr.derived_absolute_delta is not None:
                        u = f" {tr.units_observed[0]}" if tr.units_observed else ""
                        derived_obs.append(
                            f"Derived trend for {tr.label or f'itemid={tr.itemid}'}: {tr.derived_trend_direction} "
                            f"from {tr.earliest_valuenum}{u} to {tr.latest_valuenum}{u} (delta={tr.derived_absolute_delta:+g}{u}, n={tr.numeric_measurements})."
                        )
            evidence_bundle["derived_lab_trends"] = derived_obs

        if "procedures" in domains:
            procs = self.repo.get_procedures(
                subject_id, hadm_id=request.hadm_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0
            ).items
            evidence_bundle["procedures"] = [
                {
                    "source": pr.procedure_source,
                    "code": pr.code_or_itemid,
                    "system": pr.code_system,
                    "description": pr.description,
                    "date_or_time": pr.event_date_or_time.isoformat(),
                    "source_reference": pr.source_reference,
                }
                for pr in procs
            ]
            if not procs:
                missing_notes.append("No hospital or ICU procedures recorded for this patient/filter.")
            for pr in procs:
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
                direct_facts.append(
                    f"Procedure: {pr.description} ({pr.code_system} {pr.code_or_itemid}, {pr.event_date_or_time.isoformat()}) [{pr.source_reference}]"
                )

        if "icu_stays" in domains:
            icus = self.repo.get_icu_stays(subject_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0).items
            if request.hadm_id is not None:
                icus = [s for s in icus if s.hadm_id == request.hadm_id]
            evidence_bundle["icu_stays"] = [
                {
                    "stay_id": s.stay_id,
                    "hadm_id": s.hadm_id,
                    "first_careunit": s.first_careunit,
                    "last_careunit": s.last_careunit,
                    "intime": s.intime.isoformat(),
                    "outtime": s.outtime.isoformat(),
                    "los_days": s.los,
                    "source_reference": s.source_reference,
                }
                for s in icus
            ]
            if not icus:
                missing_notes.append("No ICU stays are recorded for this patient/filter.")
            for s in icus:
                evidence.append(
                    EvidenceItem(
                        source_table="icustays",
                        source_record_id=str(s.stay_id),
                        source_reference=s.source_reference,
                        subject_id=s.subject_id,
                        hadm_id=s.hadm_id,
                        stay_id=s.stay_id,
                        event_time=s.intime.isoformat(),
                        description=f"ICU stay {s.first_careunit} -> {s.last_careunit}",
                        value=f"{s.los:.2f}",
                        unit="days",
                    )
                )
                direct_facts.append(
                    f"ICU stay stay_id={s.stay_id} (hadm_id={s.hadm_id}): {s.first_careunit}, {s.intime.isoformat()} to {s.outtime.isoformat()} (los={s.los:.2f} days) [{s.source_reference}]"
                )

        if "transfers_services" in domains:
            svcs = self.repo.get_services(subject_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0).items
            trs = self.repo.get_transfers(subject_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0).items
            if request.hadm_id is not None:
                svcs = [s for s in svcs if s.hadm_id == request.hadm_id]
                trs = [t for t in trs if t.hadm_id == request.hadm_id]
            evidence_bundle["services"] = [
                {
                    "hadm_id": sv.hadm_id,
                    "prev_service": sv.prev_service,
                    "curr_service": sv.curr_service,
                    "transfertime": sv.transfertime.isoformat(),
                    "source_reference": sv.source_reference,
                }
                for sv in svcs
            ]
            evidence_bundle["transfers"] = [
                {
                    "hadm_id": t.hadm_id,
                    "eventtype": t.eventtype,
                    "careunit": t.careunit,
                    "intime": t.intime.isoformat(),
                    "outtime": t.outtime.isoformat() if t.outtime else None,
                    "source_reference": t.source_reference,
                }
                for t in trs
            ]
            if not svcs and not trs:
                missing_notes.append("No service handoff or transfer records found for this patient/filter.")
            for sv in svcs:
                evidence.append(
                    EvidenceItem(
                        source_table="services",
                        source_record_id=sv.source_reference.split(":", 1)[1],
                        source_reference=sv.source_reference,
                        subject_id=sv.subject_id,
                        hadm_id=sv.hadm_id,
                        event_time=sv.transfertime.isoformat(),
                        description=f"Service {sv.prev_service or 'Initial'} -> {sv.curr_service}",
                    )
                )
                direct_facts.append(
                    f"Service {sv.prev_service or 'Initial'} -> {sv.curr_service} at {sv.transfertime.isoformat()} (hadm_id={sv.hadm_id}) [{sv.source_reference}]"
                )
            for t in trs[:6]:
                evidence.append(
                    EvidenceItem(
                        source_table="transfers",
                        source_record_id=str(t.transfer_id),
                        source_reference=t.source_reference,
                        subject_id=t.subject_id,
                        hadm_id=t.hadm_id,
                        event_time=t.intime.isoformat(),
                        description=f"Transfer {t.eventtype} ({t.careunit or 'NULL'})",
                    )
                )
                direct_facts.append(
                    f"Transfer {t.eventtype} ({t.careunit or 'NULL'}) at {t.intime.isoformat()} [{t.source_reference}]"
                )

        if "microbiology" in domains:
            micros = self.repo.get_microbiology(subject_id, limit=_MAX_ITEMS_PER_DOMAIN, offset=0).items
            if request.hadm_id is not None:
                micros = [m for m in micros if m.hadm_id == request.hadm_id]
            evidence_bundle["microbiology"] = [
                {
                    "hadm_id": m.hadm_id,
                    "chartdate": m.chartdate.isoformat(),
                    "spec_type_desc": m.spec_type_desc,
                    "test_name": m.test_name,
                    "org_name": m.org_name,
                    "ab_name": m.ab_name,
                    "interpretation": m.interpretation,
                    "source_reference": m.source_reference,
                }
                for m in micros
            ]
            if not micros:
                missing_notes.append("No microbiology culture records found for this patient/filter.")
            for m in micros:
                evidence.append(
                    EvidenceItem(
                        source_table="microbiologyevents",
                        source_record_id=str(m.microevent_id),
                        source_reference=m.source_reference,
                        subject_id=m.subject_id,
                        hadm_id=m.hadm_id,
                        event_time=(m.charttime.isoformat() if m.charttime else m.chartdate.isoformat()),
                        description=f"{m.spec_type_desc} {m.test_name} (org={m.org_name or 'none/NULL'})",
                    )
                )
                direct_facts.append(
                    f"Microbiology ({m.chartdate.isoformat()}): {m.spec_type_desc} / {m.test_name}, organism={m.org_name or 'none recorded'} [{m.source_reference}]"
                )

        # 5. If zero retrieved evidence items exist for the routed domains -> insufficient_evidence!
        if not evidence:
            return ClinicianAnswerResponse(
                subject_id=subject_id,
                hadm_id_filter=request.hadm_id,
                routed_domains=domains,
                answer_status="insufficient_evidence",
                generation_mode="insufficient_evidence_guard",
                model_used=None,
                fallback_reason=None,
                answer=(
                    f"Insufficient evidence: no records were found for patient {subject_id} in the "
                    f"queried clinical domain(s): {', '.join(domains)}."
                ),
                direct_database_facts=[],
                derived_observations=[],
                missing_or_unavailable_information=missing_notes
                or [f"No records found in {', '.join(domains)}."],
                cited_references=[],
                evidence=[],
                dataset_limitations=list(DATASET_LIMITATIONS),
            )

        allowed_refs = {ev.source_reference for ev in evidence}
        all_ref_list = [ev.source_reference for ev in evidence]
        fallback_status = "partially_supported" if asks_unsupported else "supported"
        deterministic_answer = (
            f"Based on {len(evidence)} retrieved PostgreSQL record(s) for patient {subject_id} "
            f"across {', '.join(domains)}: " + "; ".join(direct_facts[:5]) + "."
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
                direct_database_facts=direct_facts[:8],
                derived_observations=derived_obs,
                missing_or_unavailable_information=missing_notes,
                cited_references=all_ref_list[:12],
                evidence=evidence,
                dataset_limitations=list(DATASET_LIMITATIONS),
            )

        # 6. Local Ollama synthesis with strict Pydantic schema + reference validation.
        user_prompt = build_qa_user_prompt(
            request.question,
            evidence_bundle,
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
            for note in missing_notes:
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
                direct_database_facts=llm_payload.direct_database_facts or direct_facts[:6],
                derived_observations=llm_payload.derived_observations or derived_obs,
                missing_or_unavailable_information=merged_missing,
                cited_references=valid_refs,
                evidence=evidence,
                dataset_limitations=list(DATASET_LIMITATIONS),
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
                direct_database_facts=direct_facts[:8],
                derived_observations=derived_obs,
                missing_or_unavailable_information=missing_notes,
                cited_references=all_ref_list[:12],
                evidence=evidence,
                dataset_limitations=list(DATASET_LIMITATIONS),
            )
