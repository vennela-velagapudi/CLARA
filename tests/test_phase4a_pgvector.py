"""Automated Pytest suite for CLARA Phase 4A: PostgreSQL pgvector(768) verification.

Verifies against the live local PostgreSQL 16 + pgvector container on 127.0.0.1:5433
without leaving any synthetic rows in `clinical_embeddings` (all write tests roll back):
1. `vector` extension is enabled, `clinical_embeddings.embedding` is `vector(768)`,
   and the HNSW cosine index (`vector_cosine_ops`) is present.
2. 768-dimensional vector insertion and cosine (`<=>`) / L2 (`<->`) similarity retrieval work.
3. Dimension validation rejects non-768 vectors (384-dim and 769-dim).
4. Patient-scoped vector filtering (`WHERE subject_id = :sid`) strictly prevents cross-patient leakage.
5. `/api/v1/health/database` accurately reports `vector_search_ready=True` and `pgvector` version.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DataError, OperationalError
from sqlalchemy.orm import Session

from backend.db.config import get_db_settings
from backend.db.models import ClinicalEmbedding
from backend.db.session import check_db_connection, check_pgvector_status, create_db_engine
from backend.main import create_app
from backend.retrieval.embeddings import inspect_vector_storage_status


def _unit_vec(index: int, dims: int = 768) -> list[float]:
    vec = [0.0] * dims
    vec[index] = 1.0
    return vec


@pytest.fixture(scope="module")
def pg_engine():
    engine = create_db_engine(get_db_settings())
    try:
        check_db_connection(engine)
    except OperationalError as exc:
        engine.dispose()
        pytest.skip(f"Local PostgreSQL database unavailable: {type(exc).__name__}")
    yield engine
    engine.dispose()


def test_01_pgvector_extension_vector_768_and_hnsw_index(pg_engine) -> None:
    pgv = check_pgvector_status(pg_engine)
    assert pgv["available_on_server"] is True
    assert pgv["enabled_in_database"] is True
    assert pgv["enabled_version"] is not None
    assert pgv["clinical_embeddings_vector_column_type"] == "vector"

    storage_status = inspect_vector_storage_status(pg_engine)
    assert storage_status.vector_search_ready is True
    assert storage_status.pgvector_enabled_version == pgv["enabled_version"]

    with pg_engine.connect() as conn:
        formatted_type = conn.execute(
            text(
                "SELECT format_type(a.atttypid, a.atttypmod) "
                "FROM pg_attribute a "
                "JOIN pg_class c ON c.oid = a.attrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = 'clinical_embeddings' "
                "AND a.attname = 'embedding';"
            )
        ).scalar_one()
        assert formatted_type == "vector(768)"

        index_def = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename = 'clinical_embeddings' "
                "AND indexname = 'ix_clinical_embeddings_embedding_hnsw_cosine';"
            )
        ).scalar_one_or_none()
        assert index_def is not None
        assert "USING hnsw" in index_def
        assert "vector_cosine_ops" in index_def


def test_02_vector_768_insertion_and_cosine_similarity_retrieval(pg_engine) -> None:
    with pg_engine.connect() as conn:
        trans = conn.begin()
        try:
            sid = int(conn.execute(text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 1;")).scalar_one())
            session = Session(bind=conn)
            v_exact = _unit_vec(0, 768)
            v_near = [0.8, 0.6] + [0.0] * 766
            v_ortho = _unit_vec(1, 768)

            session.add_all(
                [
                    ClinicalEmbedding(
                        subject_id=sid,
                        source_table="synthetic_test",
                        source_record_id="vec_ortho",
                        content_reference="synthetic_test:vec_ortho",
                        content_text="Synthetic orthogonal test entry",
                        embedding_model="nomic-embed-text:latest",
                        embedding_dimension=768,
                        embedding=v_ortho,
                        metadata_json={"test": True},
                    ),
                    ClinicalEmbedding(
                        subject_id=sid,
                        source_table="synthetic_test",
                        source_record_id="vec_near",
                        content_reference="synthetic_test:vec_near",
                        content_text="Synthetic near test entry",
                        embedding_model="nomic-embed-text:latest",
                        embedding_dimension=768,
                        embedding=v_near,
                        metadata_json={"test": True},
                    ),
                    ClinicalEmbedding(
                        subject_id=sid,
                        source_table="synthetic_test",
                        source_record_id="vec_exact",
                        content_reference="synthetic_test:vec_exact",
                        content_text="Synthetic exact test entry",
                        embedding_model="nomic-embed-text:latest",
                        embedding_dimension=768,
                        embedding=v_exact,
                        metadata_json={"test": True},
                    ),
                ]
            )
            session.flush()

            cos_dist = ClinicalEmbedding.embedding.cosine_distance(v_exact).label("cos_dist")
            l2_dist = ClinicalEmbedding.embedding.l2_distance(v_exact).label("l2_dist")
            stmt = (
                select(ClinicalEmbedding.source_record_id, cos_dist, l2_dist)
                .where(
                    ClinicalEmbedding.subject_id == sid,
                    ClinicalEmbedding.source_table == "synthetic_test",
                )
                .order_by(cos_dist.asc())
            )
            rows = session.execute(stmt).all()
            assert [r[0] for r in rows] == ["vec_exact", "vec_near", "vec_ortho"]
            assert abs(float(rows[0][1])) < 1e-6
            assert 0.19 < float(rows[1][1]) < 0.21
            assert abs(float(rows[2][1]) - 1.0) < 1e-6
            assert abs(float(rows[0][2])) < 1e-6
        finally:
            trans.rollback()


def test_03_vector_dimension_validation_rejects_wrong_dimensions(pg_engine) -> None:
    with pg_engine.connect() as conn:
        trans = conn.begin()
        try:
            sid = int(conn.execute(text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 1;")).scalar_one())
            for bad_dims in (384, 769):
                sp = conn.begin_nested()
                session = Session(bind=conn)
                session.add(
                    ClinicalEmbedding(
                        subject_id=sid,
                        source_table="synthetic_test",
                        source_record_id=f"bad_{bad_dims}",
                        content_reference=f"synthetic_test:bad_{bad_dims}",
                        content_text="Synthetic wrong dimension entry",
                        embedding_model="nomic-embed-text:latest",
                        embedding_dimension=bad_dims,
                        embedding=_unit_vec(0, bad_dims),
                        metadata_json={"test": True},
                    )
                )
                with pytest.raises(DataError):
                    session.flush()
                sp.rollback()
        finally:
            trans.rollback()


def test_04_patient_specific_vector_filtering_prevents_cross_patient_leakage(pg_engine) -> None:
    with pg_engine.connect() as conn:
        count_before = int(conn.execute(text("SELECT COUNT(*) FROM clinical_embeddings;")).scalar_one())

    with pg_engine.connect() as conn:
        trans = conn.begin()
        try:
            subjects = conn.execute(
                text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 2;")
            ).scalars().all()
            assert len(subjects) == 2
            sid_a, sid_b = int(subjects[0]), int(subjects[1])
            assert sid_a != sid_b
            session = Session(bind=conn)
            query_vec = _unit_vec(0, 768)
            patient_a_vec = [0.6, 0.8] + [0.0] * 766
            # Patient B has an exact 0.0-distance match, which MUST NOT appear when querying Patient A
            session.add_all(
                [
                    ClinicalEmbedding(
                        subject_id=sid_a,
                        source_table="synthetic_test",
                        source_record_id="patient_a_rec",
                        content_reference="synthetic_test:patient_a_rec",
                        content_text="Synthetic record scoped to Patient A",
                        embedding_model="nomic-embed-text:latest",
                        embedding_dimension=768,
                        embedding=patient_a_vec,
                        metadata_json={},
                    ),
                    ClinicalEmbedding(
                        subject_id=sid_b,
                        source_table="synthetic_test",
                        source_record_id="patient_b_rec",
                        content_reference="synthetic_test:patient_b_rec",
                        content_text="Synthetic record scoped to Patient B",
                        embedding_model="nomic-embed-text:latest",
                        embedding_dimension=768,
                        embedding=query_vec,
                        metadata_json={},
                    ),
                ]
            )
            session.flush()

            cos_dist = ClinicalEmbedding.embedding.cosine_distance(query_vec)
            results_a = session.execute(
                select(ClinicalEmbedding)
                .where(
                    ClinicalEmbedding.subject_id == sid_a,
                    ClinicalEmbedding.source_table == "synthetic_test",
                )
                .order_by(cos_dist.asc())
                .limit(5)
            ).scalars().all()

            assert len(results_a) == 1
            assert results_a[0].subject_id == sid_a
            assert results_a[0].source_record_id == "patient_a_rec"
            assert all(r.subject_id == sid_a for r in results_a)
        finally:
            trans.rollback()

    # Confirm zero synthetic test rows persisted (row count unchanged after rollback)
    with pg_engine.connect() as conn:
        remaining = int(conn.execute(text("SELECT COUNT(*) FROM clinical_embeddings;")).scalar_one())
        assert remaining == count_before


def test_05_api_database_health_reports_pgvector_ready() -> None:
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/health/database")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["connected"] is True
        assert body["clinical_tables_accessible"] == 22
        pgv = body["pgvector"]
        assert pgv["available_on_server"] is True
        assert pgv["enabled_in_database"] is True
        assert pgv["enabled_version"] is not None
        assert pgv["clinical_embeddings_vector_column_type"] == "vector"
        assert pgv["vector_search_ready"] is True
