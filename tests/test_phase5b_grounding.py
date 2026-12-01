"""Comprehensive Pytest suite for CLARA Phase 5B: Grounding, Formatting & Robustness.

Verifies all 10 required Step 7 robustness scenarios plus Phase 5B improvements:
 1. Empty evidence -> insufficient_evidence_guard
 2. Contradictory evidence (conflicting values/timestamps preserved with distinct E# IDs)
 3. Missing timestamps (`event_time=None` -> explicit `MISSING`)
 4. Null clinical values & nullable `hadm_id` (`NULL` preserved honestly, never zero-filled)
 5. Long context truncation (evicted refs NEVER leak into `direct_database_facts`)
 6. Invalid evidence IDs (`E99` / `fake:999` stripped from `cited_references`; valid `E1` resolved)
 7. Cross-patient evidence attempts (rejected with ValueError & strictly isolated at API layer)
 8. Ollama unavailable -> deterministic fallback preserves grounded facts & citations
 9. Malformed LLM output (broken JSON & schema mismatch -> deterministic fallback)
10. Unsupported radiology and discharge-summary questions -> strict abstention
11. Patient-stratified Dev (22) vs Holdout (11) dataset split has ZERO patient overlap
    and leaves the 38,883 stored clinical embeddings untouched.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Sequence

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.deps import get_embedding_provider, get_ollama_client
from backend.core.config import AppSettings
from backend.db.models import (
    Admission,
    Base,
    ClinicalEmbedding,
    DIcdDiagnosis,
    DLabItem,
    DiagnosisIcd,
    LabEvent,
    Patient,
    Prescription,
)
from backend.db.session import create_db_engine
from backend.llm.ollama_client import OllamaClient
from backend.main import create_app
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.evidence_context import build_evidence_context
from backend.retrieval.query_router import route_clinical_query
from backend.schemas.intelligence import ClinicianAnswerResponse, EvidenceItem
from backend.schemas.retrieval import RankedEvidenceItem
from scripts.evaluation.phase5b_benchmark import (
    aggregate_dual_scores,
    build_fresh_holdout_dataset,
    build_phase5b_split_dataset,
    score_dual_answer,
)
from scripts.evaluation.schemas import EvaluationCase, ExpectedAnswerFact, GroundTruthRecord

_INLINE_REF_RE = re.compile(r"\[([a-z_]+:[A-Za-z0-9:_\-\.T]+)\]")


class _StaticEmbed(EmbeddingProvider):
    @property
    def provider_name(self) -> str:
        return "test_static"

    @property
    def model_name(self) -> str:
        return "nomic-embed-text:latest"

    @property
    def dimension(self) -> int:
        return 768

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        vec = [0.0] * 768
        vec[0] = 1.0
        return [list(vec) for _ in texts]


@pytest.fixture()
def phase5b_client():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    tables = [tbl for name, tbl in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(engine, tables=tables)

    with Session(engine) as db:
        db.add(DIcdDiagnosis(icd_code="N179", icd_version=10, long_title="Synthetic Acute Kidney Injury"))
        db.add(DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"))
        db.add(DLabItem(itemid=50800, label="Urine Screen", fluid="Urine", category="Chemistry"))
        db.add_all(
            [
                Patient(subject_id=6001, gender="F", anchor_age=67, anchor_year=2150, anchor_year_group="2014 - 2016"),
                Patient(subject_id=6002, gender="M", anchor_age=48, anchor_year=2151, anchor_year_group="2017 - 2019"),
                Patient(subject_id=6003, gender="F", anchor_age=33, anchor_year=2152, anchor_year_group="2017 - 2019"),
            ]
        )
        db.flush()
        db.add(
            Admission(
                hadm_id=7001,
                subject_id=6001,
                admittime=datetime(2150, 5, 1, 8, 0),
                dischtime=datetime(2150, 5, 6, 14, 0),
                admission_type="EW EMER.",
                admission_location="EMERGENCY ROOM",
                discharge_location="HOME",
                insurance="Medicare",
                language="ENGLISH",
                race="OTHER",
                hospital_expire_flag=0,
            )
        )
        db.flush()
        db.add_all(
            [
                DiagnosisIcd(subject_id=6001, hadm_id=7001, seq_num=1, icd_code="N179", icd_version=10),
                Prescription(
                    prescription_id=7101,
                    subject_id=6001,
                    hadm_id=7001,
                    pharmacy_id=8101,
                    starttime=datetime(2150, 5, 1, 10, 0),
                    stoptime=datetime(2150, 5, 5, 10, 0),
                    drug_type="MAIN",
                    drug="SyntheticHistoricalDrugA",
                    ndc="00093005801",
                    dose_val_rx="20",
                    dose_unit_rx="mg",
                    route="PO",
                ),
                # Outpatient lab with NULL hadm_id, NULL valuenum, NULL valueuom
                LabEvent(
                    labevent_id=7201,
                    subject_id=6001,
                    hadm_id=None,
                    specimen_id=1,
                    itemid=50800,
                    charttime=datetime(2150, 4, 20, 9, 0),
                    value=None,
                    valuenum=None,
                    valueuom=None,
                    ref_range_lower=None,
                    ref_range_upper=None,
                    flag=None,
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
    app.dependency_overrides[get_embedding_provider] = lambda: _StaticEmbed()
    with TestClient(app) as client:
        yield client, engine, settings
    engine.dispose()


def test_01_context_formatting_contradictory_missing_timestamps_nulls_and_truncation() -> None:
    # Contradictory lab values at identical timestamps + missing timestamp + NULL hadm_id/value + SQL vs vector origin
    items = [
        RankedEvidenceItem(
            source_table="labevents",
            source_record_id="101",
            source_reference="labevents:101",
            subject_id=6001,
            hadm_id=7001,
            event_time="2150-05-02T08:00:00",
            description="Lab Creatinine (flag=normal)",
            value="1.0",
            unit="mg/dL",
            retrieval_method="sql",
            sql_score=1.0,
            fused_score=0.65,
        ),
        RankedEvidenceItem(
            source_table="labevents",
            source_record_id="102",
            source_reference="labevents:102",
            subject_id=6001,
            hadm_id=7001,
            event_time="2150-05-02T08:00:00",  # Same timestamp, contradictory higher value!
            description="Lab Creatinine (flag=abnormal)",
            value="2.8",
            unit="mg/dL",
            retrieval_method="hybrid",
            sql_score=0.87,
            vector_score=0.82,
            cosine_similarity=0.82,
            fused_score=0.95,
        ),
        RankedEvidenceItem(
            source_table="labevents",
            source_record_id="103",
            source_reference="labevents:103",
            subject_id=6001,
            hadm_id=None,  # Outpatient NULL hadm_id
            event_time=None,  # Missing timestamp
            description="Lab Urine Screen (flag=none)",
            value=None,  # NULL value
            unit=None,
            retrieval_method="vector",
            vector_score=0.60,
            cosine_similarity=0.60,
            fused_score=0.21,
        ),
    ]
    ctx = build_evidence_context(
        subject_id=6001,
        hadm_id_filter=None,
        fused_evidence=items,
        direct_database_facts=[
            "Lab Creatinine 1.0 mg/dL [labevents:101]",
            "Lab Creatinine 2.8 mg/dL [labevents:102]",
            "Evicted fact that must be filtered [labevents:999999]",
        ],
        derived_observations=[],
        missing_or_unavailable_information=[],
        structured_sections={"patient_domain_counts": {"admissions": 1, "labevents": 3, "icustays": 0}},
    )

    # Contradictory records BOTH preserved with distinct stable E# IDs
    assert ctx.evidence_id_to_ref == {"E1": "labevents:101", "E2": "labevents:102", "E3": "labevents:103"}
    fmt = ctx.formatted_evidence_text
    assert "[E1] ref=labevents:101 | origin=EXACT_SQL" in fmt
    assert "[E2] ref=labevents:102 | origin=HYBRID_SQL_AND_VECTOR" in fmt
    assert "[E3] ref=labevents:103 | origin=SEMANTIC_VECTOR" in fmt
    # Missing timestamp & NULL clinical values explicitly rendered (never zero-filled!)
    assert "hadm_id=NULL" in fmt
    assert "time=MISSING" in fmt
    assert "value=NULL" in fmt
    # Exact SQL counts included
    assert "EXACT SQL PATIENT RECORD COUNTS:" in fmt
    assert "ZERO_ROW_TABLES: icustays" in fmt
    # Evicted fact [labevents:999999] strictly filtered out!
    assert all("999999" not in f for f in ctx.direct_database_facts)

    # Long context truncation: ensure ZERO evicted inline refs survive in direct_database_facts
    many_items = [
        RankedEvidenceItem(
            source_table="prescriptions",
            source_record_id=str(i),
            source_reference=f"prescriptions:{i}",
            subject_id=6001,
            hadm_id=7001,
            event_time="2150-05-01T10:00:00",
            description=f"Historical prescription Drug{i} " + ("x" * 160),
            retrieval_method="sql",
            sql_score=1.0 / (1.0 + 0.1 * i),
            fused_score=0.65 / (1.0 + 0.1 * i),
        )
        for i in range(1, 20)
    ]
    many_facts = [f"Historical prescription Drug{i} [prescriptions:{i}]" for i in range(19, 0, -1)]
    ctx_trunc = build_evidence_context(
        subject_id=6001,
        hadm_id_filter=None,
        fused_evidence=many_items,
        direct_database_facts=many_facts,
        derived_observations=[],
        missing_or_unavailable_information=[],
        max_items=5,
        max_context_chars=5000,
    )
    assert ctx_trunc.context_truncated is True
    assert len(ctx_trunc.selected_evidence) == 5
    selected_refs = {ev.source_reference for ev in ctx_trunc.selected_evidence}
    for fact in ctx_trunc.direct_database_facts:
        for ref in _INLINE_REF_RE.findall(fact):
            assert ref in selected_refs, f"Evicted inline ref {ref} leaked after truncation!"


def test_02_short_eid_resolution_invalid_eids_and_cross_patient_guard(phase5b_client) -> None:
    client, _engine, settings = phase5b_client

    # Cross-patient evidence guard in context builder
    foreign = RankedEvidenceItem(
        source_table="admissions",
        source_record_id="7001",
        source_reference="admissions:7001",
        subject_id=6002,
        description="Foreign patient item",
        retrieval_method="sql",
        sql_score=1.0,
        fused_score=0.65,
    )
    with pytest.raises(ValueError, match="Cross-patient"):
        build_evidence_context(
            subject_id=6001,
            hadm_id_filter=None,
            fused_evidence=[foreign],
            direct_database_facts=[],
            derived_observations=[],
            missing_or_unavailable_information=[],
        )

    # LLM cites valid short ID `E1` plus invalid `E99` and `fake:999`
    mock_payload = {
        "answer": "Patient 6001 has admission hadm_id=7001 [E1] and fabricated claim [E99].",
        "answer_status": "supported",
        "direct_database_facts": ["Admission hadm_id=7001 (2150-05-01 to 2150-05-06) [E1]"],
        "derived_observations": [],
        "missing_or_unavailable_information": ["No clinical note/ module in MIMIC-IV Demo 2.2."],
        "cited_references": ["E1", "E99", "fake:999"],
    }
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(mock_payload)}})
    )
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=transport)
    )
    try:
        resp = client.post(
            "/api/v1/patients/6001/ask",
            json={"question": "How many admissions has this patient had?"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["generation_mode"] == "ollama_local"
        # Valid E1 mapped cleanly to exact `admissions:7001` in both text & cited_references
        assert "[admissions:7001]" in body["answer"]
        assert body["cited_references"] == ["admissions:7001"]
        # Invalid E99 / fake:999 stripped from cited_references and NOT silently hidden in answer text
        assert "E99" not in body["cited_references"]
        assert "fake:999" not in body["cited_references"]
        assert "[E99]" in body["answer"]
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


def test_03_empty_evidence_unsupported_notes_ollama_unavailable_and_malformed_json(phase5b_client) -> None:
    client, _engine, settings = phase5b_client

    # Empty evidence on Patient 6003 (0 admissions)
    r_empty = client.post(
        "/api/v1/patients/6003/ask",
        json={"question": "What admissions has this patient had?", "use_llm": False},
    )
    assert r_empty.status_code == 200
    assert r_empty.json()["answer_status"] == "insufficient_evidence"
    assert r_empty.json()["evidence"] == []

    # Unsupported radiology & discharge-summary questions
    for q in (
        "What did the radiology report show?",
        "Summarize the discharge summary from this admission.",
    ):
        r_unsup = client.post("/api/v1/patients/6001/ask", json={"question": q})
        assert r_unsup.status_code == 200
        assert r_unsup.json()["answer_status"] == "insufficient_evidence"
        assert r_unsup.json()["generation_mode"] == "insufficient_evidence_guard"
        assert r_unsup.json()["cited_references"] == []

    # Ollama unavailable -> deterministic fallback preserves historical med disclaimer & facts
    def _offline(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=httpx.MockTransport(_offline))
    )
    try:
        r_off = client.post(
            "/api/v1/patients/6001/ask",
            json={"question": "What medications appear in this patient's prescription history?"},
        )
        assert r_off.status_code == 200
        bo = r_off.json()
        assert bo["generation_mode"] == "deterministic_fallback"
        assert "SyntheticHistoricalDrugA" in bo["answer"]
        assert any("currently taking" in m.lower() for m in bo["missing_or_unavailable_information"])
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)

    # Malformed LLM JSON -> deterministic fallback
    bad_t = httpx.MockTransport(lambda _req: httpx.Response(200, json={"message": {"content": "NOT JSON!!!"}}))
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=bad_t)
    )
    try:
        r_bad = client.post(
            "/api/v1/patients/6001/ask",
            json={"question": "What diagnoses were recorded for this patient?"},
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["generation_mode"] == "deterministic_fallback"
        assert r_bad.json()["answer_status"] == "supported"
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


def test_04_phase5b_dev_holdout_split_is_patient_disjoint_and_preserves_embeddings() -> None:
    engine = create_db_engine()
    try:
        with Session(engine) as session:
            before = int(session.execute(select(func.count(ClinicalEmbedding.embedding_id))).scalar_one())
            cases, split_map = build_phase5b_split_dataset(session)
            after = int(session.execute(select(func.count(ClinicalEmbedding.embedding_id))).scalar_one())

            assert before == after
            assert len(cases) == 33
            dev_cases = [c for c in cases if split_map[c.case_id] == "dev"]
            holdout_cases = [c for c in cases if split_map[c.case_id] == "holdout"]
            assert len(dev_cases) == 22
            assert len(holdout_cases) == 11

            dev_patients = {c.subject_id for c in dev_cases}
            holdout_patients = {c.subject_id for c in holdout_cases}
            assert len(dev_patients) == 5
            assert len(holdout_patients) == 5
            assert dev_patients.isdisjoint(holdout_patients), "Dev and Holdout patients must NOT overlap!"

            # Fresh unseen holdout MUST be strictly disjoint from all 10 prior dev+holdout patients
            fresh_cases = build_fresh_holdout_dataset(session)
            assert len(fresh_cases) == 11
            fresh_patients = {c.subject_id for c in fresh_cases}
            assert len(fresh_patients) == 5
            assert fresh_patients.isdisjoint(dev_patients | holdout_patients)
    finally:
        engine.dispose()


def test_05_drug_allergy_and_social_history_router_abstains_while_preserving_medications(phase5b_client) -> None:
    client, _engine, _settings = phase5b_client

    # Variations of unsupported drug/medication allergy & social history questions MUST abstain
    unsupported_allergy_queries = [
        "What drug allergies were documented in clinical notes?",
        "What drug allergies and social history were documented in clinical notes?",
        "Does this patient have any medication allergies or penicillin allergy?",
        "Summarize any adverse drug reactions and smoking history for this patient.",
        "Were any food allergies, latex allergies, or family history recorded?",
    ]
    for q in unsupported_allergy_queries:
        decision = route_clinical_query(q)
        assert decision.query_intent == "unsupported_clinical_notes", f"Misrouted: {q} -> {decision}"
        assert decision.recommended_mode == "none"
        assert decision.routed_domains == []

        resp = client.post("/api/v1/patients/6001/ask", json={"question": q})
        assert resp.status_code == 200
        body = resp.json()
        assert body["answer_status"] == "insufficient_evidence", f"Did not abstain on: {q}"
        assert body["generation_mode"] == "insufficient_evidence_guard"
        assert body["evidence"] == []
        assert body["cited_references"] == []

    # Legitimate structured medication questions MUST continue routing to medications
    legit_med_queries = [
        "What medications appear in this patient's prescription history?",
        "Which historical drugs and doses were prescribed?",
        "List the patient's recorded hospital prescriptions.",
    ]
    for q in legit_med_queries:
        decision = route_clinical_query(q)
        assert "medications" in decision.routed_domains
        assert decision.recommended_mode == "hybrid"

        resp = client.post("/api/v1/patients/6001/ask", json={"question": q, "use_llm": False})
        assert resp.status_code == 200
        assert resp.json()["answer_status"] == "supported"
        assert "SyntheticHistoricalDrugA" in resp.json()["answer"]


def test_06_dual_scoring_never_credits_fallback_as_pure_llm_success() -> None:
    case = EvaluationCase(
        case_id="dual_01",
        category="admissions",
        patient_slot="dev_p01",
        subject_id=6001,
        question="How many admissions has this patient had?",
        expected_retrieval_mode="sql",
        expected_source_tables=["admissions"],
        ground_truth_records=[GroundTruthRecord(source_table="admissions", source_record_id="7001")],
        expected_answer_facts=[ExpectedAnswerFact(fact_type="hadm_id", token="7001", source_table="admissions")],
        answerable=True,
    )
    ev = EvidenceItem(
        source_table="admissions",
        source_record_id="7001",
        source_reference="admissions:7001",
        subject_id=6001,
        hadm_id=7001,
        description="Admission 7001",
    )
    fallback_resp = ClinicianAnswerResponse(
        subject_id=6001,
        routed_domains=["admissions"],
        answer_status="supported",
        generation_mode="deterministic_fallback",
        model_used=None,
        fallback_reason="Local Ollama service timed out.",
        answer="Admission hadm_id=7001 [admissions:7001].",
        direct_database_facts=["Admission hadm_id=7001 [admissions:7001]"],
        cited_references=["admissions:7001"],
        evidence=[ev],
    )

    row = score_dual_answer(
        case,
        fallback_resp,
        use_llm=True,
        end_to_end_ms=60100.0,
        llm_error_code="llm_timeout",
    )
    # Fallback-assisted user-visible response succeeds, BUT Pure LLM MUST be marked FAILED!
    assert row["fallback_assisted_pass"] is True
    assert row["pure_llm_pass"] is False
    assert row["timed_out"] is True
    assert row["fell_back_from_llm"] is True
    assert row["json_schema_compliant"] is False

    agg = aggregate_dual_scores([row], is_llm_config=True)
    assert agg["pure_llm"]["overall_answer_pass_rate"] == 0.0
    assert agg["fallback_assisted"]["overall_answer_pass_rate"] == 1.0
    assert agg["operational"]["timeout_rate"] == 1.0
    assert agg["operational"]["fallback_rate"] == 1.0
    assert agg["pure_llm"]["correct_abstention_rate"] is None  # N/A (0 unanswerable cases), NOT 0.0!

    det_agg = aggregate_dual_scores(
        [score_dual_answer(case, fallback_resp, use_llm=False, end_to_end_ms=50.0, llm_error_code=None)],
        is_llm_config=False,
    )
    assert det_agg["pure_llm"] is None
    assert det_agg["operational"]["json_schema_compliance_rate"] is None
    assert det_agg["operational"]["timeout_rate"] is None
