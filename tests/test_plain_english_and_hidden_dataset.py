"""Regression tests verifying Requirement 1 (hidden dataset info) and Requirement 2 (plain-English clinical output).

Uses strictly synthetic in-memory SQLite fixtures (zero real patient records).
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.config import AppSettings
from backend.db.models import (
    Admission,
    Base,
    DIcdDiagnosis,
    DLabItem,
    DiagnosisIcd,
    LabEvent,
    Patient,
    Prescription,
)
from backend.llm.intelligence_prompts import HANDOFF_SYSTEM_PROMPT, QA_SYSTEM_PROMPT
from backend.llm.ollama_client import OllamaClient
from backend.llm.summary_prompt import SUMMARY_SYSTEM_PROMPT
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.retrieval.lab_repository import LabTrendRepository
from backend.schemas.chat import PatientChatMessageRequest
from backend.schemas.intelligence import ClinicianQuestionRequest
from backend.services.chat_service import PatientChatService
from backend.services.handoff_service import ClinicalHandoffService
from backend.services.qa_service import ClinicianQAService
from backend.services.summary_service import LongitudinalSummaryService

FORBIDDEN_DATASET_RE = re.compile(
    r"(mimic[\s\-]?iv|demo\s*2\.2|note/\s*module|dataset\s+does\s+not|"
    r"not\s+available\s+in\s+the\s+dataset|shifted\s+date|hosp_labevents|postgresql)",
    re.IGNORECASE,
)


def _assert_no_dataset_leaks(payload: object, context: str) -> None:
    serialized = json.dumps(payload, default=str)
    match = FORBIDDEN_DATASET_RE.search(serialized)
    assert match is None, f"Dataset leak '{match.group(0)}' found in {context}: {serialized[:400]}"


def _make_synthetic_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    tables = [t for name, t in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(bind=engine, tables=tables)
    SessionLocal = sessionmaker(bind=engine, future=True)
    db = SessionLocal()

    db.add(
        Patient(
            subject_id=81001,
            gender="F",
            anchor_age=58,
            anchor_year=2170,
            anchor_year_group="2014 - 2016",
            dod=None,
        )
    )
    db.flush()
    db.add(
        Admission(
            hadm_id=91001,
            subject_id=81001,
            admittime=datetime(2170, 4, 10, 9, 15),
            dischtime=datetime(2170, 4, 14, 16, 30),
            admission_type="EW EMER.",
            admission_location="EMERGENCY ROOM",
            discharge_location="HOME",
            insurance="Medicare",
            language="ENGLISH",
            race="UNKNOWN",
            hospital_expire_flag=0,
            is_edouttime_before_edregtime=False,
        )
    )
    db.add(DIcdDiagnosis(icd_code="I10", icd_version=10, long_title="Essential (primary) hypertension"))
    db.add(DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"))
    db.flush()
    db.add(
        DiagnosisIcd(
            subject_id=81001,
            hadm_id=91001,
            seq_num=1,
            icd_code="I10",
            icd_version=10,
        )
    )
    db.add_all(
        [
            LabEvent(
                labevent_id=92001,
                subject_id=81001,
                hadm_id=91001,
                specimen_id=10,
                itemid=50912,
                charttime=datetime(2170, 4, 10, 10, 0),
                value="1.1",
                valuenum=1.1,
                valueuom="mg/dL",
                ref_range_lower=0.5,
                ref_range_upper=1.2,
                flag=None,
            ),
            LabEvent(
                labevent_id=92002,
                subject_id=81001,
                hadm_id=91001,
                specimen_id=11,
                itemid=50912,
                charttime=datetime(2170, 4, 12, 10, 0),
                value="___",
                valuenum=2.3,
                valueuom="mg/dL",
                ref_range_lower=0.5,
                ref_range_upper=1.2,
                flag="abnormal",
            ),
        ]
    )
    db.add(
        Prescription(
            prescription_id=93001,
            subject_id=81001,
            hadm_id=91001,
            pharmacy_id=55001,
            drug_type="MAIN",
            starttime=datetime(2170, 4, 11, 8, 0),
            stoptime=datetime(2170, 4, 11, 7, 0),
            drug="Lisinopril",
            dose_val_rx="10",
            dose_unit_rx="mg",
            route="PO",
            is_stoptime_before_starttime=True,
        )
    )
    db.commit()
    return db


def test_system_prompts_contain_zero_dataset_references() -> None:
    for name, prompt in (
        ("HANDOFF_SYSTEM_PROMPT", HANDOFF_SYSTEM_PROMPT),
        ("QA_SYSTEM_PROMPT", QA_SYSTEM_PROMPT),
        ("SUMMARY_SYSTEM_PROMPT", SUMMARY_SYSTEM_PROMPT),
    ):
        _assert_no_dataset_leaks(prompt, name)


def test_patient_detail_timeline_and_lab_trends_hide_dataset_and_use_plain_english() -> None:
    with _make_synthetic_session() as db:
        repo = ClinicalRepository(db)
        lab_repo = LabTrendRepository(db)

        detail = repo.get_patient_detail(81001)
        assert detail.missing_data_notices == []
        _assert_no_dataset_leaks(detail.model_dump(), "patient_detail")

        timeline = repo.get_timeline(81001)
        assert timeline.items[0].title == "Emergency Hospital Admission"
        _assert_no_dataset_leaks(timeline.model_dump(), "timeline")

        trend = lab_repo.get_lab_trend(81001, 50912)
        assert trend is not None
        _assert_no_dataset_leaks(trend.model_dump(), "lab_trend")


def test_handoff_qa_chat_and_summary_hide_dataset_and_preserve_clinical_accuracy() -> None:
    cfg = AppSettings(ollama_base_url="http://127.0.0.1:11434", ollama_model="llama3.2:latest")

    # Mock LLM that attempts to include dataset boilerplate in missing_or_unavailable_information
    mock_handoff_json = {
        "patient_overview": "Female patient, age 58, admitted for an emergency hospital stay.",
        "admission_history": ["Emergency hospital stay from Apr 10, 2170 to Apr 14, 2170, discharged home."],
        "diagnoses_and_codes": ["Essential (primary) hypertension (ICD-10 I10)."],
        "medication_history": ["Lisinopril 10 mg by mouth (past hospital order)."],
        "laboratory_history_and_changes": ["Creatinine rose to 2.3 mg/dL (flagged abnormal)."],
        "procedures": [],
        "icu_stays": [],
        "transfers_and_services": [],
        "missing_or_unavailable_information": [
            "MIMIC-IV Demo 2.2 does not contain a note/ module."
        ],
        "derived_observations": ["Creatinine increased from 1.1 mg/dL to 2.3 mg/dL."],
        "cited_references": ["patients:81001", "admissions:91001", "labevents:92002"],
    }
    handoff_ollama = OllamaClient(
        settings=cfg,
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(mock_handoff_json)}})
            )
        ),
    )

    with _make_synthetic_session() as db:
        # 1. Handoff (deterministic)
        h_det = ClinicalHandoffService(db, settings=cfg, ollama_client=handoff_ollama).generate_handoff_summary(
            81001, use_llm=False
        )
        _assert_no_dataset_leaks(h_det.model_dump(), "handoff_deterministic")
        assert h_det.dataset_limitations == []
        assert h_det.summary.missing_or_unavailable_information == []
        assert "Female, age 58" in h_det.summary.patient_overview
        assert "hadm_id" not in h_det.summary.admission_history[0]
        assert "Emergency hospital stay" in h_det.summary.admission_history[0]
        assert "2.3 mg/dL" in h_det.summary.laboratory_history_and_changes[0]
        assert "earlier than start time" in h_det.summary.medication_history[0].lower()
        assert len(h_det.evidence) >= 4

        # 2. Handoff (LLM output sanitized of accidental dataset notices)
        h_llm = ClinicalHandoffService(db, settings=cfg, ollama_client=handoff_ollama).generate_handoff_summary(
            81001, use_llm=True
        )
        _assert_no_dataset_leaks(h_llm.model_dump(), "handoff_llm")
        assert h_llm.summary.missing_or_unavailable_information == []

        # 3. Q&A (clinical question, unsupported notes question, and empty-domain question)
        qa = ClinicianQAService(db, settings=cfg, ollama_client=handoff_ollama)

        q_labs = qa.answer_question(
            81001,
            ClinicianQuestionRequest(question="What abnormal lab results were recorded?", use_llm=False),
        )
        _assert_no_dataset_leaks(q_labs.model_dump(), "qa_labs")
        assert "2.3 mg/dL" in q_labs.answer
        assert "[labevents:" not in q_labs.answer
        assert any(ref == "labevents:92002" for ref in q_labs.cited_references)

        q_notes = qa.answer_question(
            81001,
            ClinicianQuestionRequest(question="What did the discharge summary say?", use_llm=False),
        )
        _assert_no_dataset_leaks(q_notes.model_dump(), "qa_unsupported_notes")
        assert q_notes.answer_status == "insufficient_evidence"
        assert "no clinical notes" in q_notes.answer.lower()
        assert q_notes.missing_or_unavailable_information == []

        q_empty = qa.answer_question(
            81001,
            ClinicianQuestionRequest(question="Did this patient have any ICU stays?", use_llm=False),
        )
        _assert_no_dataset_leaks(q_empty.model_dump(), "qa_empty_icu")
        assert q_empty.answer_status == "insufficient_evidence"
        assert "no matching records" in q_empty.answer.lower()

        # 4. Longitudinal summary (deterministic)
        summ = LongitudinalSummaryService(db, settings=cfg, ollama_client=handoff_ollama).generate_summary(
            81001, use_llm=False
        )
        _assert_no_dataset_leaks(summ.model_dump(), "longitudinal_summary")
        assert summ.summary.documented_missing_information == []

        # 5. Patient Chatbot
        chat = PatientChatService(db, settings=cfg, ollama_client=handoff_ollama)
        turn = chat.send_message(
            81001,
            PatientChatMessageRequest(
                message="What past medications were ordered?",
                use_llm=False,
            ),
        )
        _assert_no_dataset_leaks(turn.model_dump(), "patient_chat_turn")
        assert "Lisinopril" in turn.assistant_message.content
        assert "earlier than start time" in turn.assistant_message.content.lower()
