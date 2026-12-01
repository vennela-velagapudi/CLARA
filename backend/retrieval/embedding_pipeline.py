"""Resumable, idempotent, privacy-safe local clinical embedding pipeline (Phase 4B).

Guarantees:
- Uses ONLY local Ollama (`nomic-embed-text:latest`, 768 dims) via `EmbeddingProvider`.
- Validates exact 768 dimensions and finite floats before inserting into PostgreSQL.
- Commits per batch with exponential-backoff retries so runs are safely resumable.
- Idempotent upsert on `(source_table, source_record_id, embedding_model)` prevents duplicates.
- Privacy-safe logging: never logs clinical text, values, or patient-identifiable details.
- Supports strictly patient-scoped (`WHERE subject_id = :sid`) pgvector cosine search.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.db.models import ClinicalEmbedding
from backend.retrieval.clinical_text_builder import (
    SUPPORTED_EMBEDDING_TABLES,
    ClinicalDocument,
    count_eligible_records,
    extract_clinical_documents,
)
from backend.retrieval.embeddings import EmbeddingProvider, OllamaEmbeddingProvider

logger = get_logger("retrieval.embedding_pipeline")


class EmbeddingValidationError(ValueError):
    """Raised when an embedding vector fails dimension or numeric finiteness checks."""


def validate_embedding_vector(vector: Sequence[float], *, expected_dimension: int = 768) -> list[float]:
    """Validate exact dimension and finite float values before PostgreSQL storage."""
    if not isinstance(vector, (list, tuple)):
        raise EmbeddingValidationError("Embedding vector must be a sequence of floats.")
    if len(vector) != expected_dimension:
        raise EmbeddingValidationError(
            f"Expected {expected_dimension}-dimensional embedding, received {len(vector)}."
        )
    validated: list[float] = []
    for val in vector:
        fval = float(val)
        if not math.isfinite(fval):
            raise EmbeddingValidationError("Embedding vector contains non-finite value (NaN or Inf).")
        validated.append(fval)
    return validated


@dataclass
class TableIngestionSummary:
    """Aggregate, privacy-safe progress summary for one source table."""

    source_table: str
    eligible_extracted: int = 0
    skipped_existing: int = 0
    embedded_upserted: int = 0
    failed_batches: int = 0
    failed_records: int = 0
    elapsed_seconds: float = 0.0


@dataclass
class EmbeddingRunSummary:
    """Aggregate, privacy-safe summary across an entire embedding pipeline execution."""

    embedding_model: str
    embedding_dimension: int
    batch_size: int
    tables_processed: list[TableIngestionSummary] = field(default_factory=list)
    total_extracted: int = 0
    total_skipped: int = 0
    total_embedded: int = 0
    total_failed_records: int = 0
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class TableCoverageRow:
    source_table: str
    eligible_count: int
    embedded_count: int
    distinct_patients: int
    coverage_pct: float


@dataclass(frozen=True)
class EmbeddingCoverageReport:
    embedding_model: str
    total_eligible: int
    total_embedded: int
    total_coverage_pct: float
    distinct_patients_covered: int
    notes_module_available: bool
    by_table: list[TableCoverageRow]


def _upsert_batch(
    session: Session,
    docs: Sequence[ClinicalDocument],
    vectors: Sequence[list[float]],
    *,
    embedding_model: str,
    embedding_dimension: int,
) -> int:
    """Idempotently upsert a validated batch into `clinical_embeddings`."""
    dialect_name = session.get_bind().dialect.name
    rows = [
        {
            "subject_id": doc.subject_id,
            "hadm_id": doc.hadm_id,
            "stay_id": doc.stay_id,
            "source_table": doc.source_table,
            "source_record_id": doc.source_record_id,
            "content_reference": doc.content_reference,
            "content_text": doc.content_text,
            "embedding_model": embedding_model,
            "embedding_dimension": embedding_dimension,
            "embedding": vec,
            "metadata_json": doc.metadata_json,
        }
        for doc, vec in zip(docs, vectors, strict=True)
    ]

    if dialect_name == "postgresql":
        stmt = pg_insert(ClinicalEmbedding).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_clinical_embeddings_source_model",
            set_={
                "subject_id": stmt.excluded.subject_id,
                "hadm_id": stmt.excluded.hadm_id,
                "stay_id": stmt.excluded.stay_id,
                "content_reference": stmt.excluded.content_reference,
                "content_text": stmt.excluded.content_text,
                "embedding_dimension": stmt.excluded.embedding_dimension,
                "embedding": stmt.excluded.embedding,
                "metadata_json": stmt.excluded.metadata_json,
            },
        )
        session.execute(stmt)
        session.commit()
        return len(rows)

    # SQLite fallback for in-memory unit testing
    for row_data in rows:
        existing = session.execute(
            select(ClinicalEmbedding).where(
                ClinicalEmbedding.source_table == row_data["source_table"],
                ClinicalEmbedding.source_record_id == row_data["source_record_id"],
                ClinicalEmbedding.embedding_model == row_data["embedding_model"],
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.subject_id = row_data["subject_id"]
            existing.hadm_id = row_data["hadm_id"]
            existing.stay_id = row_data["stay_id"]
            existing.content_reference = row_data["content_reference"]
            existing.content_text = row_data["content_text"]
            existing.embedding_dimension = row_data["embedding_dimension"]
            existing.embedding = row_data["embedding"]
            existing.metadata_json = row_data["metadata_json"]
        else:
            session.add(ClinicalEmbedding(**row_data))
    session.commit()
    return len(rows)


class ClinicalEmbeddingPipeline:
    """Batch, retryable, resumable local clinical embedding generator."""

    def __init__(
        self,
        session: Session,
        *,
        provider: EmbeddingProvider | None = None,
        settings: AppSettings | None = None,
        expected_dimension: int = 768,
        batch_size: int = 64,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.0,
    ) -> None:
        if batch_size < 1 or batch_size > 256:
            raise ValueError("batch_size must be between 1 and 256.")
        if max_retries < 1:
            raise ValueError("max_retries must be >= 1.")

        self.session = session
        self.settings = settings or get_app_settings()
        self.provider = provider or OllamaEmbeddingProvider(settings=self.settings)
        self.expected_dimension = expected_dimension
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds

    def _existing_record_ids(self, source_table: str) -> set[str]:
        stmt = select(ClinicalEmbedding.source_record_id).where(
            ClinicalEmbedding.source_table == source_table,
            ClinicalEmbedding.embedding_model == self.provider.model_name,
        )
        return set(self.session.execute(stmt).scalars().all())

    def _embed_with_retries(self, texts: list[str]) -> list[list[float]]:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                raw_vectors = self.provider.embed_texts(texts)
                if len(raw_vectors) != len(texts):
                    raise EmbeddingValidationError(
                        f"Provider returned {len(raw_vectors)} vectors for {len(texts)} inputs."
                    )
                return [
                    validate_embedding_vector(vec, expected_dimension=self.expected_dimension)
                    for vec in raw_vectors
                ]
            except EmbeddingValidationError:
                # Dimension/NaN errors are deterministic validation errors; do not retry blindly.
                raise
            except (LLMServiceError, Exception) as exc:
                last_exc = exc
                logger.warning(
                    "Embedding batch attempt %s/%s failed (%s).",
                    attempt,
                    self.max_retries,
                    type(exc).__name__,
                )
                if attempt < self.max_retries and self.retry_backoff_seconds > 0:
                    time.sleep(self.retry_backoff_seconds * (2 ** (attempt - 1)))
        assert last_exc is not None
        raise last_exc

    def run(
        self,
        *,
        tables: Sequence[str] | None = None,
        subject_ids: Sequence[int] | None = None,
        limit_per_table: int | None = None,
        force: bool = False,
        continue_on_batch_error: bool = True,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> EmbeddingRunSummary:
        """Generate and store embeddings across selected tables with resumability."""
        run_start = time.perf_counter()
        selected_tables = tuple(tables) if tables is not None else SUPPORTED_EMBEDDING_TABLES
        summary = EmbeddingRunSummary(
            embedding_model=self.provider.model_name,
            embedding_dimension=self.expected_dimension,
            batch_size=self.batch_size,
        )

        for table_name in selected_tables:
            t0 = time.perf_counter()
            docs = extract_clinical_documents(
                self.session,
                tables=[table_name],
                subject_ids=subject_ids,
                limit_per_table=limit_per_table,
            )
            tbl_summary = TableIngestionSummary(
                source_table=table_name,
                eligible_extracted=len(docs),
            )

            if not force and docs:
                existing_ids = self._existing_record_ids(table_name)
                pending = [d for d in docs if d.source_record_id not in existing_ids]
                tbl_summary.skipped_existing = len(docs) - len(pending)
            else:
                pending = docs

            logger.info(
                "Embedding table=%s extracted=%s skipped=%s pending=%s batch_size=%s.",
                table_name,
                tbl_summary.eligible_extracted,
                tbl_summary.skipped_existing,
                len(pending),
                self.batch_size,
            )

            processed_in_table = 0
            for start_idx in range(0, len(pending), self.batch_size):
                batch_docs = pending[start_idx : start_idx + self.batch_size]
                batch_texts = [d.content_text for d in batch_docs]
                try:
                    vectors = self._embed_with_retries(batch_texts)
                    upserted = _upsert_batch(
                        self.session,
                        batch_docs,
                        vectors,
                        embedding_model=self.provider.model_name,
                        embedding_dimension=self.expected_dimension,
                    )
                    tbl_summary.embedded_upserted += upserted
                    processed_in_table += upserted
                except Exception as exc:
                    self.session.rollback()
                    tbl_summary.failed_batches += 1
                    tbl_summary.failed_records += len(batch_docs)
                    logger.error(
                        "Embedding batch failed for table=%s offset=%s count=%s (%s).",
                        table_name,
                        start_idx,
                        len(batch_docs),
                        type(exc).__name__,
                    )
                    if not continue_on_batch_error:
                        raise

                if progress_callback is not None:
                    progress_callback(table_name, processed_in_table, len(pending))

            tbl_summary.elapsed_seconds = round(time.perf_counter() - t0, 2)
            summary.tables_processed.append(tbl_summary)
            summary.total_extracted += tbl_summary.eligible_extracted
            summary.total_skipped += tbl_summary.skipped_existing
            summary.total_embedded += tbl_summary.embedded_upserted
            summary.total_failed_records += tbl_summary.failed_records

        summary.elapsed_seconds = round(time.perf_counter() - run_start, 2)
        logger.info(
            "Embedding run finished: model=%s extracted=%s skipped=%s embedded=%s failed=%s elapsed=%.2fs.",
            summary.embedding_model,
            summary.total_extracted,
            summary.total_skipped,
            summary.total_embedded,
            summary.total_failed_records,
            summary.elapsed_seconds,
        )
        return summary


def get_embedding_coverage(
    session: Session,
    *,
    embedding_model: str | None = None,
    tables: Sequence[str] | None = None,
) -> EmbeddingCoverageReport:
    """Compute privacy-safe embedding coverage counts by source table."""
    cfg = get_app_settings()
    model_name = embedding_model or cfg.ollama_embedding_model
    selected = tuple(tables) if tables is not None else SUPPORTED_EMBEDDING_TABLES
    eligible_map = count_eligible_records(session, tables=selected)

    grouped_stmt = (
        select(
            ClinicalEmbedding.source_table,
            func.count(ClinicalEmbedding.embedding_id),
            func.count(func.distinct(ClinicalEmbedding.subject_id)),
        )
        .where(
            ClinicalEmbedding.embedding_model == model_name,
            ClinicalEmbedding.source_table.in_(list(selected)),
        )
        .group_by(ClinicalEmbedding.source_table)
    )
    embedded_map: dict[str, tuple[int, int]] = {
        str(tbl): (int(cnt), int(pats)) for tbl, cnt, pats in session.execute(grouped_stmt).all()
    }

    distinct_pats = int(
        session.execute(
            select(func.count(func.distinct(ClinicalEmbedding.subject_id))).where(
                ClinicalEmbedding.embedding_model == model_name,
                ClinicalEmbedding.source_table.in_(list(selected)),
            )
        ).scalar_one()
    )

    rows: list[TableCoverageRow] = []
    total_eligible = 0
    total_embedded = 0
    for tbl in selected:
        elig = eligible_map.get(tbl, 0)
        emb, pats = embedded_map.get(tbl, (0, 0))
        pct = round((emb / elig) * 100.0, 2) if elig > 0 else 100.0
        rows.append(
            TableCoverageRow(
                source_table=tbl,
                eligible_count=elig,
                embedded_count=emb,
                distinct_patients=pats,
                coverage_pct=pct,
            )
        )
        total_eligible += elig
        total_embedded += emb

    total_pct = round((total_embedded / total_eligible) * 100.0, 2) if total_eligible > 0 else 100.0
    return EmbeddingCoverageReport(
        embedding_model=model_name,
        total_eligible=total_eligible,
        total_embedded=total_embedded,
        total_coverage_pct=total_pct,
        distinct_patients_covered=distinct_pats,
        notes_module_available=False,
        by_table=rows,
    )


def search_patient_embeddings(
    session: Session,
    *,
    subject_id: int,
    query_embedding: Sequence[float],
    top_k: int = 5,
    source_tables: Sequence[str] | None = None,
    embedding_model: str | None = None,
    expected_dimension: int = 768,
) -> list[tuple[ClinicalEmbedding, float]]:
    """Strictly patient-scoped pgvector cosine similarity search (`WHERE subject_id == subject_id`)."""
    vec = validate_embedding_vector(query_embedding, expected_dimension=expected_dimension)
    cos_dist = ClinicalEmbedding.embedding.cosine_distance(vec).label("cosine_distance")
    stmt = (
        select(ClinicalEmbedding, cos_dist)
        .where(
            ClinicalEmbedding.subject_id == subject_id,
            ClinicalEmbedding.embedding.is_not(None),
        )
        .order_by(cos_dist.asc())
        .limit(top_k)
    )
    if source_tables:
        stmt = stmt.where(ClinicalEmbedding.source_table.in_(list(source_tables)))
    if embedding_model:
        stmt = stmt.where(ClinicalEmbedding.embedding_model == embedding_model)

    return [(row[0], float(row[1])) for row in session.execute(stmt).all()]
