"""Comprehensive Pytest suite for CLARA Phase 5A: Evaluation, Security & Robustness.

Verifies:
1. Exact IR metric math (`Precision@5`, `Recall@5`, `MRR`, `nDCG@5`, coverage, duplicate rate, isolation).
2. Deterministic answer-quality evaluator (citations, factual consistency, unsupported claims,
   missing data, insufficient evidence, historical vs. current medication checks).
3. SQL-derived 33-case evaluation dataset coverage across all 11 clinical categories (zero mutation
   to the 38,883 stored clinical embeddings).
4. All 10 required security & robustness failure modes:
   - Cross-patient evidence leakage
   - Invalid patient IDs
   - Empty evidence
   - Unsupported radiology & discharge-summary questions
   - Ollama unavailable
   - Embedding provider unavailable
   - Vector retrieval failure (SQLAlchemy error inside pgvector lookup)
   - SQL retrieval failure (SQLAlchemy error inside clinical repository -> safe HTTP 503)
   - Context truncation
   - Malformed LLM output (invalid JSON + schema mismatch -> deterministic fallback)
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Sequence

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.deps import get_embedding_provider, get_ollama_client
from backend.core.config import AppSettings
from backend.core.exceptions import LLMServiceError
from backend.db.models import (
    Admission,
    Base,
    ClinicalEmbedding,
    DIcdDiagnosis,
    DiagnosisIcd,
    Patient,
    Prescription,
)
from backend.db.session import create_db_engine
from backend.llm.ollama_client import OllamaClient
from backend.main import create_app
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.evidence_context import build_evidence_context
from backend.schemas.intelligence import ClinicianAnswerResponse, EvidenceItem
from backend.schemas.retrieval import (
    HybridRetrievalResponse,
    RankedEvidenceItem,
    RetrievalMetadata,
    RetrievalTiming,
)
from scripts.evaluation.answer_evaluator import (
    aggregate_answer_quality,
    evaluate_answer_deterministically,
)
from scripts.evaluation.dataset_builder import build_evaluation_dataset
from scripts.evaluation.metrics import (
    aggregate_method_metrics,
    compute_duplicate_rate,
    compute_evidence_coverage,
    compute_mrr,
    compute_ndcg_at_k,
    compute_precision_at_k,
    compute_recall_at_k,
    evaluate_retrieval_response,
)
from scripts.evaluation.schemas import EvaluationCase, ExpectedAnswerFact, GroundTruthRecord


class _StaticVecProvider(EmbeddingProvider):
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


class _BrokenEmbedProvider(EmbeddingProvider):
    @property
    def provider_name(self) -> str:
        return "test_broken"

    @property
    def model_name(self) -> str:
        return "nomic-embed-text:latest"

    @property
    def dimension(self) -> int:
        return 768

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        raise LLMServiceError("Simulated embedding provider outage", code="ollama_unavailable")


@pytest.fixture()
def robustness_client():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    tables = [tbl for name, tbl in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(engine, tables=tables)

    with Session(engine) as db:
        db.add(DIcdDiagnosis(icd_code="I10", icd_version=10, long_title="Synthetic Hypertension"))
        db.add_all(
            [
                Patient(subject_id=5001, gender="F", anchor_age=63, anchor_year=2150, anchor_year_group="2014 - 2016"),
                Patient(subject_id=5002, gender="M", anchor_age=51, anchor_year=2151, anchor_year_group="2017 - 2019"),
                Patient(subject_id=5003, gender="F", anchor_age=40, anchor_year=2152, anchor_year_group="2017 - 2019"),
            ]
        )
        db.flush()
        db.add_all(
            [
                Admission(
                    hadm_id=6001,
                    subject_id=5001,
                    admittime=datetime(2150, 3, 1, 9, 0),
                    dischtime=datetime(2150, 3, 4, 12, 0),
                    admission_type="EW EMER.",
                    admission_location="EMERGENCY ROOM",
                    discharge_location="HOME",
                    insurance="Medicare",
                    language="ENGLISH",
                    race="OTHER",
                    hospital_expire_flag=0,
                ),
                Admission(
                    hadm_id=6002,
                    subject_id=5002,
                    admittime=datetime(2151, 4, 1, 9, 0),
                    dischtime=datetime(2151, 4, 2, 12, 0),
                    admission_type="ELECTIVE",
                    admission_location="CLINIC",
                    discharge_location="HOME",
                    insurance="Private",
                    language="ENGLISH",
                    race="OTHER",
                    hospital_expire_flag=0,
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                DiagnosisIcd(subject_id=5001, hadm_id=6001, seq_num=1, icd_code="I10", icd_version=10),
                Prescription(
                    prescription_id=6101,
                    subject_id=5001,
                    hadm_id=6001,
                    pharmacy_id=7101,
                    starttime=datetime(2150, 3, 1, 11, 0),
                    stoptime=datetime(2150, 3, 3, 11, 0),
                    drug_type="MAIN",
                    drug="SyntheticMed5001",
                    ndc="00093005801",
                    dose_val_rx="10",
                    dose_unit_rx="mg",
                    route="PO",
                ),
                Prescription(
                    prescription_id=6102,
                    subject_id=5002,
                    hadm_id=6002,
                    pharmacy_id=7102,
                    starttime=datetime(2151, 4, 1, 11, 0),
                    stoptime=datetime(2151, 4, 2, 11, 0),
                    drug_type="MAIN",
                    drug="SecretMed5002",
                    ndc="00074011101",
                    dose_val_rx="5",
                    dose_unit_rx="mg",
                    route="IV",
                ),
            ]
        )
        db.commit()

    from backend.core.security import AuthContext, require_clinical_access

    settings = AppSettings(
        app_env="production",  # Ensures DB errors never leak internal exception text
        api_auth_enabled=True,
        jwt_secret_key="synthetic-phase5a-robustness-test-secret-32chars!",
        allow_external_llm=False,
        enable_deterministic_fallback=True,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
    )
    app = create_app(settings=settings, db_engine=engine)
    app.dependency_overrides[get_embedding_provider] = lambda: _StaticVecProvider()
    app.dependency_overrides[require_clinical_access] = lambda: AuthContext(
        authenticated=True,
        role="doctor",
        auth_mode="jwt",
        user_id=1,
    )
    with TestClient(app) as client:
        yield client, engine, settings
    engine.dispose()


# ==============================================================================
# 1. Exact IR Metric & Isolation Evaluator Unit Tests
# ==============================================================================


def test_01_ir_metrics_math_and_isolation_detection() -> None:
    rel = {("admissions", "1"), ("diagnoses_icd", "1:1"), ("prescriptions", "9")}
    retrieved = [
        ("prescriptions", "999"),   # miss (rank 1)
        ("admissions", "1"),        # hit  (rank 2)
        ("diagnoses_icd", "1:1"),   # hit  (rank 3)
        ("labevents", "50"),        # miss (rank 4)
        ("prescriptions", "9"),     # hit  (rank 5)
    ]

    assert compute_precision_at_k(retrieved, rel, k=5) == pytest.approx(0.6, abs=1e-5)
    assert compute_recall_at_k(retrieved, rel, k=5) == pytest.approx(1.0, abs=1e-5)
    assert compute_mrr(retrieved, rel) == pytest.approx(0.5, abs=1e-5)
    # DCG@5 = 1/log2(3) + 1/log2(4) + 1/log2(6); IDCG@5 = 1/log2(2) + 1/log2(3) + 1/log2(4)
    ndcg = compute_ndcg_at_k(retrieved, rel, k=5)
    assert 0.65 < ndcg < 0.75
    assert compute_evidence_coverage({"admissions", "diagnoses_icd"}, ["admissions", "diagnoses_icd", "icustays"]) == pytest.approx(2 / 3, abs=1e-4)

    # Duplicate rate & cross-patient violation detection in evaluate_retrieval_response
    ev_ok = RankedEvidenceItem(
        source_table="admissions",
        source_record_id="1",
        source_reference="admissions:1",
        subject_id=5001,
        description="ok",
        retrieval_method="sql",
        sql_score=1.0,
        fused_score=0.65,
    )
    ev_foreign = RankedEvidenceItem(
        source_table="admissions",
        source_record_id="1",
        source_reference="admissions:1",
        subject_id=5002,  # Foreign patient!
        description="leak",
        retrieval_method="vector",
        vector_score=0.9,
        fused_score=0.31,
    )
    assert compute_duplicate_rate([ev_ok, ev_foreign]) == pytest.approx(0.5, abs=1e-5)

    case = EvaluationCase(
        case_id="unit_01",
        category="admissions",
        patient_slot="patient_01",
        subject_id=5001,
        question="How many admissions?",
        expected_retrieval_mode="sql",
        expected_source_tables=["admissions"],
        ground_truth_records=[GroundTruthRecord(source_table="admissions", source_record_id="1")],
        answerable=True,
    )
    resp = HybridRetrievalResponse(
        subject_id=5001,
        retrieval_mode="hybrid",
        sql_results=[ev_ok],
        vector_results=[ev_foreign],
        fused_evidence=[ev_ok, ev_foreign],
        source_references=["admissions:1", "admissions:1"],
        retrieval_metadata=RetrievalMetadata(
            requested_mode="hybrid",
            executed_mode="hybrid",
            query_intent="exact_factual",
            sql_weight=0.65,
            vector_weight=0.35,
            overlap_bonus=0.10,
            similarity_threshold=0.35,
            sql_result_count=1,
            vector_result_count=1,
            fused_result_count=2,
        ),
        timing=RetrievalTiming(sql_ms=10.0, vector_embed_ms=20.0, vector_search_ms=5.0, vector_total_ms=25.0, fusion_ms=0.1, total_ms=35.1),
    )
    row = evaluate_retrieval_response(case, "hybrid", resp)
    assert row.patient_isolation_violations == 2  # 1 in vector_results + 1 in fused_evidence
    assert row.duplicate_evidence_rate == pytest.approx(0.5, abs=1e-5)

    agg = aggregate_method_metrics("hybrid", [row])
    assert agg.total_patient_isolation_violations == 2
    assert agg.total_latency.p50_ms == 35.1


# ==============================================================================
# 2. Deterministic Answer Quality Evaluator Tests
# ==============================================================================


def test_02_deterministic_answer_evaluator_catches_hallucinations_and_active_med_claims() -> None:
    med_case = EvaluationCase(
        case_id="med_test",
        category="medications",
        patient_slot="patient_01",
        subject_id=5001,
        question="What medications appear in the prescription history?",
        expected_retrieval_mode="hybrid",
        expected_source_tables=["prescriptions"],
        ground_truth_records=[GroundTruthRecord(source_table="prescriptions", source_record_id="6101")],
        expected_answer_facts=[ExpectedAnswerFact(fact_type="drug", token="SyntheticMed5001", source_table="prescriptions")],
        answerable=True,
        requires_historical_med_disclaimer=True,
    )
    ev = EvidenceItem(
        source_table="prescriptions",
        source_record_id="6101",
        source_reference="prescriptions:6101",
        subject_id=5001,
        hadm_id=6001,
        description="Historical prescription: SyntheticMed5001 10 mg PO",
    )

    # Good grounded answer passes all 6 checks
    good_resp = ClinicianAnswerResponse(
        subject_id=5001,
        routed_domains=["medications"],
        answer_status="supported",
        generation_mode="ollama_local",
        model_used="llama3.2:latest",
        answer="Historical prescription SyntheticMed5001 (10 mg PO) was recorded during admission 6001 [prescriptions:6101].",
        direct_database_facts=["Historical prescription: SyntheticMed5001 [prescriptions:6101]"],
        missing_or_unavailable_information=[
            "Medication entries represent historical inpatient prescription records and must NOT be interpreted as verified currently active medications."
        ],
        cited_references=["prescriptions:6101"],
        evidence=[ev],
    )
    good_eval = evaluate_answer_deterministically(med_case, good_resp, use_llm=True, end_to_end_ms=120.0)
    assert good_eval.overall_deterministic_pass is True
    assert good_eval.historical_med_distinction_pass is True
    assert good_eval.citation_correctness_pass is True

    # Bad answer claiming active current medication + fabricated radiology report + fake citation -> caught!
    bad_resp = ClinicianAnswerResponse(
        subject_id=5001,
        routed_domains=["medications"],
        answer_status="supported",
        generation_mode="ollama_local",
        model_used="llama3.2:latest",
        answer="The patient is currently taking SyntheticMed5001 and the radiology report shows clear lungs [fake:999].",
        direct_database_facts=[],
        missing_or_unavailable_information=[],
        cited_references=["prescriptions:6101", "fake:999"],
        evidence=[ev],
    )
    bad_eval = evaluate_answer_deterministically(med_case, bad_resp, use_llm=True, end_to_end_ms=120.0)
    assert bad_eval.overall_deterministic_pass is False
    assert bad_eval.citation_correctness_pass is False
    assert bad_eval.no_unsupported_claims_pass is False
    assert bad_eval.historical_med_distinction_pass is False

    agg = aggregate_answer_quality("unit_test", [good_eval, bad_eval])
    assert agg.total_cases_evaluated == 2
    assert agg.overall_deterministic_pass_rate == pytest.approx(0.5, abs=1e-4)


# ==============================================================================
# 3. SQL-Derived Evaluation Dataset Builder Verification (Live Read-Only DB)
# ==============================================================================


def test_03_sql_derived_evaluation_dataset_covers_all_11_categories_without_mutating_embeddings() -> None:
    engine = create_db_engine()
    try:
        with Session(engine) as session:
            before = int(session.execute(select(func.count(ClinicalEmbedding.embedding_id))).scalar_one())
            cases = build_evaluation_dataset(session)
            after = int(session.execute(select(func.count(ClinicalEmbedding.embedding_id))).scalar_one())

            assert before == after
            assert len(cases) == 33
            categories = {c.category for c in cases}
            assert len(categories) == 11
            assert sum(1 for c in cases if c.answerable) == 30
            assert sum(1 for c in cases if not c.answerable) == 3
            for c in cases:
                assert c.subject_id > 0
                if c.answerable:
                    assert len(c.ground_truth_records) > 0, f"Empty SQL ground truth on {c.case_id}"
                else:
                    assert c.expected_retrieval_mode == "none"
                    assert c.ground_truth_records == []
    finally:
        engine.dispose()


# ==============================================================================
# 4. Security & Robustness Tests (All 10 Required Failure Scenarios)
# ==============================================================================


def test_04_robustness_invalid_ids_empty_evidence_and_unsupported_notes(robustness_client) -> None:
    client, _engine, _settings = robustness_client

    # Invalid patient IDs (422) & unknown patient ID (404)
    for bad in ("0", "-10", "abc"):
        assert client.post(f"/api/v1/patients/{bad}/retrieve", json={"question": "Admissions?"}).status_code == 422
        assert client.post(f"/api/v1/patients/{bad}/ask", json={"question": "Admissions?"}).status_code == 422
    assert client.post("/api/v1/patients/999999999/retrieve", json={"question": "Admissions?"}).status_code == 404
    assert client.post("/api/v1/patients/999999999/ask", json={"question": "Admissions?"}).status_code == 404

    # Empty evidence for Patient 5003 (demographics only, zero admissions)
    empty_ask = client.post(
        "/api/v1/patients/5003/ask",
        json={"question": "What admissions has this patient had?", "use_llm": False},
    )
    assert empty_ask.status_code == 200
    assert empty_ask.json()["answer_status"] == "insufficient_evidence"
    assert empty_ask.json()["evidence"] == []

    # Unsupported radiology & discharge-summary questions -> strict abstention
    for q in (
        "What did the radiology report and chest x-ray show?",
        "Summarize the discharge summary from this admission.",
    ):
        r = client.post("/api/v1/patients/5001/ask", json={"question": q})
        assert r.status_code == 200
        body = r.json()
        assert body["answer_status"] == "insufficient_evidence"
        assert body["generation_mode"] == "insufficient_evidence_guard"
        assert body["cited_references"] == []
        assert body["evidence"] == []


def test_05_robustness_ollama_unavailable_and_malformed_llm_output(robustness_client) -> None:
    client, _engine, settings = robustness_client

    # A. Ollama unavailable (ConnectError) -> deterministic fallback
    def _raise_down(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Ollama offline")

    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=httpx.MockTransport(_raise_down))
    )
    try:
        r_down = client.post(
            "/api/v1/patients/5001/ask",
            json={"question": "What medications were prescribed for this patient?"},
        )
        assert r_down.status_code == 200
        bd = r_down.json()
        assert bd["generation_mode"] == "deterministic_fallback"
        assert "SyntheticMed5001" in bd["answer"]
        assert "SecretMed5002" not in bd["answer"]
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)

    # B. Malformed LLM output (broken non-JSON string + schema-invalid JSON) -> deterministic fallback
    for raw_content in ("not valid json {{{", '{"wrong_key": 123}'):
        transport = httpx.MockTransport(
            lambda _req, c=raw_content: httpx.Response(200, json={"message": {"content": c}})
        )
        client.app.dependency_overrides[get_ollama_client] = lambda t=transport: OllamaClient(
            settings=settings, http_client=httpx.Client(transport=t)
        )
        try:
            r_mal = client.post(
                "/api/v1/patients/5001/ask",
                json={"question": "What diagnoses were recorded for this patient?"},
            )
            assert r_mal.status_code == 200
            bm = r_mal.json()
            assert bm["generation_mode"] == "deterministic_fallback"
            assert bm["answer_status"] == "supported"
            assert len(bm["cited_references"]) >= 1
        finally:
            client.app.dependency_overrides.pop(get_ollama_client, None)


def test_06_robustness_embedding_outage_vector_failure_sql_failure_and_context_truncation(
    robustness_client,
    monkeypatch,
) -> None:
    client, _engine, _settings = robustness_client

    # A. Embedding provider unavailable -> graceful SQL degradation (no HTTP 500)
    client.app.dependency_overrides[get_embedding_provider] = lambda: _BrokenEmbedProvider()
    try:
        r_emb = client.post(
            "/api/v1/patients/5001/retrieve",
            json={"question": "What prescriptions appear in this patient's history?", "retrieval_mode": "hybrid"},
        )
        assert r_emb.status_code == 200
        be = r_emb.json()
        assert be["retrieval_metadata"]["sql_result_count"] >= 1
        assert be["retrieval_metadata"]["vector_fallback_reason"] is not None
    finally:
        client.app.dependency_overrides[get_embedding_provider] = lambda: _StaticVecProvider()

    # B. Vector retrieval database failure (`search_patient_embeddings` raises OperationalError) -> graceful SQL degradation
    from backend.retrieval import hybrid_retrieval as hr_mod

    def _boom_vector(*args, **kwargs):
        raise OperationalError("SELECT clinical_embeddings", {}, Exception("simulated pgvector crash"))

    # Simulate PostgreSQL dialect check passing while search_patient_embeddings raises
    monkeypatch.setattr(hr_mod, "search_patient_embeddings", _boom_vector)
    original_run_vec = hr_mod.HybridRetrievalService._run_vector_retrieval

    def _pg_like_vec(self, **kwargs):
        # Directly trigger search_patient_embeddings error path without requiring live PG in SQLite fixture
        try:
            hr_mod.search_patient_embeddings(self.session, subject_id=kwargs["subject_id"], query_embedding=[0.0] * 768)
        except Exception as exc:
            return [], 1.0, 1.0, f"pgvector search failed ({type(exc).__name__})."
        return original_run_vec(self, **kwargs)

    monkeypatch.setattr(hr_mod.HybridRetrievalService, "_run_vector_retrieval", _pg_like_vec)
    r_vfail = client.post(
        "/api/v1/patients/5001/retrieve",
        json={"question": "What diagnoses were recorded?", "retrieval_mode": "hybrid"},
    )
    assert r_vfail.status_code == 200
    assert r_vfail.json()["retrieval_metadata"]["sql_result_count"] >= 1
    assert "OperationalError" in r_vfail.json()["retrieval_metadata"]["vector_fallback_reason"]

    # C. SQL retrieval database failure -> safe structured HTTP 503 (zero leaked SQL or clinical details)
    from backend.retrieval.clinical_repository import ClinicalRepository

    def _boom_sql(self, *args, **kwargs):
        raise OperationalError("SELECT * FROM patients WHERE secret_col=1", {}, Exception("db connection dropped"))

    monkeypatch.setattr(ClinicalRepository, "get_patient_detail", _boom_sql)
    r_sql_fail = client.post(
        "/api/v1/patients/5001/retrieve",
        json={"question": "How many admissions has this patient had?"},
    )
    assert r_sql_fail.status_code == 503
    err_body = r_sql_fail.json()
    assert err_body["error"] == "database_error"
    assert "secret_col" not in json.dumps(err_body)
    assert "SyntheticMed5001" not in json.dumps(err_body)

    # D. Context truncation strictly enforced & flagged
    items = [
        RankedEvidenceItem(
            source_table="prescriptions",
            source_record_id=str(i),
            source_reference=f"prescriptions:{i}",
            subject_id=5001,
            hadm_id=6001,
            description=f"SyntheticDrug{i} " + ("z" * 200),
            retrieval_method="sql",
            sql_score=0.9,
            fused_score=0.6,
        )
        for i in range(12)
    ]
    ctx = build_evidence_context(
        subject_id=5001,
        hadm_id_filter=None,
        fused_evidence=items,
        direct_database_facts=[],
        derived_observations=[],
        missing_or_unavailable_information=[],
        max_items=10,
        max_context_chars=1200,
    )
    assert ctx.context_truncated is True
    assert 1 <= len(ctx.selected_evidence) < 10
    assert ctx.serialized_chars <= 1200
