"""Comprehensive Pytest suite for CLARA Phase 4B Clinical Embedding Generation & Storage.

Covers:
1. Unit tests: deterministic null-preserving clinical text builders across all 10 source tables
   (never fabricates missing fields, preserves NULL hadm_id and string ICD/NDC/GSN codes).
2. Dimension & finiteness validation (rejects 384-dim, 769-dim, NaN, Inf).
3. Local-only privacy guard (blocks non-local embedding endpoint when ALLOW_EXTERNAL_LLM=false).
4. Integration + idempotency + resumability (re-running skips existing; --force upserts with 0 duplicates).
5. Failure recovery (transient Ollama error recovers via retry; persistent batch error allows resume).
6. Privacy-safe logging (verifies zero clinical text appears in emitted log records).
7. Coverage reporting by source table (distinct patients, eligible vs embedded counts).
8. Live PostgreSQL pgvector patient-scoped cosine search (`search_patient_embeddings`) isolation.
"""

from __future__ import annotations

import logging
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.core.config import AppSettings
from backend.core.exceptions import LLMServiceError
from backend.db.config import get_db_settings
from backend.db.models import (
    Admission,
    Base,
    ClinicalEmbedding,
    DIcdDiagnosis,
    DIcdProcedure,
    DItem,
    DLabItem,
    DiagnosisIcd,
    DrgCode,
    IcuProcedureEvent,
    IcuStay,
    LabEvent,
    MicrobiologyEvent,
    Patient,
    Prescription,
    ProcedureIcd,
    Service,
)
from backend.db.session import check_db_connection, create_db_engine
from backend.retrieval.clinical_text_builder import (
    SUPPORTED_EMBEDDING_TABLES,
    count_eligible_records,
    extract_clinical_documents,
)
from backend.retrieval.embedding_pipeline import (
    ClinicalEmbeddingPipeline,
    EmbeddingValidationError,
    get_embedding_coverage,
    search_patient_embeddings,
    validate_embedding_vector,
)
from backend.retrieval.embeddings import EmbeddingProvider, OllamaEmbeddingProvider


class _StubEmbeddingProvider(EmbeddingProvider):
    """Deterministic local stub returning normalized 768-dim vectors without network calls."""

    def __init__(self, *, dims: int = 768, fail_times: int = 0, always_fail_batch: int | None = None) -> None:
        self._dims = dims
        self._fail_times = fail_times
        self._always_fail_batch = always_fail_batch
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return "stub_local"

    @property
    def model_name(self) -> str:
        return "nomic-embed-text:latest"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self._fail_times > 0:
            self._fail_times -= 1
            raise LLMServiceError("Transient local Ollama timeout.", code="embedding_timeout")
        if self._always_fail_batch is not None and self.calls == self._always_fail_batch:
            raise LLMServiceError("Simulated batch outage.", code="embedding_unreachable")
        out: list[list[float]] = []
        for idx, _txt in enumerate(texts):
            v = [0.0] * self._dims
            v[idx % self._dims] = 1.0
            out.append(v)
        return out


@pytest.fixture()
def synthetic_db_session():
    """In-memory SQLite clinical fixture covering all 10 supported embedding source tables."""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        db.add_all(
            [
                DIcdDiagnosis(icd_code="042", icd_version=9, long_title="Synthetic Diagnosis Alpha"),
                DIcdProcedure(icd_code="0016", icd_version=9, long_title="Synthetic Procedure Alpha"),
                DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"),
                DLabItem(itemid=50800, label="Qualitative Test", fluid="Urine", category="Chemistry"),
                DItem(
                    itemid=225401,
                    label="Synthetic Bedside Line",
                    abbreviation="SBL",
                    linksto="procedureevents",
                    category="Access Lines",
                    param_type="Processes",
                ),
            ]
        )
        db.add_all(
            [
                Patient(subject_id=200, gender="F", anchor_age=61, anchor_year=2150, anchor_year_group="2014 - 2016", dod=None),
                Patient(subject_id=201, gender="M", anchor_age=55, anchor_year=2152, anchor_year_group="2017 - 2019", dod=None),
            ]
        )
        db.flush()
        db.add_all(
            [
                Admission(
                    hadm_id=20001,
                    subject_id=200,
                    admittime=datetime(2150, 3, 1, 8, 0),
                    dischtime=datetime(2150, 3, 5, 14, 0),
                    deathtime=None,
                    admission_type="EW EMER.",
                    admission_location="EMERGENCY ROOM",
                    discharge_location=None,  # Deliberate NULL to test null preservation
                    insurance="Medicare",
                    language="ENGLISH",
                    race="UNKNOWN",
                    hospital_expire_flag=0,
                ),
                Admission(
                    hadm_id=20101,
                    subject_id=201,
                    admittime=datetime(2152, 4, 1, 10, 0),
                    dischtime=datetime(2152, 4, 4, 15, 0),
                    admission_type="ELECTIVE",
                    admission_location="CLINIC REFERRAL",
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
                DiagnosisIcd(subject_id=200, hadm_id=20001, seq_num=1, icd_code="042", icd_version=9),
                DiagnosisIcd(subject_id=201, hadm_id=20101, seq_num=1, icd_code="042", icd_version=9),
                DrgCode(subject_id=200, hadm_id=20001, drg_type="HCFA", drg_code="001", description="Synthetic DRG Group"),
                Prescription(
                    prescription_id=8001,
                    subject_id=200,
                    hadm_id=20001,
                    pharmacy_id=9001,
                    starttime=datetime(2150, 3, 1, 10, 0),
                    stoptime=None,
                    drug_type="MAIN",
                    drug="Synthetic Med SecretMarkerXYZ",
                    ndc="00093005801",
                    gsn="001234",
                    route="PO",
                ),
                ProcedureIcd(subject_id=200, hadm_id=20001, seq_num=1, chartdate=date(2150, 3, 2), icd_code="0016", icd_version=9),
                IcuStay(
                    stay_id=40001,
                    subject_id=200,
                    hadm_id=20001,
                    first_careunit="MICU",
                    last_careunit="MICU",
                    intime=datetime(2150, 3, 1, 12, 0),
                    outtime=datetime(2150, 3, 3, 12, 0),
                    los=2.0,
                ),
                IcuProcedureEvent(
                    procedureevent_id=60001,
                    subject_id=200,
                    hadm_id=20001,
                    stay_id=40001,
                    starttime=datetime(2150, 3, 1, 13, 0),
                    endtime=datetime(2150, 3, 2, 13, 0),
                    storetime=datetime(2150, 3, 2, 13, 5),
                    itemid=225401,
                    value=1.0,
                    valueuom="unit",
                    orderid=1,
                    linkorderid=1,
                    ordercategoryname="Access Lines",
                    ordercategorydescription="Continuous",
                    patientweight=70.0,
                    statusdescription="FinishedRunning",
                    originalamount=1.0,
                    originalrate=1.0,
                ),
                MicrobiologyEvent(
                    microevent_id=70001,
                    subject_id=200,
                    hadm_id=None,  # Deliberate NULL hadm_id
                    micro_specimen_id=11,
                    chartdate=date(2150, 3, 2),
                    spec_itemid=1,
                    spec_type_desc="BLOOD CULTURE",
                    test_seq=1,
                    test_itemid=2,
                    test_name="BLOOD CULTURE",
                    org_name=None,
                ),
                Service(
                    subject_id=200,
                    hadm_id=20001,
                    transfertime=datetime(2150, 3, 1, 8, 5),
                    prev_service=None,
                    curr_service="MED",
                ),
                LabEvent(
                    labevent_id=90001,
                    subject_id=200,
                    hadm_id=20001,
                    specimen_id=100,
                    itemid=50912,
                    charttime=datetime(2150, 3, 1, 9, 0),
                    value="1.4",
                    valuenum=1.4,
                    valueuom="mg/dL",
                    flag="abnormal",
                ),
                LabEvent(
                    labevent_id=90002,
                    subject_id=200,
                    hadm_id=None,  # Deliberate NULL hadm_id and NULL valuenum
                    specimen_id=101,
                    itemid=50800,
                    charttime=datetime(2150, 3, 2, 9, 0),
                    value="NEGATIVE",
                    valuenum=None,
                    valueuom=None,
                ),
            ]
        )
        db.commit()
        yield db

    engine.dispose()


def test_text_builder_covers_all_10_tables_and_preserves_nulls_and_codes(synthetic_db_session: Session) -> None:
    docs = extract_clinical_documents(synthetic_db_session)
    tables_present = {d.source_table for d in docs}
    assert tables_present == set(SUPPORTED_EMBEDDING_TABLES)

    # Leading-zero ICD/NDC/GSN/DRG codes preserved as text
    diag_doc = next(d for d in docs if d.source_table == "diagnoses_icd" and d.subject_id == 200)
    assert "ICD-9 code 042" in diag_doc.content_text
    assert "Patient: 200" in diag_doc.content_text

    rx_doc = next(d for d in docs if d.source_table == "prescriptions")
    assert "NDC=00093005801" in rx_doc.content_text
    assert "GSN=001234" in rx_doc.content_text
    assert "Historical inpatient medication order" in rx_doc.content_text
    assert "Stop: not recorded" in rx_doc.content_text

    # NULL hadm_id and NULL discharge_location preserved honestly
    adm_doc = next(d for d in docs if d.source_table == "admissions" and d.subject_id == 200)
    assert "to not recorded" in adm_doc.content_text

    micro_doc = next(d for d in docs if d.source_table == "microbiologyevents")
    assert micro_doc.hadm_id is None
    assert "Admission: NULL (unlinked)" in micro_doc.content_text
    assert "no organism recorded" in micro_doc.content_text

    # Non-numeric lab preserves NULL valuenum without converting to 0
    qual_lab = next(d for d in docs if d.source_table == "labevents" and d.source_record_id == "200:50800")
    assert "No numeric measurements recorded" in qual_lab.content_text

    # Eligible counts match extracted docs
    eligible = count_eligible_records(synthetic_db_session)
    assert sum(eligible.values()) == len(docs)


def test_dimension_validation_and_external_endpoint_guard() -> None:
    good = validate_embedding_vector([0.0] * 768, expected_dimension=768)
    assert len(good) == 768

    with pytest.raises(EmbeddingValidationError):
        validate_embedding_vector([0.0] * 384, expected_dimension=768)
    with pytest.raises(EmbeddingValidationError):
        validate_embedding_vector([0.0] * 769, expected_dimension=768)
    with pytest.raises(EmbeddingValidationError):
        validate_embedding_vector([float("nan")] + [0.0] * 767, expected_dimension=768)
    with pytest.raises(EmbeddingValidationError):
        validate_embedding_vector([float("inf")] + [0.0] * 767, expected_dimension=768)

    # Local-only privacy guard blocks external URLs when ALLOW_EXTERNAL_LLM=false
    ext_cfg = AppSettings(
        ollama_base_url="https://api.external-example.com",
        allow_external_llm=False,
    )
    provider = OllamaEmbeddingProvider(settings=ext_cfg)
    with pytest.raises(LLMServiceError) as exc_info:
        provider.embed_texts(["synthetic prompt"])
    assert exc_info.value.code == "external_embedding_blocked"


def test_pipeline_idempotency_resumability_retry_and_safe_logging(
    synthetic_db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="clara.retrieval.embedding_pipeline")

    # 1. Transient failure recovers cleanly on retry
    stub_retry = _StubEmbeddingProvider(dims=768, fail_times=1)
    pipe = ClinicalEmbeddingPipeline(
        synthetic_db_session,
        provider=stub_retry,
        batch_size=2,
        max_retries=3,
        retry_backoff_seconds=0.0,
    )
    res1 = pipe.run(tables=["admissions", "prescriptions", "diagnoses_icd"])
    assert res1.total_failed_records == 0
    assert res1.total_embedded == 5  # 2 admissions + 1 rx + 2 diagnoses
    assert res1.total_skipped == 0

    # Privacy-safe logging check: clinical marker text MUST NEVER appear in logs
    combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "SecretMarkerXYZ" not in combined_logs

    # 2. Re-running without force skips all existing (resumability & zero duplicates)
    res2 = pipe.run(tables=["admissions", "prescriptions", "diagnoses_icd"])
    assert res2.total_embedded == 0
    assert res2.total_skipped == 5

    # 3. Re-running with force upserts cleanly with zero duplicates
    res3 = pipe.run(tables=["admissions", "prescriptions", "diagnoses_icd"], force=True)
    assert res3.total_embedded == 5
    total_rows = int(
        synthetic_db_session.execute(select(func.count()).select_from(ClinicalEmbedding)).scalar_one()
    )
    assert total_rows == 5

    # 4. Partial batch failure followed by clean resume finishes remaining records
    failing_stub = _StubEmbeddingProvider(dims=768, always_fail_batch=1)
    pipe_fail = ClinicalEmbeddingPipeline(
        synthetic_db_session,
        provider=failing_stub,
        batch_size=1,
        max_retries=1,
        retry_backoff_seconds=0.0,
    )
    res_fail = pipe_fail.run(tables=["labevents"])
    assert res_fail.total_failed_records == 1
    assert res_fail.total_embedded == 1  # 2nd batch succeeded

    # Resume with healthy stub -> embeds ONLY the 1 previously failed record
    res_resume = pipe.run(tables=["labevents"])
    assert res_resume.total_skipped == 1
    assert res_resume.total_embedded == 1
    assert res_resume.total_failed_records == 0

    # 5. Wrong dimension returned by provider fails validation cleanly without inserting
    bad_dim_pipe = ClinicalEmbeddingPipeline(
        synthetic_db_session,
        provider=_StubEmbeddingProvider(dims=384),
        batch_size=2,
        max_retries=2,
        retry_backoff_seconds=0.0,
    )
    res_bad = bad_dim_pipe.run(tables=["icustays"])
    assert res_bad.total_failed_records == 1
    assert res_bad.total_embedded == 0

    # 6. Coverage report reflects accurate counts by source table
    cov = get_embedding_coverage(
        synthetic_db_session,
        embedding_model="nomic-embed-text:latest",
        tables=["admissions", "prescriptions", "diagnoses_icd", "labevents", "icustays"],
    )
    by_tbl = {r.source_table: r for r in cov.by_table}
    assert by_tbl["admissions"].coverage_pct == 100.0
    assert by_tbl["labevents"].coverage_pct == 100.0
    assert by_tbl["icustays"].embedded_count == 0
    assert cov.notes_module_available is False


def test_live_pgvector_search_patient_embeddings_isolation() -> None:
    """Verify `search_patient_embeddings` enforces strict patient isolation on live PostgreSQL."""
    engine = create_db_engine(get_db_settings())
    try:
        check_db_connection(engine)
    except OperationalError as exc:
        engine.dispose()
        pytest.skip(f"Local PostgreSQL unavailable: {type(exc).__name__}")

    try:
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                sids = conn.execute(
                    text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 2;")
                ).scalars().all()
                assert len(sids) == 2
                sid_a, sid_b = int(sids[0]), int(sids[1])
                session = Session(bind=conn)

                q_vec = [1.0] + [0.0] * 767
                a_vec = [0.7, 0.7141428] + [0.0] * 766
                session.add_all(
                    [
                        ClinicalEmbedding(
                            subject_id=sid_a,
                            source_table="phase4b_iso_test",
                            source_record_id="a1",
                            content_reference="phase4b_iso_test:a1",
                            content_text="Synthetic record for Patient A",
                            embedding_model="nomic-embed-text:latest",
                            embedding_dimension=768,
                            embedding=a_vec,
                            metadata_json={},
                        ),
                        ClinicalEmbedding(
                            subject_id=sid_b,
                            source_table="phase4b_iso_test",
                            source_record_id="b1",
                            content_reference="phase4b_iso_test:b1",
                            content_text="Synthetic exact-match record for Patient B",
                            embedding_model="nomic-embed-text:latest",
                            embedding_dimension=768,
                            embedding=q_vec,
                            metadata_json={},
                        ),
                    ]
                )
                session.flush()

                hits_a = search_patient_embeddings(
                    session,
                    subject_id=sid_a,
                    query_embedding=q_vec,
                    top_k=5,
                    source_tables=["phase4b_iso_test"],
                )
                assert len(hits_a) == 1
                assert hits_a[0][0].subject_id == sid_a
                assert hits_a[0][0].source_record_id == "a1"
            finally:
                trans.rollback()
    finally:
        engine.dispose()
