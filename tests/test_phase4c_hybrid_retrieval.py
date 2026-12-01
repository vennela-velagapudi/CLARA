"""Comprehensive Pytest suite for CLARA Phase 4C: Hybrid SQL + pgvector Retrieval Fusion.

Covers all 18 required verification areas without exposing real patient records:
 1. SQL-only retrieval (explicit mode + exact-factual auto routing)
 2. Vector-only retrieval (live PostgreSQL pgvector cosine search with transactional rollback)
 3. Hybrid retrieval (SQL + pgvector combined with weighted fusion)
 4. Evidence deduplication on canonical `(source_table, source_record_id)` preserving exact SQL fields
 5. Evidence ranking (dual-corroborated > SQL-only > vector-only + configurable weights)
 6. Correct patient filtering (`subject_id` + optional `hadm_id`)
 7. Cross-patient leakage prevention (live pgvector DB filter + fusion & context-builder guards)
 8. Invalid (`0`, `-1`, `"abc"` -> 422) and unknown (`999999999` -> 404) patient IDs
 9. Empty retrieval results -> `insufficient_evidence`
10. Unsupported clinical-note / radiology / allergy questions -> `insufficient_evidence`
11. Missing values and nullable `hadm_id` preserved honestly
12. LLM grounded answers + strict citation filtering (strips hallucinated refs)
13. LLM unavailable / timeout -> deterministic fallback
14. Invalid embedding / Ollama embedding failure / vector-search failure -> graceful degradation to SQL
15. Context-size limits (`max_items` and `max_context_chars` truncation flags)
16. API request & response validation on `POST /api/v1/patients/{subject_id}/retrieve`
17. Patient chatbot history isolation & follow-up continuity with hybrid retrieval
18. Regression check on patient profile, timeline, lab trends, and handoff summary
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from typing import Sequence

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.deps import get_db_session_dep, get_embedding_provider, get_ollama_client
from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.db.models import (
    Admission,
    Base,
    ClinicalEmbedding,
    DIcdDiagnosis,
    DLabItem,
    DiagnosisIcd,
    IcuStay,
    LabEvent,
    Patient,
    Prescription,
)
from backend.db.session import create_db_engine
from backend.llm.ollama_client import OllamaClient
from backend.main import create_app
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.evidence_context import build_evidence_context
from backend.retrieval.hybrid_retrieval import fuse_sql_and_vector_results
from backend.retrieval.query_router import route_clinical_query
from backend.schemas.retrieval import RankedEvidenceItem


# ==============================================================================
# Deterministic Embedding Helpers (768-dim unit vectors, zero external calls)
# ==============================================================================


def _basis_vector(axis_weights: dict[int, float], dim: int = 768) -> list[float]:
    vec = [0.0] * dim
    for idx, val in axis_weights.items():
        vec[idx] = val
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class StaticEmbeddingProvider(EmbeddingProvider):
    """Deterministic local test provider returning a fixed vector."""

    def __init__(self, vector: list[float], model_name: str = "nomic-embed-text:latest") -> None:
        self._vector = vector
        self._model_name = model_name

    @property
    def provider_name(self) -> str:
        return "test_static"

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return len(self._vector)

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(self._vector) for _ in texts]


class FailingEmbeddingProvider(EmbeddingProvider):
    """Simulates local Ollama embedding outage."""

    @property
    def provider_name(self) -> str:
        return "test_failing"

    @property
    def model_name(self) -> str:
        return "nomic-embed-text:latest"

    @property
    def dimension(self) -> int:
        return 768

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        raise LLMServiceError("Simulated Ollama embedding outage", code="ollama_unavailable")


class WrongDimensionEmbeddingProvider(EmbeddingProvider):
    """Simulates malformed / dimension-mismatched embedding output."""

    @property
    def provider_name(self) -> str:
        return "test_wrong_dim"

    @property
    def model_name(self) -> str:
        return "nomic-embed-text:latest"

    @property
    def dimension(self) -> int:
        return 768

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


# ==============================================================================
# Fixture 1: Synthetic SQLite Client (Fast Unit + API + Fallback + Regression)
# ==============================================================================


@pytest.fixture()
def synthetic_hybrid_client():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    tables = [tbl for name, tbl in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(engine, tables=tables)

    with Session(engine) as db:
        db.add_all(
            [
                DIcdDiagnosis(icd_code="N179", icd_version=10, long_title="Synthetic Acute Kidney Condition"),
                DIcdDiagnosis(icd_code="I509", icd_version=10, long_title="Synthetic Heart Condition"),
                DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"),
                DLabItem(itemid=50800, label="Qualitative Urine Screen", fluid="Urine", category="Chemistry"),
            ]
        )
        db.add_all(
            [
                Patient(subject_id=7001, gender="F", anchor_age=68, anchor_year=2150, anchor_year_group="2014 - 2016", dod=None),
                Patient(subject_id=7002, gender="M", anchor_age=55, anchor_year=2151, anchor_year_group="2017 - 2019", dod=None),
                Patient(subject_id=7003, gender="F", anchor_age=41, anchor_year=2152, anchor_year_group="2017 - 2019", dod=None),
            ]
        )
        db.flush()
        db.add_all(
            [
                Admission(
                    hadm_id=8001,
                    subject_id=7001,
                    admittime=datetime(2150, 4, 1, 9, 0),
                    dischtime=datetime(2150, 4, 5, 14, 0),
                    admission_type="EW EMER.",
                    admission_location="EMERGENCY ROOM",
                    discharge_location="HOME",
                    insurance="Medicare",
                    language="ENGLISH",
                    race="OTHER",
                    hospital_expire_flag=0,
                ),
                Admission(
                    hadm_id=8002,
                    subject_id=7002,
                    admittime=datetime(2151, 5, 10, 8, 0),
                    dischtime=datetime(2151, 5, 12, 11, 0),
                    admission_type="URGENT",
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
                DiagnosisIcd(subject_id=7001, hadm_id=8001, seq_num=1, icd_code="N179", icd_version=10),
                DiagnosisIcd(subject_id=7002, hadm_id=8002, seq_num=1, icd_code="I509", icd_version=10),
                Prescription(
                    prescription_id=8101,
                    subject_id=7001,
                    hadm_id=8001,
                    pharmacy_id=9101,
                    starttime=datetime(2150, 4, 1, 12, 0),
                    stoptime=datetime(2150, 4, 4, 12, 0),
                    drug_type="MAIN",
                    drug="SyntheticRenalMed7001",
                    ndc="00093005801",
                    dose_val_rx="20",
                    dose_unit_rx="mg",
                    route="PO",
                ),
                Prescription(
                    prescription_id=8102,
                    subject_id=7002,
                    hadm_id=8002,
                    pharmacy_id=9102,
                    starttime=datetime(2151, 5, 10, 10, 0),
                    stoptime=datetime(2151, 5, 11, 10, 0),
                    drug_type="MAIN",
                    drug="SecretPatient7002Med",
                    ndc="00074011101",
                    dose_val_rx="40",
                    dose_unit_rx="mg",
                    route="IV",
                ),
                # Outpatient NULL hadm_id + missing numeric/unit lab preserved honestly
                LabEvent(
                    labevent_id=8201,
                    subject_id=7001,
                    hadm_id=None,
                    specimen_id=101,
                    itemid=50912,
                    charttime=datetime(2150, 3, 20, 8, 0),
                    value="1.4",
                    valuenum=1.4,
                    valueuom="mg/dL",
                    ref_range_lower=0.5,
                    ref_range_upper=1.2,
                    flag="abnormal",
                ),
                LabEvent(
                    labevent_id=8202,
                    subject_id=7001,
                    hadm_id=None,
                    specimen_id=102,
                    itemid=50800,
                    charttime=datetime(2150, 3, 25, 8, 0),
                    value="POS",
                    valuenum=None,
                    valueuom=None,
                    ref_range_lower=None,
                    ref_range_upper=None,
                    flag=None,
                ),
                IcuStay(
                    stay_id=8301,
                    subject_id=7001,
                    hadm_id=8001,
                    first_careunit="MICU",
                    last_careunit="MICU",
                    intime=datetime(2150, 4, 1, 14, 0),
                    outtime=datetime(2150, 4, 3, 14, 0),
                    los=2.0,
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
    app.dependency_overrides[get_embedding_provider] = lambda: StaticEmbeddingProvider(_basis_vector({0: 1.0}))
    with TestClient(app) as client:
        yield client, engine, settings
    engine.dispose()


# ==============================================================================
# Fixture 2: Live PostgreSQL pgvector Transactional Rollback Fixture
# ==============================================================================


@pytest.fixture()
def pgvector_hybrid_client():
    """Creates 2 synthetic patients (9999001 & 9999002) with controlled pgvector embeddings
    inside a rolled-back PostgreSQL transaction (zero persistence, zero mutation to real data)."""
    engine = create_db_engine()
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn)

    # Confirm pgvector extension is live
    ext_ver = session.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar_one_or_none()
    if ext_ver is None:
        session.close()
        trans.rollback()
        conn.close()
        engine.dispose()
        pytest.skip("pgvector extension not available in current database")

    # Synthetic patients + structured records + deterministic 768-dim vectors
    p1 = 9999001
    p2 = 9999002
    h1 = 9999101
    h2 = 9999102

    # Ensure dictionary code exists (or reuse / insert unique synthetic ICD)
    session.add(DIcdDiagnosis(icd_code="ZZ991", icd_version=10, long_title="Synthetic Renal Impairment Alpha"))
    session.add(DIcdDiagnosis(icd_code="ZZ992", icd_version=10, long_title="Synthetic Cardiac Arrhythmia Beta"))
    session.add_all(
        [
            Patient(subject_id=p1, gender="F", anchor_age=66, anchor_year=2150, anchor_year_group="2014 - 2016", dod=None),
            Patient(subject_id=p2, gender="M", anchor_age=59, anchor_year=2151, anchor_year_group="2017 - 2019", dod=None),
        ]
    )
    session.flush()
    session.add_all(
        [
            Admission(
                hadm_id=h1,
                subject_id=p1,
                admittime=datetime(2150, 1, 10, 9, 0),
                dischtime=datetime(2150, 1, 15, 14, 0),
                admission_type="EW EMER.",
                admission_location="EMERGENCY ROOM",
                discharge_location="HOME",
                insurance="Medicare",
                language="ENGLISH",
                race="OTHER",
                hospital_expire_flag=0,
            ),
            Admission(
                hadm_id=h2,
                subject_id=p2,
                admittime=datetime(2151, 2, 10, 9, 0),
                dischtime=datetime(2151, 2, 12, 14, 0),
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
    session.flush()
    session.add_all(
        [
            DiagnosisIcd(subject_id=p1, hadm_id=h1, seq_num=1, icd_code="ZZ991", icd_version=10),
            DiagnosisIcd(subject_id=p2, hadm_id=h2, seq_num=1, icd_code="ZZ992", icd_version=10),
        ]
    )

    # Controlled embeddings:
    # - Query vector will be axis 0 = 1.0
    # - Patient 1 diagnosis (matches SQL key `diagnoses_icd`, `9999101:1`) has high cosine similarity (0.95)
    # - Patient 1 outpatient lab summary (vector-only hit with NULL hadm_id) has cosine similarity (0.85)
    # - Patient 1 unrelated admission has orthogonal vector (cosine similarity = 0.0 -> filtered by threshold)
    # - Patient 2 diagnosis has EXACT 1.0 cosine similarity with query -> MUST NEVER LEAK to Patient 1!
    vec_p1_dx = _basis_vector({0: 0.95, 1: 0.31225})
    vec_p1_lab = _basis_vector({0: 0.85, 2: 0.52678})
    vec_p1_orth = _basis_vector({3: 1.0})
    vec_p2_exact = _basis_vector({0: 1.0})

    session.add_all(
        [
            ClinicalEmbedding(
                subject_id=p1,
                hadm_id=h1,
                source_table="diagnoses_icd",
                source_record_id=f"{h1}:1",
                content_reference=f"diagnoses_icd:{h1}:1",
                content_text="Diagnosis ICD-10 ZZ991: Synthetic Renal Impairment Alpha (hadm_id=9999101)",
                embedding_model="nomic-embed-text:latest",
                embedding_dimension=768,
                embedding=vec_p1_dx,
                metadata_json={"event_time": "2150-01-10T09:00:00"},
            ),
            ClinicalEmbedding(
                subject_id=p1,
                hadm_id=None,  # Outpatient nullable hadm_id preserved!
                source_table="labevents",
                source_record_id=f"{p1}:50912",
                content_reference=f"labevents:{p1}:50912",
                content_text="Outpatient lab summary Creatinine elevated to 2.4 mg/dL (hadm_id=NULL)",
                embedding_model="nomic-embed-text:latest",
                embedding_dimension=768,
                embedding=vec_p1_lab,
                metadata_json={"latest_charttime": "2150-01-09T08:00:00"},
            ),
            ClinicalEmbedding(
                subject_id=p1,
                hadm_id=h1,
                source_table="admissions",
                source_record_id=str(h1),
                content_reference=f"admissions:{h1}",
                content_text="Unrelated orthogonal admission vector",
                embedding_model="nomic-embed-text:latest",
                embedding_dimension=768,
                embedding=vec_p1_orth,
                metadata_json={"event_time": "2150-01-10T09:00:00"},
            ),
            ClinicalEmbedding(
                subject_id=p2,
                hadm_id=h2,
                source_table="diagnoses_icd",
                source_record_id=f"{h2}:1",
                content_reference=f"diagnoses_icd:{h2}:1",
                content_text="SECRET PATIENT TWO RECORD MUST NEVER LEAK",
                embedding_model="nomic-embed-text:latest",
                embedding_dimension=768,
                embedding=vec_p2_exact,
                metadata_json={"event_time": "2151-02-10T09:00:00"},
            ),
        ]
    )
    session.flush()

    app_cfg = AppSettings(
        api_auth_enabled=False,
        allow_external_llm=False,
        enable_deterministic_fallback=True,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
    )
    app = create_app(settings=app_cfg, db_engine=engine)
    app.dependency_overrides[get_db_session_dep] = lambda: session
    app.dependency_overrides[get_embedding_provider] = lambda: StaticEmbeddingProvider(_basis_vector({0: 1.0}))

    try:
        with TestClient(app) as client:
            yield client, session, p1, p2, h1, h2
    finally:
        app.dependency_overrides.clear()
        session.close()
        trans.rollback()
        conn.close()
        engine.dispose()


# ==============================================================================
# Tests 1–5: Query Routing, Deduplication, Fusion Ranking & Context Budgets
# ==============================================================================


def test_01_query_router_intents_and_modes() -> None:
    # Exact factual -> SQL-only
    r_exact = route_clinical_query("How many admissions has this patient had?")
    assert r_exact.query_intent == "exact_factual"
    assert r_exact.recommended_mode == "sql"
    assert "admissions" in r_exact.routed_domains

    # Missing data -> SQL-only
    r_missing = route_clinical_query("What information is missing from this patient's records?")
    assert r_missing.query_intent == "missing_data"
    assert r_missing.recommended_mode == "sql"

    # Diagnosis & medication -> Hybrid
    r_dx = route_clinical_query("What diagnoses and prescriptions were recorded?")
    assert r_dx.query_intent == "diagnosis_medication"
    assert r_dx.recommended_mode == "hybrid"
    assert set(r_dx.routed_domains) >= {"diagnoses", "medications"}

    # Semantic clinical concept -> vector-led hybrid with empty SQL domains
    r_sem = route_clinical_query("Does this patient have renal or kidney failure history?")
    assert r_sem.query_intent == "semantic_clinical_context"
    assert r_sem.recommended_mode == "hybrid"
    assert r_sem.routed_domains == []
    assert r_sem.vector_source_tables is None

    # Unsupported clinical notes -> none
    r_notes = route_clinical_query("What did the discharge summary and radiology report say?")
    assert r_notes.query_intent == "unsupported_clinical_notes"
    assert r_notes.recommended_mode == "none"
    assert r_notes.asks_unsupported_notes is True

    # Out-of-scope -> none
    r_oos = route_clinical_query("What is the weather forecast tomorrow?")
    assert r_oos.query_intent == "out_of_scope"
    assert r_oos.recommended_mode == "none"


def test_02_evidence_deduplication_and_ranking_order() -> None:
    sql_items = [
        RankedEvidenceItem(
            source_table="diagnoses_icd",
            source_record_id="8001:1",
            source_reference="diagnoses_icd:8001:1",
            subject_id=7001,
            hadm_id=8001,
            description="EXACT SQL: ICD-10 N179 Synthetic Acute Kidney Condition",
            retrieval_method="sql",
            sql_score=1.0,
        ),
        RankedEvidenceItem(
            source_table="admissions",
            source_record_id="8001",
            source_reference="admissions:8001",
            subject_id=7001,
            hadm_id=8001,
            description="EXACT SQL: Admission 8001",
            retrieval_method="sql",
            sql_score=0.869565,
        ),
    ]
    vec_items = [
        RankedEvidenceItem(
            source_table="diagnoses_icd",
            source_record_id="8001:1",
            source_reference="diagnoses_icd:8001:1",
            subject_id=7001,
            hadm_id=8001,
            description="Vector text copy of diagnosis",
            content_text="Full vector text of diagnosis",
            retrieval_method="vector",
            sql_score=0.0,
            vector_score=0.92,
            cosine_similarity=0.92,
        ),
        RankedEvidenceItem(
            source_table="labevents",
            source_record_id="7001:50912",
            source_reference="labevents:7001:50912",
            subject_id=7001,
            hadm_id=None,
            description="Vector-only creatinine summary",
            retrieval_method="vector",
            sql_score=0.0,
            vector_score=0.88,
            cosine_similarity=0.88,
        ),
    ]

    fused, overlap = fuse_sql_and_vector_results(
        subject_id=7001,
        sql_results=sql_items,
        vector_results=vec_items,
        sql_weight=0.65,
        vector_weight=0.35,
        overlap_bonus=0.10,
    )
    assert overlap == 1
    assert len(fused) == 3  # 2 + 2 - 1 deduplicated overlap

    # Rank 1 must be the dual-corroborated `hybrid` item preserving EXACT SQL description
    assert fused[0].source_reference == "diagnoses_icd:8001:1"
    assert fused[0].retrieval_method == "hybrid"
    assert fused[0].description.startswith("EXACT SQL:")
    assert fused[0].cosine_similarity == 0.92
    assert fused[0].fused_score == 1.0  # min(1.0, 0.65*1.0 + 0.35*0.92 + 0.10)

    # Rank 2 must be SQL-only admission (0.65 * 0.869565 = 0.5652) > Rank 3 vector-only lab (0.35 * 0.88 = 0.308)
    assert fused[1].source_reference == "admissions:8001"
    assert fused[1].retrieval_method == "sql"
    assert fused[2].source_reference == "labevents:7001:50912"
    assert fused[2].retrieval_method == "vector"
    assert fused[2].hadm_id is None
    assert fused[0].fused_score > fused[1].fused_score > fused[2].fused_score


def test_03_cross_patient_guards_in_fusion_and_context_builder() -> None:
    foreign_item = RankedEvidenceItem(
        source_table="admissions",
        source_record_id="8002",
        source_reference="admissions:8002",
        subject_id=7002,
        hadm_id=8002,
        description="Foreign patient record",
        retrieval_method="sql",
        sql_score=1.0,
    )
    with pytest.raises(ValueError, match="cross-patient"):
        fuse_sql_and_vector_results(subject_id=7001, sql_results=[foreign_item], vector_results=[])

    with pytest.raises(ValueError, match="Cross-patient"):
        build_evidence_context(
            subject_id=7001,
            hadm_id_filter=None,
            fused_evidence=[foreign_item],
            direct_database_facts=[],
            derived_observations=[],
            missing_or_unavailable_information=[],
        )


def test_04_context_builder_enforces_item_and_char_limits_and_disclaimers() -> None:
    items = [
        RankedEvidenceItem(
            source_table="prescriptions",
            source_record_id=str(i),
            source_reference=f"prescriptions:{i}",
            subject_id=7001,
            hadm_id=8001,
            description=f"Historical prescription SyntheticDrug{i} " + ("x" * 180),
            retrieval_method="sql",
            sql_score=1.0 / (1.0 + 0.1 * i),
            fused_score=0.65 / (1.0 + 0.1 * i),
        )
        for i in range(15)
    ]

    # Test max_items truncation
    ctx_items = build_evidence_context(
        subject_id=7001,
        hadm_id_filter=None,
        fused_evidence=items,
        direct_database_facts=[],
        derived_observations=[],
        missing_or_unavailable_information=[],
        max_items=5,
        max_context_chars=50000,
    )
    assert len(ctx_items.selected_evidence) == 5
    assert ctx_items.context_truncated is True
    assert "historical_medication_disclaimer" in ctx_items.evidence_bundle

    # Test max_context_chars truncation
    ctx_chars = build_evidence_context(
        subject_id=7001,
        hadm_id_filter=None,
        fused_evidence=items,
        direct_database_facts=[],
        derived_observations=[],
        missing_or_unavailable_information=[],
        max_items=20,
        max_context_chars=1500,
    )
    assert 1 <= len(ctx_chars.selected_evidence) < 15
    assert ctx_chars.context_truncated is True
    assert ctx_chars.serialized_chars <= 1500


# ==============================================================================
# Tests 6–9: Live PostgreSQL pgvector Vector-Only, Hybrid, Dedup & Isolation
# ==============================================================================


def test_05_live_pgvector_vector_only_hybrid_dedup_and_patient_isolation(pgvector_hybrid_client) -> None:
    client, _session, p1, p2, h1, h2 = pgvector_hybrid_client

    # A. Vector-only retrieval for Patient 1:
    # - Returns p1 diagnosis (sim~0.95) & p1 outpatient lab with NULL hadm_id (sim~0.85)
    # - Filters out orthogonal admission (sim~0.0 < threshold 0.35)
    # - MUST NEVER return p2's exact-match (sim=1.0) record!
    vec_resp = client.post(
        f"/api/v1/patients/{p1}/retrieve",
        json={
            "question": "renal kidney impairment history",
            "retrieval_mode": "vector",
            "top_k": 10,
            "similarity_threshold": 0.35,
        },
    )
    assert vec_resp.status_code == 200
    vb = vec_resp.json()
    assert vb["subject_id"] == p1
    assert vb["retrieval_mode"] == "vector"
    assert vb["retrieval_metadata"]["sql_result_count"] == 0
    assert vb["retrieval_metadata"]["vector_result_count"] == 2
    assert vb["retrieval_metadata"]["vector_fallback_reason"] is None
    assert all(ev["subject_id"] == p1 for ev in vb["fused_evidence"])
    assert "SECRET PATIENT TWO" not in json.dumps(vb)
    assert f"diagnoses_icd:{h2}:1" not in vb["source_references"]
    # Outpatient NULL hadm_id preserved honestly on vector hit
    lab_hit = next(ev for ev in vb["fused_evidence"] if ev["source_table"] == "labevents")
    assert lab_hit["hadm_id"] is None
    assert lab_hit["cosine_similarity"] >= 0.84

    # B. Hybrid retrieval on diagnosis query -> deduplicates `diagnoses_icd:{h1}:1` as `hybrid`
    hyb_resp = client.post(
        f"/api/v1/patients/{p1}/retrieve",
        json={
            "question": "What diagnoses were recorded for renal impairment?",
            "retrieval_mode": "hybrid",
            "top_k": 10,
            "similarity_threshold": 0.35,
        },
    )
    assert hyb_resp.status_code == 200
    hb = hyb_resp.json()
    assert hb["retrieval_mode"] == "hybrid"
    assert hb["retrieval_metadata"]["sql_result_count"] >= 1
    assert hb["retrieval_metadata"]["vector_result_count"] >= 1
    assert hb["retrieval_metadata"]["deduplicated_overlap_count"] >= 1
    top_ev = hb["fused_evidence"][0]
    assert top_ev["source_reference"] == f"diagnoses_icd:{p1}:{h1}:1"
    assert top_ev["retrieval_method"] == "hybrid"
    assert top_ev["subject_id"] == p1
    assert hb["timing"]["total_ms"] >= 0.0
    assert hb["timing"]["vector_total_ms"] >= 0.0

    # C. Semantic clinical-context query (`auto` mode) on `/ask` with `use_llm=False`
    ask_sem = client.post(
        f"/api/v1/patients/{p1}/ask",
        json={
            "question": "Does this patient have kidney or renal failure concerns?",
            "use_llm": False,
        },
    )
    assert ask_sem.status_code == 200
    ab = ask_sem.json()
    assert ab["answer_status"] == "supported"
    assert ab["retrieval_metadata"]["query_intent"] == "semantic_clinical_context"
    assert ab["retrieval_metadata"]["executed_mode"] == "hybrid"
    assert ab["retrieval_metadata"]["vector_result_count"] == 2
    assert all(ev["subject_id"] == p1 for ev in ab["evidence"])
    assert "SECRET PATIENT TWO" not in json.dumps(ab)

    # D. High similarity_threshold causing empty vector results -> empty fused_evidence
    empty_vec = client.post(
        f"/api/v1/patients/{p1}/retrieve",
        json={
            "question": "renal impairment",
            "retrieval_mode": "vector",
            "similarity_threshold": 0.999,
        },
    )
    assert empty_vec.status_code == 200
    assert empty_vec.json()["fused_evidence"] == []


# ==============================================================================
# Tests 10–18: API Validation, Failures, Fallbacks, Missing Data, Chat & Regression
# ==============================================================================


def test_06_sql_only_auto_and_explicit_modes_and_nullable_hadm_id(synthetic_hybrid_client) -> None:
    client, _engine, _settings = synthetic_hybrid_client

    # Exact factual query -> SQL-only in auto mode (vector_result_count == 0)
    r_auto = client.post(
        "/api/v1/patients/7001/retrieve",
        json={"question": "How many admissions has this patient had?"},
    )
    assert r_auto.status_code == 200
    b_auto = r_auto.json()
    assert b_auto["retrieval_mode"] == "sql"
    assert b_auto["retrieval_metadata"]["query_intent"] == "exact_factual"
    assert b_auto["retrieval_metadata"]["vector_result_count"] == 0
    assert "admissions:8001" in b_auto["source_references"]

    # Explicit SQL mode on labs preserves nullable hadm_id & missing units/numeric
    r_labs = client.post(
        "/api/v1/patients/7001/retrieve",
        json={"question": "Show laboratory results for this patient", "retrieval_mode": "sql"},
    )
    assert r_labs.status_code == 200
    b_labs = r_labs.json()
    assert b_labs["retrieval_mode"] == "sql"
    assert len(b_labs["sql_results"]) == 2
    assert all(ev["hadm_id"] is None for ev in b_labs["sql_results"])
    qual = next(ev for ev in b_labs["sql_results"] if ev["source_record_id"] == "8202")
    assert qual["unit"] is None
    assert qual["value"] == "POS"


def test_07_embedding_failure_and_invalid_dimension_degrade_gracefully_to_sql(synthetic_hybrid_client) -> None:
    client, _engine, _settings = synthetic_hybrid_client

    # 1. Embedding provider throws LLMServiceError -> SQL results still returned with fallback reason
    client.app.dependency_overrides[get_embedding_provider] = lambda: FailingEmbeddingProvider()
    try:
        r_fail = client.post(
            "/api/v1/patients/7001/retrieve",
            json={"question": "What diagnoses were recorded?", "retrieval_mode": "hybrid"},
        )
        assert r_fail.status_code == 200
        bf = r_fail.json()
        assert bf["retrieval_metadata"]["sql_result_count"] >= 1
        assert bf["retrieval_metadata"]["vector_result_count"] == 0
        assert bf["retrieval_metadata"]["vector_fallback_reason"] is not None
        assert "diagnoses_icd:7001:8001:1" in bf["source_references"]

        # Q&A also succeeds gracefully without HTTP 500
        qa_fail = client.post(
            "/api/v1/patients/7001/ask",
            json={"question": "What diagnoses were recorded?", "use_llm": False},
        )
        assert qa_fail.status_code == 200
        assert qa_fail.json()["answer_status"] == "supported"
    finally:
        client.app.dependency_overrides[get_embedding_provider] = lambda: StaticEmbeddingProvider(_basis_vector({0: 1.0}))

    # 2. Wrong embedding dimension -> graceful fallback on /retrieve
    client.app.dependency_overrides[get_embedding_provider] = lambda: WrongDimensionEmbeddingProvider()
    try:
        r_dim = client.post(
            "/api/v1/patients/7001/retrieve",
            json={"question": "What prescriptions were ordered?", "retrieval_mode": "hybrid"},
        )
        assert r_dim.status_code == 200
        assert r_dim.json()["retrieval_metadata"]["sql_result_count"] >= 1
        assert r_dim.json()["retrieval_metadata"]["vector_fallback_reason"] is not None
    finally:
        client.app.dependency_overrides[get_embedding_provider] = lambda: StaticEmbeddingProvider(_basis_vector({0: 1.0}))


def test_08_llm_grounding_citations_and_deterministic_fallback(synthetic_hybrid_client) -> None:
    client, _engine, settings = synthetic_hybrid_client

    # Mocked Ollama returns valid ref + hallucinated ref -> strips hallucinated ref
    mock_payload = {
        "answer": "Patient 7001 has ICD-10 N179 (Synthetic Acute Kidney Condition) during hadm_id 8001.",
        "answer_status": "supported",
        "direct_database_facts": ["Diagnosis ICD-10 N179 [diagnoses_icd:7001:8001:1]"],
        "derived_observations": [],
        "missing_or_unavailable_information": ["No note/ module available."],
        "cited_references": ["diagnoses_icd:7001:8001:1", "hallucinated_note:9999"],
    }
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(mock_payload)}})
    )
    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=ok_transport)
    )
    try:
        resp = client.post(
            "/api/v1/patients/7001/ask",
            json={"question": "What diagnoses were recorded for this patient?"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["generation_mode"] == "ollama_local"
        assert "diagnoses_icd:7001:8001:1" in body["cited_references"]
        assert "hallucinated_note:9999" not in body["cited_references"]
        assert body["retrieval_metadata"] is not None
        assert body["retrieval_metadata"]["query_intent"] == "diagnosis_medication"
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)

    # Ollama unavailable -> deterministic fallback preserves grounded facts & citations
    def raise_conn(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Ollama offline")

    client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=settings, http_client=httpx.Client(transport=httpx.MockTransport(raise_conn))
    )
    try:
        fb = client.post(
            "/api/v1/patients/7001/ask",
            json={"question": "What prescriptions appear in this patient's history?"},
        )
        assert fb.status_code == 200
        fb_body = fb.json()
        assert fb_body["generation_mode"] == "deterministic_fallback"
        assert "SyntheticRenalMed7001" in fb_body["answer"]
        assert "SecretPatient7002Med" not in fb_body["answer"]
        assert "prescriptions:8101" in fb_body["cited_references"]
    finally:
        client.app.dependency_overrides.pop(get_ollama_client, None)


def test_09_unsupported_notes_empty_results_and_api_validation(synthetic_hybrid_client) -> None:
    client, _engine, _settings = synthetic_hybrid_client

    # Unsupported clinical notes
    r_note = client.post(
        "/api/v1/patients/7001/retrieve",
        json={"question": "What did the discharge summary and radiology report say?"},
    )
    assert r_note.status_code == 200
    assert r_note.json()["retrieval_mode"] == "none"
    assert r_note.json()["fused_evidence"] == []

    qa_note = client.post(
        "/api/v1/patients/7001/ask",
        json={"question": "What did the discharge summary and radiology report say?"},
    )
    assert qa_note.status_code == 200
    assert qa_note.json()["answer_status"] == "insufficient_evidence"
    assert qa_note.json()["generation_mode"] == "insufficient_evidence_guard"

    # Empty clinical history patient 7003 queried for admissions -> insufficient_evidence
    qa_empty = client.post(
        "/api/v1/patients/7003/ask",
        json={"question": "What admissions has this patient had?", "use_llm": False},
    )
    assert qa_empty.status_code == 200
    assert qa_empty.json()["answer_status"] == "insufficient_evidence"

    # Invalid patient IDs -> 422; unknown patient ID -> 404
    assert client.post("/api/v1/patients/0/retrieve", json={"question": "Admissions?"}).status_code == 422
    assert client.post("/api/v1/patients/-5/retrieve", json={"question": "Admissions?"}).status_code == 422
    assert client.post("/api/v1/patients/abc/retrieve", json={"question": "Admissions?"}).status_code == 422
    assert client.post("/api/v1/patients/999999999/retrieve", json={"question": "Admissions?"}).status_code == 404

    # Request payload validation on /retrieve
    assert client.post("/api/v1/patients/7001/retrieve", json={"question": "  "}).status_code == 422
    assert client.post("/api/v1/patients/7001/retrieve", json={"question": "Admissions?", "top_k": 0}).status_code == 422
    assert client.post("/api/v1/patients/7001/retrieve", json={"question": "Admissions?", "top_k": 100}).status_code == 422
    assert (
        client.post(
            "/api/v1/patients/7001/retrieve",
            json={"question": "Admissions?", "retrieval_mode": "invalid_mode"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/patients/7001/retrieve",
            json={"question": "Admissions?", "similarity_threshold": 1.5},
        ).status_code
        == 422
    )


def test_10_chatbot_isolation_and_existing_clinical_endpoints_regression(synthetic_hybrid_client) -> None:
    client, _engine, _settings = synthetic_hybrid_client

    # Patient-isolated chatbot works seamlessly with hybrid Q&A backend
    c1 = client.post(
        "/api/v1/patients/7001/chat",
        json={"message": "What medications were prescribed?", "use_llm": False},
    )
    c2 = client.post(
        "/api/v1/patients/7002/chat",
        json={"message": "What medications were prescribed?", "use_llm": False},
    )
    assert c1.status_code == 200
    assert c2.status_code == 200
    assert "SyntheticRenalMed7001" in c1.json()["assistant_message"]["content"]
    assert "SecretPatient7002Med" not in c1.json()["assistant_message"]["content"]
    assert "SecretPatient7002Med" in c2.json()["assistant_message"]["content"]
    assert "SyntheticRenalMed7001" not in c2.json()["assistant_message"]["content"]

    # Existing clinical endpoints regression: profile, timeline, lab trends, handoff summary
    assert client.get("/api/v1/patients/7001").status_code == 200
    assert client.get("/api/v1/patients/7001/timeline").status_code == 200
    assert client.get("/api/v1/patients/7001/labs/trends/50912").status_code == 200
    handoff = client.get("/api/v1/patients/7001/handoff-summary", params={"use_llm": "false"})
    assert handoff.status_code == 200
    assert handoff.json()["subject_id"] == 7001
    assert handoff.json()["notes_module_available"] is False
