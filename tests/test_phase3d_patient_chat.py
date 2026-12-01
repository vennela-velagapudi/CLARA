"""Comprehensive Pytest suite for Phase 3D Patient-Specific Chatbot.

Uses deterministic synthetic in-memory SQLite fixtures (zero real MIMIC-IV patient records)
with Patients 100 and 101 to verify all strict isolation, persistence, follow-up context,
grounding, insufficient-evidence, and input validation requirements:
1. Patient 100 creates a dedicated chat session.
2. Patient 101 receives a different chat session.
3. Patient 100's history is never visible to Patient 101.
4. Clearing Patient 100's chat does not affect Patient 101's history.
5. Composite FK & repository guards refuse cross-patient writes and keep all retrieval patient-scoped.
6. Supported clinical questions (admissions, diagnoses, meds, labs, procedures, ICU, timeline, missing data)
   return evidence-grounded answers with citations.
7. Unsupported clinical-note questions return insufficient_evidence responses.
8. Follow-up questions ("What about the previous admission?") retain the same patient's context
   and never bleed context across patients.
9. Invalid subject_id values return 422 / 404.
"""

from __future__ import annotations

import json
from datetime import date, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.deps import get_ollama_client
from backend.core.config import AppSettings
from backend.db.models import (
    Admission,
    Base,
    DIcdDiagnosis,
    DIcdProcedure,
    DLabItem,
    DiagnosisIcd,
    IcuStay,
    LabEvent,
    Patient,
    PatientChatMessage,
    PatientChatSession,
    Prescription,
    ProcedureIcd,
)
from backend.llm.ollama_client import OllamaClient
from backend.main import create_app


@pytest.fixture()
def chat_client():
    """Isolated synthetic SQLite database with Patient 100 and Patient 101."""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    tables = [
        tbl for name, tbl in Base.metadata.tables.items() if name != "clinical_embeddings"
    ]
    Base.metadata.create_all(engine, tables=tables)

    with Session(engine) as db:
        db.add_all(
            [
                DIcdDiagnosis(icd_code="I10", icd_version=10, long_title="Synthetic Hypertension Alpha"),
                DIcdDiagnosis(icd_code="E119", icd_version=10, long_title="Synthetic Diabetes Beta"),
                DIcdProcedure(icd_code="0016", icd_version=9, long_title="Synthetic Procedure Alpha"),
                DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"),
            ]
        )
        db.add_all(
            [
                Patient(
                    subject_id=100,
                    gender="F",
                    anchor_age=62,
                    anchor_year=2150,
                    anchor_year_group="2014 - 2016",
                    dod=None,
                ),
                Patient(
                    subject_id=101,
                    gender="M",
                    anchor_age=54,
                    anchor_year=2152,
                    anchor_year_group="2017 - 2019",
                    dod=date(2152, 8, 15),
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                # Patient 100 has TWO distinct admissions (for follow-up "previous admission" test)
                Admission(
                    hadm_id=10001,
                    subject_id=100,
                    admittime=datetime(2150, 2, 1, 9, 0),
                    dischtime=datetime(2150, 2, 5, 14, 0),
                    admission_type="EW EMER.",
                    admission_location="EMERGENCY ROOM",
                    discharge_location="HOME",
                    insurance="Medicare",
                    language="ENGLISH",
                    race="UNKNOWN",
                    hospital_expire_flag=0,
                ),
                Admission(
                    hadm_id=10002,
                    subject_id=100,
                    admittime=datetime(2150, 6, 10, 11, 0),
                    dischtime=datetime(2150, 6, 14, 16, 0),
                    admission_type="URGENT",
                    admission_location="CLINIC REFERRAL",
                    discharge_location="HOME HEALTH CARE",
                    insurance="Medicare",
                    language="ENGLISH",
                    race="UNKNOWN",
                    hospital_expire_flag=0,
                ),
                # Patient 101 has ONE completely separate admission
                Admission(
                    hadm_id=20001,
                    subject_id=101,
                    admittime=datetime(2152, 7, 1, 8, 0),
                    dischtime=datetime(2152, 7, 3, 12, 0),
                    admission_type="ELECTIVE",
                    admission_location="PHYSICIAN REFERRAL",
                    discharge_location="HOME",
                    insurance="Private",
                    language="ENGLISH",
                    race="UNKNOWN",
                    hospital_expire_flag=0,
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                DiagnosisIcd(subject_id=100, hadm_id=10002, seq_num=1, icd_code="I10", icd_version=10),
                DiagnosisIcd(subject_id=101, hadm_id=20001, seq_num=1, icd_code="E119", icd_version=10),
                Prescription(
                    prescription_id=5001,
                    subject_id=100,
                    hadm_id=10002,
                    pharmacy_id=7001,
                    starttime=datetime(2150, 6, 10, 12, 0),
                    stoptime=datetime(2150, 6, 14, 10, 0),
                    drug_type="MAIN",
                    drug="Synthetic Drug Alpha100",
                    ndc="00093005801",
                    route="PO",
                ),
                Prescription(
                    prescription_id=5002,
                    subject_id=101,
                    hadm_id=20001,
                    pharmacy_id=7002,
                    starttime=datetime(2152, 7, 1, 9, 0),
                    stoptime=datetime(2152, 7, 3, 9, 0),
                    drug_type="MAIN",
                    drug="Synthetic Drug Beta101",
                    ndc="00074011101",
                    route="PO",
                ),
                LabEvent(
                    labevent_id=9001,
                    subject_id=100,
                    hadm_id=10001,
                    specimen_id=8001,
                    itemid=50912,
                    charttime=datetime(2150, 2, 2, 7, 0),
                    value="1.0",
                    valuenum=1.0,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                ),
                LabEvent(
                    labevent_id=9002,
                    subject_id=100,
                    hadm_id=10002,
                    specimen_id=8002,
                    itemid=50912,
                    charttime=datetime(2150, 6, 11, 7, 0),
                    value="1.7",
                    valuenum=1.7,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                    flag="abnormal",
                ),
                ProcedureIcd(
                    subject_id=100,
                    hadm_id=10002,
                    seq_num=1,
                    chartdate=date(2150, 6, 11),
                    icd_code="0016",
                    icd_version=9,
                ),
                IcuStay(
                    stay_id=30001,
                    subject_id=100,
                    hadm_id=10002,
                    first_careunit="MICU",
                    last_careunit="MICU",
                    intime=datetime(2150, 6, 10, 13, 0),
                    outtime=datetime(2150, 6, 12, 13, 0),
                    los=2.0,
                ),
            ]
        )
        db.commit()

    cfg = AppSettings(
        APP_ENV="development",
        API_AUTH_ENABLED=False,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
        enable_deterministic_fallback=True,
    )
    app = create_app(settings=cfg, db_engine=engine)
    with TestClient(app) as client:
        yield client, engine
    engine.dispose()


def test_patient_sessions_and_history_strictly_isolated(chat_client) -> None:
    client, _engine = chat_client

    # 1. Patient 100 creates a chat session & sends a message
    r100_init = client.get("/api/v1/patients/100/chat/history")
    assert r100_init.status_code == 200
    sess100 = r100_init.json()["session_id"]
    assert r100_init.json()["subject_id"] == 100
    assert r100_init.json()["message_count"] == 0

    # 2. Patient 101 receives a different session
    r101_init = client.get("/api/v1/patients/101/chat/history")
    assert r101_init.status_code == 200
    sess101 = r101_init.json()["session_id"]
    assert sess101 != sess100

    # Send messages for both patients (deterministic mode for speed & determinism)
    t100 = client.post(
        "/api/v1/patients/100/chat",
        json={"message": "What medications were prescribed?", "use_llm": False},
    )
    assert t100.status_code == 200
    body100 = t100.json()
    assert body100["session_id"] == sess100
    assert body100["subject_id"] == 100
    assert "Synthetic Drug Alpha100" in body100["assistant_message"]["content"]
    assert "Synthetic Drug Beta101" not in body100["assistant_message"]["content"]
    assert all(ev["subject_id"] == 100 for ev in body100["assistant_message"]["evidence"])

    t101 = client.post(
        "/api/v1/patients/101/chat",
        json={"message": "What medications were prescribed?", "use_llm": False},
    )
    assert t101.status_code == 200
    body101 = t101.json()
    assert body101["session_id"] == sess101
    assert body101["subject_id"] == 101
    assert "Synthetic Drug Beta101" in body101["assistant_message"]["content"]
    assert "Synthetic Drug Alpha100" not in body101["assistant_message"]["content"]
    assert all(ev["subject_id"] == 101 for ev in body101["assistant_message"]["evidence"])

    # 3. Patient 100's history is not visible to Patient 101 (and vice versa)
    h100 = client.get("/api/v1/patients/100/chat/history").json()
    h101 = client.get("/api/v1/patients/101/chat/history").json()
    assert h100["message_count"] == 2
    assert h101["message_count"] == 2
    assert all(m["subject_id"] == 100 for m in h100["messages"])
    assert all(m["subject_id"] == 101 for m in h101["messages"])
    assert "Synthetic Drug Beta101" not in json.dumps(h100)
    assert "Synthetic Drug Alpha100" not in json.dumps(h101)

    # 4. Clearing Patient 100's chat does not clear Patient 101's history
    clear100 = client.delete("/api/v1/patients/100/chat/history")
    assert clear100.status_code == 200
    assert clear100.json()["cleared_messages_count"] == 2

    assert client.get("/api/v1/patients/100/chat/history").json()["message_count"] == 0
    h101_after = client.get("/api/v1/patients/101/chat/history").json()
    assert h101_after["message_count"] == 2
    assert "Synthetic Drug Beta101" in h101_after["messages"][1]["content"]


def test_composite_fk_prevents_cross_patient_message_persistence(chat_client) -> None:
    client, engine = chat_client
    sess100 = client.get("/api/v1/patients/100/chat/history").json()["session_id"]

    # Database constraint MUST reject inserting a Patient 101 message into Patient 100's session
    with Session(engine) as db:
        bad_msg = PatientChatMessage(
            session_id=sess100,
            subject_id=101,
            role="user",
            content="Illegal cross-patient write attempt",
        )
        db.add(bad_msg)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_supported_questions_and_missing_data_and_unsupported_guard(chat_client) -> None:
    client, _engine = chat_client

    supported_prompts = [
        "What is this patient's medical history?",
        "How many admissions has this patient had?",
        "What are the patient's latest diagnoses?",
        "What medications were prescribed?",
        "What are the most recent laboratory results?",
        "How have the patient's lab values changed over time?",
        "What procedures has the patient undergone?",
        "Has the patient had any ICU stays?",
        "Summarize the patient's clinical timeline.",
        "What information is missing from this patient's records?",
    ]
    for prompt in supported_prompts:
        resp = client.post(
            "/api/v1/patients/100/chat",
            json={"message": prompt, "use_llm": False},
        )
        assert resp.status_code == 200, f"Prompt failed: {prompt}"
        assistant = resp.json()["assistant_message"]
        assert assistant["answer_status"] in ("supported", "partially_supported"), f"Unexpected status for: {prompt}"
        assert len(assistant["evidence"]) > 0, f"Missing evidence for: {prompt}"
        assert len(assistant["cited_references"]) > 0, f"Missing citations for: {prompt}"
        assert all(ev["subject_id"] == 100 for ev in assistant["evidence"])

    # Unsupported clinical note question -> insufficient_evidence
    unsupported = client.post(
        "/api/v1/patients/100/chat",
        json={"message": "What did the discharge summary and radiology report say?", "use_llm": False},
    )
    assert unsupported.status_code == 200
    u_msg = unsupported.json()["assistant_message"]
    assert u_msg["answer_status"] == "insufficient_evidence"
    assert u_msg["generation_mode"] == "insufficient_evidence_guard"
    assert u_msg["evidence"] == []


def test_followup_context_retained_within_patient_and_grounded_with_llm(chat_client) -> None:
    client, _engine = chat_client
    captured_prompts: list[str] = []

    def mock_ollama_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_msg = body["messages"][1]["content"]
        captured_prompts.append(user_msg)
        payload = {
            "answer_status": "supported",
            "answer": "Patient 100 had an earlier admission hadm_id 10001 (2150-02-01) and a later admission hadm_id 10002 (2150-06-10).",
            "direct_database_facts": ["Admission hadm_id=10001 on 2150-02-01 [admissions:10001]"],
            "derived_observations": ["Two hospital admissions recorded in chronological order."],
            "missing_or_unavailable_information": ["No note/ module available in MIMIC-IV Demo 2.2."],
            "cited_references": ["admissions:10001", "admissions:10002"],
        }
        return httpx.Response(200, json={"message": {"content": json.dumps(payload)}})

    cfg = AppSettings(
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
    )
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=cfg,
        http_client=httpx.Client(transport=httpx.MockTransport(mock_ollama_handler)),
    )
    try:
        # Turn 1: ask about admissions
        r1 = client.post(
            "/api/v1/patients/100/chat",
            json={"message": "How many admissions has this patient had?", "use_llm": True},
        )
        assert r1.status_code == 200
        assert r1.json()["assistant_message"]["generation_mode"] == "ollama_local"

        # Turn 2: ambiguous follow-up referencing prior turn ("Tell me more about that previous one")
        r2 = client.post(
            "/api/v1/patients/100/chat",
            json={"message": "What about the previous one?", "use_llm": True},
        )
        assert r2.status_code == 200
        m2 = r2.json()["assistant_message"]
        assert "admissions" in m2["routed_domains"]
        assert m2["answer_status"] == "supported"
        assert "admissions:10001" in m2["cited_references"]
        # Verify same-patient conversation context was forwarded to local Ollama
        assert len(captured_prompts) == 2
        assert "Recent conversation turns for this SAME patient" in captured_prompts[1]
        assert "How many admissions has this patient had?" in captured_prompts[1]
        # Verify Patient 101 does NOT inherit Patient 100's context
        r101 = client.post(
            "/api/v1/patients/101/chat",
            json={"message": "What about the previous one?", "use_llm": True},
        )
        assert r101.status_code == 200
        assert r101.json()["assistant_message"]["answer_status"] == "insufficient_evidence"
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


def test_invalid_subject_ids_and_validation(chat_client) -> None:
    client, _engine = chat_client

    # Nonexistent patient -> 404 across GET / POST / DELETE
    assert client.get("/api/v1/patients/999999/chat/history").status_code == 404
    assert (
        client.post("/api/v1/patients/999999/chat", json={"message": "What admissions?"}).status_code
        == 404
    )
    assert client.delete("/api/v1/patients/999999/chat/history").status_code == 404

    # Invalid subject_id (0, negative, non-numeric) -> 422
    assert client.get("/api/v1/patients/0/chat/history").status_code == 422
    assert client.get("/api/v1/patients/-5/chat/history").status_code == 422
    assert client.get("/api/v1/patients/not-an-id/chat/history").status_code == 422

    # Too-short message -> 422
    assert client.post("/api/v1/patients/100/chat", json={"message": "hi"}).status_code == 422
