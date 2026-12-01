"""Database and local Ollama LLM health endpoints (`/api/v1/health/*`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import Engine, inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.api.deps import get_db_engine, get_db_session_dep, get_ollama_client
from backend.db.config import get_db_settings
from backend.db.session import check_db_connection
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embedding_pipeline import get_embedding_coverage
from backend.retrieval.embeddings import inspect_vector_storage_status
from backend.schemas.health import (
    DatabaseHealthResponse,
    EmbeddingCoverageResponse,
    EmbeddingTableCoverageSchema,
    LLMHealthResponse,
    PgVectorStatusSchema,
)

router = APIRouter(prefix="/health", tags=["Health"])

EXPECTED_CLINICAL_TABLES: frozenset[str] = frozenset(
    {
        "patients",
        "admissions",
        "d_icd_diagnoses",
        "diagnoses_icd",
        "drgcodes",
        "d_labitems",
        "labevents",
        "pharmacy",
        "prescriptions",
        "emar",
        "d_icd_procedures",
        "procedures_icd",
        "icustays",
        "d_items",
        "icu_chartevents",
        "icu_inputevents",
        "icu_outputevents",
        "icu_procedureevents",
        "transfers",
        "services",
        "omr",
        "microbiologyevents",
    }
)


@router.get(
    "/database",
    response_model=DatabaseHealthResponse,
    summary="Check PostgreSQL connectivity, clinical tables, and pgvector status",
)
def database_health(
    response: Response,
    engine: Engine = Depends(get_db_engine),
) -> DatabaseHealthResponse:
    try:
        conn_info = check_db_connection(engine)
        actual_tables = set(inspect(engine).get_table_names(schema="public"))
        accessible_count = len(EXPECTED_CLINICAL_TABLES & actual_tables)
        vec_status = inspect_vector_storage_status(engine)
    except SQLAlchemyError as exc:
        meta = get_db_settings().safe_connection_summary()
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DatabaseHealthResponse(
            status="unavailable",
            connected=False,
            clinical_tables_expected=len(EXPECTED_CLINICAL_TABLES),
            clinical_tables_accessible=0,
            detail=(
                f"Unable to connect to local PostgreSQL ({type(exc).__name__}) "
                f"at {meta['host']}:{meta['port']}/{meta['database']}."
            ),
        )

    is_healthy = accessible_count == len(EXPECTED_CLINICAL_TABLES)
    return DatabaseHealthResponse(
        status="healthy" if is_healthy else "degraded",
        connected=True,
        database=conn_info["database"],
        server_version=conn_info["server_version"],
        clinical_tables_expected=len(EXPECTED_CLINICAL_TABLES),
        clinical_tables_accessible=accessible_count,
        pgvector=PgVectorStatusSchema(
            available_on_server=vec_status.pgvector_available,
            available_version=vec_status.pgvector_available_version,
            enabled_in_database=vec_status.pgvector_enabled,
            enabled_version=vec_status.pgvector_enabled_version,
            clinical_embeddings_vector_column_type=vec_status.embedding_column_type,
            vector_search_ready=vec_status.vector_search_ready,
            status_note=vec_status.reason,
        ),
        detail=(
            "PostgreSQL is connected and all 22 clinical tables are accessible."
            if is_healthy
            else f"Connected, but only {accessible_count}/{len(EXPECTED_CLINICAL_TABLES)} clinical tables are accessible."
        ),
    )


@router.get(
    "/llm",
    response_model=LLMHealthResponse,
    summary="Check local Ollama availability and installed model status",
)
def llm_health(
    ollama: OllamaClient = Depends(get_ollama_client),
) -> LLMHealthResponse:
    return ollama.check_health()


@router.get(
    "/embeddings",
    response_model=EmbeddingCoverageResponse,
    summary="Report aggregate clinical embedding coverage by source table (zero clinical content)",
)
def embeddings_coverage(
    session: Session = Depends(get_db_session_dep),
) -> EmbeddingCoverageResponse:
    report = get_embedding_coverage(session)
    return EmbeddingCoverageResponse(
        embedding_model=report.embedding_model,
        embedding_dimension=768,
        total_eligible=report.total_eligible,
        total_embedded=report.total_embedded,
        total_coverage_pct=report.total_coverage_pct,
        distinct_patients_covered=report.distinct_patients_covered,
        notes_module_available=report.notes_module_available,
        by_table=[
            EmbeddingTableCoverageSchema(
                source_table=r.source_table,
                eligible_count=r.eligible_count,
                embedded_count=r.embedded_count,
                distinct_patients=r.distinct_patients,
                coverage_pct=r.coverage_pct,
            )
            for r in report.by_table
        ],
    )
