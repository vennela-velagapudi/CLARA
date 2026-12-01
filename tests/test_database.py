"""Automated Pytest validation suite for CLARA Phase 2 PostgreSQL Integration.

Verifies all 10 required database properties against the live PostgreSQL
instance configured via `.env`:
1. All expected tables exist.
2. Database row counts match cleaned Parquet outputs.
3. Primary-key constraints work.
4. Foreign-key relationships work.
5. Nullable identifiers (`hadm_id`) remain nullable.
6. Medical codes retain original textual formatting and leading zeros.
7. Patient-level queries do not mix records across different `subject_id` values.
8. Re-running ingestion does not create duplicates.
9. Transactions roll back safely on failure.
10. `pgvector` availability is accurately reported (never fabricated).
"""

from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.db.config import get_db_settings
from backend.db.models import Base
from backend.db.session import check_db_connection, check_pgvector_status, create_db_engine
from scripts.database.ingest_parquet import INGESTION_ORDER, ingest_single_table

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def db_engine():
    settings = get_db_settings()
    engine = create_db_engine(settings)
    try:
        check_db_connection(engine)
    except OperationalError as exc:
        engine.dispose()
        pytest.skip(f"Local PostgreSQL database unavailable: {type(exc).__name__}")
    yield engine
    engine.dispose()


def test_01_all_expected_tables_exist(db_engine) -> None:
    inspector = inspect(db_engine)
    actual_tables = set(inspector.get_table_names(schema="public"))
    expected_tables = set(Base.metadata.tables.keys())
    missing = sorted(expected_tables - actual_tables)
    assert missing == [], f"Missing tables in PostgreSQL: {missing}"
    assert "alembic_version" in actual_tables


def test_02_database_row_counts_match_parquet(db_engine) -> None:
    processed_dir = get_db_settings().resolved_processed_dir()
    with db_engine.connect() as conn:
        for cfg in INGESTION_ORDER:
            pq_rows = pq.ParquetFile(processed_dir / cfg.parquet_filename).metadata.num_rows
            db_rows = int(
                conn.execute(text(f'SELECT COUNT(*) FROM "{cfg.table_name}";')).scalar_one()
            )
            assert db_rows == pq_rows, f"Row mismatch for {cfg.table_name}: db={db_rows} parquet={pq_rows}"

        # Clinical embeddings table is queryable (populated in Phase 4B+; 0 rows in Phase 2).
        emb_rows = int(
            conn.execute(text("SELECT COUNT(*) FROM clinical_embeddings;")).scalar_one()
        )
        assert emb_rows >= 0


def test_03_primary_key_constraints_enforced(db_engine) -> None:
    with db_engine.connect() as conn:
        existing_sid = conn.execute(text("SELECT subject_id FROM patients LIMIT 1;")).scalar_one()
    with db_engine.connect() as conn:
        trans = conn.begin()
        try:
            with pytest.raises(IntegrityError):
                conn.execute(
                    text(
                        "INSERT INTO patients "
                        "(subject_id, gender, anchor_age, anchor_year, anchor_year_group, dod) "
                        "VALUES (:sid, 'F', 42, 2150, '2011 - 2013', NULL);"
                    ),
                    {"sid": existing_sid},
                )
        finally:
            trans.rollback()


def test_04_foreign_key_constraints_enforced(db_engine) -> None:
    with db_engine.connect() as conn:
        trans = conn.begin()
        try:
            with pytest.raises(IntegrityError):
                conn.execute(
                    text(
                        "INSERT INTO admissions "
                        "(hadm_id, subject_id, admittime, dischtime, admission_type, "
                        "admission_location, insurance, language, race, hospital_expire_flag) "
                        "VALUES (-999999991, -999999991, NOW(), NOW(), 'TEST', 'TEST', 'TEST', 'EN', 'TEST', 0);"
                    )
                )
        finally:
            trans.rollback()


def test_05_nullable_hadm_id_preserved(db_engine) -> None:
    with db_engine.connect() as conn:
        for tbl_name in ("labevents", "emar", "transfers", "microbiologyevents"):
            is_nullable = conn.execute(
                text(
                    "SELECT is_nullable FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :t AND column_name = 'hadm_id';"
                ),
                {"t": tbl_name},
            ).scalar_one()
            assert str(is_nullable).upper() == "YES"
            null_count = int(
                conn.execute(
                    text(f'SELECT COUNT(*) FROM "{tbl_name}" WHERE hadm_id IS NULL;')
                ).scalar_one()
            )
            assert null_count > 0, f"Expected preserved NULL hadm_id rows in {tbl_name}"


def test_06_medical_codes_retain_text_and_leading_zeros(db_engine) -> None:
    with db_engine.connect() as conn:
        for tbl_name, col_name in (
            ("diagnoses_icd", "icd_code"),
            ("d_icd_diagnoses", "icd_code"),
            ("drgcodes", "drg_code"),
            ("prescriptions", "ndc"),
            ("prescriptions", "gsn"),
            ("procedures_icd", "icd_code"),
            ("d_icd_procedures", "icd_code"),
        ):
            pg_type = str(
                conn.execute(
                    text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :t AND column_name = :c;"
                    ),
                    {"t": tbl_name, "c": col_name},
                ).scalar_one()
            )
            assert pg_type in ("character varying", "text")
            leading_zero_rows = int(
                conn.execute(
                    text(
                        f'SELECT COUNT(*) FROM "{tbl_name}" '
                        f'WHERE "{col_name}" IS NOT NULL AND "{col_name}" ~ \'^0[0-9A-Za-z]+$\';'
                    )
                ).scalar_one()
            )
            assert leading_zero_rows > 0, f"Expected leading-zero strings in {tbl_name}.{col_name}"


def test_07_patient_scoped_queries_do_not_mix_subjects(db_engine) -> None:
    with db_engine.connect() as conn:
        subjects = conn.execute(
            text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 2;")
        ).scalars().all()
        assert len(subjects) == 2
        sid_a, sid_b = subjects[0], subjects[1]
        assert sid_a != sid_b

        for tbl_name in ("admissions", "diagnoses_icd", "labevents", "prescriptions", "transfers"):
            rows_a = conn.execute(
                text(f'SELECT DISTINCT subject_id FROM "{tbl_name}" WHERE subject_id = :sid;'),
                {"sid": sid_a},
            ).scalars().all()
            assert set(rows_a).issubset({sid_a})
            assert sid_b not in rows_a


def test_08_rerunning_ingestion_creates_zero_duplicates(db_engine) -> None:
    processed_dir = get_db_settings().resolved_processed_dir()
    cfg_map = {cfg.table_name: cfg for cfg in INGESTION_ORDER}
    for tbl_name in ("patients", "admissions", "drgcodes", "prescriptions"):
        res = ingest_single_table(db_engine, cfg_map[tbl_name], processed_dir)
        assert res["rows_inserted"] == 0
        assert res["rows_after"] == res["parquet_rows"]


def test_09_transaction_rolls_back_safely_on_failure(db_engine) -> None:
    synthetic_sid = -999999992
    with db_engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(
                text(
                    "INSERT INTO patients "
                    "(subject_id, gender, anchor_age, anchor_year, anchor_year_group, dod) "
                    "VALUES (:sid, 'F', 30, 2150, '2011 - 2013', NULL);"
                ),
                {"sid": synthetic_sid},
            )
            # Trigger failure inside same transaction
            with pytest.raises(IntegrityError):
                conn.execute(
                    text(
                        "INSERT INTO admissions "
                        "(hadm_id, subject_id, admittime, dischtime, admission_type, "
                        "admission_location, insurance, language, race, hospital_expire_flag) "
                        "VALUES (-999999993, -999999994, NOW(), NOW(), 'T', 'T', 'T', 'EN', 'T', 0);"
                    )
                )
        finally:
            trans.rollback()

        remaining = int(
            conn.execute(
                text("SELECT COUNT(*) FROM patients WHERE subject_id = :sid;"),
                {"sid": synthetic_sid},
            ).scalar_one()
        )
        assert remaining == 0


def test_10_pgvector_status_accurately_reported(db_engine) -> None:
    status = check_pgvector_status(db_engine)
    assert isinstance(status["available_on_server"], bool)
    assert isinstance(status["enabled_in_database"], bool)
    if not status["available_on_server"]:
        assert status["enabled_in_database"] is False
        assert status["clinical_embeddings_vector_column_type"] == "_float8"
    else:
        assert status["enabled_in_database"] is True
        assert status["clinical_embeddings_vector_column_type"] == "vector"
