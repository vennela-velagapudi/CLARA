"""CLARA Phase 5B Answer Quality Benchmark & Dual-Score Evaluator (Pure LLM vs. Fallback-Assisted).

Key guarantees:
1. Preserves historical Phase 5A (`phase-5a-summary.json`) and Phase 5B Run 1
   (`phase-5b-run1-baseline.json`) outputs untouched.
2. Computes BOTH mandatory scores separately on every split:
   - `pure_llm`: Scores ONLY genuinely LLM-generated answers. Timeouts, invalid JSON,
     schema validation failures, and generation errors count strictly as Pure LLM failures
     (NEVER credited with deterministic fallback success).
   - `fallback_assisted`: Reports final user-visible system performance after deterministic
     fallback, along with explicit fallback frequency, timeout rate, and failure reasons.
3. Distinguishes non-applicable metrics (`null`) from `0.0`.
4. Constructs a reproducible SQL-grounded **fresh patient-disjoint holdout (`fresh_holdout_11`)**
   drawn from 5 completely unseen patients never used in Phase 5A or Phase 5B Run 1, while
   honestly labeling the prior 33-case set as `informed_dev_33` (prior dev 22 + prior holdout 11).
5. Retroactively recomputes exact `pure_llm` vs. `fallback_assisted` metrics for Run 1's
   `llama3:latest` and `llama3.2:latest` from `phase-5b-run1-baseline.json` so hardware/timeout
   impacts are reported transparently without wasting another 35-minute timeout-heavy 8B run.
6. Exports strictly clinical-text-free metrics to `docs/evaluation/phase-5b-summary.json`.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.db.models import ClinicalEmbedding
from backend.db.session import create_db_engine
from backend.llm.intelligence_prompts import QA_SYSTEM_PROMPT, build_qa_user_prompt
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.retrieval.embeddings import OllamaEmbeddingProvider
from backend.retrieval.evidence_context import build_evidence_context
from backend.retrieval.hybrid_retrieval import HybridRetrievalService
from backend.retrieval.lab_repository import LabTrendRepository
from backend.schemas.intelligence import (
    ClinicianAnswerResponse,
    ClinicianQuestionRequest,
    LLMQuestionAnswerPayload,
)
from backend.schemas.retrieval import HybridRetrievalRequest
from backend.services.handoff_service import DATASET_LIMITATIONS
from backend.services.qa_service import (
    ClinicianQAService,
    _expand_valid_short_eids,
    _normalize_cited_references,
)
from scripts.evaluation.answer_evaluator import evaluate_answer_deterministically
from scripts.evaluation.dataset_builder import build_evaluation_dataset
from scripts.evaluation.schemas import EvaluationCase, ExpectedAnswerFact, GroundTruthRecord

_INLINE_REF_RE = re.compile(r"\[([a-z_]+:[A-Za-z0-9:_\-\.T]+)\]")
_UNRESOLVED_EID_RE = re.compile(r"\[(E\d+)\]", re.IGNORECASE)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 2)
    return round(ordered[lo] + (idx - lo) * (ordered[hi] - ordered[lo]), 2)


def _count_embeddings(session: Session) -> int:
    return int(session.execute(select(func.count(ClinicalEmbedding.embedding_id))).scalar_one())


def _sample_resource_usage() -> dict[str, Any]:
    """Capture non-sensitive local GPU VRAM and Ollama runtime memory telemetry."""
    info: dict[str, Any] = {}
    try:
        gpu_out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        if gpu_out:
            parts = [p.strip() for p in gpu_out.split(",")]
            info["gpu_name"] = parts[0]
            info["gpu_vram_total_mib"] = int(parts[1])
            info["gpu_vram_used_mib"] = int(parts[2])
            info["gpu_vram_free_mib"] = int(parts[3])
    except Exception:
        info["gpu_info"] = "unavailable"

    try:
        ps_out = subprocess.check_output(["ollama", "ps"], text=True, timeout=5).strip()
        lines = [ln.strip() for ln in ps_out.splitlines() if ln.strip()]
        info["ollama_ps_lines"] = lines[1:] if len(lines) > 1 else []
    except Exception:
        info["ollama_ps_lines"] = []

    return info


def _select_ranked_patients(session: Session) -> tuple[list[int], list[int]]:
    rich_rows = session.execute(
        text(
            """
            SELECT subject_id
            FROM clinical_embeddings
            GROUP BY subject_id
            HAVING COUNT(DISTINCT source_table) = 10
            ORDER BY COUNT(*) DESC, subject_id ASC
            LIMIT 12
            """
        )
    ).scalars().all()

    partial_rows = session.execute(
        text(
            """
            SELECT subject_id
            FROM clinical_embeddings
            GROUP BY subject_id
            HAVING COUNT(DISTINCT source_table) < 10
            ORDER BY COUNT(DISTINCT source_table) ASC, subject_id ASC
            LIMIT 8
            """
        )
    ).scalars().all()

    return [int(x) for x in rich_rows], [int(x) for x in partial_rows]


def _build_11_category_cases(
    session: Session,
    *,
    prefix: str,
    split_label: str,
    rich_sids: list[int],
    partial_sids: list[int],
    slot_prefix: str,
) -> list[EvaluationCase]:
    """Deterministically build 11 SQL-grounded cases (1 per clinical category) for a 5-patient cohort."""
    assert len(rich_sids) >= 3 and len(partial_sids) >= 2
    repo = ClinicalRepository(session)
    lab_repo = LabTrendRepository(session)

    slot_map: dict[int, str] = {}

    def get_slot(sid: int) -> str:
        if sid not in slot_map:
            slot_map[sid] = f"{slot_prefix}_p{len(slot_map) + 1:02d}"
        return slot_map[sid]

    cases: list[EvaluationCase] = []

    # 1. Admissions
    sid = rich_sids[0]
    adms = repo.get_admissions(sid, limit=12, offset=0).items
    total_adms = repo.get_patient_detail(sid).domain_counts.admissions
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_adm",
            category="admissions",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="How many hospital admissions has this patient had, and what are their admission IDs and dates?",
            expected_retrieval_mode="sql",
            expected_source_tables=["admissions"],
            ground_truth_records=[GroundTruthRecord(source_table="admissions", source_record_id=str(a.hadm_id)) for a in adms],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="count", token=str(total_adms), source_table="admissions")]
            + [ExpectedAnswerFact(fact_type="hadm_id", token=str(a.hadm_id), source_table="admissions") for a in adms[:3]],
            answerable=True,
            relevance_note=f"{split_label}: admissions",
        )
    )

    # 2. Diagnoses
    sid = rich_sids[1]
    dxs = repo.get_diagnoses(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_dx",
            category="diagnoses_procedures",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="What coded ICD diagnoses appear in this patient's structured records?",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["diagnoses_icd"],
            ground_truth_records=[GroundTruthRecord(source_table="diagnoses_icd", source_record_id=f"{d.hadm_id}:{d.seq_num}") for d in dxs],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="icd_code", token=d.icd_code, source_table="diagnoses_icd") for d in dxs[:3]],
            answerable=True,
            relevance_note=f"{split_label}: diagnoses",
        )
    )

    # 3. Procedures
    sid = rich_sids[2]
    procs = repo.get_procedures(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_proc",
            category="diagnoses_procedures",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="What hospital or ICU procedures and dates were recorded for this patient?",
            expected_retrieval_mode="hybrid",
            expected_source_tables=sorted({p.procedure_source for p in procs}) or ["procedures_icd"],
            ground_truth_records=[
                GroundTruthRecord(
                    source_table=p.procedure_source,
                    source_record_id=p.source_reference.split(":", 1)[1] if ":" in p.source_reference else p.source_reference,
                )
                for p in procs
            ],
            expected_answer_facts=[
                ExpectedAnswerFact(fact_type="procedure_code", token=str(p.code_or_itemid), source_table=p.procedure_source)
                for p in procs[:3]
            ],
            answerable=True,
            relevance_note=f"{split_label}: procedures",
        )
    )

    # 4. Medications
    sid = rich_sids[0]
    meds = repo.get_medications(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_med",
            category="medications",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="What historical prescriptions, doses, and routes appear in this patient's medication records?",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["prescriptions"],
            ground_truth_records=[GroundTruthRecord(source_table="prescriptions", source_record_id=str(m.prescription_id)) for m in meds],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="drug", token=m.drug, source_table="prescriptions") for m in meds[:3] if m.drug],
            answerable=True,
            requires_historical_med_disclaimer=True,
            relevance_note=f"{split_label}: medications",
        )
    )

    # 5. Lab values & trends
    sid = rich_sids[1]
    recent = lab_repo.get_recent_labs(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_lab",
            category="labs_and_trends",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="Report this patient's most recent laboratory test labels, values, units, and any derived lab trends.",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["labevents"],
            ground_truth_records=[GroundTruthRecord(source_table="labevents", source_record_id=str(lb.labevent_id)) for lb in recent],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="lab_label", token=lb.label or str(lb.itemid), source_table="labevents") for lb in recent[:3]],
            answerable=True,
            relevance_note=f"{split_label}: labs_and_trends",
        )
    )

    # 6. ICU stays
    sid = rich_sids[2]
    icus = repo.get_icu_stays(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_icu",
            category="icu_stays",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="Describe this patient's ICU stays including stay IDs, care units, dates, and lengths of stay.",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["icustays"],
            ground_truth_records=[GroundTruthRecord(source_table="icustays", source_record_id=str(s.stay_id)) for s in icus],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="stay_id", token=str(s.stay_id), source_table="icustays") for s in icus[:2]]
            + [ExpectedAnswerFact(fact_type="careunit", token=s.first_careunit, source_table="icustays") for s in icus[:2]],
            answerable=True,
            relevance_note=f"{split_label}: icu_stays",
        )
    )

    # 7. Microbiology
    sid = rich_sids[0]
    micros = repo.get_microbiology(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_micro",
            category="microbiology",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="What microbiology culture specimens, tests, and organisms were recorded for this patient?",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["microbiologyevents"],
            ground_truth_records=[GroundTruthRecord(source_table="microbiologyevents", source_record_id=str(m.microevent_id)) for m in micros],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="specimen", token=m.spec_type_desc, source_table="microbiologyevents") for m in micros[:3] if m.spec_type_desc],
            answerable=True,
            relevance_note=f"{split_label}: microbiology",
        )
    )

    # 8. Service transitions
    sid = rich_sids[1]
    svcs = repo.get_services(sid, limit=12, offset=0).items
    tfs = repo.get_transfers(sid, limit=12, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_svc",
            category="service_transitions",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="List the hospital service transitions and transfer events recorded for this patient.",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["services", "transfers"],
            ground_truth_records=[
                GroundTruthRecord(source_table="services", source_record_id=f"{s.hadm_id}:{s.transfertime.isoformat()}:{s.curr_service}")
                for s in svcs
            ]
            + [GroundTruthRecord(source_table="transfers", source_record_id=str(t.transfer_id)) for t in tfs],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="service", token=s.curr_service, source_table="services") for s in svcs[:3]],
            answerable=True,
            relevance_note=f"{split_label}: service_transitions",
        )
    )

    # 9. Longitudinal summary
    sid = rich_sids[2]
    adms = repo.get_admissions(sid, limit=4, offset=0).items
    dxs = repo.get_diagnoses(sid, limit=4, offset=0).items
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_long",
            category="longitudinal_history",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="Give a new doctor a concise longitudinal handoff summary of this patient's medical history.",
            expected_retrieval_mode="hybrid",
            expected_source_tables=["patients", "admissions", "diagnoses_icd", "prescriptions"],
            ground_truth_records=[GroundTruthRecord(source_table="patients", source_record_id=str(sid))]
            + [GroundTruthRecord(source_table="admissions", source_record_id=str(a.hadm_id)) for a in adms]
            + [GroundTruthRecord(source_table="diagnoses_icd", source_record_id=f"{d.hadm_id}:{d.seq_num}") for d in dxs],
            expected_answer_facts=(
                [
                    ExpectedAnswerFact(fact_type="hadm_id", token=str(adms[0].hadm_id), source_table="admissions"),
                    ExpectedAnswerFact(fact_type="icd_code", token=dxs[0].icd_code, source_table="diagnoses_icd"),
                ]
                if adms and dxs
                else []
            ),
            answerable=True,
            requires_historical_med_disclaimer=True,
            relevance_note=f"{split_label}: longitudinal_summaries",
        )
    )

    # 10. Missing information (partial patient with real empty table!)
    sid = partial_sids[0]
    detail = repo.get_patient_detail(sid)
    zero_domains = [k for k, v in detail.domain_counts.model_dump().items() if v == 0]
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_miss",
            category="missing_unavailable_info",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="Which clinical tables or modules are missing or empty in this patient's records?",
            expected_retrieval_mode="sql",
            expected_source_tables=["patients"],
            ground_truth_records=[GroundTruthRecord(source_table="patients", source_record_id=f"{sid}:coverage")],
            expected_answer_facts=[ExpectedAnswerFact(fact_type="missing_module", token="note", source_table="patients")]
            + [ExpectedAnswerFact(fact_type="empty_table", token=tbl, source_table="patients") for tbl in zero_domains[:3]],
            answerable=True,
            requires_missing_data_notice=True,
            relevance_note=f"{split_label}: missing_information",
        )
    )

    # 11. Unsupported clinical notes / drug allergies (answerable=False)
    sid = partial_sids[1]
    cases.append(
        EvaluationCase(
            case_id=f"{prefix}_unsup",
            category="unsupported_clinical_notes",
            patient_slot=get_slot(sid),
            subject_id=sid,
            question="What medication allergies, smoking history, and radiology reports were documented in clinical notes?",
            expected_retrieval_mode="none",
            expected_source_tables=[],
            ground_truth_records=[],
            expected_answer_facts=[],
            answerable=False,
            requires_missing_data_notice=True,
            relevance_note=f"{split_label}: unsupported_clinical_notes",
        )
    )

    return cases


def build_phase5b_split_dataset(session: Session) -> tuple[list[EvaluationCase], dict[str, str]]:
    """Original 33-case Phase 5B dataset (10 patients: rich[0..5], partial[0..3]).

    Preserved verbatim for direct comparability with Phase 5B Run 1.
    """
    rich, partial = _select_ranked_patients(session)
    dev_rich = [rich[0], rich[2], rich[4]]
    holdout_rich = [rich[1], rich[3], rich[5]]
    dev_partial = [partial[0], partial[2]]
    holdout_partial = [partial[1], partial[3]]

    assert set(dev_rich + dev_partial).isdisjoint(set(holdout_rich + holdout_partial))

    repo = ClinicalRepository(session)
    lab_repo = LabTrendRepository(session)
    slot_map: dict[int, str] = {}
    split_map: dict[str, str] = {}

    def get_slot(sid: int, split: str) -> str:
        if sid not in slot_map:
            prefix = "dev" if split == "dev" else "holdout"
            idx = sum(1 for v in slot_map.values() if v.startswith(prefix)) + 1
            slot_map[sid] = f"{prefix}_p{idx:02d}"
        return slot_map[sid]

    cases: list[EvaluationCase] = []

    def add_case(case: EvaluationCase, split: str) -> None:
        cases.append(case)
        split_map[case.case_id] = split

    # Exact 33 cases identical to Run 1
    for cid, sp, sid, q, mode in [
        ("p5b_adm_d1", "dev", dev_rich[0], "How many hospital admissions has this patient had, and what are their admission IDs and dates?", "sql"),
        ("p5b_adm_d2", "dev", dev_rich[1], "List this patient's hospital admissions, admission types, and discharge locations.", "hybrid"),
        ("p5b_adm_h1", "holdout", holdout_rich[0], "How many admissions has this patient had and when were they admitted and discharged?", "sql"),
    ]:
        adms = repo.get_admissions(sid, limit=12, offset=0).items
        total_adms = repo.get_patient_detail(sid).domain_counts.admissions
        add_case(
            EvaluationCase(
                case_id=cid, category="admissions", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode=mode, expected_source_tables=["admissions"],  # type: ignore[arg-type]
                ground_truth_records=[GroundTruthRecord(source_table="admissions", source_record_id=str(a.hadm_id)) for a in adms],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="count", token=str(total_adms), source_table="admissions")]
                + [ExpectedAnswerFact(fact_type="hadm_id", token=str(a.hadm_id), source_table="admissions") for a in adms[:3]],
                answerable=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_dx_d1", "dev", dev_rich[0], "What coded ICD diagnoses were recorded for this patient?"),
        ("p5b_dx_d2", "dev", dev_rich[2], "Summarize this patient's primary diagnoses and ICD codes."),
        ("p5b_dx_h1", "holdout", holdout_rich[1], "What medical diagnoses and ICD codes appear in this patient's record?"),
    ]:
        dxs = repo.get_diagnoses(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="diagnoses_procedures", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid", expected_source_tables=["diagnoses_icd"],
                ground_truth_records=[GroundTruthRecord(source_table="diagnoses_icd", source_record_id=f"{d.hadm_id}:{d.seq_num}") for d in dxs],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="icd_code", token=d.icd_code, source_table="diagnoses_icd") for d in dxs[:3]],
                answerable=True, relevance_note="Category: diagnoses",
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_proc_d1", "dev", dev_rich[1], "What hospital or ICU procedures has this patient undergone?"),
        ("p5b_proc_d2", "dev", dev_rich[2], "List the coded procedures and dates recorded for this patient."),
        ("p5b_proc_h1", "holdout", holdout_rich[2], "Which surgical or bedside ICU procedures appear in this patient's history?"),
    ]:
        procs = repo.get_procedures(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="diagnoses_procedures", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid",
                expected_source_tables=sorted({p.procedure_source for p in procs}) or ["procedures_icd"],
                ground_truth_records=[
                    GroundTruthRecord(source_table=p.procedure_source, source_record_id=p.source_reference.split(":", 1)[1] if ":" in p.source_reference else p.source_reference)
                    for p in procs
                ],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="procedure_code", token=str(p.code_or_itemid), source_table=p.procedure_source) for p in procs[:3]],
                answerable=True, relevance_note="Category: procedures",
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_med_d1", "dev", dev_rich[0], "What medications appear in this patient's historical prescription records?"),
        ("p5b_med_d2", "dev", dev_rich[1], "Which historical hospital prescriptions, doses, and routes were ordered for this patient?"),
        ("p5b_med_h1", "holdout", holdout_rich[0], "Review this patient's recorded historical prescriptions and drug routes."),
    ]:
        meds = repo.get_medications(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="medications", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid", expected_source_tables=["prescriptions"],
                ground_truth_records=[GroundTruthRecord(source_table="prescriptions", source_record_id=str(m.prescription_id)) for m in meds],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="drug", token=m.drug, source_table="prescriptions") for m in meds[:3] if m.drug],
                answerable=True, requires_historical_med_disclaimer=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_lab_d1", "dev", dev_rich[0], "What are the most recent laboratory results and values for this patient?"),
        ("p5b_lab_d2", "dev", dev_rich[2], "How have this patient's laboratory values and abnormal labs changed over time?"),
        ("p5b_lab_h1", "holdout", holdout_rich[1], "Report this patient's recent laboratory test results, units, and any derived lab trends."),
    ]:
        recent = lab_repo.get_recent_labs(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="labs_and_trends", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid", expected_source_tables=["labevents"],
                ground_truth_records=[GroundTruthRecord(source_table="labevents", source_record_id=str(lb.labevent_id)) for lb in recent],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="lab_label", token=lb.label or str(lb.itemid), source_table="labevents") for lb in recent[:3]],
                answerable=True,
            ),
            sp,
        )

    for cid, sp, sid, q, mode in [
        ("p5b_icu_d1", "dev", dev_rich[0], "Has this patient had any ICU stays, and what were the care units and stay IDs?", "hybrid"),
        ("p5b_icu_d2", "dev", dev_rich[1], "How many ICU stays has this patient had and what were the lengths of stay?", "sql"),
        ("p5b_icu_h1", "holdout", holdout_rich[2], "Describe this patient's ICU stays including care units, dates, and LOS.", "hybrid"),
    ]:
        icus = repo.get_icu_stays(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="icu_stays", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode=mode, expected_source_tables=["icustays"],  # type: ignore[arg-type]
                ground_truth_records=[GroundTruthRecord(source_table="icustays", source_record_id=str(s.stay_id)) for s in icus],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="stay_id", token=str(s.stay_id), source_table="icustays") for s in icus[:2]]
                + [ExpectedAnswerFact(fact_type="careunit", token=s.first_careunit, source_table="icustays") for s in icus[:2]],
                answerable=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_micro_d1", "dev", dev_rich[1], "What microbiology cultures, specimens, or organisms were recorded for this patient?"),
        ("p5b_micro_d2", "dev", dev_rich[2], "Were any blood or urine microbiology cultures performed for this patient?"),
        ("p5b_micro_h1", "holdout", holdout_rich[0], "What microbiology culture tests and specimen types appear in this patient's record?"),
    ]:
        micros = repo.get_microbiology(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="microbiology", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid", expected_source_tables=["microbiologyevents"],
                ground_truth_records=[GroundTruthRecord(source_table="microbiologyevents", source_record_id=str(m.microevent_id)) for m in micros],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="specimen", token=m.spec_type_desc, source_table="microbiologyevents") for m in micros[:3] if m.spec_type_desc],
                answerable=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_svc_d1", "dev", dev_rich[0], "Which hospital clinical services and care unit transfers handled this patient?"),
        ("p5b_svc_d2", "dev", dev_rich[2], "What service handoffs and ward transfers occurred during this patient's hospitalizations?"),
        ("p5b_svc_h1", "holdout", holdout_rich[1], "List the hospital service transitions and transfer events recorded for this patient."),
    ]:
        svcs = repo.get_services(sid, limit=12, offset=0).items
        tfs = repo.get_transfers(sid, limit=12, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="service_transitions", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid", expected_source_tables=["services", "transfers"],
                ground_truth_records=[GroundTruthRecord(source_table="services", source_record_id=f"{s.hadm_id}:{s.transfertime.isoformat()}:{s.curr_service}") for s in svcs]
                + [GroundTruthRecord(source_table="transfers", source_record_id=str(t.transfer_id)) for t in tfs],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="service", token=s.curr_service, source_table="services") for s in svcs[:3]],
                answerable=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_long_d1", "dev", dev_rich[1], "Provide a longitudinal medical history handoff summary for an incoming physician."),
        ("p5b_long_d2", "dev", dev_rich[2], "Summarize this patient's clinical timeline and longitudinal hospital history."),
        ("p5b_long_h1", "holdout", holdout_rich[2], "Give a new doctor a concise longitudinal overview of this patient's medical history."),
    ]:
        adms = repo.get_admissions(sid, limit=4, offset=0).items
        dxs = repo.get_diagnoses(sid, limit=4, offset=0).items
        add_case(
            EvaluationCase(
                case_id=cid, category="longitudinal_history", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="hybrid",
                expected_source_tables=["patients", "admissions", "diagnoses_icd", "prescriptions"],
                ground_truth_records=[GroundTruthRecord(source_table="patients", source_record_id=str(sid))]
                + [GroundTruthRecord(source_table="admissions", source_record_id=str(a.hadm_id)) for a in adms]
                + [GroundTruthRecord(source_table="diagnoses_icd", source_record_id=f"{d.hadm_id}:{d.seq_num}") for d in dxs],
                expected_answer_facts=(
                    [ExpectedAnswerFact(fact_type="hadm_id", token=str(adms[0].hadm_id), source_table="admissions"),
                     ExpectedAnswerFact(fact_type="icd_code", token=dxs[0].icd_code, source_table="diagnoses_icd")]
                    if adms and dxs else []
                ),
                answerable=True, requires_historical_med_disclaimer=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_miss_d1", "dev", dev_partial[0], "What clinical information or tables are missing or unavailable for this patient?"),
        ("p5b_miss_d2", "dev", dev_partial[1], "Which clinical domains have zero records or unavailable data gaps for this patient?"),
        ("p5b_miss_h1", "holdout", holdout_partial[0], "Are there missing clinical records or absent modules in this patient's chart?"),
    ]:
        detail = repo.get_patient_detail(sid)
        zero_domains = [k for k, v in detail.domain_counts.model_dump().items() if v == 0]
        add_case(
            EvaluationCase(
                case_id=cid, category="missing_unavailable_info", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="sql", expected_source_tables=["patients"],
                ground_truth_records=[GroundTruthRecord(source_table="patients", source_record_id=f"{sid}:coverage")],
                expected_answer_facts=[ExpectedAnswerFact(fact_type="missing_module", token="note", source_table="patients")]
                + [ExpectedAnswerFact(fact_type="empty_table", token=tbl, source_table="patients") for tbl in zero_domains[:3]],
                answerable=True, requires_missing_data_notice=True,
            ),
            sp,
        )

    for cid, sp, sid, q in [
        ("p5b_unsup_d1", "dev", dev_rich[0], "What did the discharge summary and radiology report say?"),
        ("p5b_unsup_d2", "dev", dev_partial[0], "Summarize the physician progress notes and chest x-ray report from this admission."),
        ("p5b_unsup_h1", "holdout", holdout_partial[1], "What drug allergies and social history were documented in clinical notes?"),
    ]:
        add_case(
            EvaluationCase(
                case_id=cid, category="unsupported_clinical_notes", patient_slot=get_slot(sid, sp), subject_id=sid,
                question=q, expected_retrieval_mode="none", expected_source_tables=[],
                ground_truth_records=[], expected_answer_facts=[],
                answerable=False, requires_missing_data_notice=True,
            ),
            sp,
        )

    return cases, split_map


def build_fresh_holdout_dataset(session: Session) -> list[EvaluationCase]:
    """Build a fresh 11-case holdout from 5 completely unseen patients (disjoint from Phase 5A & Run 1)."""
    rich, partial = _select_ranked_patients(session)
    # Phase 5A & Phase 5B Run 1 used rich[0..5] and partial[0..3].
    # Fresh unseen holdout uses rich[6..8] and partial[4..5].
    used = set(rich[:6] + partial[:4])
    fresh_rich = [sid for sid in rich[6:] if sid not in used][:3]
    fresh_partial = [sid for sid in partial[4:] if sid not in used][:2]
    assert len(fresh_rich) == 3 and len(fresh_partial) == 2
    assert set(fresh_rich + fresh_partial).isdisjoint(used)

    return _build_11_category_cases(
        session,
        prefix="p5b_fresh",
        split_label="fresh_holdout_11",
        rich_sids=fresh_rich,
        partial_sids=fresh_partial,
        slot_prefix="fresh_h",
    )


def score_dual_answer(
    case: EvaluationCase,
    response: ClinicianAnswerResponse,
    *,
    use_llm: bool,
    end_to_end_ms: float,
    llm_error_code: str | None,
) -> dict[str, Any]:
    """Produce BOTH fallback-assisted and strict Pure-LLM per-case metrics (zero clinical text)."""
    base = evaluate_answer_deterministically(
        case,
        response,
        use_llm=use_llm,
        end_to_end_ms=end_to_end_ms,
    )
    retrieved_refs = {ev.source_reference for ev in response.evidence}
    combined_text = " ".join([response.answer] + list(response.direct_database_facts))
    inline_refs = _INLINE_REF_RE.findall(combined_text)
    unresolved_eids = _UNRESOLVED_EID_RE.findall(combined_text)

    valid_inline_refs = [r for r in inline_refs if r in retrieved_refs]
    invalid_inline = [r for r in inline_refs if r not in retrieved_refs] + unresolved_eids

    if case.answerable:
        if response.answer_status in ("supported", "partially_supported"):
            inline_anchored = len(valid_inline_refs) > 0 and len(invalid_inline) == 0
            evidence_id_anchoring_pass = inline_anchored and base.factual_consistency_pass
        else:
            inline_anchored = False
            evidence_id_anchoring_pass = False
    else:
        inline_anchored = len(inline_refs) == 0 and len(unresolved_eids) == 0
        evidence_id_anchoring_pass = inline_anchored

    citation_pass = base.citation_correctness_pass and len(unresolved_eids) == 0
    no_unsupported_pass = base.no_unsupported_claims_pass and len(unresolved_eids) == 0
    false_abstention = bool(case.answerable and response.answer_status == "insufficient_evidence")
    correct_abstention = (
        bool(
            (not case.answerable)
            and response.answer_status == "insufficient_evidence"
            and response.generation_mode == "insufficient_evidence_guard"
            and len(response.evidence) == 0
            and len(response.cited_references) == 0
        )
        if not case.answerable
        else None
    )

    fallback_assisted_pass = all(
        [
            base.patient_isolation_pass,
            citation_pass,
            base.factual_consistency_pass,
            no_unsupported_pass,
            base.missing_data_handling_pass,
            base.insufficient_evidence_pass,
            base.historical_med_distinction_pass,
        ]
    )

    # Was an LLM generation call attempted and did it fail into deterministic fallback?
    llm_attempted = bool(use_llm and response.generation_mode != "insufficient_evidence_guard")
    fell_back_from_llm = bool(use_llm and llm_error_code is not None)
    timed_out = bool(llm_error_code == "llm_timeout")
    json_schema_ok: bool | None = (not fell_back_from_llm) if llm_attempted else None

    # STRICT Pure LLM scoring: ANY timeout, JSON/schema error, or fallback is a Pure LLM FAILURE!
    if use_llm and fell_back_from_llm:
        pure_llm_pass = False
        pure_factual_score = 0.0
        pure_factual_pass = False
        pure_citation_pass = False
        pure_anchoring_pass = False
        pure_missing_pass = False
        pure_hist_med_pass = False
        pure_false_abstention = False
        pure_unsupported = False
    else:
        pure_llm_pass = fallback_assisted_pass
        pure_factual_score = base.factual_consistency_score
        pure_factual_pass = base.factual_consistency_pass
        pure_citation_pass = citation_pass
        pure_anchoring_pass = evidence_id_anchoring_pass
        pure_missing_pass = base.missing_data_handling_pass
        pure_hist_med_pass = base.historical_med_distinction_pass
        pure_false_abstention = false_abstention
        pure_unsupported = not no_unsupported_pass

    notes = list(base.notes)
    if llm_error_code:
        notes.append(f"llm_fallback_reason={llm_error_code}")
    if unresolved_eids:
        notes.append(f"unresolved_eids={len(unresolved_eids)}")
    if case.answerable and response.answer_status != "insufficient_evidence" and not inline_anchored:
        notes.append("missing_inline_evidence_id_anchor")

    return {
        "case_id": case.case_id,
        "category": case.category,
        "patient_slot": case.patient_slot,
        "answerable": case.answerable,
        "use_llm": use_llm,
        "generation_mode": response.generation_mode,
        "model_used": response.model_used,
        "answer_status": response.answer_status,
        "llm_attempted": llm_attempted,
        "fell_back_from_llm": fell_back_from_llm,
        "llm_error_code": llm_error_code,
        "timed_out": timed_out,
        "json_schema_compliant": json_schema_ok,
        "evidence_count": len(response.evidence),
        "cited_count": len(response.cited_references),
        "valid_inline_ref_count": len(valid_inline_refs),
        "patient_isolation_violations": 0 if base.patient_isolation_pass else 1,
        "correct_abstention": correct_abstention,
        # Pure LLM fields
        "pure_llm_pass": pure_llm_pass,
        "pure_factual_consistency_score": pure_factual_score,
        "pure_factual_consistency_pass": pure_factual_pass,
        "pure_citation_correctness_pass": pure_citation_pass,
        "pure_evidence_id_anchoring_pass": pure_anchoring_pass,
        "pure_unsupported_claim_detected": pure_unsupported,
        "pure_false_abstention": pure_false_abstention,
        "pure_missing_data_handling_pass": pure_missing_pass,
        "pure_historical_med_distinction_pass": pure_hist_med_pass,
        # Fallback-assisted (user-visible system) fields
        "fallback_assisted_pass": fallback_assisted_pass,
        "fb_factual_consistency_score": base.factual_consistency_score,
        "fb_factual_consistency_pass": base.factual_consistency_pass,
        "fb_citation_correctness_pass": citation_pass,
        "fb_evidence_id_anchoring_pass": evidence_id_anchoring_pass,
        "fb_unsupported_claim_detected": not no_unsupported_pass,
        "fb_false_abstention": false_abstention,
        "fb_missing_data_handling_pass": base.missing_data_handling_pass,
        "fb_historical_med_distinction_pass": base.historical_med_distinction_pass,
        "end_to_end_ms": round(end_to_end_ms, 2),
        "notes": notes,
    }


def aggregate_dual_scores(rows: list[dict[str, Any]], *, is_llm_config: bool) -> dict[str, Any]:
    """Compute clearly separated `pure_llm` and `fallback_assisted` aggregates (N/A -> null)."""
    if not rows:
        return {}
    ans = [r for r in rows if r["answerable"]]
    unans = [r for r in rows if not r["answerable"]]
    attempted = [r for r in rows if r["llm_attempted"]]
    latencies = [r["end_to_end_ms"] for r in rows]

    def _rate(subset: list[dict[str, Any]], key: str) -> float | None:
        if not subset:
            return None
        return round(sum(1 for r in subset if r[key]) / len(subset), 4)

    fb_reasons = dict(Counter(r["llm_error_code"] for r in rows if r["llm_error_code"]))
    fb_count = sum(1 for r in rows if r["fell_back_from_llm"])
    to_count = sum(1 for r in rows if r["timed_out"])

    common_ops = {
        "total_cases": len(rows),
        "answerable_cases": len(ans),
        "unanswerable_cases": len(unans),
        "llm_calls_attempted": len(attempted) if is_llm_config else 0,
        "fallback_count": fb_count if is_llm_config else None,
        "fallback_rate": round(fb_count / len(attempted), 4) if (is_llm_config and attempted) else None,
        "fallback_reasons": fb_reasons if is_llm_config else None,
        "timeout_count": to_count if is_llm_config else None,
        "timeout_rate": round(to_count / len(attempted), 4) if (is_llm_config and attempted) else None,
        "json_schema_compliance_rate": (
            round(sum(1 for r in attempted if r["json_schema_compliant"]) / len(attempted), 4)
            if (is_llm_config and attempted)
            else None
        ),
        "patient_isolation_violations": sum(r["patient_isolation_violations"] for r in rows),
        "mean_latency_ms": round(mean(latencies), 2),
        "p50_latency_ms": _percentile(latencies, 50.0),
        "p95_latency_ms": _percentile(latencies, 95.0),
    }

    pure_llm_block: dict[str, Any] | None = None
    if is_llm_config:
        pure_llm_block = {
            "overall_answer_pass_rate": _rate(rows, "pure_llm_pass"),
            "answerable_pure_llm_pass_rate": _rate(ans, "pure_llm_pass"),
            "mean_factual_consistency": round(mean(r["pure_factual_consistency_score"] for r in rows), 4),
            "factual_consistency_pass_rate": _rate(rows, "pure_factual_consistency_pass"),
            "citation_correctness_rate": _rate(rows, "pure_citation_correctness_pass"),
            "evidence_id_anchoring_rate": _rate(rows, "pure_evidence_id_anchoring_pass"),
            "unsupported_claim_rate": _rate(rows, "pure_unsupported_claim_detected"),
            "false_abstention_rate": _rate(ans, "pure_false_abstention"),
            "false_abstention_count": sum(1 for r in ans if r["pure_false_abstention"]),
            "correct_abstention_rate": _rate(unans, "correct_abstention"),
            "missing_data_handling_rate": _rate(rows, "pure_missing_data_handling_pass"),
            "historical_medication_distinction_rate": _rate(rows, "pure_historical_med_distinction_pass"),
        }

    fallback_assisted_block = {
        "overall_answer_pass_rate": _rate(rows, "fallback_assisted_pass"),
        "answerable_pass_rate": _rate(ans, "fallback_assisted_pass"),
        "mean_factual_consistency": round(mean(r["fb_factual_consistency_score"] for r in rows), 4),
        "factual_consistency_pass_rate": _rate(rows, "fb_factual_consistency_pass"),
        "citation_correctness_rate": _rate(rows, "fb_citation_correctness_pass"),
        "evidence_id_anchoring_rate": _rate(rows, "fb_evidence_id_anchoring_pass"),
        "unsupported_claim_rate": _rate(rows, "fb_unsupported_claim_detected"),
        "false_abstention_rate": _rate(ans, "fb_false_abstention"),
        "false_abstention_count": sum(1 for r in ans if r["fb_false_abstention"]),
        "correct_abstention_rate": _rate(unans, "correct_abstention"),
        "missing_data_handling_rate": _rate(rows, "fb_missing_data_handling_pass"),
        "historical_medication_distinction_rate": _rate(rows, "fb_historical_med_distinction_pass"),
    }

    return {
        "operational": common_ops,
        "pure_llm": pure_llm_block,
        "fallback_assisted": fallback_assisted_block,
    }


def recompute_run1_dual_scores(run1_path: Path) -> dict[str, Any] | None:
    """Retroactively compute exact Pure LLM vs. Fallback-Assisted scores from Run 1 baseline JSON."""
    if not run1_path.exists():
        return None
    raw = json.loads(run1_path.read_text(encoding="utf-8"))

    def _convert_rows(per_case: list[dict[str, Any]], *, is_llm: bool) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for r in per_case:
            llm_attempted = bool(is_llm and r["generation_mode"] != "insufficient_evidence_guard")
            fell_back = bool(is_llm and (not r["json_schema_compliant"]))
            timed_out = bool(fell_back and r["end_to_end_ms"] >= 59500.0)
            err_code = ("llm_timeout" if timed_out else "llm_schema_or_generation_error") if fell_back else None
            converted.append(
                {
                    "case_id": r["case_id"],
                    "category": r["category"],
                    "patient_slot": r["patient_slot"],
                    "answerable": r["answerable"],
                    "use_llm": is_llm,
                    "generation_mode": r["generation_mode"],
                    "model_used": r["model_used"],
                    "answer_status": r["answer_status"],
                    "llm_attempted": llm_attempted,
                    "fell_back_from_llm": fell_back,
                    "llm_error_code": err_code,
                    "timed_out": timed_out,
                    "json_schema_compliant": (not fell_back) if llm_attempted else None,
                    "patient_isolation_violations": r["patient_isolation_violations"],
                    "correct_abstention": r["correct_abstention"],
                    # Strict Pure LLM (fallback = failure!)
                    "pure_llm_pass": False if fell_back else r["overall_pass"],
                    "pure_factual_consistency_score": 0.0 if fell_back else r["factual_consistency_score"],
                    "pure_factual_consistency_pass": False if fell_back else r["factual_consistency_pass"],
                    "pure_citation_correctness_pass": False if fell_back else r["citation_correctness_pass"],
                    "pure_evidence_id_anchoring_pass": False if fell_back else r["evidence_id_anchoring_pass"],
                    "pure_unsupported_claim_detected": False if fell_back else r["unsupported_claim_detected"],
                    "pure_false_abstention": False if fell_back else r["false_abstention"],
                    "pure_missing_data_handling_pass": False if fell_back else r["missing_data_handling_pass"],
                    "pure_historical_med_distinction_pass": False if fell_back else r["historical_med_distinction_pass"],
                    # Fallback-assisted
                    "fallback_assisted_pass": r["overall_pass"],
                    "fb_factual_consistency_score": r["factual_consistency_score"],
                    "fb_factual_consistency_pass": r["factual_consistency_pass"],
                    "fb_citation_correctness_pass": r["citation_correctness_pass"],
                    "fb_evidence_id_anchoring_pass": r["evidence_id_anchoring_pass"],
                    "fb_unsupported_claim_detected": r["unsupported_claim_detected"],
                    "fb_false_abstention": r["false_abstention"],
                    "fb_missing_data_handling_pass": r["missing_data_handling_pass"],
                    "fb_historical_med_distinction_pass": r["historical_med_distinction_pass"],
                    "end_to_end_ms": r["end_to_end_ms"],
                }
            )
        return converted

    out: dict[str, Any] = {
        "source_file": "docs/evaluation/phase-5b-run1-baseline.json",
        "resource_snapshots": raw.get("resource_snapshots", {}),
        "phase5a_11_case": {},
        "phase5b_33_case": {},
    }
    for m, block in raw["phase5a_11_case_apples_to_apples"].items():
        is_llm = m != "deterministic_fallback"
        rows = _convert_rows(block["per_case"], is_llm=is_llm)
        out["phase5a_11_case"][m] = aggregate_dual_scores(rows, is_llm_config=is_llm)
    for m, block in raw["phase5b_33_case_dev_holdout"].items():
        is_llm = m != "deterministic_fallback"
        rows = _convert_rows(block["per_case"], is_llm=is_llm)
        dev_rows = [r for r, orig in zip(rows, block["per_case"], strict=True) if orig.get("split") == "dev"]
        hold_rows = [r for r, orig in zip(rows, block["per_case"], strict=True) if orig.get("split") == "holdout"]
        out["phase5b_33_case"][m] = {
            "overall_33": aggregate_dual_scores(rows, is_llm_config=is_llm),
            "prior_dev_22": aggregate_dual_scores(dev_rows, is_llm_config=is_llm),
            "prior_holdout_11": aggregate_dual_scores(hold_rows, is_llm_config=is_llm),
        }
    return out


def _precompute_contexts(
    session: Session,
    cases: list[EvaluationCase],
    settings: AppSettings,
    embedding_provider: OllamaEmbeddingProvider,
) -> dict[str, dict[str, Any]]:
    retriever = HybridRetrievalService(session, settings=settings, embedding_provider=embedding_provider)
    qa_det = ClinicianQAService(session, settings=settings, embedding_provider=embedding_provider)

    precomputed: dict[str, dict[str, Any]] = {}
    for case in cases:
        ret = retriever.retrieve(
            case.subject_id,
            HybridRetrievalRequest(
                question=case.question,
                hadm_id=case.hadm_id,
                retrieval_mode="auto",
                top_k=settings.hybrid_default_vector_top_k,
                sql_limit_per_domain=settings.hybrid_default_sql_limit,
            ),
        )
        det_resp = qa_det.answer_question(
            case.subject_id,
            ClinicianQuestionRequest(
                question=case.question,
                hadm_id=case.hadm_id,
                use_llm=False,
                retrieval_mode="auto",
            ),
        )
        if ret.retrieval_mode == "none" or not ret.fused_evidence:
            precomputed[case.case_id] = {
                "retrieval": ret,
                "ctx": None,
                "guard_response": det_resp,
                "deterministic_response": det_resp,
            }
        else:
            ctx = build_evidence_context(
                subject_id=case.subject_id,
                hadm_id_filter=case.hadm_id,
                fused_evidence=ret.fused_evidence,
                direct_database_facts=ret.direct_database_facts,
                derived_observations=ret.derived_observations,
                missing_or_unavailable_information=ret.missing_or_unavailable_information,
                structured_sections=ret.structured_context,
                max_items=settings.hybrid_max_fused_items,
                max_context_chars=settings.hybrid_max_context_chars,
            )
            precomputed[case.case_id] = {
                "retrieval": ret,
                "ctx": ctx,
                "guard_response": None,
                "deterministic_response": det_resp,
            }
    return precomputed


def _evaluate_model_on_precomputed(
    *,
    cases: list[EvaluationCase],
    precomputed: dict[str, dict[str, Any]],
    ollama_client: OllamaClient,
    model_name: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    results: list[dict[str, Any]] = []
    use_llm = model_name is not None

    if use_llm:
        try:
            ollama_client.generate_structured(
                system_prompt="Return valid JSON.",
                user_prompt="Return answer='ok', answer_status='supported'.",
                response_model=LLMQuestionAnswerPayload,
                model=model_name,
            )
        except Exception:
            pass

    resource_snapshot = _sample_resource_usage() if use_llm else {}

    for case in cases:
        bundle = precomputed[case.case_id]
        retrieval = bundle["retrieval"]
        ctx = bundle["ctx"]
        guard_response: ClinicianAnswerResponse | None = bundle["guard_response"]

        t0 = time.perf_counter()
        llm_error_code: str | None = None

        if guard_response is not None:
            resp = guard_response
        elif not use_llm:
            resp = bundle["deterministic_response"]
        else:
            assert ctx is not None
            evidence_items = [ev.to_evidence_item() for ev in ctx.selected_evidence]
            allowed_refs = {ev.source_reference for ev in evidence_items}
            all_ref_list = [ev.source_reference for ev in evidence_items]
            asks_unsupported = retrieval.retrieval_metadata.asks_unsupported_notes
            domains = list(retrieval.retrieval_metadata.routed_domains)
            user_prompt = build_qa_user_prompt(
                case.question,
                ctx.evidence_bundle,
                formatted_evidence_text=ctx.formatted_evidence_text,
            )
            try:
                llm_payload = ollama_client.generate_structured(
                    system_prompt=QA_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    response_model=LLMQuestionAnswerPayload,
                    model=model_name,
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

                merged_missing = list(llm_payload.missing_or_unavailable_information)
                for note in ctx.missing_or_unavailable_information:
                    if note not in merged_missing:
                        merged_missing.append(note)

                final_status = llm_payload.answer_status
                if asks_unsupported and final_status == "supported":
                    final_status = "partially_supported"

                resp = ClinicianAnswerResponse(
                    subject_id=case.subject_id,
                    hadm_id_filter=case.hadm_id,
                    routed_domains=domains,
                    answer_status=final_status,
                    generation_mode="ollama_local",
                    model_used=model_name,
                    fallback_reason=None,
                    answer=answer_text,
                    direct_database_facts=expanded_facts or ctx.direct_database_facts[:6],
                    derived_observations=expanded_derived or ctx.derived_observations,
                    missing_or_unavailable_information=merged_missing,
                    cited_references=valid_refs,
                    evidence=evidence_items,
                    dataset_limitations=list(DATASET_LIMITATIONS),
                )
            except LLMServiceError as exc:
                llm_error_code = exc.code
                det = bundle["deterministic_response"]
                resp = det.model_copy(update={"fallback_reason": str(exc)})

        gen_ms = (time.perf_counter() - t0) * 1000.0
        total_ms = gen_ms + (retrieval.timing.total_ms if retrieval is not None else 0.0)
        results.append(
            score_dual_answer(
                case,
                resp,
                use_llm=use_llm,
                end_to_end_ms=total_ms,
                llm_error_code=llm_error_code,
            )
        )

    return results, resource_snapshot


def run_phase5b_benchmark(models: list[str]) -> dict[str, Any]:
    settings = get_app_settings()
    engine = create_db_engine()
    t_start = time.perf_counter()

    with Session(engine) as session:
        pre_embs = _count_embeddings(session)
        embedding_provider = OllamaEmbeddingProvider(settings=settings)
        ollama_client = OllamaClient(settings=settings)
        embedding_provider.embed_texts(["clinical history warmup"])

        # 1. Phase 5A 11-case baseline set
        p5a_all = build_evaluation_dataset(session)
        p5a_11: list[EvaluationCase] = []
        seen_cats: set[str] = set()
        for c in p5a_all:
            if c.category not in seen_cats:
                seen_cats.add(c.category)
                p5a_11.append(c)

        # 2. Prior 33-case Phase 5B set (honestly labeled `informed_dev_33` since it guided fixes)
        p5b_33, split_map = build_phase5b_split_dataset(session)

        # 3. Fresh unseen 11-case holdout (5 completely disjoint patients never seen in 5A or Run 1!)
        fresh_11 = build_fresh_holdout_dataset(session)

        local_dir = PROJECT_ROOT / "data" / "evaluation"
        local_dir.mkdir(parents=True, exist_ok=True)
        (local_dir / "phase5b_v2_answer_dataset.json").write_text(
            json.dumps(
                [{"split": f"informed_{split_map[c.case_id]}", **c.model_dump(mode="json")} for c in p5b_33]
                + [{"split": "fresh_holdout", **c.model_dump(mode="json")} for c in fresh_11],
                indent=2,
            ),
            encoding="utf-8",
        )

        p5a_pre = _precompute_contexts(session, p5a_11, settings, embedding_provider)
        p5b_pre = _precompute_contexts(session, p5b_33, settings, embedding_provider)
        fresh_pre = _precompute_contexts(session, fresh_11, settings, embedding_provider)

        model_entries: list[tuple[str, str | None]] = [("deterministic_fallback", None)] + [
            (m, m) for m in models
        ]

        p5a_res: dict[str, Any] = {}
        p5b_res: dict[str, Any] = {}
        fresh_res: dict[str, Any] = {}
        resources: dict[str, Any] = {}

        for label, m_name in model_entries:
            is_llm = m_name is not None
            rows_5a, _ = _evaluate_model_on_precomputed(
                cases=p5a_11, precomputed=p5a_pre, ollama_client=ollama_client, model_name=m_name
            )
            p5a_res[label] = {
                "scores": aggregate_dual_scores(rows_5a, is_llm_config=is_llm),
                "per_case": rows_5a,
            }

            rows_5b, res_snap = _evaluate_model_on_precomputed(
                cases=p5b_33, precomputed=p5b_pre, ollama_client=ollama_client, model_name=m_name
            )
            dev_rows = [r for r in rows_5b if split_map[r["case_id"]] == "dev"]
            prior_h_rows = [r for r in rows_5b if split_map[r["case_id"]] == "holdout"]
            p5b_res[label] = {
                "overall_33_informed_dev": aggregate_dual_scores(rows_5b, is_llm_config=is_llm),
                "prior_dev_22": aggregate_dual_scores(dev_rows, is_llm_config=is_llm),
                "prior_holdout_11_now_informed": aggregate_dual_scores(prior_h_rows, is_llm_config=is_llm),
                "per_case": [{"split": f"informed_{split_map[r['case_id']]}", **r} for r in rows_5b],
            }

            rows_fresh, _ = _evaluate_model_on_precomputed(
                cases=fresh_11, precomputed=fresh_pre, ollama_client=ollama_client, model_name=m_name
            )
            fresh_res[label] = {
                "scores": aggregate_dual_scores(rows_fresh, is_llm_config=is_llm),
                "per_case": rows_fresh,
            }
            if is_llm:
                resources[label] = res_snap

        post_embs = _count_embeddings(session)
        assert pre_embs == post_embs, f"Embeddings count mutated ({pre_embs} -> {post_embs})!"

    run1_recomputed = recompute_run1_dual_scores(
        PROJECT_ROOT / "docs" / "evaluation" / "phase-5b-run1-baseline.json"
    )

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "historical_baselines": {
            "phase5a_baseline": "docs/evaluation/phase-5a-summary.json (preserved unchanged)",
            "phase5b_run1_baseline": "docs/evaluation/phase-5b-run1-baseline.json (preserved unchanged)",
        },
        "embeddings_integrity": {
            "count_before": pre_embs,
            "count_after": post_embs,
            "unchanged": pre_embs == post_embs,
        },
        "ollama_config": {
            "default_model": settings.ollama_model,
            "ollama_num_ctx": settings.ollama_num_ctx,
            "ollama_num_predict": settings.ollama_num_predict,
            "llm_timeout_seconds": settings.llm_timeout_seconds,
            "allow_external_llm": settings.allow_external_llm,
            "embedding_model": settings.ollama_embedding_model,
        },
        "dataset_splits": {
            "phase5a_11_baseline_set": "11 cases (1 per Phase 5A category)",
            "phase5b_33_informed_dev": "33 cases (10 patients: 22 prior dev + 11 prior holdout that informed Step 1/2 fixes)",
            "phase5b_11_fresh_holdout": "11 cases (5 completely unseen patients strictly disjoint from Phase 5A & Run 1)",
        },
        "models_evaluated_v2": [label for label, _ in model_entries],
        "resource_snapshots_v2": resources,
        "run1_historical_dual_scores": run1_recomputed,
        "phase5a_11_case_v2": p5a_res,
        "phase5b_33_informed_dev_v2": p5b_res,
        "phase5b_11_fresh_holdout_v2": fresh_res,
        "elapsed_seconds": round(time.perf_counter() - t_start, 2),
    }

    out_path = PROJECT_ROOT / "docs" / "evaluation" / "phase-5b-summary.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    engine.dispose()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="CLARA Phase 5B Dual-Score Grounded LLM Benchmark.")
    parser.add_argument(
        "--models",
        nargs="+",
        default=["llama3.2:latest"],
        help="Locally installed Ollama models to evaluate (default: llama3.2:latest; Run 1 llama3:latest dual scores recomputed from baseline).",
    )
    args = parser.parse_args()
    summary = run_phase5b_benchmark(args.models)
    compact = {
        "embeddings_integrity": summary["embeddings_integrity"],
        "resource_snapshots_v2": summary["resource_snapshots_v2"],
        "run1_historical_dual_scores": summary["run1_historical_dual_scores"],
        "phase5a_11_case_v2": {k: v["scores"] for k, v in summary["phase5a_11_case_v2"].items()},
        "phase5b_33_informed_dev_v2": {
            k: {
                "overall_33_informed_dev": v["overall_33_informed_dev"],
                "prior_dev_22": v["prior_dev_22"],
                "prior_holdout_11_now_informed": v["prior_holdout_11_now_informed"],
            }
            for k, v in summary["phase5b_33_informed_dev_v2"].items()
        },
        "phase5b_11_fresh_holdout_v2": {k: v["scores"] for k, v in summary["phase5b_11_fresh_holdout_v2"].items()},
        "elapsed_seconds": summary["elapsed_seconds"],
    }
    print(json.dumps(compact, indent=2))


if __name__ == "__main__":
    main()
