"""Comprehensive Pytest suite for CLARA Phase 3B Clinical Intelligence Layer.

Uses deterministic synthetic in-memory SQLite fixtures (zero real patient records)
for fast, repeatable edge-case testing across:
1. Handoff summary generation (LLM + deterministic fallback)
2. Empty patient history
3. Missing clinical domains
4. Lab trend ordering, duplicate timestamps, recent labs, date ranges, and pagination
5. Missing units, missing reference ranges, NULL valuenum, and mixed units
6. Strict cross-patient isolation across handoff, lab trends, and Q&A
7. Clinician Q&A domain routing & evidence retrieval
8. Unsupported questions (notes/radiology/allergies/empty domain) -> insufficient_evidence
9. Invalid LLM JSON/schema output handling
10. Ollama timeout & unavailable scenarios
11. Deterministic fallback preservation
12. Evidence-reference validation (strips hallucinated refs)
13. SQL parameterization & injection resistance
14. API input validation (422 / 404)
"""

from __future__ import annotations

import json
from datetime import date, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.deps import get_ollama_client
from backend.core.config import AppSettings
from backend.db.models import (
    Admission,
    Base,
    DIcdDiagnosis,
    DIcdProcedure,
    DItem,
    DLabItem,
    DiagnosisIcd,
    IcuStay,
    LabEvent,
    Patient,
    Prescription,
    ProcedureIcd,
    Service,
    Transfer,
)
from backend.llm.ollama_client import OllamaClient
from backend.main import create_app


@pytest.fixture()
def synthetic_client():
    """Create an isolated in-memory synthetic clinical database with 3 controlled patients:
    - Patient 1001: Rich longitudinal record (admissions, ICD dx, leading-zero meds, labs with
      trend/duplicates/missing ref ranges/missing units/mixed units, procedure, ICU stay, services).
    - Patient 1002: Distinct patient for strict cross-patient isolation testing (partial domains).
    - Patient 1003: Empty-history patient (demographics only, 0 clinical events).
    """
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    clinical_tables = [
        tbl for name, tbl in Base.metadata.tables.items() if name != "clinical_embeddings"
    ]
    Base.metadata.create_all(engine, tables=clinical_tables)

    with Session(engine) as db:
        # Dictionaries
        db.add_all(
            [
                DIcdDiagnosis(icd_code="042", icd_version=9, long_title="Synthetic Condition Alpha"),
                DIcdDiagnosis(icd_code="E119", icd_version=10, long_title="Synthetic Condition Beta"),
                DIcdProcedure(icd_code="0016", icd_version=9, long_title="Synthetic Procedure One"),
                DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"),
                DLabItem(itemid=51222, label="Hemoglobin", fluid="Blood", category="Hematology"),
                DLabItem(itemid=50800, label="Qualitative Assay", fluid="Urine", category="Chemistry"),
                DLabItem(itemid=59999, label="Unused Lab Item", fluid="Blood", category="Chemistry"),
                DItem(
                    itemid=220045,
                    label="Heart Rate",
                    abbreviation="HR",
                    linksto="chartevents",
                    category="Routine Vital Signs",
                    unitname="bpm",
                    param_type="Numeric",
                ),
            ]
        )

        # Patients
        db.add_all(
            [
                Patient(subject_id=1001, gender="F", anchor_age=64, anchor_year=2150, anchor_year_group="2014 - 2016", dod=None),
                Patient(subject_id=1002, gender="M", anchor_age=52, anchor_year=2152, anchor_year_group="2017 - 2019", dod=None),
                Patient(subject_id=1003, gender="F", anchor_age=31, anchor_year=2155, anchor_year_group="2017 - 2019", dod=None),
            ]
        )

        # Admissions
        db.add_all(
            [
                Admission(
                    hadm_id=2001,
                    subject_id=1001,
                    admittime=datetime(2150, 3, 1, 8, 0),
                    dischtime=datetime(2150, 3, 6, 14, 0),
                    deathtime=None,
                    admission_type="EW EMER.",
                    admission_location="EMERGENCY ROOM",
                    discharge_location="HOME",
                    insurance="Medicare",
                    language="ENGLISH",
                    marital_status="MARRIED",
                    race="OTHER",
                    hospital_expire_flag=0,
                    is_edouttime_before_edregtime=False,
                ),
                Admission(
                    hadm_id=2002,
                    subject_id=1002,
                    admittime=datetime(2152, 5, 10, 9, 0),
                    dischtime=datetime(2152, 5, 12, 11, 0),
                    deathtime=None,
                    admission_type="ELECTIVE",
                    admission_location="CLINIC",
                    discharge_location="HOME",
                    insurance="Other",
                    language="ENGLISH",
                    marital_status=None,
                    race="OTHER",
                    hospital_expire_flag=0,
                    is_edouttime_before_edregtime=False,
                ),
            ]
        )

        # Diagnoses
        db.add_all(
            [
                DiagnosisIcd(subject_id=1001, hadm_id=2001, seq_num=1, icd_code="042", icd_version=9),
                DiagnosisIcd(subject_id=1002, hadm_id=2002, seq_num=1, icd_code="E119", icd_version=10),
            ]
        )

        # Prescriptions (leading-zero NDC & GSN)
        db.add_all(
            [
                Prescription(
                    prescription_id=1,
                    subject_id=1001,
                    hadm_id=2001,
                    pharmacy_id=3001,
                    starttime=datetime(2150, 3, 1, 10, 0),
                    stoptime=datetime(2150, 3, 5, 10, 0),
                    drug_type="MAIN",
                    drug="SyntheticDrugAlpha",
                    gsn="001234",
                    ndc="00009001301",
                    dose_val_rx="10",
                    dose_unit_rx="mg",
                    route="PO",
                    is_stoptime_before_starttime=False,
                ),
                Prescription(
                    prescription_id=2,
                    subject_id=1002,
                    hadm_id=2002,
                    pharmacy_id=3002,
                    starttime=datetime(2152, 5, 10, 12, 0),
                    stoptime=datetime(2152, 5, 11, 12, 0),
                    drug_type="MAIN",
                    drug="SecretPatientTwoMed",
                    gsn="009999",
                    ndc="00001000202",
                    dose_val_rx="5",
                    dose_unit_rx="mg",
                    route="IV",
                    is_stoptime_before_starttime=False,
                ),
            ]
        )

        # Labs for Patient 1001:
        # - itemid 50912 (Creatinine): 3 chronological points incl. duplicate timestamp + rising trend + outpatient NULL hadm_id
        # - itemid 51222 (Hemoglobin): mixed units -> delta should NOT be computed!
        # - itemid 50800 (Qualitative): NULL valuenum, NULL valueuom, NULL ref_ranges
        db.add_all(
            [
                LabEvent(
                    labevent_id=9001,
                    subject_id=1001,
                    hadm_id=None,  # Outpatient lab preserved
                    specimen_id=1,
                    itemid=50912,
                    charttime=datetime(2150, 2, 20, 9, 0),
                    value="1.0",
                    valuenum=1.0,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                    flag=None,
                ),
                LabEvent(
                    labevent_id=9002,
                    subject_id=1001,
                    hadm_id=2001,
                    specimen_id=2,
                    itemid=50912,
                    charttime=datetime(2150, 3, 2, 7, 0),
                    value="1.8",
                    valuenum=1.8,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                    flag="abnormal",
                ),
                LabEvent(
                    labevent_id=9003,
                    subject_id=1001,
                    hadm_id=2001,
                    specimen_id=3,
                    itemid=50912,
                    charttime=datetime(2150, 3, 2, 7, 0),  # Exact duplicate charttime
                    value="2.1",
                    valuenum=2.1,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                    flag="abnormal",
                ),
                # Mixed units on itemid 51222
                LabEvent(
                    labevent_id=9004,
                    subject_id=1001,
                    hadm_id=2001,
                    specimen_id=4,
                    itemid=51222,
                    charttime=datetime(2150, 3, 1, 9, 0),
                    value="11.0",
                    valuenum=11.0,
                    valueuom="g/dL",
                    ref_range_lower=None,
                    ref_range_upper=None,
                    flag=None,
                ),
                LabEvent(
                    labevent_id=9005,
                    subject_id=1001,
                    hadm_id=2001,
                    specimen_id=5,
                    itemid=51222,
                    charttime=datetime(2150, 3, 3, 9, 0),
                    value="105",
                    valuenum=105.0,
                    valueuom="g/L",
                    ref_range_lower=None,
                    ref_range_upper=None,
                    flag=None,
                ),
                # Missing numeric + missing unit + missing ref range on itemid 50800
                LabEvent(
                    labevent_id=9006,
                    subject_id=1001,
                    hadm_id=2001,
                    specimen_id=6,
                    itemid=50800,
                    charttime=datetime(2150, 3, 2, 12, 0),
                    value="NEG",
                    valuenum=None,
                    valueuom=None,
                    ref_range_lower=None,
                    ref_range_upper=None,
                    flag=None,
                ),
                # Patient 1002 lab (must NEVER leak to Patient 1001)
                LabEvent(
                    labevent_id=9099,
                    subject_id=1002,
                    hadm_id=2002,
                    specimen_id=99,
                    itemid=50912,
                    charttime=datetime(2152, 5, 10, 10, 0),
                    value="4.5",
                    valuenum=4.5,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                    flag="abnormal",
                ),
            ]
        )

        # Procedure, ICU stay, Transfer, Service for Patient 1001 only (Patient 1002 lacks ICU/procedures/services)
        db.add_all(
            [
                ProcedureIcd(
                    subject_id=1001,
                    hadm_id=2001,
                    seq_num=1,
                    chartdate=date(2150, 3, 2),
                    icd_code="0016",
                    icd_version=9,
                ),
                IcuStay(
                    stay_id=4001,
                    subject_id=1001,
                    hadm_id=2001,
                    first_careunit="MICU",
                    last_careunit="MICU",
                    intime=datetime(2150, 3, 1, 12, 0),
                    outtime=datetime(2150, 3, 3, 12, 0),
                    los=2.0,
                ),
                Transfer(
                    transfer_id=5001,
                    subject_id=1001,
                    hadm_id=2001,
                    eventtype="admit",
                    careunit="MICU",
                    intime=datetime(2150, 3, 1, 12, 0),
                    outtime=datetime(2150, 3, 3, 12, 0),
                ),
                Service(
                    subject_id=1001,
                    hadm_id=2001,
                    transfertime=datetime(2150, 3, 1, 8, 5),
                    prev_service=None,
                    curr_service="MED",
                ),
            ]
        )
        db.commit()

    settings = AppSettings(
        api_auth_enabled=False,
        allow_external_llm=False,
        enable_deterministic_fallback=True,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
    )
    app = create_app(settings=settings, db_engine=engine)
    with TestClient(app) as client:
        yield client, engine, settings
    engine.dispose()


# ==============================================================================
# 1. Handoff Summary Tests (LLM, Fallback, Empty Patient, Missing Domains, Refs)
# ==============================================================================


def test_handoff_summary_llm_validates_and_strips_hallucinated_refs(synthetic_client) -> None:
    client, _engine, settings = synthetic_client
    mock_handoff = {
        "patient_overview": "Patient 1001 had 1 historical admission and 1 MICU stay.",
        "admission_history": ["hadm_id=2001 (EW EMER.) 2150-03-01 to 2150-03-06"],
        "diagnoses_and_codes": ["ICD-9 042: Synthetic Condition Alpha"],
        "medication_history": ["Historical prescription: SyntheticDrugAlpha 10 mg PO"],
        "laboratory_history_and_changes": ["Creatinine rose from 1.0 to 2.1 mg/dL"],
        "procedures": ["Synthetic Procedure One (0016)"],
        "icu_stays": ["MICU stay_id=4001 (2.00 days)"],
        "transfers_and_services": ["Service Initial -> MED"],
        "missing_or_unavailable_information": ["No note/ module in MIMIC-IV Demo 2.2."],
        "derived_observations": ["Creatinine increased by +1.1 mg/dL."],
        "cited_references": ["patients:1001", "admissions:2001", "fabricated_table:777"],
    }
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(mock_handoff)}})
    )
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=transport)
    )
    try:
        resp = client.get("/api/v1/patients/1001/handoff-summary")
        assert resp.status_code == 200
        body = resp.json()
        assert body["generation_mode"] == "ollama_local"
        assert body["model_used"] == "llama3.2:latest"
        assert body["notes_module_available"] is False
        assert "currently taking" in body["historical_medication_disclaimer"].lower()
        assert "mimic" not in body["historical_medication_disclaimer"].lower()
        assert "patients:1001" in body["summary"]["cited_references"]
        assert "admissions:2001" in body["summary"]["cited_references"]
        assert "fabricated_table:777" not in body["summary"]["cited_references"]
        assert body["summary"]["missing_or_unavailable_information"] == []
        assert all(ev["subject_id"] == 1001 for ev in body["evidence"])
        assert all(ev["evidence_kind"] == "database_fact" for ev in body["evidence"])
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


def test_handoff_summary_empty_patient_history_and_missing_domains(synthetic_client) -> None:
    client, _engine, _settings = synthetic_client

    # Patient 1003 has demographics ONLY (empty clinical history) -> must NOT fabricate events
    empty_resp = client.get("/api/v1/patients/1003/handoff-summary")
    assert empty_resp.status_code == 200
    body = empty_resp.json()
    assert body["generation_mode"] == "deterministic_fallback"
    assert body["summary"]["admission_history"] == []
    assert body["summary"]["diagnoses_and_codes"] == []
    assert body["summary"]["medication_history"] == []
    assert body["summary"]["icu_stays"] == []
    # Empty sections are cleanly omitted rather than emitting unavailable-data boilerplate
    assert body["summary"]["missing_or_unavailable_information"] == []

    # Patient 1002 has admissions/diagnoses/meds/labs, but is missing ICU stays, procedures, services
    partial_resp = client.get("/api/v1/patients/1002/handoff-summary", params={"use_llm": "false"})
    assert partial_resp.status_code == 200
    p_body = partial_resp.json()
    assert p_body["summary"]["icu_stays"] == []
    assert p_body["summary"]["procedures"] == []
    assert p_body["summary"]["missing_or_unavailable_information"] == []


def test_handoff_summary_ollama_timeout_and_invalid_json_fallback(synthetic_client) -> None:
    client, _engine, settings = synthetic_client

    # Timeout fallback
    def raise_timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=httpx.MockTransport(raise_timeout))
    )
    try:
        r_to = client.get("/api/v1/patients/1001/handoff-summary")
        assert r_to.status_code == 200
        assert r_to.json()["generation_mode"] == "deterministic_fallback"
        assert "timed out" in r_to.json()["fallback_reason"].lower()
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)

    # Invalid LLM schema fallback
    bad_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": '{"bad_field": true}'}})
    )
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=bad_transport)
    )
    try:
        r_bad = client.get("/api/v1/patients/1001/handoff-summary")
        assert r_bad.status_code == 200
        assert r_bad.json()["generation_mode"] == "deterministic_fallback"
        assert "validation" in r_bad.json()["fallback_reason"].lower()
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


# ==============================================================================
# 2. Laboratory Trend Analysis Tests
# ==============================================================================


def test_lab_trend_ordering_duplicates_delta_and_date_range(synthetic_client) -> None:
    client, _engine, _settings = synthetic_client

    # Full chronological trend for Creatinine (itemid 50912) on Patient 1001
    resp = client.get("/api/v1/patients/1001/labs/trends/50912")
    assert resp.status_code == 200
    body = resp.json()
    assert body["subject_id"] == 1001
    assert body["itemid"] == 50912
    assert body["total_measurements"] == 3
    assert body["numeric_measurements"] == 3
    assert body["missing_numeric_count"] == 0
    assert body["duplicate_timestamp_count"] == 2
    assert body["source_abnormal_count"] == 2
    assert body["unit_consistency"] == "consistent"
    assert body["earliest_valuenum"] == 1.0
    assert body["latest_valuenum"] == 2.1
    assert body["derived_absolute_delta"] == 1.1
    assert body["derived_trend_direction"] == "increased"

    pts = body["points"]
    assert [p["labevent_id"] for p in pts] == [9001, 9002, 9003]
    assert pts[0]["hadm_id"] is None  # Outpatient NULL hadm_id preserved
    assert pts[0]["derived_range_status"] == "within_source_ref_range"
    assert pts[1]["source_abnormal_flag"] == "abnormal"
    assert pts[1]["derived_range_status"] == "above_source_ref_range"
    assert pts[1]["has_duplicate_charttime"] is True
    assert pts[2]["has_duplicate_charttime"] is True

    # Date-range filtering & pagination
    ranged = client.get(
        "/api/v1/patients/1001/labs/history",
        params={"start_time": "2150-03-01T00:00:00", "end_time": "2150-03-02T23:59:59", "limit": 2, "offset": 0},
    )
    assert ranged.status_code == 200
    assert ranged.json()["pagination"]["limit"] == 2
    assert all(item["subject_id"] == 1001 for item in ranged.json()["items"])

    # Recent labs (one latest per distinct itemid: 50912, 51222, 50800 -> 3 items)
    recent = client.get("/api/v1/patients/1001/labs/recent")
    assert recent.status_code == 200
    recent_items = recent.json()["items"]
    assert len(recent_items) == 3
    latest_creat = next(x for x in recent_items if x["itemid"] == 50912)
    assert latest_creat["labevent_id"] == 9003
    assert latest_creat["valuenum"] == 2.1


def test_lab_trend_missing_units_missing_ref_ranges_and_mixed_units(synthetic_client) -> None:
    client, _engine, _settings = synthetic_client

    # Mixed units (g/dL + g/L) & missing ref ranges on itemid 51222
    mixed = client.get("/api/v1/patients/1001/labs/trends/51222")
    assert mixed.status_code == 200
    mb = mixed.json()
    assert mb["unit_consistency"] == "mixed_units"
    assert mb["derived_absolute_delta"] is None
    assert mb["derived_trend_direction"] == "not_computed_insufficient_or_mixed_units"
    assert all(
        p["derived_range_status"] == "unavailable_missing_ref_range_or_numeric"
        for p in mb["points"]
    )

    # Missing numeric + missing units + missing ref ranges on itemid 50800
    qual = client.get("/api/v1/patients/1001/labs/trends/50800")
    assert qual.status_code == 200
    qb = qual.json()
    assert qb["missing_numeric_count"] == 1
    assert qb["unit_consistency"] == "missing_units"
    assert qb["points"][0]["is_missing_numeric"] is True
    assert qb["points"][0]["valuenum"] is None
    assert qb["points"][0]["derived_range_status"] == "unavailable_missing_ref_range_or_numeric"

    # Unknown itemid -> 404; invalid date range -> 422
    assert client.get("/api/v1/patients/1001/labs/trends/999999").status_code == 404
    bad_range = client.get(
        "/api/v1/patients/1001/labs/history",
        params={"start_time": "2150-05-01T00:00:00", "end_time": "2150-01-01T00:00:00"},
    )
    assert bad_range.status_code == 422


# ==============================================================================
# 3. Clinician Q&A, Patient Isolation, Unsupported Questions & SQL Injection
# ==============================================================================


def test_qa_evidence_retrieval_llm_grounding_and_fallback(synthetic_client) -> None:
    client, _engine, settings = synthetic_client

    # Mocked Ollama grounded answer with hallucinated ref filtered out
    mock_qa = {
        "answer": "Patient 1001 had 1 recorded admission (hadm_id=2001) and 1 MICU stay.",
        "answer_status": "supported",
        "direct_database_facts": ["Admission hadm_id=2001 from 2150-03-01 to 2150-03-06."],
        "derived_observations": [],
        "missing_or_unavailable_information": ["No discharge summary notes available."],
        "cited_references": ["admissions:2001", "icustays:4001", "fake:999"],
    }
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(mock_qa)}})
    )
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=ok_transport)
    )
    try:
        resp = client.post(
            "/api/v1/patients/1001/ask",
            json={"question": "What were this patient's previous hospital admissions and ICU stays?"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["generation_mode"] == "ollama_local"
        assert body["answer_status"] == "supported"
        assert "admissions" in body["routed_domains"]
        assert "icu_stays" in body["routed_domains"]
        assert "admissions:2001" in body["cited_references"]
        assert "fake:999" not in body["cited_references"]
        assert all(ev["subject_id"] == 1001 for ev in body["evidence"])
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)

    # Ollama unavailable -> deterministic fallback preserves facts & evidence
    def raise_down(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=httpx.MockTransport(raise_down))
    )
    try:
        fb = client.post(
            "/api/v1/patients/1001/ask",
            json={"question": "What medications appear in the prescription history?"},
        )
        assert fb.status_code == 200
        fb_body = fb.json()
        assert fb_body["generation_mode"] == "deterministic_fallback"
        assert "SyntheticDrugAlpha" in fb_body["answer"]
        assert "SecretPatientTwoMed" not in fb_body["answer"]
        assert any("currently taking" in m.lower() for m in fb_body["missing_or_unavailable_information"])
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


def test_qa_unsupported_questions_and_empty_domain_return_insufficient_evidence(synthetic_client) -> None:
    client, _engine, _settings = synthetic_client

    # Asking for discharge summary / radiology report (absent note/ module)
    note_q = client.post(
        "/api/v1/patients/1001/ask",
        json={"question": "What did the radiology report and discharge summary say?"},
    )
    assert note_q.status_code == 200
    nb = note_q.json()
    assert nb["answer_status"] == "insufficient_evidence"
    assert nb["generation_mode"] == "insufficient_evidence_guard"
    assert nb["cited_references"] == []
    assert nb["evidence"] == []

    # Asking about ICU stays for Patient 1002 (who has 0 ICU stays)
    empty_icu = client.post(
        "/api/v1/patients/1002/ask",
        json={"question": "Were there any ICU stays for this patient?"},
    )
    assert empty_icu.status_code == 200
    assert empty_icu.json()["answer_status"] == "insufficient_evidence"
    assert empty_icu.json()["cited_references"] == []

    # Asking an off-topic / non-clinical question
    off_topic = client.post(
        "/api/v1/patients/1001/ask",
        json={"question": "What is the weather forecast tomorrow?"},
    )
    assert off_topic.status_code == 200
    assert off_topic.json()["answer_status"] == "insufficient_evidence"


def test_patient_isolation_sql_parameterization_and_input_validation(synthetic_client) -> None:
    client, engine, _settings = synthetic_client

    # Patient 1001 lab trend must never contain Patient 1002's labevent 9099 (4.5 mg/dL)
    t1 = client.get("/api/v1/patients/1001/labs/trends/50912").json()
    assert all(p["subject_id"] == 1001 for p in t1["points"])
    assert all(p["labevent_id"] != 9099 for p in t1["points"])

    # SQL injection attempt in Q&A question must remain strictly parameterized
    inj = client.post(
        "/api/v1/patients/1001/ask",
        json={
            "question": "Which admissions occurred? '; DROP TABLE patients; SELECT * FROM prescriptions WHERE subject_id=1002; --",
            "use_llm": False,
        },
    )
    assert inj.status_code == 200
    ib = inj.json()
    assert all(ev["subject_id"] == 1001 for ev in ib["evidence"])
    assert "SecretPatientTwoMed" not in json.dumps(ib)

    # Confirm `patients` table still has all 3 synthetic patients untouched
    with Session(engine) as db:
        count = len(db.execute(select(Patient)).scalars().all())
        assert count == 3

    # Input validation: blank/too-short question -> 422, >500-char question -> 422, nonexistent patient -> 404
    assert client.post("/api/v1/patients/1001/ask", json={"question": "  "}).status_code == 422
    assert client.post("/api/v1/patients/1001/ask", json={"question": "a" * 501}).status_code == 422
    assert client.post("/api/v1/patients/999999/ask", json={"question": "What were the admissions?"}).status_code == 404
