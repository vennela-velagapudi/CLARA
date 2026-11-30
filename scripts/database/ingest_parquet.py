#!/usr/bin/env python3
"""Reproducible, transactional, idempotent Parquet-to-PostgreSQL ingestion pipeline.

Loads all 22 cleaned Phase 1 Parquet files from `data/processed/` into PostgreSQL
in strict foreign-key dependency order using batched psycopg COPY into a
transaction-scoped staging table + `INSERT ... ON CONFLICT DO NOTHING`.

Privacy & integrity guarantees:
- Never modifies Parquet files (verified via before/after SHA-256).
- Never prints patient-level records, clinical values, or credentials.
- Preserves NULLs, nullable `hadm_id` relationships, and leading-zero clinical codes.
- Safe to rerun repeatedly without creating duplicate rows.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq
from sqlalchemy import Engine, text

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.db.config import get_db_settings
from backend.db.session import create_db_engine


@dataclass(frozen=True)
class IngestionTableConfig:
    """Mapping from a cleaned Parquet file to its PostgreSQL table."""

    table_name: str
    parquet_filename: str
    surrogate_pk_column: str | None = None
    date_columns: tuple[str, ...] = ()


# Strict topological FK dependency order across all 22 cleaned tables.
INGESTION_ORDER: tuple[IngestionTableConfig, ...] = (
    # Level 0: Independent root & reference dictionaries
    IngestionTableConfig("patients", "patients.parquet", date_columns=("dod",)),
    IngestionTableConfig("d_icd_diagnoses", "d_icd_diagnoses.parquet"),
    IngestionTableConfig("d_icd_procedures", "d_icd_procedures.parquet"),
    IngestionTableConfig("d_labitems", "d_labitems.parquet"),
    IngestionTableConfig("d_items", "d_items.parquet"),
    # Level 1: Hospital encounters (depends on patients)
    IngestionTableConfig("admissions", "admissions.parquet"),
    # Level 2: ICU stays (depends on patients, admissions)
    IngestionTableConfig("icustays", "icustays.parquet"),
    # Level 3: Clinical fact & event tables
    IngestionTableConfig("diagnoses_icd", "diagnoses_icd.parquet"),
    IngestionTableConfig("drgcodes", "drgcodes.parquet"),
    IngestionTableConfig("labevents", "labevents.parquet"),
    IngestionTableConfig("pharmacy", "pharmacy.parquet"),
    IngestionTableConfig("prescriptions", "prescriptions.parquet", surrogate_pk_column="prescription_id"),
    IngestionTableConfig("emar", "emar.parquet"),
    IngestionTableConfig("procedures_icd", "procedures_icd.parquet", date_columns=("chartdate",)),
    IngestionTableConfig("icu_chartevents", "icu_chartevents.parquet", surrogate_pk_column="chartevent_id"),
    IngestionTableConfig("icu_inputevents", "icu_inputevents.parquet", surrogate_pk_column="inputevent_id"),
    IngestionTableConfig("icu_outputevents", "icu_outputevents.parquet", surrogate_pk_column="outputevent_id"),
    IngestionTableConfig("icu_procedureevents", "icu_procedureevents.parquet", surrogate_pk_column="procedureevent_id"),
    IngestionTableConfig("transfers", "transfers.parquet"),
    IngestionTableConfig("services", "services.parquet"),
    IngestionTableConfig("omr", "omr.parquet", date_columns=("chartdate",)),
    IngestionTableConfig(
        "microbiologyevents",
        "microbiologyevents.parquet",
        date_columns=("chartdate", "storedate"),
    ),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_parquet_hashes(processed_dir: Path) -> dict[str, str]:
    """Snapshot SHA-256 of all expected Parquet files before/after ingestion."""
    hashes: dict[str, str] = {}
    for cfg in INGESTION_ORDER:
        p = processed_dir / cfg.parquet_filename
        if p.exists():
            hashes[cfg.parquet_filename] = _sha256_file(p)
    return hashes


def _sanitize_value(val: Any, is_date_col: bool = False) -> Any:
    """Convert pandas/numpy/pyarrow scalars to native Python types, preserving NULL as None."""
    if val is None:
        return None
    if val is pd.NA or val is pd.NaT:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        py_dt = val.to_pydatetime()
        return py_dt.date() if is_date_col else py_dt
    if isinstance(val, datetime) and is_date_col:
        return val.date()
    if isinstance(val, date):
        return val
    # Native numpy scalar conversion (e.g. numpy.int64, numpy.bool_, numpy.float64)
    if hasattr(val, "item") and not isinstance(val, (bytes, bytearray, str)):
        item = val.item()
        if isinstance(item, float) and math.isnan(item):
            return None
        return item
    return val


def ingest_single_table(
    engine: Engine,
    cfg: IngestionTableConfig,
    processed_dir: Path,
    batch_size: int = 25_000,
) -> dict[str, Any]:
    """Load one Parquet file into PostgreSQL transactionally and idempotently."""
    parquet_path = processed_dir / cfg.parquet_filename
    if not parquet_path.exists():
        raise FileNotFoundError(f"Missing cleaned Parquet file: {parquet_path}")

    started = time.perf_counter()
    parquet_file = pq.ParquetFile(parquet_path)
    parquet_rows = parquet_file.metadata.num_rows
    parquet_cols = parquet_file.schema_arrow.names

    target_cols = (
        [cfg.surrogate_pk_column, *parquet_cols] if cfg.surrogate_pk_column else list(parquet_cols)
    )
    quoted_cols = ", ".join(f'"{c}"' for c in target_cols)
    date_col_flags = [c in cfg.date_columns for c in target_cols]

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            cur.execute(f'SELECT COUNT(*) FROM "{cfg.table_name}";')
            rows_before = int(cur.fetchone()[0])

            stage_name = f"_stage_{cfg.table_name}"
            cur.execute(
                f'CREATE TEMP TABLE "{stage_name}" '
                f'(LIKE "{cfg.table_name}" INCLUDING DEFAULTS) ON COMMIT DROP;'
            )

            next_surrogate_id = 1
            batch_count = 0

            with cur.copy(f'COPY "{stage_name}" ({quoted_cols}) FROM STDIN') as copy:
                for arrow_batch in parquet_file.iter_batches(batch_size=batch_size):
                    batch_count += 1
                    df_batch = arrow_batch.to_pandas()
                    if cfg.surrogate_pk_column:
                        end_id = next_surrogate_id + len(df_batch)
                        df_batch.insert(
                            0,
                            cfg.surrogate_pk_column,
                            range(next_surrogate_id, end_id),
                        )
                        next_surrogate_id = end_id

                    # Convert column-wise to native Python objects preserving NULLs.
                    col_lists = [
                        [_sanitize_value(v, is_date_col=is_dt) for v in df_batch[col].tolist()]
                        for col, is_dt in zip(target_cols, date_col_flags, strict=True)
                    ]
                    for row_tuple in zip(*col_lists, strict=True):
                        copy.write_row(row_tuple)

            cur.execute(
                f'INSERT INTO "{cfg.table_name}" ({quoted_cols}) '
                f'SELECT {quoted_cols} FROM "{stage_name}" '
                f"ON CONFLICT DO NOTHING;"
            )
            rows_inserted = int(cur.rowcount) if cur.rowcount is not None and cur.rowcount >= 0 else 0

            cur.execute(f'SELECT COUNT(*) FROM "{cfg.table_name}";')
            rows_after = int(cur.fetchone()[0])

        raw_conn.commit()
    except Exception as exc:
        raw_conn.rollback()
        # Never expose raw clinical values from database exception context in logs.
        raise RuntimeError(
            f"Ingestion rolled back for table '{cfg.table_name}' due to {type(exc).__name__}."
        ) from None
    finally:
        raw_conn.close()

    elapsed = round(time.perf_counter() - started, 3)
    return {
        "table_name": cfg.table_name,
        "parquet_file": cfg.parquet_filename,
        "parquet_rows": parquet_rows,
        "rows_before": rows_before,
        "rows_inserted": rows_inserted,
        "rows_skipped_existing": parquet_rows - rows_inserted,
        "rows_after": rows_after,
        "batches": batch_count,
        "elapsed_seconds": elapsed,
        "row_count_matches_parquet": rows_after == parquet_rows,
    }


def ingest_all_tables(
    engine: Engine,
    processed_dir: Path,
    batch_size: int = 25_000,
    tables_filter: set[str] | None = None,
) -> dict[str, Any]:
    """Ingest all 22 cleaned Parquet datasets in FK order and verify Parquet immutability."""
    before_hashes = snapshot_parquet_hashes(processed_dir)
    started = time.perf_counter()

    results: list[dict[str, Any]] = []
    for cfg in INGESTION_ORDER:
        if tables_filter and cfg.table_name not in tables_filter:
            continue
        res = ingest_single_table(engine, cfg, processed_dir, batch_size=batch_size)
        results.append(res)
        print(
            f"[{res['table_name']:<20}] parquet={res['parquet_rows']:>7,} | "
            f"inserted={res['rows_inserted']:>7,} | total_db={res['rows_after']:>7,} | "
            f"{res['elapsed_seconds']:>5.2f}s"
        )

    after_hashes = snapshot_parquet_hashes(processed_dir)
    parquet_unchanged = before_hashes == after_hashes

    total_parquet_rows = sum(r["parquet_rows"] for r in results)
    total_inserted = sum(r["rows_inserted"] for r in results)
    total_db_rows = sum(r["rows_after"] for r in results)

    # Confirm zero rows in clinical_embeddings (no embeddings generated in Phase 2).
    with engine.connect() as conn:
        embeddings_count = int(
            conn.execute(text("SELECT COUNT(*) FROM clinical_embeddings;")).scalar_one()
        )

    return {
        "tables_ingested": len(results),
        "total_parquet_rows": total_parquet_rows,
        "total_rows_inserted": total_inserted,
        "total_db_rows": total_db_rows,
        "clinical_embeddings_rows": embeddings_count,
        "all_counts_match": all(r["row_count_matches_parquet"] for r in results),
        "parquet_files_unchanged": parquet_unchanged,
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "tables": results,
    }


def main(argv: list[str] | None = None) -> int:
    settings = get_db_settings()
    parser = argparse.ArgumentParser(
        description="Ingest cleaned Phase 1 MIMIC-IV Demo 2.2 Parquet files into PostgreSQL."
    )
    parser.add_argument(
        "--processed-dir",
        type=Path,
        default=settings.resolved_processed_dir(),
        help="Directory containing cleaned Parquet files (default: data/processed).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=25_000,
        help="Rows per Parquet batch read (default: 25,000).",
    )
    args = parser.parse_args(argv)

    engine = create_db_engine(settings)
    try:
        summary = ingest_all_tables(
            engine=engine,
            processed_dir=args.processed_dir.resolve(),
            batch_size=args.batch_size,
        )
    finally:
        engine.dispose()

    print("-" * 78)
    print(f"Tables loaded            : {summary['tables_ingested']}")
    print(f"Total Parquet rows       : {summary['total_parquet_rows']:,}")
    print(f"Rows inserted this run   : {summary['total_rows_inserted']:,}")
    print(f"Total DB rows (22 tables): {summary['total_db_rows']:,}")
    print(f"All counts reconciled    : {summary['all_counts_match']}")
    print(f"Parquet files untouched  : {summary['parquet_files_unchanged']}")
    print(f"Elapsed time             : {summary['elapsed_seconds']}s")

    return 0 if (summary["all_counts_match"] and summary["parquet_files_unchanged"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
